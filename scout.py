#!/usr/bin/env python3
"""美股「类 FIG」低位探寻 —— 规则筛选结果，不是投资建议。

  python3 scout.py                          全美股扫描（市值 ≥ 2B），首次约 6–8 分钟，同一天重跑走缓存
  python3 scout.py --sort fig               按 FIG 标签数排序（默认按综合分）
  python3 scout.py --tickers ADBE INTU      只看自己的名单（没过门槛也列出来，写明卡在哪条）
  python3 scout.py --tickers-file my.txt    名单文件：每行一个代码
  python3 scout.py --ai                     进阶：用自己的大模型 key 写复核提示（见 README）
  python3 scout.py --no-proxy               直连（不走系统代理）

输出：./out/fig_<时间>.html / .csv / .json
"""
import argparse
import json
import os
import sys
import time
import webbrowser

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def load_config():
    """config.local.json（不进仓库）里可以放 sponsor_url / project_url / polygon_api_key。环境变量优先。"""
    p = os.path.join(HERE, "config.local.json")
    cfg = json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}
    cfg["polygon_api_key"] = os.environ.get("POLYGON_API_KEY") or cfg.get("polygon_api_key")
    return cfg


def main():
    ap = argparse.ArgumentParser(description="美股「类 FIG」低位探寻（规则筛选结果，不是投资建议）")
    ap.add_argument("--tickers", nargs="*")
    ap.add_argument("--tickers-file")
    ap.add_argument("--top", type=int, default=50, help="报告最多列多少行")
    ap.add_argument("--sort", choices=["score", "fig"], default="score", help="score=综合分（默认）；fig=FIG 标签数")
    ap.add_argument("--ai", action="store_true", help="用自己的大模型 key 生成复核提示")
    ap.add_argument("--rules", default=os.path.join(HERE, "rules.json"))
    ap.add_argument("--out", default=os.path.join(os.getcwd(), "out"))
    ap.add_argument("--no-proxy", action="store_true")
    ap.add_argument("--open", action="store_true", help="生成后用浏览器打开报告")
    a = ap.parse_args()
    a.out = os.path.abspath(a.out)
    if a.no_proxy:
        os.environ["SCOUT_NO_PROXY"] = "1"
    from lowpos import ai, report, screen   # 放在设置代理之后导入

    tickers = list(a.tickers or [])
    if a.tickers_file:
        tickers += [x.strip() for x in open(a.tickers_file, encoding="utf-8") if x.strip() and not x.startswith("#")]
    rules = json.load(open(a.rules, encoding="utf-8"))
    cfg = load_config()
    t0 = time.time()
    rows, funnel = screen.run(rules, tickers or None, polygon_key=cfg.get("polygon_api_key"), sort=a.sort)
    rows = rows[:a.top]
    notes = {}
    if a.ai:
        if ai.configured():
            print("AI 复核中…", file=sys.stderr)
            notes = ai.review(rows)
        else:
            print("没找到大模型配置（SCOUT_LLM_PROVIDER / SCOUT_LLM_API_KEY），跳过 AI 复核。", file=sys.stderr)
    base = report.write(rows, funnel, a.out, notes, cfg.get("sponsor_url", ""), cfg.get("project_url", ""))

    print("\n筛选漏斗：")
    for k, v in funnel.items():
        print(f"  {v:>6}  {k}")
    print(f"\n结果 {len(rows)} 行（{time.time()-t0:.0f} 秒）：")
    for r in rows[:15]:
        print(f"  {r.get('score', '—'):>3}分 FIG {len(r.get('fig_tags', [])):>2}/10 {r['code']:<6} {str(r['name'])[:12]:<12} {r['status'][:8]:<8} " + "；".join(r["why"][:3]))
    print(f"\n报告：{base}.html\n      {base}.csv / .json")
    print("⚠️ 规则筛选结果，不是投资建议。入选只说明值得去读财报。")
    if a.open:
        webbrowser.open("file://" + base + ".html")


if __name__ == "__main__":
    main()
