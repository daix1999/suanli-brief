#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""算力简报 · 条目级分类纠偏
源级分类（sources.json 的 cat）只是默认值。综合商业媒体（36氪、钛媒体）会把
宏观、电力、汽车稿一并带进来，整体标成 ai 就会出现「美联储加息」混进 AI 类。

本模块按标题+摘要做条目级判定，规则：
  1) 命中类目关键词并加权求和，取最高分且领先第二名 ≥ MARGIN 才覆盖源级分类
  2) 领先不足 → 保留源级分类，标 cat_conf="low"
  3) 命中离题词且无任何类目强命中 → offtopic=True（汽车/电影/医保/气象等）

用法
----
    python classify.py --apply ../data/raw/2026-12-10.json    # 离线纠偏已有采集
    python classify.py --dry   ../data/raw/2026-12-11.json    # 只看分布变化
"""
import argparse
import json
import os
import sys
from collections import Counter

# 权重：2.0=强信号（几乎可单独定类）  1.0=一般  \u0030.5=弱旁证
KW = {
    "server": {
        "服务器": 2.0, "数据中心": 2.0, "智算中心": 2.0, "超节点": 2.0, "机柜": 1.5,
        "液冷": 1.5, "IDC": 1.5, "AIDC": 1.5, "机架": 1.2, "交换机": 1.5, "路由器": 1.3,
        "光模块": 1.5, "光纤": 1.2, "光缆": 1.2, "存储阵列": 1.5, "分布式存储": 1.5,
        "全闪存": 1.5, "对象存储": 1.3, "PUE": 1.3, "托管": 0.8, "边缘节点": 1.2,
        "运营商": 1.2, "中国移动": 1.2, "中国电信": 1.2, "中国联通": 1.2,
        "基站": 1.0, "5G": 0.8, "6G": 1.0, "一体化能源柜": 1.5, "集群": 0.8,
    },
    "hw": {
        "内存": 2.0, "DRAM": 2.0, "NAND": 2.0, "SSD": 1.8, "固态硬盘": 1.8, "机械硬盘": 1.5,
        "显卡": 2.0, "显存": 1.8, "CPU": 1.8, "处理器": 1.5, "主板": 1.8, "电源": 1.2,
        "散热器": 1.3, "机箱": 1.3, "显示器": 1.5, "键鼠": 1.3, "笔记本": 1.8,
        "台式机": 1.8, "一体机": 1.2, "工作站": 1.5, "整机": 1.3, "装机": 1.5,
        "准系统": 1.5, "内存条": 2.0, "晶圆": 1.5, "封装": 1.2, "代工": 1.2,
        "PCIe": 1.3, "DDR4": 2.0, "DDR5": 2.0, "HBM": 1.8, "芯片": 0.8,
    },
    "ai": {
        "大模型": 2.0, "模型": 1.0, "推理": 1.5, "训练": 1.2, "智能体": 1.8, "Agent": 1.5,
        "AIGC": 1.5, "多模态": 1.5, "开源": 1.2, "榜单": 1.2, "基准测试": 1.5,
        "Token": 1.2, "微调": 1.5, "蒸馏": 1.2, "ChatGPT": 1.8, "Claude": 1.8,
        "Gemini": 1.5, "DeepSeek": 1.8, "通义": 1.5, "豆包": 1.5, "文心": 1.5,
        "混元": 1.5, "千问": 1.5, "MCP": 1.2, "上下下文": 0.5, "幻觉": 1.2,
    },
    "policy": {
        "工信部": 2.0, "商务部": 2.0, "海关": 1.8, "统计局": 2.0, "国务院": 1.8,
        "发改委": 1.8, "网信办": 1.8, "财政部": 1.5, "政策": 1.2, "指导意见": 1.5,
        "通知": 1.0, "规划": 1.2, "国标": 1.5, "国家标准": 1.5, "条例": 1.5,
        "医保": 1.8, "外交部": 1.5, "国防": 1.2, "气象": 1.5, "监管": 1.0,
        "试点": 1.0, "办法": 1.0, "规定": 1.0, "两会": 1.5, "十五五": 1.5,
    },
    "market": {
        "指数": 1.5, "板块": 1.5, "融资余额": 1.8, "加息": 2.0, "降息": 2.0,
        "美联储": 2.0, "CPI": 1.8, "PPI": 1.8, "财报": 1.8, "营收": 1.5,
        "净利": 1.5, "股价": 1.8, "市值": 1.5, "IPO": 1.8, "分红": 1.5,
        "券商": 1.5, "机构": 1.0, "调研": 1.0, "股市": 1.8, "债市": 1.5,
        "汇率": 1.5, "黄金": 1.2, "原油": 1.2, "涨停": 1.5, "跌停": 1.5,
        "并购": 1.5, "收购": 1.0, "估值": 1.2, "招股": 1.5, "港交所": 1.2,
    },
}

# 离题词：与算力/硬件产业链无关，命中且无类目强命中时标 offtopic
OFFTOPIC = ["汽车", "车型", "试驾", "新车", "续航", "发动机", "PHEV", "纯电", "混动",
            "OTA 更新", "广汽", "比亚迪", "蔚来", "小鹏", "问界", "极氪", "领克",
            "传祺", "长城", "吉利", "丰田", "本田", "宝马", "奔驰", "奥迪", "理想汽车",
            "电影", "票房", "明星", "综艺", "演唱会", "电视剧", "球队", "赛事",
            "联赛", "冠军", "夺冠", "PS5", "Xbox", "Switch", "手柄", "游戏", "电竞",
            "GTA", "任天堂", "主机", "空气净化器", "剃须刀", "空调", "冰箱",
            "洗衣机", "扫地机", "电饭煲", "火箭", "航天中心", "地震", "台风",
            "车祸", "美食", "餐厅", "旅游", "景区", "彩票", "美容", "减肥",
            "穿搭", "宠物", "手机壳", "贴膜"]

MARGIN = 1.0
MIN_SCORE = 2.0
STRONG = 1.5   # 覆盖时必须至少命中一个权重 ≥ 此值的词


def score_cats(text):
    t = text or ""
    out = {}
    for cat, words in KW.items():
        s, hits = 0.0, []
        for w, weight in words.items():
            if w.lower() in t.lower():
                s += weight
                hits.append(w)
        if s > 0:
            out[cat] = (round(s, 1), hits)
    return out


def classify(title, summary, src_cat, src_name=""):
    """返回 dict: cat / cat_src / cat_conf / cat_hits / offtopic"""
    text = (title or "") + " " + (summary or "")
    sc = score_cats(text)
    off = [w for w in OFFTOPIC if w in text]
    res = {"cat_src": src_cat, "cat": src_cat, "cat_conf": "low",
           "cat_hits": [], "offtopic": False}
    if not sc:
        res["offtopic"] = bool(off)
        res["cat_conf"] = "none"
        return res
    ranked = sorted(sc.items(), key=lambda x: -x[1][0])
    top_cat, (top_s, top_hits) = ranked[0]
    second = ranked[1][1][0] if len(ranked) > 1 else 0
    res["cat_hits"] = top_hits[:4]
    strong_hit = any(KW[top_cat].get(h, 0) >= STRONG for h in top_hits)
    if top_s >= MIN_SCORE and (top_s - second) >= MARGIN and strong_hit:
        res["cat"] = top_cat
        res["cat_conf"] = "high" if top_s >= 3.0 else "mid"
    elif top_s >= MIN_SCORE and top_cat == src_cat:
        res["cat_conf"] = "mid"
        res["cat_hits"] = top_hits[:4]
    else:
        # 有信号但领先不足，且与源级不同 → 记录候选但不覆盖
        res["cat_conf"] = "low"
    if off and top_s < 2.5:
        res["offtopic"] = True
        res["cat_conf"] = "low"
    return res


# ---------------- 离线纠偏已有采集结果 ----------------

def apply_file(path, dry=False, verbose=True):
    d = json.load(open(path, encoding="utf-8"))
    items = d.get("items", [])
    before = Counter(i["cat"] for i in items)
    changes, offtopic = [], []
    for it in items:
        r = classify(it.get("title", ""), it.get("summary", ""),
                     it["cat"], it.get("src_name", ""))
        it["cat_src"] = r["cat_src"]
        it["cat_conf"] = r["cat_conf"]
        it["cat_hits"] = r["cat_hits"]
        it["offtopic"] = r["offtopic"]
        if r["cat"] != it["cat"]:
            changes.append((it["cat"], r["cat"], it["src_name"], it["title"][:44]))
            if it.get("sub"):
                it["sub_src"] = it["sub"]
                it["sub"] = None      # sub 是 hw/market 的细分口径，换类目后不再适用
            it["cat"] = r["cat"]
        if r["offtopic"]:
            offtopic.append((it["src_name"], it["title"][:44]))
    after = Counter(i["cat"] for i in items)

    # 离题与低置信条目降级
    for it in items:
        if it.get("offtopic") and it.get("rel") == "core":
            it["rel"] = "related"
            it["rel_downgraded"] = "offtopic"
        elif it.get("cat_conf") in ("low", "none") and it.get("rel") == "core" \
                and it.get("weight", 1.0) < 1.3:
            it["rel"] = "related"
            it["rel_downgraded"] = "low_cat_conf"

    if verbose:
        print("=" * 64)
        print(os.path.basename(path))
        print("=" * 64)
        print("%-8s %6s %6s %8s" % ("分类", "改前", "改后", "变化"))
        for k in sorted(set(before) | set(after)):
            b, a = before.get(k, 0), after.get(k, 0)
            print("%-8s %6d %6d %8s" % (k, b, a, ("%+d" % (a - b)) if a != b else "-"))
        print("\n共调整 %d 条分类 | 离题标记 %d 条" % (len(changes), len(offtopic)))
        print("\n--- 调整样例（前 10）---")
        for src, dst, sname, t in changes[:10]:
            print("  %-7s→%-7s %s ｜ %s" % (src, dst, sname[:12], t))
        if offtopic:
            print("\n--- 离题样例（前 5）---")
            for sname, t in offtopic[:5]:
                print("  %s ｜ %s" % (sname[:14], t))

    if not dry:
        d["meta"]["classify"] = {
            "applied_at": __import__("datetime").datetime.now().isoformat(timespec="seconds"),
            "changed": len(changes), "offtopic": len(offtopic),
            "before": dict(before), "after": dict(after),
        }
        with open(path, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
        print("\n已写回: %s" % path)
    return before, after, changes, offtopic


def main():
    ap = argparse.ArgumentParser(description="算力简报 · 条目级分类纠偏")
    ap.add_argument("file", nargs="?", help="采集结果 JSON")
    ap.add_argument("--apply", action="store_true", help="写回文件（默认只预览）")
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--all", action="store_true", help="处理 data/raw 下全部文件")
    args = ap.parse_args()

    if args.all:
        base = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "data", "raw")
        files = [os.path.join(base, f) for f in sorted(os.listdir(base))
                 if f.endswith(".json")]
    elif args.file:
        files = [args.file]
    else:
        ap.error("需要指定文件，或用 --all")
    for f in files:
        apply_file(f, dry=not args.apply)
    return 0


if __name__ == "__main__":
    sys.exit(main())
