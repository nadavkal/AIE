"""Bench runner: one AIE ticket per task, graded officially, one results.csv row each."""
import argparse
import csv
import json
import secrets
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from aie import config, cost, proxy, ticket

from .grade import grade
from .images import image_name, local_images
from .reporter import answer_pending
from .tasks import make_ticket, task

OUT = Path(__file__).parent / "out"
COLS = ["instance_id", "set", "resolved", "aie_outcome", "questions_asked", "deepseek_usd", "claude_usd",
        "wall_s", "failure_category", "ticket"]
AUTH_WAIT_S, AUTH_WAITS, MAX_IMAGES = 15 * 60, 8, 10


def _lines(p: Path) -> int:
    return len(p.read_text().splitlines()) if p.exists() else 0


def _ensure_image(iid):
    if image_name(iid) not in local_images():  # gold.py may have deleted it
        subprocess.run(["docker", "pull", "-q", "--platform", "linux/amd64", image_name(iid)], check=True)


def _answer(d, iid):
    cfg = config.load()["proxy"]
    dummy = secrets.token_hex(16)
    srv = proxy.serve(0, cfg["upstream"], proxy.read_key(cfg["keychain_item"]), dummy,
                      cfg["allowed_model_prefix"], d / "usage.jsonl")
    try:
        answer_pending(d, task(iid), f"http://127.0.0.1:{srv.server_address[1]}", dummy)
    finally:
        srv.shutdown()


def _patch(d, state) -> str:
    a = d / f"attempt-{state['attempt']}"
    for name in ("commit.diff", "patch.diff"):
        if (a / name).exists():
            return (a / name).read_text()
    return ""


def run_task(instance_id: str, set_name: str) -> dict:
    t0 = time.time()
    _ensure_image(instance_id)
    d = make_ticket(instance_id)
    waits = 0
    while True:
        subprocess.run([sys.executable, "-m", "aie.pipeline", str(d)])
        st = ticket.load(d)
        if st["status"] != "paused":
            break
        if st["reason"] == "answer":
            _answer(d, instance_id)
        elif st["reason"] == "auth" and waits < AUTH_WAITS:
            waits += 1
            time.sleep(AUTH_WAIT_S)
        else:
            break
    subprocess.run(["docker", "rm", "-f", f"aie-{st['id']}"], capture_output=True)
    c = cost.write(d)
    g = grade({instance_id: _patch(d, st)}, run_id=f"aie-{instance_id}")[instance_id]
    resolved = g["resolved"]
    err = (d / "error.txt").read_text() if (d / "error.txt").exists() else ""
    if resolved:
        cat = None
    elif st["status"] == "paused" and st["reason"] in ("auth", "budget"):
        cat = st["reason"]
    elif "model gateway unreachable" in err:
        cat = "harness"
    elif resolved is None:
        cat = "grader"
    else:
        cat = "agent"
    row = {"instance_id": instance_id, "set": set_name, "resolved": resolved,
           "aie_outcome": st["outcome"] or f"paused:{st['reason']}",
           "questions_asked": _lines(d / "questions.jsonl"), "deepseek_usd": c["deepseek_usd"],
           "claude_usd": c["claude_usd"], "wall_s": round(time.time() - t0), "failure_category": cat,
           "ticket": st["id"]}
    f = OUT / "results.csv"
    new = not f.exists()
    with f.open("a", newline="") as fh:
        w = csv.DictWriter(fh, COLS)
        if new:
            w.writeheader()
        w.writerow(row)
    _free_image(instance_id)
    return row


def _free_image(iid):
    sets = OUT / "sets.json"
    if sets.exists() and len(local_images()) > MAX_IMAGES and iid not in json.loads(sets.read_text())["tune"]:
        subprocess.run(["docker", "rmi", "-f", image_name(iid)], capture_output=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", default="tune")
    ap.add_argument("--ids", nargs="*")
    ap.add_argument("--parallel", type=int, default=2)
    a = ap.parse_args()
    ids = a.ids or json.loads((OUT / "sets.json").read_text())[a.set]
    with ThreadPoolExecutor(a.parallel) as ex:
        for r in ex.map(lambda i: run_task(i, a.set), ids):
            print(r, flush=True)
