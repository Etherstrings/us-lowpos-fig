"""进阶：用使用者自己的大模型 key 给每只入选股写一句「复核提示」。

key 只从本机环境变量读，只发给使用者自己选的服务商：
  SCOUT_LLM_PROVIDER = anthropic | openai          （openai 指 OpenAI 兼容接口：OpenAI、DeepSeek、各种中转）
  SCOUT_LLM_API_KEY  = 你的 key                    （anthropic 也可以直接用 ANTHROPIC_API_KEY）
  SCOUT_LLM_BASE_URL = 可选，例如 https://api.deepseek.com
  SCOUT_LLM_MODEL    = 可选，默认 claude-opus-5-5 / deepseek-chat
anthropic 需要先 `pip install anthropic`；openai 兼容接口只用标准库。
"""
import json
import os
import re
import urllib.request

SYSTEM = ("你是一个审慎的财报复核助手。用户给你一批按公开规则筛出来的股票和指标。"
          "你的任务不是推荐买卖，而是帮用户找漏洞：对每只股票用一句话（不超过 80 个汉字）指出"
          "最可能让这条筛选结论失效的反证，以及最该去财报里核对的具体科目。"
          "禁止给出买入、卖出、目标价、仓位建议；不确定就说不确定。"
          '只输出 JSON：{"notes": [{"code": "...", "note": "..."}]}')

KEEP = ("code", "name", "industry", "px", "mcap", "score", "fig_tags", "pattern", "dd52", "above_low", "r20", "rev_yoy",
        "fcf_margin", "fcf_yield", "ps", "netcash", "l_tier", "b_state", "t_state", "next_earnings", "why", "check", "q_date")


def configured():
    p = os.environ.get("SCOUT_LLM_PROVIDER", "").lower()
    if p == "anthropic":
        return bool(os.environ.get("SCOUT_LLM_API_KEY") or os.environ.get("ANTHROPIC_API_KEY"))
    return p == "openai" and bool(os.environ.get("SCOUT_LLM_API_KEY"))


def _ask_anthropic(prompt):
    import anthropic   # pip install anthropic
    key = os.environ.get("SCOUT_LLM_API_KEY")
    client = anthropic.Anthropic(api_key=key) if key else anthropic.Anthropic()
    if os.environ.get("SCOUT_LLM_BASE_URL"):
        client = client.with_options(base_url=os.environ["SCOUT_LLM_BASE_URL"])
    args = dict(model=os.environ.get("SCOUT_LLM_MODEL", "claude-opus-5-5"), max_tokens=16000,
                system=SYSTEM, messages=[{"role": "user", "content": prompt}])
    try:   # 被安全策略拒答时由服务端自动换模型重试；中转或旧版 SDK 不支持时退回普通请求
        resp = client.beta.messages.create(**args, betas=["server-side-fallback-2026-07-01"], fallbacks="default")
    except (TypeError, anthropic.BadRequestError):
        resp = client.messages.create(**args)
    if resp.stop_reason == "refusal":
        raise RuntimeError("模型拒答了这次请求")
    return "".join(b.text for b in resp.content if b.type == "text")


def _ask_openai(prompt):
    base = os.environ.get("SCOUT_LLM_BASE_URL", "https://api.deepseek.com").rstrip("/")
    url = base + ("/chat/completions" if base.endswith("/v1") or "deepseek" in base else "/v1/chat/completions")
    body = json.dumps(dict(model=os.environ.get("SCOUT_LLM_MODEL", "deepseek-chat"), temperature=0.2,
                           messages=[{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}])).encode()
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json",
                                                          "Authorization": "Bearer " + os.environ["SCOUT_LLM_API_KEY"]})
    with urllib.request.urlopen(req, timeout=180) as r:
        return json.loads(r.read())["choices"][0]["message"]["content"]


def review(rows, top=15):
    """返回 {code: note}。出错时返回空字典并打印原因（不中断扫描）。"""
    pick = [{k: r.get(k) for k in KEEP} for r in rows[:top]]
    if not pick:
        return {}
    market = "美股「类 FIG」低位高质量（位置、不追高、营收与现金流、财报形态）"
    prompt = f"筛选方法：{market}。下面是入选股票的指标（JSON）：\n" + json.dumps(pick, ensure_ascii=False, default=str)
    try:
        text = _ask_anthropic(prompt) if os.environ.get("SCOUT_LLM_PROVIDER", "").lower() == "anthropic" else _ask_openai(prompt)
        m = re.search(r"\{.*\}", text, re.S)
        notes = json.loads(m.group(0))["notes"] if m else []
        return {n["code"]: n["note"] for n in notes if n.get("code") and n.get("note")}
    except Exception as e:
        print(f"AI 复核跳过：{type(e).__name__}: {str(e)[:200]}")
        return {}
