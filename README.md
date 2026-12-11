# 算力简报 suanli-brief

面向**硬件产业链**的日报 / 周报 / 月报生产线。把散落在 46 个源里的电脑硬件、配件存储、服务器与数据中心、AI 算力、政策集采、财经渠道信息，压成一份可直接阅读的简报。

核心取舍：**日报只留当日，周报月报从本地分片按需取用，不重复抓取。**

> 全链路说明见 [`references/pipeline.md`](references/pipeline.md)：定时任务配置、命令速查、数据契约、维护手册、故障排查。

---

## 它解决什么问题

1. 硬件/服务器/存储的消息散在几十个站点，人肉刷太慢，**价格与供货信号容易被消费数码淹没**
2. 每天全量存原始新闻既存不下也没必要——真正要留的是「事实 + 数字 + 出处」，全文交给链接

---

## 数据流

```
46 源（RSS + 1 个 HTML 列表页）
   │
   ▼  fetch.py        采集 / 时间窗口 / 去重 / 相关性分级
data/raw/YYYY-MM-DD.json
   │
   ▼  classify.py     条目级分类纠偏（源级分类只作默认）
   │
   ▼  shard.py        关键点分片 + 跨日抑制（7 天，标题相似度 ≥0.5）
data/shards/YYYY-MM/YYYY-MM-DD.jsonl
   │
   ├──▶ render.py     日报 HTML（分类筛选 / 站内搜索 / 速览 / 价格轨迹）
   └──▶ hb.py         周报 / 月报（只读分片，不重抓）
```

日报是「当天的切片」，分片是「长期资产」。日报可随时重渲染，分片不行——分片错了要重建。

---

## 安装

复制到 WorkBuddy 的用户级技能目录：

```bash
git clone https://github.com/daix1999/suanli-brief.git \
  ~/.workbuddy/skills/suanli-brief
```

Windows：

```powershell
git clone https://github.com/daix1999/suanli-brief.git `
  "$env:USERPROFILE\.workbuddy\skills\suanli-brief"
```

无第三方依赖，**纯标准库**（Python 3.9+）。

---

## 快速开始

所有命令在 `scripts/` 目录下执行：

```bash
cd ~/.workbuddy/skills/suanli-brief/scripts

# 1. 采集（日常用 16 小时窗口，首次补数据可用 30）
python fetch.py --hours 16

# 2. 分类纠偏
python classify.py --apply ../data/raw/2026-12-11.json

# 3. 写分片
python shard.py --date 2026-12-11

# 4. 出日报（编辑判断可选）
python render.py --date 2026-12-11 --editorial ../data/editorial/2026-12-11.json

# 5. 出周报 / 月报
python hb.py weekly --week 2026-W50
python hb.py monthly --month 2026-12
```

---

## 五类信息

| 分类 | 覆盖 |
|---|---|
| `server` | 服务器、数据中心、液冷、机柜、超节点、交换机、光模块、运营商 |
| `hw` | 整机、CPU/主板/显卡/内存/SSD/电源/散热、显示器、外设 |
| `ai` | 模型发布、开源、榜单评测、推理与训练、智能体 |
| `market` | 行情、渠道与 MSP 商业、机构预测 |
| `policy` | 部委政策、国家标准、集采 |

二级字段 `sub`：`hw` 取 综合/整机/部件/外设/价格；`market` 取 channel / quote / discuss。

---

## 质量边界（重要）

**脚本不生成判断句。** 分片里 `so_what` 恒为 `null`；日报的导语与趋势段落必须由 `--editorial` 注入，缺省时页面显示占位说明，而不是让脚本臆测结论。

其他必须遵守的规则：

- 数字照抄来源，查不到的写「未获取到」，不填补
- `needs_verify=true` 的条目（来源无发布时间）进正文前必须核时，页面有「待核时」标记
- 集采公告 ≠ 已交付
- 通用消费颗粒与 HBM/高端配套件走势可能相反，不用一条线概括存储行情
- 社区源（什么值得买、头条、公众号）的数字，找不到第二来源不写进正文

---

## 源清单状态

`references/sources.json` 记录 46 个在用源、27 个 `search_only`、11 个 `paused`，每条都带实测结论。

### 永久缺口（不要反复重试）

| 源 | 情况 |
|---|---|
| DataCenterDynamics | 403。3 端点 × 3 套请求头全试过，拦在 IP/ASN 或 JS 挑战层 |
| 财联社 | 无 RSS；页面 JS 渲染，`__NEXT_DATA__` 里没有数据 |
| 政策类（海关总署/工信部/统计局/中国政府网） | 均无 RSS |
| VideoCardz / DigiTimes / 通信产业网 | 403 |

### 运维注意

- **C114 有频率限制**：连发会 5 个频道全部 403。脚本已加同域节流（≥1.8s），仍不要当天重复跑
- **国内财经 RSS 生态基本消亡**：财新/第一财经/界面/每经/证券时报/格隆汇/智通/金十/和讯/中证网/东方财富/FT 中文实测全部不可用
- 判断源是否可用要看**首条 `pubDate` 是否新鲜**，不能只看 HTTP 200 能否解析——新浪科技停更 8 年、人民网财经停更 18 个月，但都返回合法 RSS

---

## 目录

```
suanli-brief/
├─ SKILL.md               技能说明（Agent 用）
├─ VERSION  CHANGELOG.md  版本与变更
├─ references/
│   ├─ sources.json       源清单（含实测结论）
│   └─ pipeline.md        全链路说明与维护手册
├─ scripts/
│   ├─ fetch.py           采集
│   ├─ classify.py        条目级分类纠偏
│   ├─ shard.py           分片 + 跨日抑制
│   ├─ hb.py              周报 / 月报
│   └─ render.py          日报 HTML
└─ data/                  运行时生成（不入库）
    ├─ raw/               当日采集原始结果
    ├─ shards/            日片 JSONL + 月索引
    ├─ digests/           日报 HTML / 周月报 MD
    └─ editorial/         编辑判断
```

`data/` 已在 `.gitignore` 中排除——新闻数据属于运行产物，不进版本库。

---

## 版本

`1.0.0`：采集、分类纠偏、分片、周报月报、日报渲染均已可用。

`score.py` 暂不实现：打分缺少「产业分量」维度，但该问题用「指定必读项 + 分数排序」在渲染阶段解决更实际，硬造打分器容易过拟合。

版本语义：`X`=不兼容变更 / `Y`=新能力 / `Z`=结果不变的修复。变更见 [CHANGELOG.md](CHANGELOG.md)。

---

## 说明

个人内部工具，未附开源许可。源站内容版权归各站所有，本工具仅做索引与摘要，原文以链接指向来源页。
