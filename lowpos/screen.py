"""美股「类 FIG」低位探寻。

口径来自 skills/research-low-position-us-stocks（FIG 因果链、硬门槛公式）和后来的迭代：
review/scan_layers.py（L 流动性 / P 位置 / X 追高否决 / B 买方 / T 技术 / Q 质量 / C 财报形态）、
scripts/score-low-quality.ps1（综合分）。

流程：P 低位 ∧ ¬X 不追高 ∧ Q 底线（营收不萎缩、TTM 自由现金流 > 0）过门槛 → 补 C 财报形态 → 打综合分 → 数 FIG 标签。
最高只给「观察」，永远不给「可买」。
"""
import os
import sys
from concurrent.futures import ThreadPoolExecutor

from . import sources as S
from .indicators import analyze, earnings_pattern
from .score import us_score

WORKERS = int(os.environ.get("SCOUT_WORKERS", "8"))


def _pmap(fn, items, label):
    out, done = [], 0
    with ThreadPoolExecutor(WORKERS) as ex:
        for r in ex.map(fn, items):
            done += 1
            if done % 20 == 0 or done == len(items):
                print(f"\r{label} {done}/{len(items)}", end="", file=sys.stderr)
            out.append(r)
    if items:
        print(file=sys.stderr)
    return out


def _safe(fn):
    def w(x):
        try:
            return fn(x)
        except Exception as e:
            print(f"\n  跳过 {x.get('code')}: {e}", file=sys.stderr)
            return None
    return w


def _ttm(tab, key, n=4):
    xs = (tab.get(key) or [])[:n]
    return sum(xs) if len(xs) == n and all(x is not None for x in xs) else None


def quality(r):
    f = S.us_financials(r["code"])
    a, q = f["annual"], f["quarterly"]
    rev = a["incomeStatementTable"].get("Total Revenue") or []
    r["rev_yoy"] = (rev[0] / rev[1] - 1) * 100 if len(rev) > 1 and rev[0] and rev[1] else None
    qc, qb, qi = q["cashFlowTable"], q["balanceSheetTable"], q["incomeStatementTable"]
    ocf, capex = _ttm(qc, "Net Cash Flow-Operating"), _ttm(qc, "Capital Expenditures")
    r["fcf"] = None if ocf is None else ocf + (capex or 0)          # Nasdaq 里资本开支是负数
    ocfs, caps = (qc.get("Net Cash Flow-Operating") or [])[:4], (qc.get("Capital Expenditures") or [None] * 4)[:4]
    r["fcf_stable"] = len(ocfs) == 4 and all(o is not None and o + (c or 0) > 0 for o, c in zip(ocfs, caps))
    rev_ttm = _ttm(qi, "Total Revenue")
    r["fcf_margin"] = r["fcf"] / rev_ttm * 100 if r["fcf"] is not None and rev_ttm else None
    r["ps"] = r["mcap"] / rev_ttm if rev_ttm else None
    r["ni"] = _ttm(qi, "Net Income")
    g = lambda k: ((qb.get(k) or [None])[0]) or 0
    r["netcash"] = g("Cash and Cash Equivalents") + g("Short-Term Investments") - g("Short-Term Debt / Current Portion of Long-Term Debt") - g("Long-Term Debt")
    core = r["mcap"] - r["netcash"]
    r["ex_cash_pe"] = core / r["ni"] if r["ni"] and r["ni"] > 0 and core > 0 else None
    r["fcf_yield"] = r["fcf"] / core * 100 if r["fcf"] is not None and core > 0 else None
    r["q_date"] = (q["balanceSheetTable_dates"] or [""])[0]
    return r


def fig_tags(r):
    """FIG 不是一个标签，而是一组同时发生的变化。这里数能用免费数据验证的 10 个。"""
    t = [("深回撤", r["dd52"] <= -0.25), ("接近低点", r["above_low"] <= 0.30),
         ("营收增长≥10%", (r.get("rev_yoy") or -1) >= 10), ("现金流率≥12%", (r.get("fcf_margin") or -1) >= 12),
         ("4季现金流为正", bool(r.get("fcf_stable"))), ("净现金", (r.get("netcash") or -1) >= 0),
         ("估值不贵", (r.get("ps") or 99) <= 5 or (r.get("fcf_yield") or 0) >= 4),
         ("财报催化", r.get("pattern") in ("黄金坑", "主升浪") or ((r.get("sessions_since_e") or 99) <= 20 and (r.get("e_ret") or 0) >= 0.03)),
         ("买方出手", bool(r.get("pos_event") or r.get("abs_event"))), ("站上20日VWAP", r["px"] > r["vwap20"])]
    r["fig_tags"] = [k for k, ok in t if ok]
    return r


def run(rules, tickers=None, polygon_key=None, sort="score"):
    R = rules
    uni = S.us_universe(0 if tickers else R["min_mcap_usd"])
    if tickers:
        want = {t.upper() for t in tickers}
        uni = [u for u in uni if u["code"] in want]
    funnel = {f"美股（市值≥{R['min_mcap_usd']/1e9:.0f}B）": len(uni)}
    uni = [u for u in uni if u["sector"] not in R["exclude_sectors"] or tickers]
    funnel["排除金融、地产（现金流口径不适用）"] = len(uni)

    def tech(u):
        sym = u["code"].replace(".", "_")
        bars = S.polygon_kline(u["code"], polygon_key) if polygon_key else S.em_kline(f"{u['em_market']}.{sym}")
        t = analyze(bars)
        return dict(u, **t, _bars=bars) if t else None
    rows = [r for r in _pmap(_safe(tech), uni, "美股日K") if r]
    funnel["日K取到"] = len(rows)
    tiers = R["liquidity_tiers"]
    for r in rows:
        r["l_tier"] = next((k for k, v in tiers.items() if r["amt20"] >= v), "低")
        r["p52"] = R["p_dd52_min"] <= r["dd52"] <= R["p_dd52_max"] and r["above_low"] <= R["p_above_low_max"]
        r["p_pass"] = r["p52"] or r["dd60"] <= R["p_dd60_alt"]
    liq = [r for r in rows if r["amt20"] >= R["min_avg_dollar_volume"] or tickers]
    funnel[f"L 20日日均成交额≥{R['min_avg_dollar_volume']/1e6:.0f}M美元"] = len(liq)
    funnel["P 低位"] = sum(r["p_pass"] for r in liq)
    funnel["¬X 没在追高"] = sum(r["p_pass"] and not r["x_veto"] for r in liq)
    cand = [r for r in liq if (r["p_pass"] and not r["x_veto"]) or tickers]

    def deep(r):
        quality(r)
        past, nxt = S.us_earnings(r["code"])
        earnings_pattern(r.pop("_bars"), r, past, nxt)
        return r
    qual = [r for r in _pmap(_safe(deep), cand, "美股财报") if r]
    out = []
    for r in qual:
        q_ok = (r["rev_yoy"] is not None and r["rev_yoy"] >= R["min_rev_growth_pct"]) and \
               (not R["require_positive_ttm_fcf"] or (r["fcf"] or 0) > 0)
        r["gates"] = {"P低位": r["p_pass"], "¬X不追高": not r["x_veto"], "Q底线": q_ok}
        if not all(r["gates"].values()) and not tickers:
            continue
        us_score(r)
        fig_tags(r)
        r["why"].insert(0, f"距52周高 {r['dd52']*100:.0f}%，距52周低 +{r['above_low']*100:.0f}%"
                        + ("" if r["p52"] else f"（60日回撤型：距60日高 {r['dd60']*100:.0f}%，离52周低点还远）" if r["above_low"] > R["p_above_low_max"]
                           else "（52周跌幅超过 65%，按60日回撤口径入选）"))
        if r["pattern"]:
            r["why"].insert(1, f"财报形态：{r['pattern']}（{r.get('e_reaction')} 财报反应 {r.get('e_ret', 0)*100:+.1f}%，第 {r['sessions_since_e']} 个交易日）")
        r["check"] = checks(r)
        watch = (r["pattern"] in ("黄金坑", "主升浪") or r["t_state"] in ("修复观察", "技术确认")) and r["pattern"] != "跌破财报日低点"
        r["status"] = ("观察·形态出现" if watch else "质量池·等形态") if all(r["gates"].values()) else \
            "未过：" + "、".join(k for k, v in r["gates"].items() if not v)
        out.append(r)
    for r in rows:
        r.pop("_bars", None)
    funnel[f"Q 底线（营收同比≥{R['min_rev_growth_pct']:g}%、TTM自由现金流>0）"] = sum(all(r["gates"].values()) for r in out)
    funnel["其中出现形态（黄金坑/主升浪/技术修复）"] = sum(r["status"].startswith("观察") for r in out)
    if sort == "fig":
        out.sort(key=lambda r: (r["status"].startswith("未过"), -len(r["fig_tags"]), -r["score"]))
    else:
        out.sort(key=lambda r: (r["status"].startswith("未过"), -r["score"], -len(r["fig_tags"])))
    return out, funnel


def checks(r):
    c = [f"读最新财报（{r['q_date']} 季）和电话会：当初的悲观预期是否被证伪、指引有没有上修（FIG 因果链的第 4、5 环）",
         "基础版没算股权激励（SBC）和股本稀释，自己看现金流量表和股数变化"]
    if r["l_tier"] in ("低", "研究"): c.insert(0, f"⚠️ 流动性 {r['l_tier']} 档（20日日均 {r['amt20']/1e6:.0f}M 美元）")
    if not r["p52"]:
        c.insert(0, "⚠️ 60日回撤型：离52周低点还远，不是深度低位" if r["above_low"] > 0.8 else "⚠️ 52周跌幅超过 65%：先确认是不是业务结构性恶化")
    if r["x_veto"]: c.insert(0, "⚠️ 追高否决：" + "、".join(r["x_why"]))
    if r.get("earn_block"): c.insert(0, f"⚠️ {r['next_earnings']} 发财报，就在 3 天内")
    elif r.get("next_earnings"): c.append(f"下次财报 {r['next_earnings']}")
    if r.get("pattern") == "跌破财报日低点": c.insert(0, "⚠️ 财报后跌破了财报反应日的低点，买方没守住")
    if not r.get("fcf_stable"): c.append("最近4个季度里有季度自由现金流为负，看是季节性还是恶化")
    return c
