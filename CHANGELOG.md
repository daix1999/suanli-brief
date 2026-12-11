# CHANGELOG

## 1.0.0 — 2026-12-11

首版。状态：**采集层可用，渲染/分片/周月报尚未实现**（见 SKILL.md 路线图）。

### 新增
- [X] 目录骨架：`references/` `scripts/` `templates/` `data/`
- [Y] `references/sources.json`：46 个在用源（45 RSS + 1 HTML），另 27 个 `search_only`、11 个 `paused`，均带实测结论
- [Y] `scripts/fetch.py`：RSS/Atom + HTML 列表页双通道采集，时间窗口过滤、URL 与标题双重去重、相关性三级分级（core/related/weak）
- [Y] 相关性黑名单机制：促销、二手、抽奖、话题帖降为 weak；权重 <0.85 的补充源不给 core 位
- [Y] **market 类补齐**：新增 ChannelInsider、ChannelE2E（渠道/MSP，低频 2–4 天）、MarketWatch、CNBC、Seeking Alpha。market 条数由 18 → 64
- [Y] `http_get` 增加一次短退避重试：并发下 MarketWatch 等源会瞬时 400，重试后 46/46 全部成功
- [Z] 低频源加 `cadence` 标记（ChannelE2E 2–4d、存储在线 2–3d），避免在 30 小时日报窗口里被误判为失效
- [Y] **`sources.json` 增加 `sub` 字段**：`hw` 取 综合/整机/部件/外设/价格，`market` 取 channel（渠道商业）/ quote（行情）/ discuss（讨论）。已标注 20 个源，并附 `sub_legend` 说明取值
- [Y] 采集结果 item 级同步携带 `sub`，运行报告增加 hw / market 细分统计
- [Z] 修掉重复打印块（细分统计曾输出两遍）
- [Z] `relevance` 函数曾被补丁插成三份（旧版 3 参数覆盖新版 4 参数，导致 TypeError），已收敛为单一定义
- [Z] 分片默认上限由 120 改为 0（不限）：设上限会让同日重跑补入上次被截断的记录，分片条数漂移
- [Z] **相似度算法重写**：原 `title_key` 对中文按标点切词，整句变成一个 token，相似度永远算不准（当日仅合并 8 条）。改为中文取字符二元组 + Jaccard(0.5)
- [Z] 价格信号词收窄：去掉裸「涨/跌/崩/投产」，避免「成本增长」「上涨潜力」「燃气机组投产」被误标 💰
- [Z] 上游 feed 偶带坏字节，周报正文出现 `SK???力士`：`clean()` 清除替换字符，含损坏的 excerpt 不打印
- [Z] 分类变更后 `sub` 未清除，导致 server 类条目挂着 hw 的「综合」细分；改为变更时置空并保留 `sub_src`
- [Z] 12-10 采集曾因连发被 C114 全部 403，该日分片缺 C114 100 条（数据缺口，非逻辑错误）
- [Z] `fact` 原取摘要首句，实测常取到背景而非事件，改为清洗后的标题

- [Y] **`scripts/shard.py`**：日片 JSONL + 跨日抑制（7 天回看，标题词集相似度 ≥0.55）+ 月度索引 `index.json`
- [Y] 分片记录 `fact`（清洗后标题）/ `excerpt`（原文摘要）/ `so_what`（恒 null，留给编辑判断）三分离
- [Y] 可解释打分：2.0×源权重 + 1.6×多源附加 + 2.2（价格/供需词）+ 1.2（多实体）+ 时效

- [Y] **`scripts/hb.py`**：`weekly` / `monthly` 读分片聚合，输出 Markdown 到 `data/digests/`
- [Y] 周报综合分 = 分片分 + 连续天数加成 + 多源加成；主线排除早报/盘点聚合稿、单类最多 2 条
- [Y] 周报含：主线 3 条 / 分类看点（每类 2 条）/ 价格与供需轨迹 / 分类分布 / 每日采集 / 主题与实体热度 / 待跟踪
- [Y] 数据不足时在报头明示「有分片 N/共 M 天，不要外推整周」

- [Y] **`scripts/classify.py`**：条目级分类纠偏。带权关键词打分 + 强词门槛 + 领先幅度，才覆盖源级分类；离题词（汽车/游戏/家电/电影）标记 `offtopic` 并降级
- [Y] 分片与采集结果新增 `cat_src` / `cat_conf` / `cat_hits` / `offtopic` 字段，分类可溯源
- [Y] `fetch.py` 同域节流：同域名两次请求间隔 ≥1.8s（C114 连发会 403）

- [Y] **`scripts/render.py`**：日报单文件 HTML。分类筛选 chip + 站内搜索 + 一屏速览（分数排序，单类≤2）+ 分类卡片流 + 价格与供需轨迹表 + 待跟踪 + 页脚口径
- [Y] 编辑判断与事实分离：`--editorial` 注入导语与趋势段落，缺省时显示占位说明而非让脚本臆测
- [Y] 卡片明示「连续 N 天」「N 源」「待核时」三类标记，数据缺口不隐藏

- [Y] `references/pipeline.md`：全链路说明文档，含定时任务配置、6 步流程与硬约束、手动命令速查、数据契约、质量守则、已知缺口、维护手册、故障排查速查表
- [Y] 每日 09:00 自动任务上线（外部配置，非技能文件）

### 修复
- [Z] C114 五个频道解析失败：XML 声明写 `encoding="gb2312"`，与已解码的 str 冲突，ElementTree 抛 `multi-byte encodings are not supported`。改为解析前剥离 XML 声明
- [Z] 相关性排序 key 写错（`-weight * -multi` 实际按升序），导致二手帖与讨论帖排到最前；改为 `-(weight × multi_source)`

### 剔除（实测判定，非主观）
- [X] 新浪科技：最新条目 2018-09-23，停更 8 年
- [X] 人民网财经：最新条目 2025-06-05，停更约 18 个月
- [X] 新浪财经：条目无 `pubDate`，频道级时间戳停在 2008 年，无法时间过滤
- [X] WSJ 科技（RSSWSJD）：最新条目 2025-01-27，停更约 2 年
- [X] 东方财富（合作伙伴资讯）：条目无 `pubDate`
- [X] C114 489/518/522：频道停更（首条为多年前内容）；C114 162：feed 返回 0 条

### 已知缺口
- DataCenterDynamics：403 永久封锁（3 端点 × 3 套请求头全试过，拦在 IP/ASN 或 JS 挑战层）
- 财联社：无 RSS，`/telegraph` 为 JS 渲染，`__NEXT_DATA__.initialState` 仅含 `chooseNav`
- 政策类（海关总署/工信部/统计局/中国政府网）：均无 RSS，只能走检索
- **国内财经集体无源**：财新、第一财经、界面、每经、证券时报、格隆汇、智通、金十、和讯、中证网、FT 中文 实测全部不可用；market 类改由英文源与渠道侧源支撑
- TrendForce：RSS 停更于 2026-07-01，改走 HTML 列表页（链接自带 `/YYYY/MM/DD/`）
