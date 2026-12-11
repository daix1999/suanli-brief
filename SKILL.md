---
name: 算力简报
description: 面向硬件产业链的日报 / 周报 / 月报生产线。覆盖电脑硬件、配件存储、服务器与数据中心、AI 算力、政策集采、财经行情六类信息，采集后做去重、相关性分级与分片归档，按需聚合出周报月报。当用户需要「硬件简报」「算力简报」「今天硬件有什么」「服务器/存储/显卡动态」「硬件涨价与供货情况」「出一份周报/月报」时使用。
version: 1.0.0
---

# 算力简报

> 全链路说明见 `references/pipeline.md`（定时任务配置、命令速查、数据契约、维护手册、故障排查）。
> 本文件只讲「什么时候用、怎么调、边界在哪」。

把散落在 40+ 个源里的硬件产业链信息，变成一份可直接交付的简报；日报只留当日，周报月报从本地分片按需取用，不重复抓取。

## 当前状态（务必先读）

| 模块 | 状态 |
|---|---|
| 采集（RSS + HTML） | ✅ 可用，已跑通真实数据 |
| 去重 / 相关性分级 | ✅ 可用 |
| 条目级分类纠偏 | ✅ 可用（源级分类只作默认值） |
| 分片归档 | ✅ 可用（日片 JSONL + 跨日抑制 + 月索引） |
| 日报渲染 | ✅ 可用（单文件 HTML，含分类筛选 / 站内搜索 / 速览 / 价格轨迹） |
| 周报 / 月报聚合 | ⬜ 未实现 |

**不要把未实现的模块说成已完成。** 目前只能做到「抓一天并输出结构化 JSON」。

## 什么时候用

- 「今天硬件有什么动静」「服务器/存储/显卡/内存价格」
- 「出一份硬件简报」→ 日报
- 「这周硬件主线是什么」→ 周报（待实现）
- 「本月存储涨价轨迹」→ 月报（待实现）

## 快速开始

```bash
# 采集一天（默认 30 小时窗口，覆盖跨时区）
python scripts/fetch.py --hours 30

# 只看 RSS 通道，不写文件
python scripts/fetch.py --only rss --hours 24 --dry

# 指定输出
python scripts/fetch.py --hours 30 --out data/raw/2026-12-10.json

# 写入分片（采集结果 → data/shards/YYYY-MM/YYYY-MM-DD.jsonl）
python scripts/shard.py --date 2026-12-10

# 只统计不写；或按新口径重写当日分片
python scripts/shard.py --date 2026-12-10 --dry
python scripts/shard.py --date 2026-12-10 --rebuild

# 从分片聚合周报 / 月报（不重新抓取）
python scripts/hb.py weekly                    # 本周 ISO 周
python scripts/hb.py weekly --week 2026-W50
python scripts/hb.py monthly --month 2026-12
python scripts/hb.py weekly --dry              # 只预览不写

# 生成日报 HTML（可选注入编辑判断）
python scripts/render.py --date 2026-12-11
python scripts/render.py --date 2026-12-11 --editorial data/editorial/2026-12-11.json

# 分类纠偏（离线，不重新抓取）
python scripts/classify.py --dry ../data/raw/2026-12-11.json
python scripts/classify.py --apply --all
```

输出：`data/raw/YYYY-MM-DD.json`，含 `meta`（统计）、`sources`（每源健康度）、`items`（去重后的条目）。

## 数据契约

每条 item 关键字段：

| 字段 | 说明 |
|---|---|
| `title` / `url` | 标题与原文链接，`url` 已去 utm 参数 |
| `dt` / `dt_conf` | 发布时间；置信度 `exact`（有 pubDate）/ `date-only`（从 URL 取）/ `unknown` |
| `needs_verify` | 无发布时间，**必须人工或二次抓正文核时**，不得直接用于日报 |
| `cat` | `hw` `server` `ai` `policy` `market` |
| `rel` | `core`（硬件产业链直接相关）/ `related` / `weak`（促销、二手、抽奖、泛话题） |
| `kw` | 命中的关键词，便于解释分级原因 |
| `multi_source` | 同一事件被几家源报道；>1 时 `also_reported_by` 列出其余来源 |

## 分片字段（shard.py 产出）

| 字段 | 说明 |
|---|---|
| `fact` | **清洗后的标题**。标题由编辑写成，本身就是事件陈述，比摘要首句可靠 |
| `excerpt` | 原文摘要首句。**可能含背景，不直接当事实句用**（实测踩过：SK 海力士那条摘要首句讲的是上月 IPO 计划） |
| `so_what` | 恒为 `null`。判断句属于编辑判断，脚本不编造，日报阶段补 |
| `tags` | 命中的关键词，来自采集阶段 |
| `entities` | 标题中的厂商标识，命中 ≥2 个会在打分时加权重 |
| `score` | 可解释的 0–10：2.0×源权重 + 1.6×多源附加 + 2.2（价格/供需词）+ 1.2（多实体）+ 时效 |
| `seen_days` | 同一事件被连续报道的天数。**「反复出现」本身就是重要性信号** |
| `needs_verify` | 无发布时间，出处不可直接用于日报 |

## 日报的编辑判断边界

`render.py` 只呈现分片里已有的事实，**不生成判断句**：

| 位置 | 来源 |
|---|---|
| 一屏速览 | 脚本按分数取前 5 条，单类最多 2 条 |
| 分类卡片 | `fact`（清洗后标题）+ `excerpt`（原文摘要，含坏字节则不显示）+ 标签 + 来源 + 链接 |
| 价格与供需轨迹 | 按价格/供需词筛出，表格呈现 |
| 待跟踪 | `needs_verify` 与单源高分条目 |
| **导语 / 今日趋势** | **必须由 `--editorial` 注入**；缺省时页面显示占位说明 |

编辑判断文件格式（`data/editorial/YYYY-MM-DD.json`）：

```json
{"lead": "导语，可用 <b> 强调", "trend": ["段落一", "段落二"]}
```

**周报与日报的口径不同。** 日报看「当日分量」，周报看「持续性」：周报综合分 = 分片分 + 1.0×(连续天数-1) + 1.2×(来源数-1)。主线选取还会排除早报/盘点类聚合稿（一条含多事件，不能当单一主线），并限制单类最多 2 条。

**分数只做相对排序，不做绝对分档。** 单源条目上限约 8.6，实测当日最高 7.6、前 10% 线 6.0——建议头条取前 10% 线以上，而不是找「≥8 分」。

## 分类口径（两级）

**源级 `cat` 只是默认值**，条目级以 `classify.py` 判定为准：

| 字段 | 含义 |
|---|---|
| `cat` | 最终分类，条目级判定优先 |
| `cat_src` | 源级分类（还原用） |
| `cat_conf` | `high`（强信号≥3.0）/ `mid` / `low` / `none` |
| `cat_hits` | 命中的关键词，用于解释为什么归到这一类 |
| `offtopic` | 汽车、游戏、家电、电影等离题内容，`rel` 会被降级 |

覆盖规则：命中类目词加权求和，**取最高分且领先第二名 ≥1.0、且至少含一个权重≥1.5 的强词**才覆盖源级分类；否则保留源级并标 `low`。分类一旦变更，`sub` 置空（`sub` 是 hw/market 的细分口径，换类目后不适用）。

判定结果参考：2026-12-10 采集 580 条，仅 25 条被改类（4.3%）；12-11 采集 557 条，32 条被改类（5.7%）。改类率低说明源级分类大体可用，问题集中在综合商业媒体。

## 源的三通道（实测结论，不要重试已定性的）

| 通道 | 数量 | 说明 |
|---|---|---|
| `rss` | 36 | 可直接订阅；C114 为 **gb18030** 编码且**无 pubDate** |
| `html` | 1 | TrendForce 列表页，链接自带 `/YYYY/MM/DD/`，日期从 URL 取 |
| `search` | 16 | 无直连，只能站内检索或由 Agent 补 |

**已定性的永久缺口，不要反复试**：

- `DataCenterDynamics` — 403，3 端点 × 3 套请求头全试过，拦在 IP/ASN 或 JS 挑战层，非 header 问题
- `财联社` — 无 RSS，页面 JS 渲染，`__NEXT_DATA__` 里没有数据
- 政策类（海关总署 / 工信部 / 统计局 / 中国政府网）— 均无 RSS
- `VideoCardz` / `Digitimes` / `通信产业网` — 403
- **C114 有频率限制**：连续两次全量抓取会全部返回 403（实测 17:58 成功后 18:02 再抓即被封）。`fetch.py` 已加同域节流（同域名请求间隔 ≥1.8s），并且日常应改 `--hours 16`，不要用 30 小时窗口连续跑

## 采集后必须做的人工复核

1. **`needs_verify` 条目**（当前 C114 的 100 条全部命中）——无发布时间，不能直接写进日报，需抓正文页或换源核时。
2. **中英文同事件未合并** —— 脚本只能做字面相似度，`Samsung raises 4Q DRAM prices` 与「三星四季度 DRAM 涨价」需人工合并。
3. **`weak` 不代表无价值** —— 促销/二手帖里偶有真实的降价信号，人工过一眼再决定丢弃。
4. **链接必须实测** —— 采集只保证抓到，不保证目标页仍可访问；进正文前用 `curl -o /dev/null -w "%{http_code}"` 过一遍。

## 目录

```
suanli-brief/
  SKILL.md  VERSION  CHANGELOG.md
  references/  sources.json          ✅ 源清单（含实测结论）
               pipeline.md           ✅ 全链路说明：定时任务 / 命令 / 数据契约 / 维护手册
               （原计划的 categories / shard-schema / scoring / report-formats 已并入 pipeline.md）
  scripts/     fetch.py              ✅
               shard.py              ✅
               classify.py           ✅ 条目级分类纠偏
               render.py             ✅ 日报 HTML
               hb.py                 ✅ 周报/月报聚合
               score.py render.py    ⬜ 待建
  templates/   brief.html            ⬜ 待建
  data/        raw/     ✅ 采集原始 JSON（约 600KB/日）
               shards/  ✅ 日片 JSONL（约 800B/条，全年约 41MB）
               review/  ✅ core 复核清单
               digests/ ✅ 周月报 Markdown
```

## 路线图

1. ✅ 采集层 + 源清单
2. ✅ `shard.py`：items → 日片 JSONL，跨日以标题词集相似度（≥0.55）抑制，命中累加 `seen_days` 并回写历史分片
3. ✅ `classify.py`：条目级分类纠偏（源级分类只作默认，命中强信号词才覆盖）
4. ✅ `render.py`：日报 HTML（单文件、筛选/搜索/速览/价格轨迹）
5. ✅ `hb.py weekly / monthly`：读分片聚合，不重抓

## 版本

语义化：X=不兼容变更 / Y=新能力 / Z=结果不变的修复。本地累积，发布需确认。
