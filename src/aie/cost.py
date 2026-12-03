import json
from pathlib import Path

from . import ticket

# DeepSeek prices in microdollars per million tokens.
PRICE = {"input": 20000, "output": 200000, "cache_read": 1000, "cache_write": 0}
CLAUDE_FILES = ["plan.claude.json", "plan_review.claude.json", "code_review.claude.json"]


def deepseek_usd(usage_log: Path) -> float:
    if not usage_log.exists():
        return 0.0
    total = 0.0
    for line in usage_log.read_text().splitlines():
        if not line.strip():
            continue
        u = json.loads(line).get("usage") or {}
        total += (u.get("input_tokens", 0) * PRICE["input"]
                  + u.get("output_tokens", 0) * PRICE["output"]
                  + u.get("cache_read_input_tokens", 0) * PRICE["cache_read"]
                  + u.get("cache_creation_input_tokens", 0) * PRICE["cache_write"])
    return total / 1e12


def claude_usd(claude_json: dict) -> float:
    # ponytail: trusts the CLI's own cost fields, no local price table.
    costs = [m.get("costUSD", 0) for m in (claude_json.get("modelUsage") or {}).values()]
    if any(costs):
        return float(sum(costs))
    return float(claude_json.get("total_cost_usd") or 0)


def write(d: Path) -> dict:
    ds = deepseek_usd(d / "usage.jsonl")
    cl = 0.0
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
        assert claude_usd({"modelUsage": {"a": {"costUSD": 0.5}, "b": {"costUSD": 0.25}}}) == 0.75
        assert claude_usd({"total_cost_usd": 0.4}) == 0.4
    print("ok")
