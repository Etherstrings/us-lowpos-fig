"""技术指标（纯 Python）：MACD、KDJ、均线、位置、追高、买方确认。口径与 review/scan_layers.py 一致。"""


def ema(xs, span):
    a, out, m = 2 / (span + 1), [], None
    for x in xs:
        m = x if m is None else a * x + (1 - a) * m
        out.append(m)
    return out


def sma_last(xs, n):
    return sum(xs[-n:]) / n if len(xs) >= n else None


def macd(c):
    dif = [a - b for a, b in zip(ema(c, 12), ema(c, 26))]
    dea = ema(dif, 9)
    return dif, dea, [a - b for a, b in zip(dif, dea)]


def kdj(c, h, l, n=9):
    K, D, J, k, d = [], [], [], 50.0, 50.0
    for i in range(len(c)):
        lo, hi = min(l[max(0, i - n + 1):i + 1]), max(h[max(0, i - n + 1):i + 1])
        rsv = (c[i] - lo) / (hi - lo) * 100 if hi > lo else 50.0
        k = k * 2 / 3 + rsv / 3
        d = d * 2 / 3 + k / 3
        K.append(k); D.append(d); J.append(3 * k - 2 * d)
    return K, D, J


def analyze(bars):
    """输入日 K（旧→新），输出位置、追高、流动性、买方确认、技术状态。"""
    if len(bars) < 40:
        return None
    c = [b["close"] for b in bars]; h = [b["high"] for b in bars]; l = [b["low"] for b in bars]
    v = [b["volume"] for b in bars]; amt = [b["amount"] for b in bars]
    n, px = len(c), c[-1]
    w = min(252, n)
    hi52, lo52 = max(h[-w:]), min(l[-w:])
    hi60 = max(h[-60:])
    r = dict(asof=bars[-1]["date"], px=px, hist_days=w, hi52=hi52, lo52=lo52,
             dd52=px / hi52 - 1, above_low=px / lo52 - 1, dd60=px / hi60 - 1,
             r1=px / c[-2] - 1, r5=px / c[-6] - 1 if n > 6 else None, r20=px / c[-21] - 1 if n > 21 else None)
    # 20 日 VWAP（典型价 × 量）
    tp = [(a + b + d) / 3 for a, b, d in zip(h[-20:], l[-20:], c[-20:])]
    vs = sum(v[-20:])
    r["vwap20"] = sum(t * x for t, x in zip(tp, v[-20:])) / vs if vs else sum(c[-20:]) / 20
    r["pv20"] = px / r["vwap20"] - 1
    r["amt20"] = sum(amt[-20:]) / 20                      # 20 日日均成交额（报价币种）
    a60 = sum(v[-60:]) / min(60, n)
    r["vol_ratio"] = (sum(v[-20:]) / 20) / a60 if a60 else None
    # 买方确认（最近一日）
    base = sum(v[-21:-1]) / 20 if n > 21 else None
    rvol = v[-1] / base if base else None
    rng = h[-1] - l[-1]
    cpos = (px - l[-1]) / rng if rng > 0 else 0.5
    if rvol is None: b = "无量数据"
    elif rvol >= 1.3 and r["r1"] > 0 and cpos >= 0.65: b = "放量上涨收高"
    elif rvol >= 1.5 and r["r1"] < 0 and cpos >= 0.80: b = "放量下跌拉回"
    elif rvol >= 1.3 and r["r1"] < 0 and cpos <= 0.35: b = "放量下跌收低"
    elif rvol < 0.8: b = "缩量"
    else: b = "无确认"
    r.update(rvol=rvol, cpos=cpos, b_state=b, b_confirm=b in ("放量上涨收高", "放量下跌拉回") and px > r["vwap20"])
    # 近 20 日买卖力量（口径同 score-low-quality.ps1）：涨跌量比、CMF、吸筹/派发日、放量事件
    r["avg_sh20"] = sum(v[-20:]) / 20
    up_v = dn_v = mf = 0.0
    acc = dist = 0
    pos_ev = abs_ev = None
    for i in range(max(1, n - 20), n):
        ret = c[i] / c[i - 1] - 1
        avg = sum(v[max(0, i - 20):i]) / len(v[max(0, i - 20):i])
        rv = v[i] / avg if avg else 0
        rg = h[i] - l[i]
        cp = (c[i] - l[i]) / rg if rg > 0 else 0.5
        if ret > 0: up_v += v[i]
        elif ret < 0: dn_v += v[i]
        if rg > 0: mf += ((c[i] - l[i]) - (h[i] - c[i])) / rg * v[i]
        if ret > 0 and rv > 1: acc += 1
        if ret < 0 and rv > 1: dist += 1
        if rv >= 1.3 and ret >= 0.03 and cp >= 0.65: pos_ev = bars[i]["date"]
        if rv >= 1.5 and -0.08 <= ret < 0 and cp >= 0.80: abs_ev = bars[i]["date"]
    r.update(updown20=up_v / dn_v if dn_v else None, cmf20=mf / sum(v[-20:]) if sum(v[-20:]) else None,
             acc_days=acc, dist_days=dist, pos_event=pos_ev, abs_event=abs_ev)
    # MACD / KDJ
    dif, dea, hist = macd(c)
    K, D, J = kdj(c, h, l)
    cross = dif[-1] > dea[-1] and dif[-2] <= dea[-2]
    gc_below0 = any(dif[-i] > dea[-i] and dif[-i - 1] <= dea[-i - 1] and dif[-i] < 0 for i in range(1, 6))
    k_up = any(K[-i] > D[-i] and K[-i - 1] <= D[-i - 1] for i in (1, 2))
    hc = hist[-1] - hist[-2]
    r.update(macd="多" if dif[-1] > dea[-1] else "空", macd_cross=cross, gc_below0=gc_below0, K=K[-1], D=D[-1], J=J[-1])
    ma = {m: sma_last(c, m) for m in (5, 20, 60, 200)}
    r["ma"] = "".join("-" if ma[m] is None else ("↑" if px > ma[m] else "↓") for m in (5, 20, 60, 200))
    # X 追高否决
    why = []
    if r["r5"] is not None and r["r5"] > 0.10: why.append("5日涨超10%")
    if r["r20"] is not None and r["r20"] > 0.20: why.append("20日涨超20%")
    if r["pv20"] > 0.08: why.append("高于20日VWAP超8%")
    r["x_veto"], r["x_why"] = bool(why), why
    # T 技术状态
    if (K[-1] > 80 and D[-1] > 80) or r["pv20"] > 0.08: t = "过热"
    elif (cross or (hist[-1] > 0 and hc > 0)) and K[-1] > D[-1] and px > r["vwap20"] and (rvol or 0) >= 1 and not why: t = "技术确认"
    elif (hist[-1] < 0 and hc > 0) or (k_up and K[-1] < 50): t = "修复观察"
    elif (K[-1] < 20 or D[-1] < 20 or J[-1] < 0) and px < r["vwap20"]: t = "超卖"
    else: t = "中性"
    r["t_state"] = t
    return r


def earnings_pattern(bars, r, past_dates, next_date):
    """C 财报层（口径同 review/scan_layers.py）：找最近一次财报的反应日，判断黄金坑 / 主升浪 / 跌破财报日低点。"""
    from datetime import date as _d
    asof = bars[-1]["date"]
    past = [x for x in past_dates if x <= asof]
    r.update(last_earnings=past[-1] if past else None, next_earnings=next_date, pattern="", sessions_since_e=None)
    r["earn_block"] = bool(next_date and 0 <= (_d.fromisoformat(next_date) - _d.fromisoformat(asof)).days <= 3)
    if not past:
        return r
    dates = [b["date"] for b in bars]
    pos = next((i for i, d in enumerate(dates) if d >= past[-1]), None)
    n = len(bars)
    if pos is None or pos < 22:
        return r
    c = [b["close"] for b in bars]; v = [b["volume"] for b in bars]
    rel = lambda p: v[p] / (sum(v[p - 21:p]) / 21)
    ep = max([p for p in (pos, pos + 1) if p < n], key=rel)          # 盘后发财报时反应在次日：取相对量大的那天
    pre_c = c[ep - 1]; b = bars[ep]
    e_ret, e_gap, e_rvol = b["close"] / pre_c - 1, b["open"] / pre_c - 1, rel(ep)
    e_cpos = (b["close"] - b["low"]) / (b["high"] - b["low"]) if b["high"] > b["low"] else 0.5
    since = n - 1 - ep
    post = bars[ep:]
    post_low, post_high = min(x["low"] for x in post), max(x["high"] for x in post)
    lo_i = min(range(len(post)), key=lambda i: post[i]["low"])

    def avwap(seg):
        vol = sum(x["volume"] for x in seg)
        return sum((x["high"] + x["low"] + x["close"]) / 3 * x["volume"] for x in seg) / vol if vol else None
    av_low, av_e = avwap(post[lo_i:]), avwap(post)
    below_e_low = any(x["close"] < b["low"] for x in post[1:])
    px = r["px"]
    decline = min(px / pre_c - 1, px / post_high - 1)
    r.update(sessions_since_e=since, e_ret=e_ret, e_rvol=e_rvol, e_cpos=e_cpos, e_reaction=b["date"])
    if 1 <= since <= 15 and -0.25 <= decline <= -0.05 and (px >= post_low * 1.03 or px >= (b["high"] + b["low"]) / 2) \
            and (av_low is None or px <= av_low * 1.08):
        r["pattern"] = "黄金坑"
    elif 1 <= since <= 20 and (e_ret >= 0.03 or e_gap >= 0.03) and e_rvol >= 1.5 and e_cpos >= 0.70 and not below_e_low \
            and (av_e is None or px > av_e) and px > r["vwap20"] and px >= post_high * 0.97:
        r["pattern"] = "主升浪（但已追高）" if (r["pv20"] > 0.10 or (r["r5"] or 0) > 0.12) else "主升浪"
    elif 1 <= since <= 20 and below_e_low:
        r["pattern"] = "跌破财报日低点"
    elif since == 0:
        r["pattern"] = f"今天是财报反应日（{e_ret*100:+.1f}%）"
    return r
