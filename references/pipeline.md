# 算力简报 · 定时链路说明

> 版本 1.0.0 ｜ 更新 2026-12-11 ｜ 适用技能 `suanli-brief`
> 这份文档写给两类读者：**要维护它的人**（怎么加源、怎么改口径、坏了怎么修），和**要用它的人**（每天在哪里拿到什么）。

---

## 一、这套东西在干什么

一句话：**每天早上 9 点，把 40 多个源里的硬件产业链信息，压成一份能直接读的日报；不重抓历史，周报月报从本地分片按需取用。**

解决的问题有两个：

1. 硬件/服务器/存储/AI 的消息散在几十个站点，人肉刷太慢，而且**价格与供货信号容易被淹没在消费数码里**
2. 每天全量记录原始新闻既存不下也没必要——真正要留的是「事实 + 数字 + 出处」，其余交给链接

### 链路总览

```
        46 个源（RSS + 1 个 HTML 列表页）
                    │
                    ▼
        ┌───────────────────────┐
        │ fetch.py   采集/过滤/去重 │  → data/raw/YYYY-MM-DD.json（约 600KB）
        └───────────────────────┘
                    │
                    ▼
        ┌───────────────────────┐
        │ classify.py  条目级分类  │  源级分类只作默认，强信号词才覆盖
        └───────────────────────┘
                    │
                    ▼
        ┌───────────────────────┐
        │ shard.py   关键点分片    │  → data/shards/YYYY-MM/YYYY-MM-DD.jsonl（约 55–150 条）
        └───────────────────────┘        跨日抑制：7 天内同一事件合并并累加 seen_days
                    │
          ┌─────────┴─────────┐
          ▼                   ▼
   render.py 日报        hb.py 周报/月报
   （+编辑判断注入）      （只读分片，不重抓）
```

**关键设计**：日报是「当天的切片」，分片是「长期资产」。日报可以随时重渲染，分片不行——分片错了要重建。

---

## 二、目录与产物

```
C:\Users\Administrator\.workbuddy\skills\suanli-brief\
├─ SKILL.md                    技能说明（给 Agent 读）
├─ VERSION / CHANGELOG.md      版本与变更
├─ references\
│   ├─ sources.json            46 个在用源 + 27 个 search_only + 11 个 paused（含实测结论）
│   └─ pipeline.md             本文档
├─ scripts\
│   ├─ fetch.py                采集（RSS/Atom + HTML 列表页，含同域节流、重试）
│   ├─ classify.py             条目级分类纠偏
│   ├─ shard.py                分片（跨日抑制 + 月索引）
│   ├─ hb.py                   周报/月报聚合
│   └─ render.py               日报 HTML
└─ data\
    ├─ raw\YYYY-MM-DD.json     当日采集原始结果（可删，丢了要重抓）
    ├─ shards\YYYY-MM\
    │   ├─ YYYY-MM-DD.jsonl    日片（长期资产，不要删）
    │   └─ index.json          月索引：每日条数 / 分类分布 / 抑制数
    ├─ digests\
    │   ├─ daily-YYYY-MM-DD.html   日报
    │   └─ YYYY-Www.md             周报（2026-Www）
    ├─ editorial\YYYY-MM-DD.json   编辑判断（导语与趋势）
    └─ review\core-YYYY-MM-DD.md   core 条目复核清单
```

**哪些能删**：`raw/` 可删（重抓即可）；`digests/` 可删（重渲染即可，但需要 editorial）。
**哪些不能删**：`shards/`——删了就没有历史，周报月报全部失效。

---

## 三、每日自动任务

| 项 | 值 |
|---|---|
| 名称 | 算力简报 · 每日 9 点出刊 |
| 频率 | 每天 09:00（CST） |
| 状态 | ACTIVE |
| 任务 ID | `d3f42690-015e-4e38-a368-e3eca1aaaf7d` |
| 下次执行 | 2026-12-12 09:00 |

任务自带独立工作目录（`D:\WorkBuddy\automation-...`），但**所有命令都指向技能的绝对路径**，所以数据仍然落在技能目录下，不受工作目录影响。

### 它每次做的 6 步

| 步 | 命令 | 产出 |
|---|---|---|
| 1 | `python fetch.py --hours 16` | `data/raw/<D>.json` |
| 2 | `python classify.py --apply ..\data\raw\<D>.json` | 原地写回分类字段 |
| 3 | `python shard.py --date <D>` | `data/shards/<月>/<D>.jsonl` |
| 4 | 读分片，撰写 `data/editorial/<D>.json` | 导语 + 趋势段落 |
| 5 | `python render.py --date <D> --editorial ..\data\editorial\<D>.json` | `data/digests/daily-<D>.html` |
| 6 | 汇报 | 路径 / 条数 / 分类分布 / 待核时 / 缺失源 / Top5 |

### 写进任务里的硬约束

这几条都是实践踩出来的，不是拍脑袋：

| 约束 | 原因 |
|---|---|
| **必须 16 小时窗口**，禁用 30 小时 | 30 小时与前一天重叠过高：2026-12-11 曾有 146 条候选里 63 条是前一日重复 |
| **当天不许跑第二遍** | C114 连发会 5 个频道全部 403（实测 17:58 成功后 18:02 再跑即封） |
| **单源失败只重试一次**，等 60 秒 | 反复重试会把临时限流变成永久封禁 |
| **不许编造判断** | 趋势只能引用分片里真实存在的事实与数字；价格信号不足 3 条要明说 |
| **不许用旧数据冒充当日** | 全部源失败时如实说明无法出刊 |
| **不许擅自改源清单** | 临时 403 记缺失即可，长期失效才动 `sources.json` |

---

## 四、手动命令速查

所有命令都在技能的 `scripts\` 目录下执行。

```bash
cd /d "C:\Users\Administrator\.workbuddy\skills\suanli-brief\scripts"
```

### 采集

```bash
python fetch.py --hours 16                         # 日常窗口
python fetch.py --hours 30                         # 首次补数据（会重叠，别连着跑）
python fetch.py --only rss --dry                   # 只看 RSS 通道，不写文件
python fetch.py --hours 16 --out ..\data\raw\2026-12-12.json
```

### 分类纠偏

```bash
python classify.py --dry ..\data\raw\2026-12-11.json    # 只看分布变化，不写
python classify.py --apply ..\data\raw\2026-12-11.json  # 写回
python classify.py --apply --all                        # 处理 raw 下全部
```

### 分片

```bash
python shard.py --date 2026-12-12                    # 常规写入
python shard.py --date 2026-12-12 --dry              # 只统计
python shard.py --date 2026-12-12 --rebuild          # 口径调整后重建当日
python shard.py --date 2026-12-12 --min-rel related  # 放宽到 related
```

### 周报 / 月报

```bash
python hb.py weekly                    # 本周
python hb.py weekly --week 2026-W50
python hb.py monthly --month 2026-12
python hb.py weekly --dry              # 预览不写
```

### 日报

```bash
python render.py --date 2026-12-12
python render.py --date 2026-12-12 --editorial ..\data\editorial\2026-12-12.json
```

---

## 五、数据契约

### 分片记录（每行一条 JSON）

| 字段 | 含义 | 注意 |
|---|---|---|
| `fact` | **清洗后的标题** | 标题由编辑写成，本身就是事件陈述，比摘要首句可靠 |
| `excerpt` | 原文摘要首句 | **可能含背景而非事件**，仅供参考；含坏字节时渲染阶段不显示 |
| `so_what` | 恒为 `null` | 判断句属编辑判断，脚本不编造 |
| `cat` / `cat_src` | 最终分类 / 源级分类 | 分类可溯源 |
| `cat_conf` | `high` / `mid` / `low` / `none` | 覆盖置信度 |
| `sub` | `hw`：综合/整机/部件/外设/价格；`market`：channel/quote/discuss | 分类变更时会置空并保留 `sub_src` |
| `tags` | 命中的关键词 | 用于周报按主题聚合 |
| `entities` | 标题中的厂商 | ≥2 个时打分加权 |
| `score` | 0–10 可解释分 | 2.0×源权重 + 1.6×多源 + 2.2（价格词）+ 1.2（多实体）+ 时效 |
| `seen_days` | 连续被报道天数 | **「反复出现」是重要性信号** |
| `needs_verify` | 来源无发布时间 | 进正文前必须核时 |
| `sources` | 报道该事件的全部来源 | 跨日抑制时合并 |

### 编辑判断文件

```json
{
  "lead": "导语，可用 <b> 强调",
  "trend": ["段落一", "段落二", "段落三"]
}
```

放在 `data/editorial/YYYY-MM-DD.json`。**缺省时页面显示占位说明，不会让脚本臆测结论。**

### 打分与分档

分数只做**相对排序**，不做绝对分档。单源条目理论上限约 8.6，实测日最高 5.5–7.6、前 10% 线 5.6–6.0。**取前 10% 线以上做头条，不要找「≥8 分」。**

---

## 六、质量守则（执行时必须遵守）

1. **不编造**：数字照抄来源；查不到的写「未获取到」，不填补。
2. **判断与事实分离**：导语与趋势必须由人/Agent 写，脚本只出事实。
3. **待核时条目不得直接引用**：`needs_verify=true` 表示来源无发布时间，卡片上有粉色标记，占比高时须在文中提示。
4. **集采公告 ≠ 已交付**：运营商集采只说明采购在推进，设备到货与上架还有周期。
5. **两本账**：通用消费类颗粒与 HBM/高端配套件的走势可能相反，不用一条线概括存储行情。
6. **链接必须实测**：采集只保证抓到，进正文前应 `curl -o /dev/null -w "%{http_code}"` 过一遍。
7. **社区源必须交叉**：什么值得买、头条、公众号的数字，找不到第二来源就不写进正文。

---

## 七、已知限制与缺口

### 永久缺口（不要反复重试）

| 源 | 情况 |
|---|---|
| DataCenterDynamics | 403。3 端点 × 3 套请求头（含 Referer、Sec-Fetch-Site）全试过，拦在 IP/ASN 或 JS 挑战层，非 header 问题 |
| 财联社 | 无 RSS；`/telegraph` 为 JS 渲染，`__NEXT_DATA__.initialState` 仅含 `chooseNav` |
| 政策类（海关总署 / 工信部 / 统计局 / 中国政府网） | 均无 RSS，只能走检索 |
| VideoCardz / DigiTimes / 通信产业网 | 403 |
| TrendForce | RSS 停更于 2026-07-01；改走 HTML 列表页（链接自带 `/YYYY/MM/DD/`） |

### 结构性偏弱

- **market 类偏薄**：国内财经 RSS 生态基本消亡（财新/第一财经/界面/每经/证券时报/格隆汇/智通/金十/和讯/中证网/东方财富/FT 中文全部实测不可用）。现有 6 个源里 channel（渠道商业）与 quote（行情）混在一起，A 股板块与财联社电报仍需检索补。
- **policy 类零 RSS**：只能靠央视、中新网这类央媒的 RSS 间接覆盖。

### 运维注意

- **C114 有频率限制**：连发会 403。已加同域节流（间隔 ≥1.8s），仍不要当天重复跑。
- **12-10 分片缺 C114 100 条**（当时被限流），属数据缺口，无法重跑补回。
- **上游 feed 偶带坏字节**：`clean()` 会清除替换字符；含损坏的 excerpt 不显示。

---

## 八、维护手册

### 加一个新源

1. 先实测三件事：HTTP 状态 → 能否解析出 `<rss>`/`<feed>`/JSON（不是人机校验页）→ **首条 `pubDate` 是否新鲜**
   > 第 3 步最容易漏。新浪科技、人民网财经都是「200 且能解析」但分别停更 8 年和 18 个月。
2. 写进 `references/sources.json` 的 `rss` 数组：
   ```json
   { "id": "xxx", "name": "显示名", "lang": "zh", "cat": "hw", "weight": 1.2,
     "url": "https://...", "encoding": "utf-8", "has_pubdate": true,
     "date_from_url": false }
   ```
3. 如果条目无 `pubDate`，把 `has_pubdate` 设 `false`，该源条目会带 `needs_verify` 标记。
4. 跑一次 `fetch.py --dry` 确认。

### 源失效了怎么办

先区分三种：

| 现象 | 处理 |
|---|---|
| 单次 403 / 超时 | 按**临时失败**处理，记缺失即可，不改清单 |
| 连续多日 403 | 加进 `search_only` 并写明原因与探测日期 |
| 能解析但停更 | 加进 `paused`，**必须写明停更到哪一天**，否则以后会当成活源重试 |

### 改分类口径

改 `classify.py` 顶部的 `KW`（带权关键词）或 `OFFTOPIC`（离题词），然后：

```bash
python classify.py --dry ..\data\raw\<D>.json     # 先看分布变化
python classify.py --apply ..\data\raw\<D>.json
python shard.py --date <D> --rebuild              # 必须重建，否则分片还是旧分类
python hb.py weekly --dry                          # 看周报口径是否跟着变
```

**口径一改，历史分片不会自动变。**需要一致口径时，对 `raw/` 里保留的文件逐个 `--apply` 再逐个 `--rebuild`。

### 改相关性判定

`fetch.py` 里的 `CORE_KW` / `REL_KW` / `NEG_KW` / `HARD_KW` / `PHONE_KW` / `EVENT_KW`。

判定优先级（顺序不能乱）：

```
① 促销/二手/抽奖 → weak（除非有硬价格词）
② 手机/消费电子 → related
③ 硬价格/供需/集采 → core（不论品类，价格信号永远优先）
④ ai 类 + 事件词 → core
⑤ 硬件核心词 → core（低权重源降 related）
```

第 ③ 条的顺序最关键：`手机存储芯片合约价首跌` 虽带「手机」，但它是价格信号，必须救回来。

---

## 九、出问题时先看哪里

| 现象 | 先查 |
|---|---|
| 日报没生成 | `data/raw/` 有没有当日文件 → `fetch.py` 是否全源失败 |
| 日报条数异常少 | `data/raw` 的 `meta.by_cat` 与 `sources[].error`；可能是某个大类源挂了 |
| 分类明显不对 | 该条目的 `cat_hits` 与 `cat_conf`，看是关键词漏了还是离题词误伤 |
| 同一事件出现多天各一条 | 跨日抑制阈值（`similar` 的 0.5）；中文标题措辞差异过大时会漏 |
| server 类突然变少 | C114 是否 403（五个频道同时挂会少约 100 条） |
| 周报和日报数字对不上 | 口径不同：日报是「当日分量」，周报综合分含连续天数与多源加成 |

---

## 十、版本与变更

- 语义化版本：`X`=不兼容变更 / `Y`=新能力 / `Z`=结果不变的修复
- 变更记在 `CHANGELOG.md`，每条标 `[X]` `[Y]` `[Z]`
- 当前 `1.0.0`：采集、分类纠偏、分片、周报月报、日报渲染均已可用；`score.py` 暂不实现（「产业分量」问题用「指定必读项 + 分数排序」在渲染阶段解决更实际）
