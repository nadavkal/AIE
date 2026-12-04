"""D4 scored walk: gold-grade the next order IDs, run AIE on each eligible one, stop at 50. Resumable, freeze-guarded."""
import csv
import hashlib
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import run
from .grade import gold
from .images import image_name

ROOT = Path(__file__).resolve().parent.parent
OUT = Path(__file__).parent / "out"
ORDER, GOLD, SETS = OUT / "order.json", OUT / "gold.csv", OUT / "sets.json"
SET = "scored"


def frozen() -> bool:
    return subprocess.run(["git", "-C", str(ROOT), "diff", "--quiet", "d4-freeze", "--", "src/aie", "prompts"]
                          ).returncode == 0


def docker_ok() -> bool:
    return subprocess.run(["docker", "info"], capture_output=True).returncode == 0


def _gold_rows():
    return list(csv.DictReader(GOLD.open())) if GOLD.exists() else []


def _order():
    return json.loads(ORDER.read_text())["ids"]


def candidates() -> list:
    seen = {r["instance_id"] for r in _gold_rows()}
    return [i for i in _order() if i not in seen]


def eligible() -> list:
    """Gold-resolving IDs outside the tuning set, in order."""
    tune = set(json.loads(SETS.read_text())["tune"])
    ok = {r["instance_id"] for r in _gold_rows() if r["gold_resolved"] == "True"}
    return [i for i in _order() if i in ok and i not in tune]


def _scored_rows():
    rows = list(csv.DictReader(run.RESULTS.open())) if run.RESULTS.exists() else []
    out = {}
    for r in rows:
        if r["set"] == SET:
            out.setdefault(r["instance_id"], []).append(r)
    return out


def _status(ids):
    """(todo, rerun): IDs with no scored row; IDs whose only row is a re-run category without its re-run yet."""
    rows = _scored_rows()
    todo = [i for i in ids if i not in rows]
    rerun = [(i, rows[i][0]["ticket"] or "(no ticket)") for i in ids if i in rows
             and not any(r["rerun_of"] for r in rows[i]) and rows[i][0]["failure_category"] in run.RERUN]
    return todo, rerun


def _drop_image(iid):
    with run.LOCK:
        run.ACTIVE.discard(iid)  # _ensure_image marked it in flight; _free_image skips in-flight images
    run._free_image(iid)


def _guard():
    if not frozen():
        sys.exit("scored: src/aie or prompts differ from d4-freeze; refusing to run")
    if not docker_ok():  # a down daemon would error every gold grade and exclude tasks for good
        _stop("docker is not reachable")


def _stop(why):
    """Outage ruling: an outage stops the walk (resumable), it is never recorded as data."""
    print(f"scored: STOP: {why}; fix it and restart (resumable)", flush=True)
    sys.exit(3)


def env_ok() -> bool:
    """Docker up, 9Router upstream answering, Claude CLI authenticated (one cheap haiku call)."""
    import tempfile
    import urllib.request
    from aie import config, roles
    if not docker_ok():
        return False
    try:
        url = config.load()["proxy"]["upstream"].rstrip("/") + "/v1/models"
        if urllib.request.urlopen(url, timeout=15).status != 200:
            return False
        roles.run_claude("probe", "ok", tempfile.gettempdir(), "claude-haiku-5-5", timeout_s=180,
                         extra_args=["--strict-mcp-config", "--restricted", "--setting-sources", ""])
    except (roles.AuthPaused, roles.RoleError, OSError) as e:
        print(f"scored: env check failed: {type(e).__name__}: {str(e)[:200]}", flush=True)
        return False
    return True


def _write_set(ids):
    sets = json.loads(SETS.read_text())
    sha = hashlib.sha256("\n".join(ids).encode()).hexdigest()
    if sets.get("scored") != ids:
        sets.update(scored=ids, scored_sha256=sha)
        SETS.write_text(json.dumps(sets, indent=1) + "\n")
        print(f"scored: scored set of {len(ids)} written to sets.json ({sha[:8]})", flush=True)


def _run(ids, parallel):
    """First runs, then (after an env check) the one re-run of harness/auth/grader rows, including ones left
    by a crash. Same rule as bench.run.main, with the outage circuit breaker in between."""
    _guard()
    todo, _ = _status(ids)
    run._migrate(run.RESULTS)
    with ThreadPoolExecutor(parallel) as ex:
        for r in ex.map(lambda i: run.run_task(i, SET), todo):
            print(r, flush=True)
        _, again = _status(ids)
        if not again:
            return
        if not env_ok():  # first rows stay; a restart re-runs them via _status
            _stop("environment check failed before re-runs")
        bad = []
        for r in ex.map(lambda x: run.run_task(x[0], SET, rerun_of=x[1]), again):
            print(r, flush=True)
            if r["failure_category"] in ("harness", "auth"):
                bad.append(r["instance_id"])
    if bad:
        _stop(f"re-run hit {bad} again (harness/auth)")


def main(target=50, parallel=2):
    if len(eligible()) >= target:
        _write_set(eligible()[:target])
    _run(eligible()[:target], parallel)  # resume: gold-eligible IDs with no final row yet
    todo = candidates()
    while len(eligible()) < target and todo:
        _guard()
        n = min(parallel, target - len(eligible()))  # never gold-grade past the 50th eligible task
        batch, todo = todo[:n], todo[n:]
        for iid in batch:
            try:
                run._ensure_image(iid)
            except Exception as e:  # the grader pulls on its own; a real failure shows up as a gold error
                print(f"scored: pull {iid} failed: {e}", flush=True)
        res = gold(batch, f"gold-scored-{batch[0]}")
        errs = [i for i in batch if res[i]["resolved"] is None]
        if errs:  # scoring ruling: one retry with a fresh run_id before exclusion
            res.update(gold(errs, f"gold-scored-{batch[0]}-retry"))
        errs = [i for i in batch if res[i]["resolved"] is None]
        if errs and len(errs) == len(batch):
            _stop(f"grader errored twice on the whole batch {batch}: {(str(res[batch[0]]['error']).strip().splitlines() or [''])[0][:200]}")
        if errs and not docker_ok():
            _stop("docker went down during gold grading")
        new = not GOLD.exists()
        with GOLD.open("a", newline="") as f:
            w = csv.writer(f)
            if new:
                w.writerow(["instance_id", "gold_resolved", "reason"])
            for i in batch:
                r = res[i]
                if r["resolved"]:
                    w.writerow([i, True, ""])
                elif r["resolved"] is None:
                    w.writerow([i, "error", "grader error twice: " + (str(r["error"]).strip().splitlines() or [""])[0]])
                else:
                    w.writerow([i, False, "gold patch did not resolve" + (f" ({r['error']})" if r["error"] else "")])
                f.flush()
        ok = [i for i in batch if res[i]["resolved"]]
        for i in batch:
            if i not in ok:
                _drop_image(i)
        print(f"scored: gold {batch} -> eligible {ok}; {len(eligible())}/{target}", flush=True)
        if len(eligible()) >= target:
            _write_set(eligible()[:target])
        _run(ok, parallel)  # run_task deletes each image after its task
    ids = eligible()[:target]
    left, rerun = _status(ids)
    if len(ids) == target and not left and not rerun:
        print(f"scored: {target}/{target} final rows", flush=True)
    else:
        print(f"scored: stopped at {len(ids)} eligible, {len(left)} without a row, {len(rerun)} awaiting re-run "
              f"(order exhausted: {not candidates()})", flush=True)


def _check():
    import tempfile
    global ORDER, GOLD, SETS, gold, frozen, docker_ok, env_ok
    real = {p: p.read_bytes() for p in (GOLD, run.RESULTS, SETS) if p.exists()}
    # real gold.csv: the walk starts at the first order ID after the tuning walk's last row
    ids, last = _order(), _gold_rows()[-1]["instance_id"]
    assert candidates()[0] == ids[ids.index(last) + 1], candidates()[:2]
    was = frozen()  # False after v3.2: the published score is from d4-freeze, and scored runs refuse newer code
    coder = ROOT / "src" / "aie" / "prompts" / "coder.md"
    orig = coder.read_bytes()
    try:
        coder.write_bytes(orig + b"\nthrowaway\n")
        assert not frozen()
    finally:
        coder.write_bytes(orig)
    assert frozen() == was

    # fake walk in a temp dir: tuning a,b; c done; d excluded; e eligible but crashed before AIE;
    # f has a lone harness row (crashed before its re-run)
    hdr = ",".join(run.COLS) + "\n"
    golds, runs, rmis = [], [], []
    verdict = {"g": True, "h": None, "i": True, "j": True, "k": True}  # h: grader error twice
    harness = {"g"}  # first run harness; re-run fine unless also in harness_again
    harness_again = set()
    env = {"ok": True, "docker": True}

    def setup():
        global ORDER, GOLD, SETS
        t = Path(tempfile.mkdtemp())
        ORDER, GOLD, SETS, run.RESULTS = t / "order.json", t / "gold.csv", t / "sets.json", t / "results.csv"
        ORDER.write_text(json.dumps({"ids": list("abcdefghijk")}))
        SETS.write_text(json.dumps({"tune": ["a", "b"], "tune_sha256": "x"}))
        GOLD.write_text("instance_id,gold_resolved,reason\na,True,\nb,True,\nc,True,\nd,False,x\ne,True,\nf,True,\n")
        run.RESULTS.write_text(hdr + "c,scored,True,,,,,,,T1,,,,z\nf,scored,,,,,,,harness,T2,,,,z\n"
                               + "c,tune,True,,,,,,,T0,,,,z\n")
        golds.clear(), runs.clear(), rmis.clear(), run.ACTIVE.clear()

    def exits(f):
        try:
            f()
        except SystemExit as e:
            return e.code
        return None

    gold = lambda b, rid: (golds.append((list(b), rid)),
                           {i: {"resolved": verdict[i], "error": None if verdict[i] is not None else "boom\nx"}
                            for i in b})[1]
    frozen = lambda: True
    docker_ok = lambda: env["docker"]
    env_ok = lambda: env["ok"]
    saved = run.run_task, run._ensure_image, run._free_image

    def fake_task(iid, s, rerun_of=""):
        bad = iid in (harness_again if rerun_of else harness)
        row = {"instance_id": iid, "set": s, "resolved": not bad, "failure_category": "harness" if bad else "",
               "ticket": f"T-{iid}-{len(runs)}", "rerun_of": rerun_of, "aie_commit": "z"}
        runs.append((iid, rerun_of))
        run._write(row)
        return row
    run.run_task, run._ensure_image, run._free_image = fake_task, lambda i: run.ACTIVE.add(i), rmis.append
    try:
        setup()
        main(target=6, parallel=2)
        # 6 = c,e,f + g,i,j; the batch at 5/6 takes only j, so k is never gold-graded
        assert [b for b, _ in golds] == [["g", "h"], ["h"], ["i", "j"]], golds
        assert golds[1][1] == "gold-scored-g-retry"
        assert runs[:4] == [("e", ""), ("f", "T2"), ("g", ""), ("g", "T-g-2")] and sorted(runs[4:]) == [
            ("i", ""), ("j", "")], runs
        assert rmis == ["h"] and not run.ACTIVE - {"g", "i", "j"}
        g = _gold_rows()
        assert [r["instance_id"] for r in g][6:] == ["g", "h", "i", "j"]
        assert (g[7]["gold_resolved"], g[7]["reason"]) == ("error", "grader error twice: boom")
        s = json.loads(SETS.read_text())
        assert s["tune"] == ["a", "b"] and s["scored"] == list("cefgij")
        assert s["scored_sha256"] == hashlib.sha256("\n".join("cefgij").encode()).hexdigest()
        n_gold, n_runs = len(golds), len(runs)
        main(target=6, parallel=2)  # restart after completion: nothing re-graded, nothing re-paid
        assert (len(golds), len(runs)) == (n_gold, n_runs)

        # outage in gold grading: the whole batch errors twice -> stop, gold.csv untouched
        setup()
        verdict.update(g=None)
        before = GOLD.read_bytes()
        assert exits(lambda: main(target=6)) == 3 and GOLD.read_bytes() == before
        assert [b for b, _ in golds] == [["g", "h"], ["g", "h"]]
        # one error with docker down -> stop, gold.csv untouched
        setup()
        verdict.update(g=True)
        gold_real = gold
        gold = lambda b, rid: (env.update(docker=False) if None in [verdict[i] for i in b] else None,
                               gold_real(b, rid))[1]
        before = GOLD.read_bytes()
        assert exits(lambda: main(target=6)) == 3 and GOLD.read_bytes() == before
        gold, env["docker"] = gold_real, True

        # env check fails before re-runs: e's first run happens, f's re-run does not
        setup()
        env["ok"] = False
        assert exits(lambda: main(target=6)) == 3 and runs == [("e", "")], runs
        env["ok"] = True
        main(target=6)  # restart: f's re-run happens now, e is not re-paid
        assert runs[1] == ("f", "T2") and runs.count(("e", "")) == 1

        # a re-run that hits harness again stops the walk
        setup()
        harness_again.add("f")
        assert exits(lambda: main(target=6)) == 3 and runs == [("e", ""), ("f", "T2")] and golds == []
        harness_again.clear()
    finally:
        run.run_task, run._ensure_image, run._free_image = saved
    assert all(p.read_bytes() == b for p, b in real.items())
    print("scored self-check ok")


if __name__ == "__main__":
    if sys.argv[1:] == ["--check"]:
        _check()
    elif sys.argv[1:]:
        sys.exit(f"usage: python -m bench.scored [--check]; got {sys.argv[1:]}")
    else:
        main()
