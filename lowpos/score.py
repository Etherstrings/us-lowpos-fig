"""综合评分。每一项都记下「得了几分、为什么」，报告里的入选理由就从这里来。

美股：照搬 skills/research-low-position-us-stocks/scripts/score-low-quality.ps1 的四块（流动性 / 质量 / 买方 / 估值），
免费数据算不出的两项（扣 SBC 后的现金流、股本变化）不计分，按实际可得满分折成百分制。
"""


def _add(items, block, pts, cond, text):
    if cond:
        items.append((block, pts, text))


def us_score(r):
    it = []
    amt, sh, vr = r["amt20"] / 1e6, (r.get("avg_sh20") or 0) / 1e6, r.get("vol_ratio") or 0
    ev = bool(r.get("pos_event") or r.get("abs_event"))
    # 流动性 45
    _add(it, "流动性", 10, vr >= 0.65 and sh >= 10 and amt >= 200, f"日均成交 {sh:.0f}M 股、{amt:.0f}M 美元")
    _add(it, "流动性", 15, amt >= 500, f"20日日均成交额 {amt:.0f}M 美元（≥500M）")
    _add(it, "流动性", 5, amt >= 1000, "成交额 ≥ 1B")
    _add(it, "流动性", 5, amt >= 2500, "成交额 ≥ 2.5B")
    _add(it, "流动性", 5, vr >= 0.9, f"近20日成交量是60日均量的 {vr:.2f} 倍")
    _add(it, "流动性", 5, ev, "近20日有放量事件")
    # 质量 31（可得 24）
    g, fm, nc = r.get("rev_yoy"), r.get("fcf_margin"), r.get("netcash")
    _add(it, "质量", 5, g is not None and g >= 10, f"营收同比 {g:+.0f}%" if g is not None else "")
    _add(it, "质量", 3, g is not None and g >= 20, "营收同比 ≥ 20%")
    _add(it, "质量", 5, fm is not None and fm >= 12, f"自由现金流率 {fm:.0f}%" if fm is not None else "")
    _add(it, "质量", 3, fm is not None and fm >= 20, "自由现金流率 ≥ 20%")
    _add(it, "质量", 5, bool(r.get("fcf_stable")), "最近4个季度自由现金流都为正")
    _add(it, "质量", 3, nc is not None and nc >= 0, f"净现金 {nc/1e9:.1f}B" if nc is not None else "")
    # 买方 34（可得 29）
    ud, cmf, r20 = r.get("updown20"), r.get("cmf20"), r.get("r20")
    _add(it, "买方", 4, ud is not None and ud >= 1.2, f"近20日上涨日成交量是下跌日的 {ud:.1f} 倍" if ud else "")
    _add(it, "买方", 4, cmf is not None and cmf >= 0.05, f"资金流 CMF {cmf:+.2f}" if cmf is not None else "")
    _add(it, "买方", 3, r.get("acc_days", 0) >= r.get("dist_days", 0), f"吸筹日 {r.get('acc_days')} ≥ 派发日 {r.get('dist_days')}")
    _add(it, "买方", 5, bool(r.get("pos_event")), f"{r.get('pos_event')} 放量上涨收在高位")
    _add(it, "买方", 5, bool(r.get("abs_event")), f"{r.get('abs_event')} 放量下跌但收回（有人接）")
    _add(it, "买方", 4, r20 is not None and -0.05 <= r20 <= 0.15, f"20日涨幅 {r20*100:+.0f}%，没追高也没在加速下跌" if r20 is not None else "")
    # 估值 10
    ps, fy = r.get("ps"), r.get("fcf_yield")
    _add(it, "估值", 5, ps is not None and ps <= 5, f"市销率 {ps:.1f}" if ps is not None else "")
    _add(it, "估值", 5, fy is not None and fy >= 4, f"自由现金流收益率 {fy:.1f}%" if fy is not None else "")
    liq = f"20日日均成交 {amt/1000:.1f}B 美元" if amt >= 1000 else f"20日日均成交 {amt:.0f}M 美元"
    return _finish(r, it, {"流动性": 45, "质量": 24, "买方": 25, "估值": 10},
                   order=["质量", "估值", "买方", "流动性"], collapse={"流动性": liq})


def _finish(r, items, caps, order=None, collapse=None):
    total_cap = sum(caps.values())
    parts = {k: sum(p for b, p, _ in items if b == k) for k in caps}
    r["score"] = round(sum(parts.values()) / total_cap * 100)
    r["score_parts"] = {k: f"{parts[k]}/{caps[k]}" for k in caps}
    # 入选理由：按块的优先顺序、块内按分值从高到低；collapse 里的块只写一行合计
    order, collapse = order or list(caps), collapse or {}
    why = []
    for blk in order:
        if blk in collapse:
            if parts[blk]: why.append(f"{collapse[blk]}（{blk}+{parts[blk]}）")
            continue
        why += [f"{t}（{blk}+{p}）" for b, p, t in sorted(items, key=lambda x: -x[1]) if b == blk and t]
    r["why"] = why
    return r
