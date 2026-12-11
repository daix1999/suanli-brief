#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""算力简报 · 日报渲染
读某一天的日片（data/shards/YYYY-MM/YYYY-MM-DD.jsonl），输出单文件 HTML 日报。

设计边界
--------
- 脚本只呈现分片里已有的事实（fact / excerpt / tags / 来源 / 链接 / 分数）。
- **不生成判断句**。速览导语与趋势段落属编辑判断，通过 --editorial 注入；
  未注入时页面显示占位说明，而不是让脚本臆测。
- needs_verify 的条目在卡片上明确标记，不隐藏。

用法
----
    python render.py --date 2026-12-11
    python render.py --date 2026-12-11 --editorial editorial.json
"""
import argparse
import html
import json
import os
import re
import sys
from collections import Counter
from datetime import datetime, timezone, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

CST = timezone(timedelta(hours=8))
CAT_ORDER = ["server", "hw", "ai", "market", "policy"]
CAT_NAME = {"server": "服务器 · 数据中心", "hw": "电脑硬件", "ai": "AI",
            "market": "财经 · 渠道", "policy": "政策 · 标准"}
CAT_COLOR = {"server": "#22d3ee", "hw": "#a78bfa", "ai": "#34d399",
             "market": "#fbbf24", "policy": "#60a5fa"}
PRICE_TAGS = {"涨价", "跌价", "缺货", "交期", "报价", "集采", "合约价", "现货",
              "售罄", "减产", "断供", "中标", "签约"}
PRICE_WORDS = ["涨价", "涨至", "上涨", "跌价", "下跌", "暴跌", "崩跌", "走跌", "回落",
               "缺货", "断供", "交期", "报价", "集采", "合约价", "现货价", "售罄",
               "减产", "砍单", "中标", "签约"]


def e(s):
    return html.escape(str(s or ""), quote=True)


def load_shard(day):
    p = os.path.join(ROOT, "data", "shards", day[:7], day + ".jsonl")
    if not os.path.exists(p):
        sys.exit("找不到分片：%s\n先跑：python shard.py --date %s" % (p, day))
    out = []
    with open(p, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
    return out, p


def is_price(r):
    tags = set(r.get("tags") or [])
    txt = (r.get("fact") or "") + " " + (r.get("title") or "")
    return bool(tags & PRICE_TAGS) or any(w in txt for w in PRICE_WORDS)


def pick_glance(recs, k=5, cat_cap=2):
    """一屏速览：分数优先，单类最多 2 条，保证跨领域。"""
    pool = sorted(recs, key=lambda r: -(r.get("score", 0)
                                        + 0.6 * (r.get("seen_days", 1) - 1)))
    out, cnt = [], Counter()
    for r in pool:
        if len(out) >= k:
            break
        if cnt[r["cat"]] >= cat_cap:
            continue
        cnt[r["cat"]] += 1
        out.append(r)
    for r in pool:
        if len(out) >= k:
            break
        if r not in out:
            out.append(r)
    return out[:k]


# ---------------- 卡片 ----------------

def card(r, idx):
    color = CAT_COLOR.get(r["cat"], "#22d3ee")
    tags = "".join('<i>%s</i>' % e(t) for t in (r.get("tags") or [])[:4])
    excerpt = r.get("excerpt") or ""
    if "\ufffd" in excerpt:
        excerpt = ""
    warn = ""
    if r.get("needs_verify"):
        warn = '<span class="warn" title="该源无发布时间，需抓正文页核对">待核时</span>'
    seen = ""
    if r.get("seen_days", 1) > 1:
        seen = '<span class="seen">连续 %d 天</span>' % r["seen_days"]
    multi = ""
    if len(r.get("sources") or []) > 1:
        multi = '<span class="seen">%d 源</span>' % len(r["sources"])
    excerpt_html = ('<p class="exc">%s</p>' % e(excerpt)) if excerpt else ""
    return """
    <article class="card" data-cat="{cat}" data-text="{txt}" style="--c:{color}">
      <div class="ch"><span class="no">{idx:02d}</span><span class="sc">{score:.1f}</span></div>
      <h3>{fact}</h3>
      {exc}
      <div class="tags">{tags}{seen}{multi}{warn}</div>
      <div class="meta"><span>{source}</span><span>{sdate}</span>
        <a href="{url}" target="_blank" rel="noopener">原文 ↗</a></div>
    </article>""".format(
        cat=e(r["cat"]), color=color, idx=idx, score=r.get("score", 0),
        txt=e(((r.get("fact") or "") + " " + excerpt + " " + (r.get("source") or ""))[:400]),
        fact=e(r.get("fact")), exc=excerpt_html, tags=tags, seen=seen, multi=multi,
        warn=warn, source=e(r.get("source")), sdate=e(r.get("source_date") or "日期未获取"),
        url=e(r.get("url")))


def build_html(day, recs, editorial, src_path):
    total = len(recs)
    by_cat = Counter(r["cat"] for r in recs)
    verify = [r for r in recs if r.get("needs_verify")]
    price = sorted([r for r in recs if is_price(r)],
                   key=lambda r: -(r.get("score", 0)))
    glance = pick_glance(recs, 5)

    ed = editorial or {}
    lead = ed.get("lead") or ""
    trend = ed.get("trend") or []

    # 速览
    gl = []
    for i, r in enumerate(glance, 1):
        gl.append("""<li data-cat="{cat}"><span class="gn" style="--c:{color}">{i}</span>
          <div><p class="gt">{fact}</p><p class="gm">{catname} ｜ {source} ｜ {sdate}</p></div></li>""".format(
            cat=e(r["cat"]), color=CAT_COLOR.get(r["cat"], "#22d3ee"), i=i,
            fact=e(r.get("fact")), catname=e(CAT_NAME.get(r["cat"], r["cat"])),
            source=e(r.get("source")), sdate=e(r.get("source_date") or "-")))
    glance_html = "".join(gl)

    # 分节
    secs = []
    for cat in CAT_ORDER:
        rs = sorted([r for r in recs if r["cat"] == cat], key=lambda r: -r.get("score", 0))
        if not rs:
            continue
        cards = "".join(card(r, i) for i, r in enumerate(rs, 1))
        secs.append("""
        <section class="sec" data-cat="{cat}">
          <div class="sh"><span class="bar" style="background:{color}"></span>
            <h2>{name}</h2><span class="cnt">{n} 条</span></div>
          <div class="grid">{cards}</div>
        </section>""".format(cat=e(cat), color=CAT_COLOR[cat],
                             name=e(CAT_NAME[cat]), n=len(rs), cards=cards))

    # 价格轨迹
    prow = ""
    for r in price[:16]:
        prow += """<tr><td class="d">{d}</td><td><b style="color:{c}">{cat}</b></td>
        <td>{fact}</td><td class="s">{src}</td><td class="n">{sc:.1f}</td>
        <td><a href="{u}" target="_blank" rel="noopener">↗</a></td></tr>""".format(
            d=e((r.get("source_date") or "-")[5:]), c=CAT_COLOR.get(r["cat"], "#22d3ee"),
            cat=e(CAT_NAME.get(r["cat"], r["cat"])), fact=e(r.get("fact")),
            src=e((r.get("source") or "")[:14]), sc=r.get("score", 0), u=e(r.get("url")))
    price_html = ("""<div class="tblwrap"><table><thead><tr>
      <th>日期</th><th>分类</th><th>信号</th><th>来源</th><th>分</th><th></th>
      </tr></thead><tbody>%s</tbody></table></div>""" % prow) if price else \
        '<p class="empty">本期未捕获价格/供需类信号。</p>'

    # 待跟踪
    track = ""
    if verify:
        track += "<p><b>待核时 %d 条</b>：来源无发布时间，进正文前须抓正文页核对日期。</p><ul>%s</ul>" % (
            len(verify), "".join("<li>%s <span class='s'>%s</span></li>"
                                 % (e((r.get("fact") or "")[:52]), e(r.get("source")))
                                 for r in verify[:6]))
    singles = [r for r in recs if len(r.get("sources") or []) == 1 and r.get("score", 0) >= 6.0]
    if singles:
        track += "<p><b>单源高分 %d 条</b>：仅一家报道，引用前建议二次确认。</p><ul>%s</ul>" % (
            len(singles), "".join("<li>%s <span class='s'>%s</span></li>"
                                  % (e((r.get("fact") or "")[:52]), e(r.get("source")))
                                  for r in singles[:6]))
    if not track:
        track = '<p class="empty">无。</p>'

    # 趋势
    if trend:
        trend_html = "".join("<p>%s</p>" % t for t in trend)
    else:
        trend_html = ('<p class="ph">本节为编辑判断位。分片里 `so_what` 为空时脚本不会臆测结论——'
                      '请用 <code>--editorial</code> 注入，或在此手工补写。</p>')

    lead_html = ('<p class="lead">%s</p>' % lead) if lead else \
        '<p class="ph">未注入导语（编辑判断位）。</p>'

    chips = "".join(
        '<button class="chip" data-cat="{c}"><i style="background:{col}"></i>{n}'
        '<em>{cnt}</em></button>'.format(c=e(cat), col=CAT_COLOR[cat],
                                         n=e(CAT_NAME[cat]), cnt=by_cat.get(cat, 0))
        for cat in CAT_ORDER if by_cat.get(cat))

    return """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>算力简报 · {day}</title>
<style>
:root{{--bg:#05070d;--panel:rgba(255,255,255,.038);--line:rgba(148,178,225,.15);
--line2:rgba(148,178,225,.3);--tx:#e7edf8;--tx2:#9fb0c8;--tx3:#6d7f99;
--mono:ui-monospace,"SF Mono",Consolas,monospace;}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--tx);font-size:15px;line-height:1.7;
font-family:"PingFang SC","Microsoft YaHei",-apple-system,sans-serif;-webkit-font-smoothing:antialiased}}
body::before{{content:"";position:fixed;inset:0;z-index:0;pointer-events:none;
background-image:linear-gradient(rgba(120,165,225,.045) 1px,transparent 1px),
linear-gradient(90deg,rgba(120,165,225,.045) 1px,transparent 1px);background-size:52px 52px;
mask-image:radial-gradient(ellipse 90% 55% at 50% 0%,#000 20%,transparent 78%);
-webkit-mask-image:radial-gradient(ellipse 90% 55% at 50% 0%,#000 20%,transparent 78%)}}
body::after{{content:"";position:fixed;inset:0;z-index:0;pointer-events:none;
background:radial-gradient(700px 380px at 12% -6%,rgba(34,211,238,.13),transparent 70%),
radial-gradient(720px 400px at 88% -2%,rgba(167,139,250,.12),transparent 70%)}}
.wrap{{position:relative;z-index:1;max-width:1080px;margin:0 auto;padding:32px 22px 70px}}
.top{{display:flex;gap:13px;flex-wrap:wrap;padding-bottom:13px;border-bottom:1px solid var(--line);
font-family:var(--mono);font-size:11px;letter-spacing:.09em;color:var(--tx3);text-transform:uppercase}}
.top .dot{{width:7px;height:7px;border-radius:50%;background:#34d399;margin-top:6px}}
.top .hi{{color:#22d3ee}}
h1{{font-size:clamp(25px,4.2vw,40px);line-height:1.18;margin:24px 0 12px;font-weight:800;
letter-spacing:-.02em;background:linear-gradient(105deg,#fff 8%,#d9e8ff 42%,#34d399 80%,#22d3ee);
-webkit-background-clip:text;background-clip:text;color:transparent}}
.sub{{font-size:13px;color:var(--tx2);max-width:800px;margin:0 0 16px;line-height:1.8}}
.sub b{{color:var(--tx)}}
.lead{{font-size:14px;color:var(--tx2);border-left:3px solid #22d3ee;padding-left:14px;margin:16px 0 22px}}
.ph{{font-size:12.5px;color:var(--tx3);background:rgba(251,191,36,.06);
border:1px dashed rgba(251,191,36,.35);border-radius:8px;padding:12px 14px;margin:16px 0 22px}}
.ph code{{background:rgba(255,255,255,.08);padding:1px 5px;border-radius:3px;font-family:var(--mono);font-size:11px}}
.bar{{position:sticky;top:0;z-index:5;backdrop-filter:blur(10px);
background:rgba(5,7,13,.88);border-bottom:1px solid var(--line);padding:11px 0;margin:0 -22px 24px}}
.barin{{max-width:1080px;margin:0 auto;padding:0 22px;display:flex;gap:8px;flex-wrap:wrap;align-items:center}}
.chip{{display:inline-flex;align-items:center;gap:6px;border:1px solid var(--line2);
background:transparent;color:var(--tx2);font-size:12px;padding:4px 10px;border-radius:20px;
cursor:pointer;font-family:inherit;transition:all .15s}}
.chip i{{width:6px;height:6px;border-radius:50%;display:block}}
.chip em{{font-style:normal;color:var(--tx3);font-family:var(--mono);font-size:10.5px}}
.chip:hover{{border-color:var(--tx3);color:var(--tx)}}
.chip.on{{background:rgba(255,255,255,.1);border-color:var(--tx3);color:#fff}}
.chip.on em{{color:#22d3ee}}
#q{{margin-left:auto;background:rgba(255,255,255,.05);border:1px solid var(--line2);
color:var(--tx);font-size:12.5px;padding:6px 12px;border-radius:20px;min-width:190px;
font-family:inherit;outline:none}}
#q::placeholder{{color:var(--tx3)}}
.glance{{border:1px solid var(--line);border-radius:12px;padding:20px 22px 8px;margin-bottom:34px;
background:linear-gradient(160deg,rgba(34,211,238,.06),rgba(255,255,255,.012))}}
.glance h2{{font-size:16px;margin:0 0 4px;font-weight:800}}
.glance .gp{{font-size:12px;color:var(--tx3);margin:0 0 12px}}
.glance ol{{list-style:none;margin:0;padding:0}}
.glance li{{display:flex;gap:13px;padding:12px 0;border-top:1px dashed rgba(148,178,225,.14)}}
.glance li:first-child{{border-top:none}}
.gn{{flex:none;width:24px;height:24px;border-radius:50%;background:rgba(255,255,255,.08);
color:var(--c,#22d3ee);font-family:var(--mono);font-size:12px;font-weight:700;
display:flex;align-items:center;justify-content:center;margin-top:3px}}
.gt{{font-size:14px;font-weight:600;margin:0 0 3px;line-height:1.55}}
.gm{{font-size:11px;color:var(--tx3);margin:0;font-family:var(--mono)}}
.sec{{margin-bottom:34px}}
.sh{{display:flex;align-items:center;gap:11px;margin-bottom:13px}}
.sh .bar{{width:4px;height:18px;border-radius:2px;position:static;margin:0;padding:0;background:#22d3ee}}
.sh h2{{font-size:17px;margin:0;font-weight:700}}
.sh .cnt{{margin-left:auto;font-family:var(--mono);font-size:11px;color:var(--tx3)}}
.grid{{display:grid;grid-template-columns:1fr 1fr;gap:11px}}
.card{{border:1px solid var(--line);border-radius:9px;padding:15px 16px 12px;background:var(--panel);
border-left:2px solid var(--c,#22d3ee);transition:border-color .18s,background .18s}}
.card:hover{{background:rgba(255,255,255,.055);border-color:var(--line2);border-left-color:var(--c)}}
.ch{{display:flex;align-items:center;justify-content:space-between;margin-bottom:7px}}
.no{{font-family:var(--mono);font-size:10px;color:var(--tx3);letter-spacing:.1em}}
.sc{{font-family:var(--mono);font-size:11px;color:var(--c,#22d3ee);font-weight:700}}
.card h3{{font-size:14px;margin:0 0 6px;font-weight:650;line-height:1.55}}
.exc{{font-size:12.3px;color:var(--tx2);margin:0 0 9px;line-height:1.72}}
.tags{{display:flex;flex-wrap:wrap;gap:5px;margin-bottom:9px}}
.tags i{{font-style:normal;font-size:10px;color:var(--tx2);border:1px solid var(--line);
border-radius:3px;padding:1px 5px;font-family:var(--mono)}}
.seen{{font-size:10px;color:#fbbf24;border:1px solid rgba(251,191,36,.4);
background:rgba(251,191,36,.1);border-radius:3px;padding:1px 5px}}
.warn{{font-size:10px;color:#fb7185;border:1px solid rgba(251,113,133,.45);
background:rgba(251,113,133,.1);border-radius:3px;padding:1px 5px}}
.meta{{display:flex;flex-wrap:wrap;gap:4px 12px;font-family:var(--mono);font-size:10px;
color:var(--tx3);padding-top:8px;border-top:1px solid rgba(148,178,225,.1)}}
.meta a{{color:#22d3ee;text-decoration:none;margin-left:auto}}
.meta a:hover{{text-decoration:underline}}
.tblwrap{{overflow-x:auto;border:1px solid var(--line);border-radius:10px}}
table{{border-collapse:collapse;width:100%;min-width:640px;font-size:12.3px}}
thead th{{text-align:left;padding:9px 11px;font-family:var(--mono);font-size:10px;
letter-spacing:.08em;text-transform:uppercase;color:var(--tx3);background:rgba(255,255,255,.03);
border-bottom:1px solid var(--line2);white-space:nowrap}}
tbody td{{padding:9px 11px;border-bottom:1px solid rgba(148,178,225,.08);color:var(--tx2)}}
tbody tr:last-child td{{border-bottom:none}}
tbody tr:hover td{{background:rgba(255,255,255,.025)}}
td.d{{font-family:var(--mono);white-space:nowrap;color:var(--tx3)}}
td.s{{font-size:11px;white-space:nowrap}}
td.n{{font-family:var(--mono);text-align:right;white-space:nowrap}}
tbody a{{color:#22d3ee;text-decoration:none}}
.track ul{{margin:6px 0 14px;padding-left:18px}}
.track li{{font-size:12.5px;color:var(--tx2);margin-bottom:4px;line-height:1.65}}
.track .s{{color:var(--tx3);font-size:11px;font-family:var(--mono);margin-left:6px}}
.trend{{border:1px solid rgba(34,211,238,.22);border-radius:12px;padding:26px 26px 22px;margin-top:8px;
background:radial-gradient(560px 300px at 8% 0%,rgba(34,211,238,.09),transparent 68%),
radial-gradient(520px 300px at 92% 100%,rgba(167,139,250,.09),transparent 68%),
linear-gradient(180deg,rgba(255,255,255,.035),rgba(255,255,255,.008))}}
.trend .lbl{{font-family:var(--mono);font-size:10px;letter-spacing:.2em;text-transform:uppercase;color:#22d3ee;margin-bottom:10px;font-weight:600}}
.trend h2{{font-size:18px;margin:0 0 14px;font-weight:700}}
.trend p{{font-size:13.4px;line-height:1.95;margin:0 0 12px;color:#c3cddd}}
.trend p:last-child{{margin-bottom:0}}
.empty{{font-size:12.5px;color:var(--tx3)}}
footer{{margin-top:32px;padding-top:18px;border-top:1px solid var(--line);
font-size:11.2px;color:var(--tx3);line-height:1.85}}
footer code{{background:rgba(255,255,255,.07);padding:1px 5px;border-radius:3px;
font-family:var(--mono);font-size:10.5px}}
.hide{{display:none !important}}
@media(max-width:820px){{.grid{{grid-template-columns:1fr}}#q{{margin-left:0;width:100%}}}}
</style>
</head>
<body>
<div class="wrap">

  <div class="top"><span class="dot"></span><span>算力简报</span><span>/</span>
    <span>{day}</span><span>/</span><span class="hi">生成 {now}</span><span>/</span>
    <span>{total} 条</span></div>

  <h1>算力简报 · {day}</h1>
  <p class="sub">数据来自 <b>{total} 条</b>已分片的关键信息点，覆盖 <b>{ncats} 个分类</b>；
    分片源于 <b>{src}</b> 的当日采集结果。每条均附来源与原文链接，<b>需核时的条目已单独标记</b>。</p>
  {lead_html}

  <div class="glance">
    <h2>一屏速览 · 今日 {ng} 条</h2>
    <p class="gp">按分数排序，单一分类最多 2 条，保证跨领域。</p>
    <ol>{glance_html}</ol>
  </div>

  <div class="bar"><div class="barin">
    <button class="chip on" data-cat="all">全部<em>{total}</em></button>
    {chips}
    <input id="q" type="search" placeholder="搜索标题 / 来源 / 关键词">
  </div></div>

  {secs}

  <section class="sec">
    <div class="sh"><span class="bar" style="background:#fbbf24"></span>
      <h2>价格与供需轨迹</h2><span class="cnt">{np} 条</span></div>
    {price_html}
  </section>

  <section class="sec track">
    <div class="sh"><span class="bar" style="background:#fb7185"></span>
      <h2>待跟踪</h2></div>
    {track_html}
  </section>

  <section class="trend">
    <div class="lbl">Editorial</div>
    <h2>今日趋势</h2>
    {trend_html}
  </section>

  <footer>
    <p><b>口径说明</b>　分类由条目级判定（源级分类仅作默认）；<code>score</code> 为可解释相对分
    （源权重 + 多源 + 价格词 + 多实体 + 时效），只做排序，不是绝对分档。
    「连续 N 天」来自跨日抑制记录，「N 源」表示同一事件被多家报道。</p>
    <p><b>不臆测</b>　分片里 <code>so_what</code> 为空时，本页不生成判断句；速览导语与趋势段落
    需通过 <code>--editorial</code> 注入。数据缺口与未获取项已在卡片上标注，不隐藏。</p>
    <p>生成：<code>render.py --date {day}</code>　｜　分片：<code>{src}</code></p>
  </footer>
</div>
<script>
(function(){{
  var cur='all', q='';
  var chips=[].slice.call(document.querySelectorAll('.chip'));
  var cards=[].slice.call(document.querySelectorAll('.card'));
  var secs=[].slice.call(document.querySelectorAll('section.sec[data-cat]'));
  function apply(){{
    cards.forEach(function(c){{
      var okc=(cur==='all'||c.dataset.cat===cur);
      var okt=(!q||(c.dataset.text||'').toLowerCase().indexOf(q)>-1);
      c.classList.toggle('hide',!(okc&&okt));
    }});
    secs.forEach(function(s){{
      var vis=(cur==='all'||s.dataset.cat===cur);
      s.classList.toggle('hide',!vis);
    }});
    chips.forEach(function(b){{b.classList.toggle('on',b.dataset.cat===cur);}});
  }}
  chips.forEach(function(b){{b.addEventListener('click',function(){{cur=b.dataset.cat;apply();}});}});
  document.getElementById('q').addEventListener('input',function(ev){{
    q=ev.target.value.trim().toLowerCase();apply();
  }});
}})();
</script>
</body>
</html>""".format(
        day=e(day), now=datetime.now(CST).strftime("%H:%M"), total=total,
        ncats=len(by_cat), src=e(os.path.basename(src_path)), lead_html=lead_html,
        ng=len(glance), glance_html=glance_html, chips=chips,
        secs="".join(secs), np=len(price), price_html=price_html,
        track_html=track, trend_html=trend_html)


def main():
    ap = argparse.ArgumentParser(description="算力简报 · 日报渲染")
    ap.add_argument("--date", default=datetime.now(CST).strftime("%Y-%m-%d"))
    ap.add_argument("--editorial", default="", help="编辑判断 JSON：{lead, trend[]}")
    ap.add_argument("--out", default="")
    args = ap.parse_args()

    recs, src = load_shard(args.date)
    if not recs:
        sys.exit("分片为空：%s" % src)
    ed = {}
    if args.editorial:
        ed = json.load(open(args.editorial, encoding="utf-8"))

    html_doc = build_html(args.date, recs, ed, src)
    out = args.out or os.path.join(ROOT, "data", "digests", "daily-%s.html" % args.date)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write(html_doc)

    by_cat = Counter(r["cat"] for r in recs)
    print("日报已生成: %s (%.1f KB)" % (out, os.path.getsize(out) / 1024.0))
    print("条目 %d ｜ 分类 %s ｜ 速览 5 条 ｜ 价格信号 %d"
          % (len(recs), " ".join("%s=%d" % (k, v) for k, v in by_cat.most_common()),
             len([r for r in recs if is_price(r)])))
    print("编辑判断: %s" % ("已注入" if ed else "未注入（页面显示占位）"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
