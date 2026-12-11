#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""算力简报 · 聚合层
从日片（data/shards/YYYY-MM/YYYY-MM-DD.jsonl）按需聚合出周报 / 月报。

不重抓、不读原文：只吃分片里的关键信息点（fact / excerpt / tags / entities / score）。
所以周报的质量上限由分片决定——这也是先做分片再做聚合的原因。

用法
----
    python hb.py weekly                      # 本周（ISO 周）
    python hb.py weekly --week 2026-W50
    python hb.py weekly --dry                # 只打印，不写文件
    python hb.py monthly --month 2026-12
"""
import argparse
import json
import os
import re
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from fetch import CST, title_key, similar

SHARD_DIR = os.path.join(ROOT, "data", "shards")
DIGEST_DIR = os.path.join(ROOT, "data", "digests")

# 价格信号：必须是明确的价格/供需事件词。不用裸"涨""跌"，否则"成本增长""上涨潜力"都会误命中
PRICE_TAGS = {"涨价", "跌价", "缺货", "交期", "报价", "集采", "合约价", "现货",
              "售罄", "减产", "断供", "中标", "签约", "投产"}
PRICE_WORDS = ["涨价", "涨至", "上涨", "跌价", "下跌", "暴跌", "崩跌", "走跌", "回落",
               "缺货", "断供", "交期", "报价", "集采", "合约价", "现货价", "售罄",
               "减产", "砍单", "中标", "签约"]
# 多主题聚合体（早报/盘点）：一条含多事件，不能当单一主线
AGG_WORDS = ["早报", "晨报", "晚报", "午报", "日报", "周报", "盘点", "速览", "一周回顾"]
CAT_NAME = {"hw": "电脑硬件", "server": "服务器·数据中心", "ai": "AI",
            "policy": "政策·集采", "market": "财经·渠道"}


# ---------------- 时间区间 ----------------

def iso_week_range(spec=None):
    if not spec or spec == "current":
        d = datetime.now(CST).date()
    elif re.match(r"^\d{4}-W\d{1,2}$", spec):
        y, w = spec.split("-W")
        d = date.fromisocalendar(int(y), int(w), 4)  # 该周周四
    else:
        d = datetime.strptime(spec, "%Y-%m-%d").date()
    y, w, _ = d.isocalendar()
    start = date.fromisocalendar(y, w, 1)
    return start, start + timedelta(days=6), "%d-W%02d" % (y, w)


def month_range(spec=None):
    if not spec or spec == "current":
        d = datetime.now(CST).date()
    else:
        d = datetime.strptime(spec + "-01", "%Y-%m-%d").date()
    start = d.replace(day=1)
    nxt = (start + timedelta(days=32)).replace(day=1)
    return start, nxt - timedelta(days=1), start.strftime("%Y-%m")


# ---------------- 读取分片 ----------------

def load_range(start, end):
    recs, days = [], []
    d = start
    while d <= end:
        p = os.path.join(SHARD_DIR, d.strftime("%Y-%m"), d.isoformat() + ".jsonl")
        n = 0
        if os.path.exists(p):
            with open(p, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        r = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    r["_day"] = d.isoformat()
                    recs.append(r)
                    n += 1
        days.append((d.isoformat(), n))
        d += timedelta(days=1)
    return recs, days


# ---------------- 聚合 ----------------

def importance(r):
    """周报排序：分数 + 连续报道 + 多源。周报看的是"持续性"，与日报的"当日分量"不同。"""
    return (r.get("score", 0)
            + 1.0 * (r.get("seen_days", 1) - 1)
            + 1.2 * (len(r.get("sources", [])) - 1))


def is_price_signal(r):
    tags = set(r.get("tags") or [])
    txt = (r.get("fact") or "") + " " + (r.get("title") or "")
    return bool(tags & PRICE_TAGS) or any(w in txt for w in PRICE_WORDS)


def is_aggregate(r):
    """判断是否为多主题聚合稿（早报/盘点类）。"""
    t = r.get("fact") or r.get("title") or ""
    if any(w in t for w in AGG_WORDS):
        return True
    # 一条标题里塞了 3 个以上分句，基本是聚合稿
    return len(re.findall(r"[;；]", t)) >= 2 or t.count("|") >= 1


def pick_mainline(recs, k=3, cat_cap=2):
    """主线选取：价格/供需信号优先，再按综合分；同一分类最多 cat_cap 条，
    避免周报主线被单一品类占满。不足 k 条时放宽分类限制补齐。"""
    pool = sorted([r for r in recs if not is_aggregate(r)],
                  key=lambda r: (is_price_signal(r), importance(r)), reverse=True)
    out, keys, cnt = [], [], Counter()
    for r in pool:
        if len(out) >= k:
            break
        if cnt[r["cat"]] >= cat_cap:
            continue
        tk = title_key(r.get("fact") or r.get("title", ""))
        if any(similar(tk, kk) for kk in keys):
            continue
        keys.append(tk)
        cnt[r["cat"]] += 1
        out.append(r)
    if len(out) < k:
        for r in pool:
            if len(out) >= k:
                break
            if r in out:
                continue
            tk = title_key(r.get("fact") or r.get("title", ""))
            if any(similar(tk, kk) for kk in keys):
                continue
            keys.append(tk)
            out.append(r)
    return out


def pick_by_cat(recs, per_cat=2):
    """分类看点：每个分类各取前 N 条，保证 server / ai 不被 hw 淹没。"""
    out = {}
    for cat in ("server", "hw", "ai", "policy", "market"):
        rs = sorted([r for r in recs if r["cat"] == cat and not is_aggregate(r)],
                    key=lambda r: (is_price_signal(r), importance(r)), reverse=True)
        seen, picked = [], []
        for r in rs:
            tk = title_key(r.get("fact") or r.get("title", ""))
            if any(similar(tk, s) for s in seen):
                continue
            seen.append(tk)
            picked.append(r)
            if len(picked) >= per_cat:
                break
        if picked:
            out[cat] = picked
    return out


def price_timeline(recs):
    """价格与供货轨迹：只取带价格/供需信号的条目，按日期升序。"""
    hits = []
    for r in recs:
        tags = set(r.get("tags") or [])
        txt = (r.get("fact") or "") + " " + (r.get("title") or "")
        if (tags & PRICE_TAGS) or any(w in txt for w in PRICE_WORDS):
            hits.append(r)
    hits.sort(key=lambda x: (x["_day"], -(x.get("score") or 0)))
    return hits


def aggregate(recs, days):
    cat = Counter(r["cat"] for r in recs)
    sub = Counter("%s/%s" % (r["cat"], r.get("sub") or "-") for r in recs)
    tags = Counter()
    ents = Counter()
    for r in recs:
        for t in (r.get("tags") or []):
            tags[t] += 1
        for e in (r.get("entities") or []):
            ents[e] += 1
    per_day = {}
    for d, n in days:
        rs = [r for r in recs if r["_day"] == d]
        per_day[d] = {
            "count": n,
            "avg": round(sum(r.get("score", 0) for r in rs) / n, 2) if n else 0,
            "top": max([r.get("score", 0) for r in rs], default=0),
        }
    return {
        "total": len(recs), "cat": cat, "sub": sub, "tags": tags, "ents": ents,
        "per_day": per_day,
        "multi": [r for r in recs if len(r.get("sources", [])) > 1],
        "repeat": [r for r in recs if r.get("seen_days", 1) > 1],
        "verify": [r for r in recs if r.get("needs_verify")],
    }


# ---------------- 渲染 ----------------

def md_escape(s):
    return (s or "").replace("|", "\\|").replace("\n", " ")


def render_md(title, period, recs, days, agg, price):
    L = []
    covered = sum(1 for _, n in days if n)
    L.append("# %s" % title)
    L.append("")
    L.append("> 区间 %s ｜ 有分片 %d 天 / 共 %d 天 ｜ 条目 %d 条 ｜ 生成 %s"
             % (period, covered, len(days), agg["total"],
                datetime.now(CST).strftime("%Y-%m-%d %H:%M")))
    if covered < len(days):
        L.append(">")
        L.append("> **数据说明：本周只有 %d 天有分片，其余日期无采集记录。"
                 "趋势判断请按实际覆盖天数看，不要外推整周。**" % covered)
    L.append("")

    # 主线
    L.append("## 本周主线")
    L.append("")
    main = pick_mainline(recs, 3)
    if not main:
        L.append("_本周无可用分片，主线无法提取。_")
    for i, r in enumerate(main, 1):
        L.append("### %d. %s" % (i, md_escape(r.get("fact") or r.get("title"))))
        L.append("")
        meta = ["%s" % CAT_NAME.get(r["cat"], r["cat"])]
        if r.get("sub"):
            meta.append(str(r["sub"]))
        meta.append("综合分 %.1f" % importance(r))
        if r.get("seen_days", 1) > 1:
            meta.append("连续 %d 天" % r["seen_days"])
        if len(r.get("sources", [])) > 1:
            meta.append("%d 源报道" % len(r["sources"]))
        L.append("`%s`" % " · ".join(meta))
        L.append("")
        ex = r.get("excerpt")
        if ex and "\ufffd" not in ex and len(ex) >= 12:
            L.append("> %s" % md_escape(ex))
            L.append("")
        L.append("来源：%s（%s）｜ [原文](%s)"
                 % (r.get("source"), r.get("source_date") or "-", r.get("url")))
        L.append("")

    # 分类看点
    L.append("## 分类看点")
    L.append("")
    bycat = pick_by_cat(recs, 2)
    if not bycat:
        L.append("_无数据。_")
    for cat, rs in bycat.items():
        L.append("**%s**" % CAT_NAME.get(cat, cat))
        L.append("")
        for r in rs:
            flag = " 💰" if is_price_signal(r) else ""
            L.append("- %s%s ｜ %s ｜ %.1f"
                     % (md_escape(r.get("fact") or "")[:64], flag,
                        r.get("source", "")[:14], importance(r)))
        L.append("")

    # 价格与供需轨迹
    L.append("## 价格与供需轨迹")
    L.append("")
    if not price:
        L.append("_本期未捕获价格/供需类信号。_")
    else:
        L.append("| 日期 | 分类 | 信号 | 来源 | 分 |")
        L.append("|---|---|---|---|---|")
        for r in price[:20]:
            L.append("| %s | %s | %s | %s | %.1f |"
                     % (r["_day"][5:], CAT_NAME.get(r["cat"], r["cat"]),
                        md_escape((r.get("fact") or "")[:58]),
                        r.get("source", "")[:12], r.get("score", 0)))
        if len(price) > 20:
            L.append("")
            L.append("_另有 %d 条未列出。_" % (len(price) - 20))
    L.append("")

    # 分类与趋势
    L.append("## 分类分布")
    L.append("")
    L.append("| 分类 | 条数 | 占比 |")
    L.append("|---|---|---|")
    for k, v in agg["cat"].most_common():
        L.append("| %s | %d | %.0f%% |"
                 % (CAT_NAME.get(k, k), v, 100.0 * v / max(agg["total"], 1)))
    L.append("")

    L.append("## 每日采集")
    L.append("")
    L.append("| 日期 | 条数 | 均分 | 最高 |")
    L.append("|---|---|---|---|")
    for d, n in days:
        s = agg["per_day"][d]
        L.append("| %s | %d | %.2f | %.1f |" % (d[5:], n, s["avg"], s["top"]))
    L.append("")

    # 主题与实体
    L.append("## 主题热度（Top 12）")
    L.append("")
    L.append(" / ".join("%s×%d" % (t, c) for t, c in agg["tags"].most_common(12)) or "_无_")
    L.append("")
    L.append("## 高频实体（Top 12）")
    L.append("")
    L.append(" / ".join("%s×%d" % (e, c) for e, c in agg["ents"].most_common(12)) or "_无_")
    L.append("")

    # 待跟踪
    L.append("## 待跟踪")
    L.append("")
    if agg["verify"]:
        L.append("- **需核时 %d 条**：无发布时间，进正文前必须抓正文页核对日期。"
                 % len(agg["verify"]))
        for r in agg["verify"][:5]:
            L.append("  - %s（%s）" % (md_escape((r.get("fact") or "")[:46]), r.get("source")))
    singles = [r for r in recs
               if len(r.get("sources", [])) == 1 and r.get("score", 0) >= 6.5]
    if singles:
        L.append("- **单源高分 %d 条**：只有一家报道但分数高，建议二次确认后再引用。"
                 % len(singles))
        for r in singles[:5]:
            L.append("  - %s（%s，%.1f）"
                     % (md_escape((r.get("fact") or "")[:46]), r.get("source"),
                        r.get("score", 0)))
    if not agg["verify"] and not singles:
        L.append("_无。_")
    L.append("")
    L.append("---")
    L.append("")
    L.append("_本报告由日片聚合生成，未重新抓取。分片内 `so_what` 为空时，判断句需在发稿前补写。_")
    return "\n".join(L)


# ---------------- 主流程 ----------------

def main():
    ap = argparse.ArgumentParser(description="算力简报 · 周报/月报聚合")
    ap.add_argument("cmd", choices=["weekly", "monthly"])
    ap.add_argument("--week", default="current", help="2026-W50 或 YYYY-MM-DD，默认本周")
    ap.add_argument("--month", default="current", help="2026-12，默认本月")
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--out", default="")
    args = ap.parse_args()

    if args.cmd == "weekly":
        start, end, label = iso_week_range(args.week)
        title = "算力简报 · 周报 %s" % label
        period = "%s ~ %s" % (start.isoformat(), end.isoformat())
        fname = "%s.md" % label
    else:
        start, end, label = month_range(args.month)
        title = "算力简报 · 月报 %s" % label
        period = "%s ~ %s" % (start.isoformat(), end.isoformat())
        fname = "%s.md" % label

    recs, days = load_range(start, end)
    if not recs:
        print("区间 %s ~ %s 内没有任何分片。" % (start, end))
        print("先跑采集与分片：python fetch.py --hours 30 && python shard.py --date YYYY-MM-DD")
        return 1

    agg = aggregate(recs, days)
    price = price_timeline(recs)
    md = render_md(title, period, recs, days, agg, price)

    covered = sum(1 for _, n in days if n)
    print("=" * 60)
    print("%s ｜ %s" % (title, period))
    print("=" * 60)
    print("有分片 %d/%d 天 ｜ 条目 %d ｜ 分类 %s"
          % (covered, len(days), agg["total"],
             " ".join("%s=%d" % (k, v) for k, v in agg["cat"].most_common())))
    print("主线 3 条：")
    for r in pick_mainline(recs, 3):
        print("  %.1f %s" % (importance(r), (r.get("fact") or "")[:56]))
    print("价格/供货信号 %d 条 ｜ 需核时 %d 条 ｜ 多源 %d 条 ｜ 连续报道 %d 条"
          % (len(price), len(agg["verify"]), len(agg["multi"]), len(agg["repeat"])))

    if args.dry:
        print("\n[dry] 未写入。预览前 40 行：")
        print("\n".join(md.splitlines()[:40]))
        return 0

    os.makedirs(DIGEST_DIR, exist_ok=True)
    out = args.out or os.path.join(DIGEST_DIR, fname)
    with open(out, "w", encoding="utf-8") as f:
        f.write(md)
    print("\n已写入: %s （%.1f KB）" % (out, os.path.getsize(out) / 1024.0))
    return 0


if __name__ == "__main__":
    sys.exit(main())
