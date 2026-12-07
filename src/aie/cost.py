import json
from pathlib import Path

from . import ticket

# DeepSeek prices in microdollars per million tokens.
PRICE = {"input": 20000, "output": 200000, "cache_read": 1000, "cache_write": 0}
# Claude Haiku 5.5 (coder A/B on the operator's login), same units; cache read 0.1x, cache write 1.25x of input.
HAIKU = {"input": 100000, "output": 500000, "cache_read": 10000, "cache_write": 125000}
CLAUDE_FILES = ["plan.claude.json", "plan_review.claude.json", "code_review.claude.json"]


def deepseek_usd(usage_log: Path, claude: bool = False) -> float:
    """Proxy usage log priced per model: DeepSeek rows by default, claude=True prices the Claude (Haiku) rows."""
    if not usage_log.exists():
        return 0.0
    total = 0.0
    for line in usage_log.read_text().splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        if str(rec.get("model", "")).startswith("claude-") != claude:
            continue
        price, u = (HAIKU if claude else PRICE), rec.get("usage") or {}
        total += (u.get("input_tokens", 0) * price["input"]
                  + u.get("output_tokens", 0) * price["output"]
                  + u.get("cache_read_input_tokens", 0) * price["cache_read"]
                  + u.get("cache_creation_input_tokens", 0) * price["cache_write"])
    return total / 1e12


def claude_usd(claude_json: dict) -> float:
    # ponytail: trusts the CLI's own cost fields, no local price table.
    costs = [m.get("costUSD", 0) for m in (claude_json.get("modelUsage") or {}).values()]
    if any(costs):
        return float(sum(costs))
    return float(claude_json.get("total_cost_usd") or 0)


def write(d: Path) -> dict:
    ds = deepseek_usd(d / "usage.jsonl")
    cl = deepseek_usd(d / "usage.jsonl", claude=True)  # a Claude coder (A/B) runs on the operator's login
    for name in CLAUDE_FILES:
        p = d / name
        if p.exists():
            cl += claude_usd(json.loads(p.read_text()))
    cost = {"deepseek_usd": round(ds, 6), "claude_usd": round(cl, 6)}
    cost["total_usd"] = round(cost["deepseek_usd"] + cost["claude_usd"], 6)
    (d / "cost.json").write_text(json.dumps(cost, indent=2))
    state = ticket.load(d)
    state["spent_usd"] = cost["total_usd"]
    ticket.save(d, state)
    return cost


if __name__ == "__main__":
    import tempfile

    with tempfile.TemporaryDirectory() as t:
        p = Path(t) / "usage.jsonl"
        p.write_text(json.dumps({"ts": "x", "model": "m", "usage": {
            "input_tokens": 1_000_000, "output_tokens": 1_000_000,
            "cache_read_input_tokens": 1_000_000}}) + "\n" + json.dumps({"usage": {}}) + "\n")
        assert abs(deepseek_usd(p) - 0.221) < 1e-9, deepseek_usd(p)
        assert deepseek_usd(Path(t) / "missing.jsonl") == 0.0
        with p.open("a") as f:  # a Haiku row: priced only as Claude, never as DeepSeek
            f.write(json.dumps({"model": "claude-haiku-5-5", "usage": {"input_tokens": 1_000_000,
                                                                       "output_tokens": 1_000_000}}) + "\n")
        assert abs(deepseek_usd(p) - 0.221) < 1e-9 and abs(deepseek_usd(p, claude=True) - 0.6) < 1e-9
        assert claude_usd({"modelUsage": {"a": {"costUSD": 0.5}, "b": {"costUSD": 0.25}}}) == 0.75
        assert claude_usd({"total_cost_usd": 0.4}) == 0.4
    print("ok")
