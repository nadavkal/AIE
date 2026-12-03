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
        sys.exit("scored: docker is not reachable; refusing to gold-grade")


def _run(ids, parallel):
    _guard()
    todo, rerun = _status(ids)
    if todo:
        run.main(todo, SET, parallel)  # first runs, then its one re-run of harness/auth/grader rows
    if rerun:  # crash between a first run and its re-run
        with ThreadPoolExecutor(parallel) as ex:
            for r in ex.map(lambda x: run.run_task(x[0], SET, rerun_of=x[1]), rerun):
                print(r, flush=True)


def main(target=50, parallel=2):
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
        new = not GOLD.exists()
        with GOLD.open("a", newline="") as f:
            w = csv.writer(f)
            if new:
                w.writerow(["instance_id", "gold_resolved", "reason"])
            for i in batch:
                r = res[i]
                if r["resolved"]:
                    w.writerow([i, True, ""])
                else:
                    w.writerow([i, r["resolved"] if r["resolved"] is not None else "error",
                                r["error"] or "gold patch did not resolve (network tests or environment)"])
                f.flush()
        ok = [i for i in batch if res[i]["resolved"]]
        for i in batch:
            if i not in ok:
                _drop_image(i)
        print(f"scored: gold {batch} -> eligible {ok}; {len(eligible())}/{target}", flush=True)
        _run(ok, parallel)  # run_task deletes each image after its task
    ids = eligible()[:target]
    todo, rerun = _status(ids)
    if len(ids) == target and not todo and not rerun:
        sets = json.loads(SETS.read_text())
        sets.update(scored=ids, scored_sha256=hashlib.sha256("\n".join(ids).encode()).hexdigest())
        SETS.write_text(json.dumps(sets, indent=1) + "\n")
        print(f"scored: {target}/{target} final rows; sets.json written", flush=True)
    else:
        print(f"scored: stopped at {len(ids)} eligible, {len(todo)} without a row, {len(rerun)} awaiting re-run "
              f"(order exhausted: {not todo and not candidates()})", flush=True)


def _check():
    import tempfile
    global ORDER, GOLD, SETS, gold, frozen, docker_ok
    real = {p: p.read_bytes() for p in (GOLD, run.RESULTS, SETS) if p.exists()}
    # real gold.csv: the walk starts at the first order ID after the tuning walk's last row
    ids, last = _order(), _gold_rows()[-1]["instance_id"]
    assert candidates()[0] == ids[ids.index(last) + 1], candidates()[:2]
    assert frozen()
    coder = ROOT / "prompts" / "coder.md"
    try:
        coder.write_text(coder.read_text() + "\nthrowaway\n")
        assert not frozen()
    finally:
        subprocess.run(["git", "-C", str(ROOT), "checkout", "--", "prompts/coder.md"], check=True)
    assert frozen()

    # fake walk in a temp dir: tuning a,b; c done; d excluded; e eligible but crashed before AIE;
    # f has a lone harness row (crashed before its re-run)
    t = Path(tempfile.mkdtemp())
    ORDER, GOLD, SETS, run.RESULTS = t / "order.json", t / "gold.csv", t / "sets.json", t / "results.csv"
    order = list("abcdefghijk")
    ORDER.write_text(json.dumps({"ids": order}))
    SETS.write_text(json.dumps({"tune": ["a", "b"], "tune_sha256": "x"}))
    GOLD.write_text("instance_id,gold_resolved,reason\na,True,\nb,True,\nc,True,\nd,False,x\ne,True,\nf,True,\n")
    hdr = ",".join(run.COLS) + "\n"
    run.RESULTS.write_text(hdr + "c,scored,True,,,,,,,T1,,,,z\nf,scored,,,,,,,harness,T2,,,,z\n"
                           + "c,tune,True,,,,,,,T0,,,,z\n")
    golds, runs, rmis = [], [], []
    verdict = {"g": True, "h": None, "i": True, "j": True, "k": True}  # h: harness error twice
    gold = lambda b, rid: (golds.append((list(b), rid)), {i: {"resolved": verdict[i], "error": None} for i in b})[1]
    frozen = docker_ok = lambda: True
    saved = run.run_task, run._ensure_image, run._free_image

    def fake_task(iid, s, rerun_of=""):
        row = {"instance_id": iid, "set": s, "resolved": iid != "g", "failure_category": "harness" if iid == "g"
               else "", "ticket": f"T-{iid}-{len(runs)}", "rerun_of": rerun_of, "aie_commit": "z"}
        runs.append((iid, rerun_of))
        run._write(row)
        return row
    run.run_task, run._ensure_image, run._free_image = fake_task, lambda i: run.ACTIVE.add(i), rmis.append
    try:
        main(target=6, parallel=2)
        # 6 = c,e,f + g,i,j; the batch at 5/6 takes only j, so k is never gold-graded
        assert [b for b, _ in golds] == [["g", "h"], ["h"], ["i", "j"]], golds
        assert golds[1][1] == "gold-scored-g-retry"
        assert runs[:4] == [("e", ""), ("f", "T2"), ("g", ""), ("g", "T-g-2")] and sorted(runs[4:]) == [
            ("i", ""), ("j", "")], runs
        assert rmis == ["h"] and not run.ACTIVE - {"g", "i", "j"}
        assert [r["instance_id"] for r in _gold_rows()][6:] == ["g", "h", "i", "j"]
        assert _gold_rows()[7]["gold_resolved"] == "error"
        s = json.loads(SETS.read_text())
        assert s["tune"] == ["a", "b"] and s["scored"] == list("cefgij")
        assert s["scored_sha256"] == hashlib.sha256("\n".join("cefgij").encode()).hexdigest()
        n_gold, n_runs = len(golds), len(runs)
        main(target=6, parallel=2)  # restart after completion: nothing re-graded, nothing re-paid
        assert (len(golds), len(runs)) == (n_gold, n_runs)
    finally:
        run.run_task, run._ensure_image, run._free_image = saved
    assert all(p.read_bytes() == b for p, b in real.items())
    print("scored self-check ok")


if __name__ == "__main__":
    if sys.argv[1:] == ["--check"]:
        _check()
        sys.exit()
    main()
