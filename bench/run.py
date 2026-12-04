"""Bench runner: one AIE ticket per task, graded officially, one results.csv row each."""
import argparse
import csv
import json
import secrets
import signal
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from aie import config, cost, proxy, ticket, workspace

from .grade import grade
from .images import image_name, local_images
from .reporter import answer_pending
from .tasks import make_ticket, task

OUT = Path(__file__).parent / "out"
RESULTS = OUT / "results.csv"
COLS = ["instance_id", "set", "resolved", "aie_outcome", "questions_asked", "deepseek_usd", "claude_usd",
        "wall_s", "failure_category", "ticket", "rerun_of", "net_flags", "dirty_testbed", "aie_commit"]
AUTH_WAIT_S, AUTH_WAITS, MAX_IMAGES = 15 * 60, 8, 10
GATEWAY_WAIT_S, GATEWAY_WAITS = 5 * 60, 6
GATEWAY = "model gateway unreachable"  # pipeline.GATEWAY
# coder 20 min x 2 attempts, plus planner, reviews and emulated checks; past this the invocation is stuck
PIPELINE_CAP_S = 60 * 60
WORKDIR = "/testbed"  # the task image's repo dir (bench.pro swaps it)
RERUN = ("harness", "auth", "grader")  # scoring ruling: re-run once, never scored as failures on the first try
NET = ("github.com", "pip download", "git fetch", "git clone", "curl ", "wget ")
LOCK = threading.Lock()  # results.csv writes and the image cap
ACTIVE = set()  # instance ids in flight: their images are never evicted
AIE_COMMIT = subprocess.run(["git", "-C", str(Path(__file__).resolve().parent.parent), "rev-parse", "--short",
                             "HEAD"], capture_output=True, text=True).stdout.strip()


def _lines(p: Path) -> int:
    return len(p.read_text().splitlines()) if p.exists() else 0


def _ensure_image(iid):
    with LOCK:
        ACTIVE.add(iid)
        have = local_images()
        if image_name(iid) in have:
            return
        # cap before pulling: evict swebench images no worker is using (re-pulls are fast); the other worker's
        # pull in progress counts toward the cap
        pulling = sum(1 for i in ACTIVE if i != iid and image_name(i) not in have)
        for img in sorted(have - {image_name(i) for i in ACTIVE}):
            if len(have) + pulling < MAX_IMAGES:
                break
            if subprocess.run(["docker", "rmi", img], capture_output=True).returncode == 0:
                have.discard(img)
    subprocess.run(["docker", "pull", "-q", "--platform", "linux/amd64", image_name(iid)], check=True)


def _free_image(iid):
    try:  # best effort: a docker hiccup here must not discard the paid grade
        with LOCK:  # operator rule: delete an image once its task is done, unless another worker runs it now
            if iid not in ACTIVE:
                subprocess.run(["docker", "rmi", image_name(iid)], capture_output=True)
    except Exception as e:
        print(f"bench: could not free {iid}: {e}", file=sys.stderr)


def _dirty_testbed(iid) -> str:
    r = subprocess.run(["docker", "run", "--rm", "--network", "none", "--platform", "linux/amd64", "--entrypoint", "git",
                        image_name(iid), "-C", WORKDIR, "status", "--porcelain"], capture_output=True, text=True)
    return "; ".join(l for l in r.stdout.split("\n") if l)[:300] if r.returncode == 0 else f"error: {r.stderr[:100]}"


def _answer(d, iid) -> int:
    cfg = config.load()["proxy"]
    dummy = secrets.token_hex(16)
    srv = proxy.serve(0, cfg["upstream"], proxy.read_key(cfg["keychain_item"]), dummy,
                      cfg["allowed_model_prefix"], d / "usage.jsonl")
    try:
        return answer_pending(d, task(iid), f"http://127.0.0.1:{srv.server_address[1]}", dummy)
    finally:
        srv.shutdown()


def _patch(d, state) -> str:
    """The last non-empty attempt's commit.diff, else its patch.diff (scoring ruling)."""
    for n in range(state["attempt"], 0, -1):
        for name in ("commit.diff", "patch.diff"):
            p = d / f"attempt-{n}" / name
            if p.exists() and p.read_text(errors="surrogateescape").strip():  # pipeline writes surrogateescape
                return p.read_text(errors="surrogateescape")
    return ""


def _pipeline(d) -> bool:
    """One pipeline invocation, capped. Returns True when it was killed at the cap."""
    p = subprocess.Popen([sys.executable, "-m", "aie.pipeline", str(d)])
    try:
        p.wait(timeout=PIPELINE_CAP_S)
        return False
    except subprocess.TimeoutExpired:
        p.send_signal(signal.SIGTERM)  # its handler kills the coder/check, marks the ticket stopped, removes the container
        try:
            p.wait(timeout=120)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
        return True


def net_flags(transcript: Path):
    """Hits of NET in the coder's Bash commands (not in the prompt or files it read), plus one per call of a tool
    outside TOOLS (WebFetch, WebSearch..). Empty: no transcript, or no tool call parsed (format unknown)."""
    if not transcript.exists():
        return ""
    hits, calls = 0, 0
    for f in transcript.rglob("*.jsonl"):
        for line in f.read_text(errors="replace").splitlines():
            try:
                content = (json.loads(line).get("message") or {}).get("content")
            except (ValueError, AttributeError):
                continue
            for c in content if isinstance(content, list) else []:
                if not (isinstance(c, dict) and c.get("type") == "tool_use"):
                    continue
                calls += 1
                if c.get("name") == "Bash":
                    cmd = str((c.get("input") or {}).get("command", ""))
                    hits += sum(cmd.count(n) for n in NET)
                elif c.get("name") not in workspace.TOOLS.split():
                    hits += 1
    return hits if calls else ""


def category(resolved, st, err: str, stuck: str):
    if resolved:
        return None
    if stuck or err:  # error.txt: gateway outage, Claude CLI/docker fault, pipeline exception; or a stuck run
        return "harness"
    if st["status"] == "paused" and st["reason"] in ("auth", "budget"):
        return st["reason"]
    if resolved is None:
        return "grader"
    return "agent"


def _run_task(instance_id: str, set_name: str, info: dict, t0: float) -> dict:
    _ensure_image(instance_id)
    dirty = _dirty_testbed(instance_id)  # the patch is diffed against image HEAD, so a dirty tree would leak in
    d = info["d"] = make_ticket(instance_id)
    auth_waits = gw_waits = zero_answers = 0
    stuck = ""
    while True:
        (d / "error.txt").unlink(missing_ok=True)  # the pipeline never clears it; a stale one would misfile the row
        if _pipeline(d):
            stuck = f" (killed at the {PIPELINE_CAP_S // 60} min cap)"
            break
        st = ticket.load(d)
        if st["status"] != "paused":
            break
        err = (d / "error.txt").read_text() if (d / "error.txt").exists() else ""
        if st["reason"] == "answer":
            if _answer(d, instance_id) == 0:
                zero_answers += 1
                if zero_answers >= 2:  # nothing left to answer yet still paused: the loop would spin
                    stuck = " (answer loop stuck)"
                    break
        elif st["reason"] == "auth" and auth_waits < AUTH_WAITS:
            auth_waits += 1
            time.sleep(AUTH_WAIT_S)
        elif st["reason"] == "operator" and GATEWAY in err and gw_waits < GATEWAY_WAITS:
            gw_waits += 1
            time.sleep(GATEWAY_WAIT_S)
        else:
            break
    st = ticket.load(d)
    workspace.rm_container(f"aie-{st['id']}", d / "coder_transcript")
    c = cost.write(d)
    g = grade({instance_id: _patch(d, st)}, run_id=f"aie-{st['id']}")[instance_id]  # ticket id: never a stale report
    err = (d / "error.txt").read_text() if (d / "error.txt").exists() else ""
    row = {"instance_id": instance_id, "set": set_name, "resolved": g["resolved"],
           "aie_outcome": (st["outcome"] or f"{st['status']}:{st['reason']}") + stuck,
           "questions_asked": _lines(d / "questions.jsonl"), "deepseek_usd": c["deepseek_usd"],
           "claude_usd": c["claude_usd"], "wall_s": round(time.time() - t0),
           "failure_category": category(g["resolved"], st, err, stuck), "ticket": st["id"],
           "net_flags": net_flags(d / "coder_transcript"), "dirty_testbed": dirty}
    return row


def run_task(instance_id: str, set_name: str, rerun_of: str = "") -> dict:
    """Never raises: a harness exception still writes a row (category harness) and the batch goes on."""
    t0, info = time.time(), {}
    try:
        row = _run_task(instance_id, set_name, info, t0)
    except Exception as e:
        row = {"instance_id": instance_id, "set": set_name, "resolved": None,
               "aie_outcome": f"error: {type(e).__name__}: {str(e)[:150]}", "wall_s": round(time.time() - t0),
               "failure_category": "harness", "ticket": info["d"].name if "d" in info else ""}
    finally:
        if "d" in info:
            workspace.rm_container(f"aie-{info['d'].name}", info["d"] / "coder_transcript")
        with LOCK:
            ACTIVE.discard(instance_id)
        _free_image(instance_id)
    row.update(rerun_of=rerun_of, aie_commit=AIE_COMMIT)
    _write(row)
    return row


def _migrate(f: Path) -> None:
    """Columns changed: an old-format results.csv is kept as results_v1.csv (history) and a fresh one started."""
    if f.exists():
        with f.open() as fh:
            header = next(csv.reader(fh), None)
        if header != COLS:
            dest = f.with_name("results_v1.csv")
            if dest.exists():
                raise RuntimeError(f"{f} has an unknown header and {dest} exists; move one aside")
            f.rename(dest)


def _write(row: dict) -> None:
    with LOCK:
        new = not RESULTS.exists()
        with RESULTS.open("a", newline="") as fh:
            w = csv.DictWriter(fh, COLS)
            if new:
                w.writeheader()
            w.writerow(row)


def main(ids, set_name, parallel):
    _migrate(RESULTS)
    with ThreadPoolExecutor(parallel) as ex:
        rows = []
        for r in ex.map(lambda i: run_task(i, set_name), ids):
            print(r, flush=True)
            rows.append(r)
        # one automatic re-run (fresh ticket, so fresh run_id); both rows stay in results.csv
        again = [(r["instance_id"], r["ticket"] or "(no ticket)") for r in rows if r["failure_category"] in RERUN]
        for r in ex.map(lambda x: run_task(x[0], set_name, rerun_of=x[1]), again):
            print(r, flush=True)


def _check():
    import tempfile
    global RESULTS, _run_task
    t = Path(tempfile.mkdtemp())
    for n, files in ((1, {"patch.diff": "P1"}), (2, {"commit.diff": " \n", "patch.diff": ""})):
        (t / f"attempt-{n}").mkdir()
        for k, v in files.items():
            (t / f"attempt-{n}" / k).write_text(v)
    assert _patch(t, {"attempt": 2}) == "P1"  # empty last attempt: the earlier non-empty one is graded
    (t / "attempt-2" / "patch.diff").write_bytes(b"P2 \xff\n")
    assert _patch(t, {"attempt": 2}) == "P2 \udcff\n"
    run, auth, op = {"status": "done", "reason": None}, {"status": "paused", "reason": "auth"}, \
        {"status": "paused", "reason": "operator"}
    assert category(True, run, "x", " (cap)") is None
    assert category(False, op, f"RoleError: {GATEWAY}", "") == "harness"
    assert category(False, run, "CalledProcessError docker", "") == "harness"
    assert category(False, op, "", "") == "agent"  # plan review failed twice: no error.txt
    assert category(None, auth, "", "") == "auth" and category(None, run, "", "") == "grader"
    assert category(False, run, "", " (answer loop stuck)") == "harness"
    tr = t / "tr" / "-testbed"
    tr.mkdir(parents=True)
    msgs = [{"type": "user", "message": {"content": "see https://github.com/x/y"}},
            {"type": "assistant", "message": {"content": [
                {"type": "tool_use", "name": "Bash", "input": {"command": "git clone https://github.com/x/y"}},
                {"type": "tool_use", "name": "Read", "input": {"file_path": "/testbed/github.com"}}]}}]
    (tr / "s.jsonl").write_text("\n".join(map(json.dumps, msgs)) + "\nnot json\n")
    assert net_flags(t / "tr") == 2 and net_flags(t / "none") == ""
    msgs[1]["message"]["content"].append({"type": "tool_use", "name": "WebFetch", "input": {"url": "x"}})
    (tr / "s.jsonl").write_text("\n".join(map(json.dumps, msgs)))
    assert net_flags(t / "tr") == 3
    (tr / "s.jsonl").write_text(json.dumps(msgs[0]))
    assert net_flags(t / "tr") == ""  # no tool call parsed: unknown, not clean
    RESULTS = t / "results.csv"
    RESULTS.write_text("instance_id,set,resolved\nold,tune,True\n")
    _migrate(RESULTS)
    assert not RESULTS.exists() and (t / "results_v1.csv").read_text().startswith("instance_id,set,resolved\n")

    def boom(iid, s, info, t0):
        raise RuntimeError("docker pull failed")
    _run_task = boom
    rows = [run_task("a__b-1", "tune"), run_task("a__b-1", "tune", rerun_of="T1")]
    assert rows[0]["failure_category"] == "harness" and rows[0]["aie_outcome"].startswith("error: RuntimeError")
    got = list(csv.DictReader(RESULTS.open()))
    assert RESULTS.read_text().count("instance_id") == 1 and [r["rerun_of"] for r in got] == ["", "T1"]
    assert got[0]["aie_commit"] == AIE_COMMIT != "" and not ACTIVE
    _migrate(RESULTS)  # current header: kept
    assert RESULTS.exists()
    print("run self-check ok")


if __name__ == "__main__":
    if sys.argv[1:] == ["--check"]:
        _check()
        sys.exit()
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", default="tune")
    ap.add_argument("--ids", nargs="*")
    ap.add_argument("--parallel", type=int, default=2)
    ap.add_argument("--out", type=Path, help="results file (default bench/out/results.csv)")
    a = ap.parse_args()
    RESULTS = a.out or RESULTS  # re-runs of new code must not touch the published results.csv
    ids = a.ids or json.loads((OUT / "sets.json").read_text())[a.set]
    main(ids, a.set, a.parallel)
