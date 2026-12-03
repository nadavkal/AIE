import json
import os
import secrets
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from . import config

STEPS = ["plan", "ask", "plan_review", "implement", "verify", "code_review", "handback"]
OUTPUT = {
    "plan": "plan.json",
    "ask": "answers.jsonl",
    "plan_review": "plan_review.json",
    "implement": "attempt-{attempt}/patch.diff",
    "verify": "evidence.json",
    "code_review": "code_review.json",
    "handback": "summary.md",
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new(task_text: str, repo: str, mode: str = "local", budget: float | None = None) -> Path:
    repo = str(Path(repo).resolve())
    sha = subprocess.run(["git", "-C", repo, "rev-parse", "HEAD"], check=True,
                         capture_output=True, text=True).stdout.strip()
    tid = datetime.now().strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(2)
    d = config.home() / "tickets" / tid
    d.mkdir(parents=True)
    (d / "ticket.md").write_text(task_text)
    if budget is None:
        budget = config.load()["budget"]["bench_usd" if mode == "bench" else "local_usd"]
    now = _now()
    save(d, {"id": tid, "mode": mode, "repo": repo, "base_sha": sha, "branch": f"aie/{tid}",
             "status": "running", "step": "plan", "step_started": False, "reason": None,
             "outcome": None, "attempt": 1, "plan_revisions": 0, "budget_usd": budget,
             "spent_usd": 0.0, "started_at": now, "updated_at": now, "pid": os.getpid()})
    return d


def load(d: Path) -> dict:
    return json.loads((d / "state.json").read_text())


def save(d: Path, state: dict) -> None:
    state["updated_at"] = _now()
    tmp = d / "state.json.tmp"
    tmp.write_text(json.dumps(state, indent=2))
    os.replace(tmp, d / "state.json")


def _asks(d: Path) -> int:
    plan = json.loads((d / "plan.json").read_text())
    return sum(1 for u in plan.get("unknowns", []) if u.get("decision") == "ask")


def _done(d: Path, state: dict, step: str) -> bool:
    if step == "ask":
        if not (d / "plan.json").exists():
            return False
        n = _asks(d)
        if n == 0:
            return True
        a = d / "answers.jsonl"
        return a.exists() and len([x for x in a.read_text().splitlines() if x.strip()]) >= n
    return (d / OUTPUT[step].format(attempt=state["attempt"])).exists()


def next_step(d: Path, state: dict) -> str | None:
    return next((s for s in STEPS if not _done(d, state, s)), None)


def validate_plan(plan: dict) -> list[str]:
    """Wrong shapes are problems (an invalid plan counts as a failed review), never crashes later."""
    bad = []
    checks = plan.get("checks") or []
    unknowns = plan.get("unknowns") or []
    if not isinstance(checks, list) or not checks:
        bad.append("no checks")
        checks = []
    for i, c in enumerate(checks):
        if not isinstance(c, dict) or not isinstance(c.get("cmd"), str) or not c["cmd"].strip():
            bad.append(f"check {i} needs a non-empty string cmd")
    goal = plan.get("goal")
    if not isinstance(goal, str) or not goal.strip():
        bad.append("goal must be a non-empty string")
    if plan.get("kind") not in ("bug", "feature"):
        bad.append("kind must be bug or feature")
    elif plan["kind"] == "bug" and not any(isinstance(c, dict) and c.get("fails_on_base") is True for c in checks):
        bad.append("bug needs a check with fails_on_base true")
    if not isinstance(unknowns, list):
        bad.append("unknowns must be a list")
        unknowns = []
    for i, u in enumerate(unknowns):
        if not isinstance(u, dict):
            bad.append(f"unknown {i} is not an object")
        elif u.get("decision") not in ("ask", "proceed") or not u.get("evidence"):
            bad.append(f"unknown {i} missing decision (ask|proceed) or evidence")
    return bad
