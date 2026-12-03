"""输出：单文件 HTML 报告（可直接发给别人看）+ CSV + JSON。"""
import csv
import html
import json
import os
from datetime import datetime

DISCLAIMER = ("本报告是把公开筛选规则跑在免费公开数据上的「规则筛选结果」，不是投资建议，不荐股，不保证数据准确。"
              "财务数据来自数据商、是近似值，入选只说明「值得去读财报」。买卖请自己判断、自己负责。")

TITLE = "美股「类 FIG」低位探寻（低位 × 不追高 × 质量 × 财报形态）"
SOURCE = "Nasdaq（股票池、财报、财报日期）+ 东方财富或 Polygon（日K）"
METHOD = [
    "思路：寻找类似 FIG 的公司——市场先形成强烈悲观、股价跌到足够低，但收入和现金流没坏；新的财报或产品数据开始改写预期，边际买家进场，价格还没远离成本区",
    "P 位置：距52周高 −15%~−65% 且距52周低 ≤ +80%；或距60日高 ≤ −25%（60日回撤型，会单独注明）",
    "X 追高否决：5日涨 > 10%、20日涨 > 20%、高于20日VWAP > 8%，任一即否决",
    "Q 底线：最近财年营收没萎缩，且最近四个季度自由现金流（经营现金流 − 资本开支）> 0",
    "C 财报形态：黄金坑 = 财报后 1–15 日回落 5–25%、离低点 ≥3%、不高于锚定VWAP 8%；主升浪 = 财报日 ≥+3% 且放量 1.5 倍、收在上30%、没跌破财报日低点、贴近财报后高点",
    "综合分（百分制）：沿用「低位高质量」评分脚本——流动性45 + 质量24 + 买方25 + 估值10（原满分120，SBC、股本变化两项免费数据算不了，不计），按综合分从高到低",
    "FIG 标签：深回撤、接近低点、营收增长、现金流率、4季现金流为正、净现金、估值不贵、财报催化、买方出手、站上20日VWAP，命中越多越像 FIG",
    "状态只有「观察·形态出现」和「质量池·等形态」，永远不给「可买」。基础版没算：SBC 与稀释、期权、盘中实时成交",
]


def _f(v, d=1, pct=False, big=False):
    if v is None:
        return "—"
    if big:
        a = abs(v)
        return f"{v/1e12:.2f}万亿" if a >= 1e12 else f"{v/1e8:.1f}亿" if a >= 1e8 else f"{v/1e4:.0f}万"
    return f"{v*100:+.{d}f}%" if pct else f"{v:.{d}f}"


COLS = [("代码", lambda r: r["code"]), ("名称", lambda r: r["name"]), ("状态", lambda r: r["status"]),
        ("综合分", lambda r: r.get("score", "—")), ("分项", lambda r: " ".join(f"{k}{v}" for k, v in (r.get("score_parts") or {}).items())),
        ("FIG标签", lambda r: f"{len(r.get('fig_tags', []))}/10 " + "·".join(r.get("fig_tags", []))),
        ("财报形态", lambda r: r.get("pattern") or "—"),
        ("现价", lambda r: _f(r.get("px"), 2)), ("市值", lambda r: _f(r["mcap"] / 1e9, 1) + "B"),
        ("距52周高", lambda r: _f(r["dd52"], 0, pct=True)), ("距52周低", lambda r: _f(r["above_low"], 0, pct=True)),
        ("5日", lambda r: _f(r.get("r5"), 1, pct=True)), ("20日", lambda r: _f(r.get("r20"), 1, pct=True)),
        ("营收同比%", lambda r: _f(r.get("rev_yoy"), 0)), ("FCF率%", lambda r: _f(r.get("fcf_margin"), 0)),
        ("FCF收益率%", lambda r: _f(r.get("fcf_yield"))), ("市销率", lambda r: _f(r.get("ps"))),
        ("流动性", lambda r: r["l_tier"]), ("20日均成交", lambda r: _f(r["amt20"] / 1e6, 0) + "M"),
        ("技术", lambda r: r["t_state"]), ("下次财报", lambda r: r.get("next_earnings") or "—"), ("行业", lambda r: r.get("industry", "")[:30])]


def write(rows, funnel, outdir, ai_notes=None, sponsor_url="", project_url=""):
    kind = "us"
    os.makedirs(outdir, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    base = os.path.join(outdir, f"fig_{stamp}")
    cols = COLS
    with open(base + ".csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow([c for c, _ in cols] + ["为什么入选", "要复核什么"])
        for r in rows:
            w.writerow([fn(r) for _, fn in cols] + ["；".join(r["why"]), "；".join(r["check"])])
    keep = lambda r: {k: v for k, v in r.items() if isinstance(v, (str, int, float, bool, list, dict, type(None)))}
    with open(base + ".json", "w", encoding="utf-8") as f:
        json.dump(dict(kind=kind, generated=stamp, disclaimer=DISCLAIMER, funnel=funnel, rows=[keep(r) for r in rows]),
                  f, ensure_ascii=False, indent=1, default=str)
    _html(base + ".html", rows, funnel, cols, ai_notes or {}, sponsor_url, project_url)
    return base


def _html(path, rows, funnel, cols, ai, sponsor_url, project_url):
    e = html.escape
    asof = max((r.get("asof") or "" for r in rows), default="")
    fun = "".join(f"<li><b>{v}</b> {e(k)}</li>" for k, v in funnel.items())
    head = "".join(f"<th>{e(c)}</th>" for c, _ in cols)
    body = []
    for r in rows:
        cls = "miss" if r["status"].startswith("未过") else "hit"
        tds = "".join(f"<td>{e(str(fn(r)))}</td>" for _, fn in cols)
        why = "".join(f"<span class=chip>{e(x)}</span>" for x in r["why"])
        chk = "".join(f"<li>{e(x)}</li>" for x in r["check"])
        note = ai.get(r["code"])
        ai_html = f"<div class=ai><b>AI 复核提示</b>（模型生成，可能出错）：{e(note)}</div>" if note else ""
        body.append(f"<tr class={cls}>{tds}</tr><tr class=detail><td colspan={len(cols)}>"
                    f"<div><b>为什么入选</b> {why}</div><div><b>要复核什么</b><ul>{chk}</ul></div>{ai_html}</td></tr>")
    foot = []
    if project_url: foot.append(f'<a href="{e(project_url)}">项目主页 / 使用说明</a>')
    if sponsor_url: foot.append(f'<a href="{e(sponsor_url)}">觉得有用？请作者喝杯奶茶 🧋</a>')
    doc = f"""<!doctype html><html lang=zh><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>{e(TITLE)}</title>
<style>
body{{font:14px/1.55 -apple-system,"PingFang SC","Microsoft YaHei",sans-serif;margin:0;background:#f6f7f9;color:#1d2433}}
main{{max-width:1500px;margin:auto;padding:20px}} h1{{font-size:22px;margin:0 0 6px}}
.warn{{background:#fff4e5;border:1px solid #f5c27a;border-radius:8px;padding:10px 14px;margin:12px 0}}
.meta{{color:#5b6475;font-size:13px}} .funnel{{display:flex;flex-wrap:wrap;gap:6px 18px;padding:0;list-style:none}}
.funnel li{{background:#fff;border:1px solid #e1e4ea;border-radius:6px;padding:4px 10px}}
.wrap{{overflow-x:auto;background:#fff;border:1px solid #e1e4ea;border-radius:8px}}
table{{border-collapse:collapse;width:100%;white-space:nowrap}} th,td{{padding:6px 9px;border-bottom:1px solid #eef0f4;text-align:left}}
th{{background:#f0f2f6;position:sticky;top:0;font-weight:600}} tr.hit td:nth-child(3){{color:#0a7d32;font-weight:600}}
tr.miss td{{color:#8a91a0}} tr.detail td{{white-space:normal;background:#fbfcfd;font-size:13px;padding:4px 12px 10px}}
.chip{{display:inline-block;background:#e9f3ff;border-radius:10px;padding:1px 8px;margin:2px 4px 2px 0}}
ul{{margin:2px 0 0 18px;padding:0}} .ai{{margin-top:4px;color:#4a3aa0}} footer{{margin:18px 0;color:#5b6475}} footer a{{margin-right:16px}}
</style><main>
<h1>{e(TITLE)}</h1>
<div class=meta>行情日期 {e(asof)} · 生成于 {datetime.now():%Y-%m-%d %H:%M} · 数据源：{e(SOURCE)} · 共 {len(rows)} 行</div>
<div class=warn>⚠️ {e(DISCLAIMER)}</div>
<details open><summary><b>口径</b></summary><ul>{''.join(f"<li>{e(x)}</li>" for x in METHOD)}</ul></details>
<h3>筛选漏斗</h3><ul class=funnel>{fun}</ul>
<div class=wrap><table><thead><tr>{head}</tr></thead><tbody>{''.join(body) or '<tr><td>今天没有股票同时满足全部门槛。没有结果也是结果。</td></tr>'}</tbody></table></div>
<footer>{' '.join(foot)}<p>口径、门槛和公式见 rules.json 与 README。一切以公司公告和财报原文为准。</p></footer>
</main></html>"""
    with open(path, "w", encoding="utf-8") as f:
        f.write(doc)
