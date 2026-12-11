#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""算力简报 · 采集层
从 references/sources.json 读取源清单，抓取 RSS 与 HTML 列表页，
做时间窗口过滤、URL 与标题去重，输出结构化 JSON。

仅用标准库。用法：
    python fetch.py --hours 30 --out ../data/raw/2026-12-10.json
    python fetch.py --only rss --hours 30 --dry
"""
import argparse
import threading
import time as _time
from urllib.parse import urlparse
import html as htmlmod
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone, time as dtime
from email.utils import parsedate_to_datetime

CST = timezone(timedelta(hours=8))
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
TAG_RE = re.compile(r"<[^>]+>")
WS_RE = re.compile(r"\s+")


# ---------------- 基础工具 ----------------

def load_sources():
    p = os.path.join(ROOT, "references", "sources.json")
    with open(p, encoding="utf-8") as f:
        return json.load(f)


_HOST_LOCK = {}
_HOST_LAST = {}
_HOST_GAP = 1.8   # 同一域名两次请求的最小间隔（秒）。实测 C114 连发会 403


def _throttle(url):
    host = urlparse(url).netloc
    lk = _HOST_LOCK.setdefault(host, threading.Lock())
    lk.acquire()
    wait = _HOST_GAP - (_time.time() - _HOST_LAST.get(host, 0))
    if wait > 0:
        _time.sleep(wait)
    _HOST_LAST[host] = _time.time()
    return lk


def http_get(url, timeout=18, retries=1):
    """抓取；对 400/403/429/5xx 与超时做一次短退避重试（并发下少数源会瞬时拒绝）。"""
    lk = _throttle(url)
    try:
        return _http_get_inner(url, timeout, retries)
    finally:
        lk.release()


def _http_get_inner(url, timeout, retries):
    last = None
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, headers={
            "User-Agent": UA,
            "Accept": "application/rss+xml, application/atom+xml, application/xml, "
                      "text/xml, text/html, */*",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Cache-Control": "no-cache",
        })
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read(), r.status
        except urllib.error.HTTPError as e:
            last = e
            if e.code in (400, 403, 408, 425, 429) or e.code >= 500:
                if attempt < retries:
                    time.sleep(1.2)
                    continue
            raise
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            last = e
            if attempt < retries:
                time.sleep(1.2)
                continue
            raise
    if last:
        raise last


def decode(raw, enc):
    for e in (enc, "utf-8", "gb18030"):
        if not e:
            continue
        try:
            return raw.decode(e)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", "ignore")


def clean(s, limit=400):
    if not s:
        return ""
    s = htmlmod.unescape(TAG_RE.sub(" ", s))
    s = s.replace("\ufffd", "")          # 上游 feed 偶带坏字节（如 36氪 个别条目）
    s = WS_RE.sub(" ", s).strip()
    s = unicodedata.normalize("NFKC", s)
    return s[:limit]


def local_name(tag):
    return tag.rsplit("}", 1)[-1].lower()


def norm_url(u):
    u = (u or "").strip()
    u = re.sub(r"[?&](utm_[^=]+|from|spm|ref)=[^&]*", "", u)
    u = re.sub(r"\?&", "?", u).rstrip("?&")
    return u.split("#")[0]


def parse_time(txt):
    """返回 (datetime|None, 置信度)。置信度：exact / date-only / unknown"""
    if not txt:
        return None, "unknown"
    t = txt.strip()
    try:
        dt = parsedate_to_datetime(t)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(CST), "exact"
    except (TypeError, ValueError):
        pass
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2}):(\d{2})", t)
    if m:
        try:
            dt = datetime(*[int(x) for x in m.groups()], tzinfo=CST)
            return dt, "exact"
        except ValueError:
            pass
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", t)
    if m:
        return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)),
                        tzinfo=CST), "date-only"
    # "Dec 9, 2026 2:33pm" 这类美式写法（FierceNetwork 等）
    for fmt in ("%b %d, %Y %I:%M%p", "%b %d, %Y %I:%M %p", "%b %d, %Y"):
        try:
            dt = datetime.strptime(t, fmt).replace(tzinfo=CST)
            return dt, ("date-only" if "%H" not in fmt and "I" not in fmt else "exact")
        except ValueError:
            continue
    return None, "unknown"


def date_from_url(url):
    m = re.search(r"/(20\d{2})/(\d{2})/(\d{2})/", url or "")
    if m:
        try:
            return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)),
                            tzinfo=CST), "date-only"
        except ValueError:
            return None, "unknown"
    return None, "unknown"


# ---------------- 解析器 ----------------

def parse_feed(text):
    """RSS 2.0 / Atom，返回 item dict 列表"""
    items = []
    # C114 等站的 XML 声明写 encoding="gb2312"，而我们已解码成 str，
    # 声明里的多字节编码会让 ElementTree 直接抛 ValueError，故先剥离声明。
    text = re.sub(r"^\s*<\?xml[^>]*\?>", "", text, count=1)
    try:
        root = ET.fromstring(text.encode("utf-8", "ignore"))
    except (ET.ParseError, ValueError):
        return parse_feed_regex(text)

    is_atom = local_name(root.tag) == "feed"
    entries = [e for e in root.iter() if local_name(e.tag) in ("item", "entry")]
    for e in entries:
        d = {"title": "", "url": "", "dt_raw": "", "summary": ""}
        for ch in e:
            n = local_name(ch.tag)
            if n == "title":
                d["title"] = clean(ch.text or "", 300)
            elif n == "link":
                href = ch.get("href") or (ch.text or "")
                if href and not d["url"]:
                    d["url"] = norm_url(href)
            elif n in ("pubdate", "published", "updated", "date"):
                if not d["dt_raw"]:
                    d["dt_raw"] = (ch.text or "").strip()
            elif n in ("description", "summary", "content"):
                if not d["summary"]:
                    d["summary"] = clean(ch.text or "", 300)
        if not d["url"]:
            for ch in e:
                if local_name(ch.tag) == "guid" and ch.text and "http" in ch.text:
                    d["url"] = norm_url(ch.text)
        if d["title"] and d["url"]:
            items.append(d)
    if not items:
        return parse_feed_regex(text)
    return items


def parse_feed_regex(text):
    items = []
    for block in re.findall(r"<item[ >](.*?)</item>", text, re.S | re.I) + \
                 re.findall(r"<entry[ >](.*?)</entry>", text, re.S | re.I):
        def pick(tag):
            m = re.search(r"<%s[^>]*>(.*?)</%s>" % (tag, tag), block, re.S | re.I)
            if not m:
                return ""
            return re.sub(r"<!\[CDATA\[|\]\]>", "", m.group(1)).strip()
        url = pick("link")
        if not url:
            m = re.search(r'<link[^>]*href="([^"]+)"', block, re.I)
            url = m.group(1) if m else ""
        title = clean(pick("title"), 300)
        if title and url:
            items.append({
                "title": title, "url": norm_url(url),
                "dt_raw": pick("pubDate") or pick("published") or pick("updated"),
                "summary": clean(pick("description") or pick("summary"), 300),
            })
    return items


def parse_html_list(src, text):
    pat = re.compile(src["item_pattern"])
    seen, out = set(), []
    # 优先取 <a> 标签内的可见文字作标题，取不到再退回 slug
    anchor = {}
    for href, inner in re.findall(
            r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', text, re.S):
        href = norm_url(href)
        txt = clean(re.sub(r"<[^>]+>", " ", inner), 200)
        if txt and len(txt) > 12 and href not in anchor:
            anchor[href] = txt
    for u in pat.findall(text):
        u = norm_url(u)
        if u in seen:
            continue
        seen.add(u)
        title = anchor.get(u)
        if not title:
            title = clean(re.sub(r"^news-", "",
                          u.rstrip("/").rsplit("/", 1)[-1]).replace("-", " "), 200)
        dt, conf = date_from_url(u)
        out.append({"title": title, "url": u,
                    "dt_raw": dt.isoformat() if dt else "", "summary": ""})
    return out


# ---------------- 抓取单个源 ----------------

def fetch_source(src, tier, hours, now):
    res = {"id": src["id"], "name": src["name"], "cat": src["cat"],
           "fetched": 0, "kept": 0, "error": None, "items": []}
    url = src.get("url") or src.get("list_url")
    try:
        raw, status = http_get(url)
        text = decode(raw, src.get("encoding", "utf-8"))
        items = parse_feed(text) if tier == "rss" else parse_html_list(src, text)
        base = re.match(r"(https?://[^/]+)", url)
        if base:
            for it in items:
                if it["url"].startswith("/"):
                    it["url"] = base.group(1) + it["url"]
        res["fetched"] = len(items)
        if not items and ("<html" in text[:500].lower() or "checking your browser" in text.lower()):
            res["error"] = "返回人机校验页"
            return res

        cutoff = now - timedelta(hours=hours)
        for it in items:
            dt, conf = (None, "unknown")
            if it.get("dt_raw"):
                dt, conf = parse_time(it["dt_raw"])
            if src.get("date_from_url") and not dt:
                dt, conf = date_from_url(it["url"])
            it["dt"] = dt.isoformat() if dt else None
            it["dt_conf"] = conf
            if dt and dt > now + timedelta(hours=2):
                continue
            if dt and dt < cutoff:
                continue
            if not dt:
                it["needs_verify"] = True
            it.update({"src_id": src["id"], "src_name": src["name"],
                       "cat": src["cat"], "sub": src.get("sub"),
                       "lang": src.get("lang", "zh"),
                       "weight": src.get("weight", 1.0)})
            res["items"].append(it)
            res["kept"] += 1
    except urllib.error.HTTPError as e:
        res["error"] = "HTTP %s" % e.code
    except urllib.error.URLError as e:
        res["error"] = "URLError: %s" % str(e.reason)[:60]
    except Exception as e:
        res["error"] = "%s: %s" % (type(e).__name__, str(e)[:50])
    return res


# ---------------- 去重 ----------------

def title_key(t):
    """标题指纹。
    中文没有词边界，按标点切会让整句变成一个 token，相似度永远算不准。
    改为：英文/数字取整词，中文取字符二元组（bigram）。
    """
    t = unicodedata.normalize("NFKC", t or "").lower()
    tokens = []
    for run in re.findall(r"[a-z0-9]+|[\u4e00-\u9fff]+", t):
        if re.match(r"[a-z0-9]", run):
            if len(run) >= 2:
                tokens.append(run)
        elif len(run) == 1:
            tokens.append(run)
        else:
            tokens.extend(run[i:i + 2] for i in range(len(run) - 1))
    return tokens


def similar(a, b, thr=0.5):
    """Jaccard 相似度。比 overlap 保守，避免短标题被长标题吸收而误合并。"""
    if not a or not b:
        return False
    sa, sb = set(a), set(b)
    inter = len(sa & sb)
    if not inter:
        return False
    return inter / len(sa | sb) >= thr


def dedupe(items):
    kept, by_url = [], {}
    for it in sorted(items, key=lambda x: -x.get("weight", 1.0)):
        u = it["url"]
        if u in by_url:
            by_url[u]["also_reported_by"].append(it["src_name"])
            continue
        tk = title_key(it["title"])
        dup = None
        for k in kept:
            if similar(tk, k["_tk"]):
                dup = k
                break
        if dup:
            dup["also_reported_by"].append(it["src_name"])
            continue
        it["_tk"] = tk
        it["also_reported_by"] = []
        by_url[u] = it
        kept.append(it)
    for k in kept:
        k.pop("_tk", None)
        k["multi_source"] = len(k["also_reported_by"]) + 1
    return kept


# ---------------- 相关性分级 ----------------
# 目的：把「IT之家一天 60 条」里与硬件产业链无关的消费电子/活动类内容降到 weak，
# 避免日报被噪声淹没。只分级不删除，最终取舍交给下游。

CORE_KW = ["DRAM", "NAND", "HBM", "DDR4", "DDR5", "内存条", "内存", "存储", "SSD", "固态",
           "显卡", "GPU", "CPU", "处理器", "主板", "服务器", "数据中心", "机柜", "液冷",
           "散热", "散热器", "电源", "涨价", "缺货", "交期", "报价", "集采", "超节点",
           "算力", "晶圆", "代工", "封装", "光模块", "交换机", "路由", "PCIe", "笔记本",
           "台式机", "工作站", "显示器", "机架", "PUE", "BMC", "信创", "国产替代"]
REL_KW = ["AI", "大模型", "模型", "推理", "训练", "芯片", "半导体", "供应链", "渠道",
          "分销", "算力", "云", "招聘", "财报", "订单", "产能"]

# 噪声词：促销、二手、抽奖、话题帖——命中即降为 weak，除非同时出现硬价格词
NEG_KW = ["抽奖", "优惠", "折扣", "券", "闲鱼", "二手", "拆机", "团购", "秒杀", "促销",
          "低价", "捡漏", "值不值", "开箱", "试用", "送", "免费领", "红包", "带货",
          "coupon", "giveaway", "win a", "deal", "sale", "discount", "review roundup"]
HARD_KW = ["涨价", "缺货", "交期", "报价", "集采", "售罄", "减产", "扩产", "合约价",
           "现货", "下跌", "中标", "签约", "投产"]

# 手机/消费电子词：命中且无硬价格信号时降级，避免手机新闻占据电脑硬件的核心位
PHONE_KW = ["手机", "折叠屏", "一加", "oppo", "vivo", "小米", "荣耀", "红米", "realme",
            "iphone", "安卓", "平板", "耳机", "手表", "手环", "充电宝", "手机壳"]

# 事件词：命中说明是"发生了什么"，而不是观点或教程
EVENT_KW = ["发布", "开源", "上线", "推出", "面世", "榜单", "评测", "基准", "融资",
            "收购", "并购", "召回", "停产", "离职", "任命", "起诉", "禁令", "获批",
            "launch", "release", "unveil", "acquire", "raises", "sue"]

# 权重低于此值的源，最多只能算 related（补充源不给 core 位）
LOW_TRUST = 0.85


def relevance(title, summary, weight=1.0, cat=""):
    """分级优先级：
    1) 促销/二手/抽奖 → weak（除非同时出现硬价格词）
    2) 手机/消费电子且无硬价格词 → related（"手机存储合约价首跌"这类价格信号会被 3) 救回）
    3) 硬价格 / 供需 / 集采词 → core（不论品类，价格信号永远优先）
    4) ai 类命中事件词 → core（模型发布、榜单、融资这类才算当日事件）
    5) 硬件核心词 → core（低权重源降 related）
    6) 相关词 → related
    """
    txt = ((title or "") + " " + (summary or "")).lower()
    neg = [k for k in NEG_KW if k.lower() in txt]
    hard = [k for k in HARD_KW if k.lower() in txt]
    phone = [k for k in PHONE_KW if k.lower() in txt]
    evt = [k for k in EVENT_KW if k.lower() in txt]
    core = [k for k in CORE_KW if k.lower() in txt]
    rel_kw = [k for k in REL_KW if k.lower() in txt]

    if neg and not hard:
        return "weak", neg[:3]
    if hard:
        return "core", (hard + core)[:4]
    if phone:
        return "related", phone[:3]
    if cat == "ai" and evt:
        return "core", evt[:3]
    if core:
        return ("core" if weight >= LOW_TRUST else "related"), core[:4]
    if rel_kw:
        return "related", rel_kw[:4]
    return "weak", []


# ---------------- 主流程 ----------------

def main():
    ap = argparse.ArgumentParser(description="算力简报 · 采集层")
    ap.add_argument("--hours", type=int, default=30, help="时间窗口（小时），默认 30")
    ap.add_argument("--only", choices=["rss", "html", "all"], default="all")
    ap.add_argument("--out", default="", help="输出 JSON 路径")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--dry", action="store_true", help="只打印统计，不写文件")
    args = ap.parse_args()

    now = datetime.now(CST)
    cfg = load_sources()
    jobs = []
    if args.only in ("rss", "all"):
        jobs += [(s, "rss") for s in cfg["rss"]]
    if args.only in ("html", "all"):
        jobs += [(s, "html") for s in cfg["html"]]

    t0 = time.time()
    results = []
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        for r in ex.map(lambda j: fetch_source(j[0], j[1], args.hours, now), jobs):
            results.append(r)

    all_items = []
    for r in results:
        all_items.extend(r["items"])
    uniq = dedupe(all_items)

    for it in uniq:
        rel, kw = relevance(it["title"], it.get("summary", ""), it["weight"], it["cat"])
        it["rel"], it["kw"] = rel, kw

    ok = [r for r in results if not r["error"]]
    bad = [r for r in results if r["error"]]

    print("=" * 72)
    print("算力简报 · 采集完成  %s CST" % now.strftime("%Y-%m-%d %H:%M"))
    print("窗口 %d 小时 | 源 %d 个 | 成功 %d / 失败 %d | 耗时 %.1fs"
          % (args.hours, len(results), len(ok), len(bad), time.time() - t0))
    print("=" * 72)
    print("\n%-26s %-8s %5s %5s  %s" % ("源", "分类", "抓取", "入选", "备注"))
    print("-" * 72)
    for r in sorted(results, key=lambda x: (x["cat"], -x["kept"])):
        note = r["error"] or ("无发布时间，需核时" if r["items"] and
                              all(i["dt_conf"] == "unknown" for i in r["items"]) else "")
        print("%-26s %-8s %5d %5d  %s" % (r["name"][:24], r["cat"],
                                          r["fetched"], r["kept"], note))

    by_cat = {}
    for it in uniq:
        by_cat[it["cat"]] = by_cat.get(it["cat"], 0) + 1
    print("\n去重后 %d 条（原始 %d 条，合并 %d 条）"
          % (len(uniq), len(all_items), len(all_items) - len(uniq)))
    print("分类分布: " + " | ".join("%s=%d" % (k, v) for k, v in sorted(by_cat.items())))
    multi = [i for i in uniq if i["multi_source"] > 1]
    print("多源报道: %d 条" % len(multi))

    for cat in ("hw", "market"):
        sc = {}
        for it in uniq:
            if it["cat"] == cat:
                sc[it.get("sub") or "未标注"] = sc.get(it.get("sub") or "未标注", 0) + 1
        if sc:
            print("%s 细分: %s" % (cat, " | ".join("%s=%d" % (k, v) for k, v in
                                                 sorted(sc.items(), key=lambda x: -x[1]))))

    rel_cnt = {}
    for it in uniq:
        rel_cnt[it["rel"]] = rel_cnt.get(it["rel"], 0) + 1
    print("相关性分级: " + " | ".join("%s=%d" % (k, v) for k, v in
                                    sorted(rel_cnt.items(), key=lambda x: -x[1])))
    core = [i for i in uniq if i["rel"] == "core"]
    print("\n--- 核心相关 Top 12（按权重×多源）---")
    for it in sorted(core, key=lambda x: -(x["weight"] * x["multi_source"]))[:12]:
        tag = "多源%d" % it["multi_source"] if it["multi_source"] > 1 else ""
        print("  [%s] %-14s %s %s" % (it["cat"], it["src_name"][:12], it["title"][:44], tag))

    payload = {
        "meta": {
            "generated_at": now.isoformat(),
            "window_hours": args.hours,
            "sources_total": len(results),
            "sources_ok": len(ok),
            "sources_failed": len(bad),
            "raw_items": len(all_items),
            "unique_items": len(uniq),
            "by_cat": by_cat,
        },
        "sources": [{k: v for k, v in r.items() if k != "items"} for r in results],
        "items": uniq,
    }

    if not args.dry:
        out = args.out or os.path.join(
            ROOT, "data", "raw", now.strftime("%Y-%m-%d") + ".json")
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(out, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=1)
        print("\n已写入: %s" % out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
