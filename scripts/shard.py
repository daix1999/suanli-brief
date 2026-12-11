#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""算力简报 · 分片层
把采集结果压成「关键信息点」写入日片 JSONL，带跨日抑制与月度索引。

设计要点
--------
1. 只存关键点，不存全文：fact 取摘要首句（≤160 字），原文交回链接。
2. so_what 由脚本留空。判断句属于编辑判断，脚本不编造，留给日报阶段的人工/Agent 填写。
3. 跨日抑制靠 title 词集相似度（≥0.55）比对过去 7 天日片；命中不新增，
   在既有记录上累加 seen_days 与 sources —— 「被反复报道」本身就是重要性信号。
4. 单日条数上限默认 40，超出部分按分数截断，只记数量进索引。

用法
----
    python shard.py --date 2026-12-10
    python shard.py --date 2026-12-10 --min-rel core --max-per-day 40
    python shard.py --date 2026-12-10 --dry          # 只统计不写
    python shard.py --date 2026-12-10 --rebuild      # 重写当日分片
"""
import argparse
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from fetch import CST, title_key, similar  # 复用同一套相似度实现

HARD_KW = ["涨价", "跌", "缺货", "交期", "报价", "集采", "售罄", "减产", "扩产",
           "合约价", "现货", "中标", "签约", "投产", "收购", "融资"]
ENTITIES = [
    "联想", "华为", "荣耀", "小米", "三星", "SK海力士", "海力士", "美光", "铠侠", "长鑫",
    "长江存储", "中芯国际", "海光", "寒武纪", "摩尔线程", "沐曦", "中科曙光", "浪潮",
    "新华三", "戴尔", "惠普", "超微", "英伟达", "英特尔", "AMD", "台积电", "中兴",
    "中国移动", "中国电信", "中国联通", "阿里", "腾讯", "字节", "百度", "亚马逊", "谷歌",
    "微软", "OpenAI", "Anthropic", "Meta", "苹果", "浪潮信息", "工业富联", "罗曼",
    "昇腾", "MindSpore", "TrendForce", "集邦", "NVIDIA", "Intel", "AMD", "ARM",
]


# ---------------- 打分 ----------------

def freshness_score(dt_iso):
    if not dt_iso:
        return 0.3
    try:
        dt = datetime.fromisoformat(dt_iso)
    except ValueError:
        return 0.3
    h = (datetime.now(CST) - dt).total_seconds() / 3600
    if h <= 6:
        return 2.0
    if h <= 12:
        return 1.4
    if h <= 24:
        return 0.8
    return 0.3


def score_item(it):
    """可解释的 0-10 分：
       3.0×源权重(0.7~1.6 → 2.1~4.8) + 1.2×多源附加(0~3.6)
       + 1.5（命中价格/供需词）+ 时效(0.3~2.0)，封顶 10
    """
    txt = it["title"] + " " + (it.get("summary") or "")
    s = 2.0 * it.get("weight", 1.0)                      # 1.4 ~ 3.2
    s += 1.6 * min(max(it.get("multi_source", 1) - 1, 0), 3)  # 0 ~ 4.8 多源是强信号
    if any(k in txt for k in HARD_KW):
        s += 2.2                                          # 价格/供需/集采
    if len(extract_entities(txt)) >= 2:
        s += 1.2                                          # 多实体=产业事件
    s += freshness_score(it.get("dt"))                    # 0.3 ~ 2.0
    return round(min(10.0, s), 1)


def extract_entities(text):
    hits = [e for e in ENTITIES if e.lower() in text.lower()]
    out = []
    for h in hits:
        if not any(h != o and h in o for o in out):
            out.append(h)
    return out[:5]


def clean_title(t):
    """去掉 [News]、早报| 这类媒体前缀，保留新闻点本身。"""
    t = re.sub(r"^\s*[\[【(（][^\]】)）]{1,8}[\]】)）]\s*", "", t or "")
    t = re.sub(r"^(科技|财经|AI)?早(报|读)\s*[|｜:：]\s*", "", t)
    t = re.sub(r"^(消息称|快讯)\s*[|｜:：]\s*", "", t)
    return t.strip()


def make_fact(it):
    """fact = 清洗后的标题：标题由编辑写成，本身就是事件陈述，比摘要首句可靠。
    excerpt = 原文摘要首句（可能含背景，仅作参考，不直接当事实句用）。"""
    title = clean_title(it["title"])[:160]
    sm = (it.get("summary") or "").strip()
    excerpt = ""
    if sm:
        parts = re.split(r"(?<=[。！？!?])", sm)
        excerpt = (parts[0].strip() if parts else sm)[:140]
    return title, excerpt


# ---------------- 分片读写 ----------------

def shard_dir(day):
    return os.path.join(ROOT, "data", "shards", day[:7])


def shard_path(day):
    return os.path.join(shard_dir(day), day + ".jsonl")


def load_jsonl(path):
    if not os.path.exists(path):
        return []
    out = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    return out


def load_recent(day, days=7):
    """读过去 N 天（不含当日）的日片，用于跨日抑制"""
    dt = datetime.strptime(day, "%Y-%m-%d")
    recs = []
    for i in range(1, days + 1):
        d = (dt - timedelta(days=i)).strftime("%Y-%m-%d")
        if os.path.exists(shard_path(d)):
            for r in load_jsonl(shard_path(d)):
                r["_day"] = d
                recs.append(r)
    return recs


def rid(day, src_id, url):
    h = hashlib.sha1(url.encode("utf-8")).hexdigest()[:8]
    return "%s-%s-%s" % (day.replace("-", ""), src_id[:12], h)


# ---------------- 主流程 ----------------

def main():
    ap = argparse.ArgumentParser(description="算力简报 · 分片层")
    ap.add_argument("--date", default=datetime.now(CST).strftime("%Y-%m-%d"))
    ap.add_argument("--input", default="")
    ap.add_argument("--min-rel", choices=["core", "related"], default="core")
    ap.add_argument("--max-per-day", type=int, default=0,
                    help="单日上限，0=不限（默认）。分片全存，精选交给日报阶段")
    ap.add_argument("--days", type=int, default=7, help="跨日抑制回看天数")
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--rebuild", action="store_true", help="重写当日分片")
    args = ap.parse_args()

    src_path = args.input or os.path.join(
        ROOT, "data", "raw", args.date + ".json")
    if not os.path.exists(src_path):
        sys.exit("找不到采集结果：%s" % src_path)
    raw = json.load(open(src_path, encoding="utf-8"))

    allow = {"core"} if args.min_rel == "core" else {"core", "related"}
    pool = [i for i in raw["items"] if i["rel"] in allow]
    pool.sort(key=lambda x: -score_item(x))

    existing = [] if args.rebuild else load_jsonl(shard_path(args.date))
    recent = load_recent(args.date, args.days)
    hist = existing + recent
    hist_keys = [(r.get("title", ""), title_key(r.get("title", "")), r) for r in hist]

    kept, dup_hits, overflow = [], 0, 0
    for it in pool:
        if args.max_per_day and len(kept) >= args.max_per_day:
            overflow = len(pool) - len(kept)
            break
        tk = title_key(it["title"])
        hit = None
        for _, hk, rec in hist_keys:
            if similar(tk, hk):
                hit = rec
                break
        if hit:
            dup_hits += 1
            if not args.dry:
                hit["seen_days"] = hit.get("seen_days", 1) + 1
                hit["last_seen"] = args.date
                srcs = hit.setdefault("sources", [hit.get("source", "")])
                if it["src_name"] not in srcs:
                    srcs.append(it["src_name"])
            continue

        fact, excerpt = make_fact(it)
        rec = {
            "id": rid(args.date, it["src_id"], it["url"]),
            "date": args.date,
            "time": (it.get("dt") or "")[11:16] or None,
            "dt_conf": it.get("dt_conf"),
            "cat": it["cat"],
            "sub": it.get("sub"),
            "tags": it.get("kw", []),
            "title": it["title"][:200],
            "fact": fact,
            "excerpt": excerpt or None,
            "so_what": None,
            "source": it["src_name"],
            "sources": [it["src_name"]],
            "source_date": (it.get("dt") or "")[:10] or None,
            "url": it["url"],
            "score": score_item(it),
            "entities": extract_entities(it["title"] + " " + (it.get("summary") or "")),
            "multi_source": it.get("multi_source", 1),
            "needs_verify": bool(it.get("needs_verify")),
            "seen_days": 1,
            "last_seen": args.date,
        }
        kept.append(rec)
        hist_keys.append((rec["title"], tk, rec))

    # 统计
    by_cat, by_sub = {}, {}
    for r in kept:
        by_cat[r["cat"]] = by_cat.get(r["cat"], 0) + 1
        k = "%s/%s" % (r["cat"], r.get("sub") or "-")
        by_sub[k] = by_sub.get(k, 0) + 1

    print("=" * 64)
    print("算力简报 · 分片  %s" % args.date)
    print("=" * 64)
    print("候选(rel>=%s): %d 条 → 入选 %d 条 | 跨日重复 %d | 超上限 %d"
          % (args.min_rel, len(pool), len(kept), dup_hits, overflow))
    print("分类: " + " | ".join("%s=%d" % (k, v) for k, v in sorted(by_cat.items())))
    print("细分: " + " | ".join("%s=%d" % (k, v) for k, v in
                              sorted(by_sub.items(), key=lambda x: -x[1])))
    sc = sorted([r["score"] for r in kept], reverse=True)
    avg = round(sum(sc) / len(sc), 2) if sc else 0
    top10 = sc[max(0, len(sc) // 10)] if sc else 0
    print("分数: 平均 %.2f | 最高 %.1f | 中位 %.1f | 前10%%线 %.1f（建议头条取此线以上）"
          % (avg, sc[0] if sc else 0, sc[len(sc)//2] if sc else 0, top10))
    nv = [r for r in kept if r["needs_verify"]]
    print("需核时: %d 条（%.0f%%）" % (len(nv), 100.0 * len(nv) / max(len(kept), 1)))
    print("\n--- 前 8 条 ---")
    for r in kept[:8]:
        print("  %.1f [%s] %s" % (r["score"], r["cat"], r["title"][:52]))

    if args.dry:
        print("\n[dry] 未写入")
        return 0

    os.makedirs(shard_dir(args.date), exist_ok=True)
    with open(shard_path(args.date), "w", encoding="utf-8") as f:
        for r in kept:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    # 更新被合并记录的 seen_days（写回历史分片）
    if dup_hits:
        touched = {}
        for r in hist:
            if r.get("last_seen") == args.date and r.get("_day") != args.date:
                touched.setdefault(r["_day"], []).append(r)
        for d, recs in touched.items():
            p = shard_path(d)
            old = load_jsonl(p)
            idx = {x["id"]: x for x in old}
            for r in recs:
                if r["id"] in idx:
                    idx[r["id"]].update(
                        {k: r[k] for k in ("seen_days", "last_seen", "sources") if k in r})
            with open(p, "w", encoding="utf-8") as f:
                for x in idx.values():
                    f.write(json.dumps(x, ensure_ascii=False) + "\n")

    # 月度索引
    idx_path = os.path.join(shard_dir(args.date), "index.json")
    idx = {"month": args.date[:7], "days": {}}
    if os.path.exists(idx_path):
        try:
            idx = json.load(open(idx_path, encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    idx["days"][args.date] = {
        "count": len(kept), "by_cat": by_cat, "by_sub": by_sub,
        "overflow": overflow, "dup_suppressed": dup_hits,
        "avg_score": avg,
    }
    idx["updated"] = datetime.now(CST).isoformat()
    with open(idx_path, "w", encoding="utf-8") as f:
        json.dump(idx, f, ensure_ascii=False, indent=1)

    size = os.path.getsize(shard_path(args.date))
    print("\n已写入: %s （%.1f KB，%d 条）"
          % (shard_path(args.date), size / 1024.0, len(kept)))
    print("索引更新: %s" % idx_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
