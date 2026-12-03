"""免费公开数据源（只用 Python 标准库）。

Nasdaq：美股股票池、年报/季报、财报日期。
东方财富：美股日 K（前复权）。
Polygon（可选，需要 POLYGON_API_KEY）：美股日 K。

所有请求按天缓存在 ~/.cache/lowpos-scout/YYYY-MM-DD/，同一天重跑不重复请求。
"""
import hashlib
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) lowpos-scout/0.1"
CACHE_ROOT = os.environ.get("SCOUT_CACHE", os.path.join(os.path.expanduser("~"), ".cache", "lowpos-scout"))
NO_PROXY = os.environ.get("SCOUT_NO_PROXY") == "1"


def _opener():
    handlers = [urllib.request.ProxyHandler({})] if NO_PROXY else []
    return urllib.request.build_opener(*handlers)


_OPENER = None


def get_json(url, headers=None, cache=True, tries=3):
    """GET 一个 JSON 接口；失败重试，成功结果按天缓存。"""
    global _OPENER
    _OPENER = _OPENER or _opener()
    day = os.path.join(CACHE_ROOT, date.today().isoformat())
    path = os.path.join(day, hashlib.md5(url.encode()).hexdigest() + ".json")
    if cache and os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    h = {"User-Agent": UA, "Accept": "application/json, text/plain, */*"}
    h.update(headers or {})
    err = None
    for k in range(tries):
        try:
            req = urllib.request.Request(url, headers=h)
            with _OPENER.open(req, timeout=30) as r:
                data = json.loads(r.read().decode("utf-8", "replace"))
            if cache:
                os.makedirs(day, exist_ok=True)
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(data, f, ensure_ascii=False)
            return data
        except Exception as e:  # 网络抖动、限流
            err = e
            time.sleep(1.5 * (k + 1))
    safe = re.sub(r"(apiKey|token|key)=[^&]+", r"\1=***", url)   # 报错里不带 key
    raise RuntimeError(f"请求失败 {safe[:110]}: {err}")


def num(v):
    """把 '-'、'$1,234'、None 之类转成 float 或 None。"""
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).replace("$", "").replace(",", "").replace("%", "").strip()
    if s in ("", "-", "--", "N/A", "NA"):
        return None
    neg = s.startswith("(") and s.endswith(")")
    try:
        x = float(s.strip("()"))
        return -x if neg else x
    except ValueError:
        return None


# ---------------------------------------------------------------- 东方财富
EM_LIST = "https://push2.eastmoney.com/api/qt/clist/get"
EM_KLINE = "https://push2his.eastmoney.com/api/qt/stock/kline/get"


def em_list(fs, fields, pages_max=60, progress=""):
    """东方财富行情列表（每页最多 100 条）。"""
    out, pn = [], 1
    while pn <= pages_max:
        q = dict(pn=pn, pz=100, po=1, np=1, fltt=2, invt=2, fid="f20", fs=fs, fields=fields)
        d = get_json(EM_LIST + "?" + urllib.parse.urlencode(q, safe=":+,"))
        rows = ((d or {}).get("data") or {}).get("diff") or []
        out += rows
        total = ((d or {}).get("data") or {}).get("total") or 0
        if progress:
            print(f"\r{progress} {len(out)}/{total}", end="", file=sys.stderr)
        if not rows or len(out) >= total:
            break
        pn += 1
    if progress:
        print(file=sys.stderr)
    return out


def em_kline(secid, n=280):
    """日 K（前复权）。返回 [{date, open, close, high, low, volume, amount}]，从旧到新。"""
    q = dict(secid=secid, fields1="f1,f2,f3", fields2="f51,f52,f53,f54,f55,f56,f57",
             klt=101, fqt=1, lmt=n, end="20500101")
    d = get_json(EM_KLINE + "?" + urllib.parse.urlencode(q))
    ks = ((d or {}).get("data") or {}).get("klines") or []
    bars = []
    for k in ks:
        p = k.split(",")
        bars.append(dict(date=p[0], open=float(p[1]), close=float(p[2]), high=float(p[3]), low=float(p[4]),
                         volume=float(p[5]), amount=float(p[6])))
    return bars


# ---------------------------------------------------------------- Nasdaq（美股）
NQ = {"Accept": "application/json", "Origin": "https://www.nasdaq.com", "Referer": "https://www.nasdaq.com/"}
EM_US_MARKET = {"nasdaq": 105, "nyse": 106, "amex": 107}


def us_universe(min_mcap):
    """Nasdaq 选股器：三大交易所全部股票，按市值过滤。"""
    out = []
    for ex, mk in EM_US_MARKET.items():
        d = get_json(f"https://api.nasdaq.com/api/screener/stocks?tableonly=true&download=true&exchange={ex}", NQ)
        for r in d["data"]["rows"]:
            sym, mc = r["symbol"].strip(), num(r.get("marketCap"))
            if not mc or mc < min_mcap or "^" in sym or "/" in sym or " " in sym:
                continue
            out.append(dict(code=sym, name=r.get("name", "")[:40], mcap=mc, sector=r.get("sector") or "",
                            industry=r.get("industry") or "", em_market=mk, px=num(r.get("lastsale"))))
    print(f"美股列表：市值 ≥ {min_mcap/1e9:.0f}B 的共 {len(out)} 只", file=sys.stderr)
    return out


def _nq_table(t):
    """Nasdaq 财报表 → {科目: [最新, 上一期, ...]}（单位：千美元）。"""
    if not t:
        return {}, []
    hs = t["headers"]
    cols = [k for k in sorted(hs) if k != "value1"]
    return ({r["value1"]: [num(r.get(c)) for c in cols] for r in t["rows"]}, [hs[c] for c in cols])


def us_financials(sym):
    """年报（营收增速）+ 季报（TTM 现金流、最新资产负债）。数值统一换成美元。"""
    out = {}
    for freq, key in ((1, "annual"), (2, "quarterly")):
        d = get_json(f"https://api.nasdaq.com/api/company/{sym}/financials?frequency={freq}", NQ)
        data = (d or {}).get("data") or {}
        tabs = {}
        for t in ("incomeStatementTable", "balanceSheetTable", "cashFlowTable"):
            rows, heads = _nq_table(data.get(t))
            tabs[t] = {k: [None if x is None else x * 1000 for x in v] for k, v in rows.items()}
            tabs[t + "_dates"] = heads
        out[key] = tabs
    return out


def us_earnings(sym):
    """最近几次财报发布日（旧→新）和下一次预计日期。"""
    past, nxt = [], None
    try:
        d = get_json(f"https://api.nasdaq.com/api/company/{sym}/earnings-surprise", NQ)
        for row in ((d.get("data") or {}).get("earningsSurpriseTable") or {}).get("rows") or []:
            m = re.match(r"(\d+)/(\d+)/(\d{4})", row.get("dateReported") or "")
            if m: past.append(f"{m.group(3)}-{int(m.group(1)):02d}-{int(m.group(2)):02d}")
    except Exception:
        pass
    try:
        d = get_json(f"https://api.nasdaq.com/api/analyst/{sym}/earnings-date", NQ)
        m = re.search(r"on\s+(\d+)/(\d+)/(\d{4})", (d.get("data") or {}).get("reportText") or "")
        if m: nxt = f"{m.group(3)}-{int(m.group(1)):02d}-{int(m.group(2)):02d}"
    except Exception:
        pass
    return sorted(past), nxt


# ---------------------------------------------------------------- Polygon（进阶，可选）
def polygon_kline(sym, key, n=280):
    end = date.today()
    start = end - timedelta(days=int(n * 1.5))
    url = (f"https://api.polygon.io/v2/aggs/ticker/{urllib.parse.quote(sym)}/range/1/day/{start}/{end}"
           f"?adjusted=true&sort=asc&limit=5000&apiKey={key}")
    d = get_json(url)
    bars = []
    for r in d.get("results") or []:
        bars.append(dict(date=datetime.utcfromtimestamp(r["t"] / 1000).strftime("%Y-%m-%d"), open=r["o"], close=r["c"],
                         high=r["h"], low=r["l"], volume=r["v"], amount=r.get("vw", r["c"]) * r["v"]))
    return bars[-n:]
