"""The `aie` command (SPECS section 6). Exit codes: 0 ok, 2 bad input, 3 ticket not found."""
import argparse
import json
import os
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from . import config, ticket, workspace


class Exit(Exception):
    def __init__(self, msg: str, code: int = 2):
        super().__init__(msg)
        self.code = code


def _jsonl(p: Path) -> list[dict]:
    return [json.loads(x) for x in p.read_text().splitlines() if x.strip()] if p.exists() else []


def _append(p: Path, row: dict) -> None:
    with open(p, "a") as f:
        f.write(json.dumps(row) + "\n")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _find(prefix: str) -> Path:
    root = config.home() / "tickets"
    hits = sorted(p for p in root.glob(prefix + "*") if (p / "state.json").exists()) if root.exists() else []
    if not hits:
        raise Exit(f"no ticket {prefix}", 3)
    if len(hits) > 1:
        raise Exit(f"ticket id prefix {prefix} is ambiguous: {', '.join(p.name for p in hits)}")
    return hits[0]


def _alive(pid) -> bool:
    try:
        os.kill(int(pid), 0)
        return True
    except (OSError, TypeError, ValueError):
        return False


def _refuse_if_running(d: Path) -> None:
    s = ticket.load(d)
    if s.get("status") == "running" and s.get("pid") != os.getpid() and _alive(s.get("pid")):  # `aie run` itself is the pid of a fresh ticket
        raise Exit("already running", 2)


def _start(d: Path) -> None:
    _refuse_if_running(d)
    with open(d / "runner.log", "a") as log:  # the runner writes its own pid into state.json
        subprocess.Popen([sys.executable, "-m", "aie.pipeline", str(d)], start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=log, stderr=log)


def _pending(d: Path) -> list[dict]:
    answered = {a.get("n") for a in _jsonl(d / "answers.jsonl")}
    return [q for q in _jsonl(d / "questions.jsonl") if q["n"] not in answered]


def cmd_run(a) -> None:
    if bool(a.text) == bool(a.file):
        raise Exit("give the task as text or --file, not both or neither")
    text = a.text or Path(a.file).read_text()
    repo = Path(a.repo or os.getcwd()).resolve()
    if subprocess.run(["git", "-C", str(repo), "rev-parse", "--git-dir"], capture_output=True).returncode:
        raise Exit(f"{repo} is not a git repo (use --repo)")
    try:
        workspace.check_repo_location(repo)
    except ValueError as e:
        raise Exit(str(e))
    d = ticket.new(text, str(repo), "local", a.budget)
    _start(d)
    print(d.name)


def _line(s: dict) -> str:
    what = s["status"] + (f" ({s['reason'] or s['outcome']})" if s["reason"] or s["outcome"] else "")
    return f"{s['id']}  {what}  step={s['step']}  spent=${s['spent_usd']:.2f}"


def cmd_status(a) -> None:
    if not a.id:
        root = config.home() / "tickets"
        rows = sorted((ticket.load(p) for p in root.glob("*/state.json") for p in [p.parent]),
                      key=lambda s: s["id"], reverse=True) if root.exists() else []
        print("\n".join(_line(s) for s in rows) or "no tickets")
        return
    d = _find(a.id)
    s = ticket.load(d)
    print(_line(s))
    for q in _pending(d):
        print(f"question {q['n']} (to {q.get('to')}): {q['text']}")
    if s["status"] == "done" and (d / "summary.md").exists():
        print(f"summary: {d / 'summary.md'}")


def cmd_answer(a) -> None:
    d = _find(a.id)
    _refuse_if_running(d)
    pending = _pending(d)
    if not pending:
        raise Exit("no pending question")
    _append(d / "answers.jsonl", {"n": pending[0]["n"], "text": a.text, "ts": _now()})
    s = ticket.load(d)
    if s["status"] == "paused" and s["reason"] == "answer" and len(pending) == 1:
        _start(d)
    rest = pending[1:]  # the ticket starts only once every question has an answer: say so
    print(f"ok, {len(rest)} more question(s) pending:" if rest else "ok")
    for q in rest:
        print(f"question {q['n']} (to {q.get('to')}): {q['text']}")


def cmd_revise(a) -> None:
    # The pipeline has no revision hook, so redo implement the way its own repair does: a new attempt whose
    # feedback.md (what the coder reads) is the change request, with the old verify/review/summary outputs dropped.
    d = _find(a.id)
    s = ticket.load(d)
    if not (d / "plan_review.json").exists():
        raise Exit("ticket has no reviewed plan yet; nothing to revise")
    _refuse_if_running(d)
    _append(d / "revisions.jsonl", {"text": a.text, "ts": _now()})
    n = s["attempt"] + 1
    (d / f"attempt-{n}").mkdir(exist_ok=True)
    (d / f"attempt-{n}" / "feedback.md").write_text(f"Change request from the operator:\n\n{a.text}\n")
    for f in ("evidence.json", "code_review.json", "summary.md", "verify.json"):
        (d / f).unlink(missing_ok=True)
    s.update(attempt=n, step="implement", step_started=False, status="paused", reason="operator", outcome=None)
    ticket.save(d, s)
    _start(d)
    print("ok")


def cmd_verify(a) -> None:
    d = _find(a.id)
    s = ticket.load(d)
    ev = [e for e in json.loads((d / "evidence.json").read_text()) if not e.get("base")] \
        if (d / "evidence.json").exists() else []
    sha = next((e["sha"] for e in reversed(ev) if e.get("sha")), None)
    (d / "verify.json").write_text(json.dumps({"sha": sha, "verdict": a.verdict, "note": a.note,
                                               "operator_minutes": a.minutes}, indent=2))
    if s["status"] == "done" and s["outcome"] == "needs_verification":
        s["outcome"] = "merge_ready" if a.verdict == "pass" else "blocked"
        ticket.save(d, s)
    print("ok")


def cmd_resume(a) -> None:
    d = _find(a.id)
    s = ticket.load(d)
    if s["status"] == "done":
        raise Exit("ticket is done")
    if a.budget is not None:
        _refuse_if_running(d)
        s["budget_usd"] = a.budget
        ticket.save(d, s)
    _start(d)
    print("ok")


def cmd_stop(a) -> None:
    d = _find(a.id)
    s = ticket.load(d)
    if s["status"] == "done":
        raise Exit("already done")
    if s["status"] == "running" and _alive(s["pid"]):
        # the runner's SIGTERM handler kills its child, records stopped (unless it just finished) and exits
        try:
            os.killpg(os.getpgid(s["pid"]), signal.SIGTERM)  # runner is its own session leader (_start)
        except OSError:
            pass
        for _ in range(50):
            if not _alive(s["pid"]):
                break
            time.sleep(0.1)
        s = ticket.load(d)
        if s["status"] == "done":
            print("ok")
            return
    s.update(status="done", outcome="stopped", reason=None, step_started=False)  # paused, or a dead runner
    ticket.save(d, s)
    print("ok")


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="aie")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("run")
    p.add_argument("text", nargs="?")
    p.add_argument("--file")
    p.add_argument("--repo")
    p.add_argument("--budget", type=float)
    sub.add_parser("status").add_argument("id", nargs="?")
    p = sub.add_parser("answer")
    p.add_argument("id")
    p.add_argument("text")
    p = sub.add_parser("revise")
    p.add_argument("id")
    p.add_argument("text")
    p = sub.add_parser("verify")
    p.add_argument("id")
    p.add_argument("verdict", choices=["pass", "fail"])
    p.add_argument("note")
    p.add_argument("--minutes", type=float)
    p = sub.add_parser("resume")
    p.add_argument("id")
    p.add_argument("--budget", type=float)
    sub.add_parser("stop").add_argument("id")
    a = ap.parse_args(argv)
    try:
        globals()["cmd_" + a.cmd](a)
    except Exit as e:
        print(f"aie: {e}", file=sys.stderr)
        sys.exit(e.code)


if __name__ == "__main__":
    main()
