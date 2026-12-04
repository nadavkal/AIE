"""v3.3 tune2: gold-grade order.json IDs that gold.csv never graded, keep the first 40 resolving ones.
Writes only gold2.csv and tune2.json (the published gold.csv / sets.json stay untouched). Resumable."""
import csv
import hashlib
import json
import subprocess
import sys

from .images import local_images
from .scored import GOLD, ORDER, OUT, SETS

GOLD2, TUNE2, N, BATCH = OUT / "gold2.csv", OUT / "tune2.json", 40, 10


def todo(order, graded, used):
    return [i for i in order if i not in graded and i not in used]


def pick(order, rows, used, n=N):
    ok = {r["instance_id"] for r in rows if r["gold_resolved"] == "True"}
    ids = [i for i in order if i in ok][:n]
    assert not set(ids) & used, "tune2 overlaps tune/scored"
    return ids


def main():
    from .grade import gold
    from .images import prefetch
    order = json.loads(ORDER.read_text())["ids"]
    sets = json.loads(SETS.read_text())
    used = set(sets["tune"]) | set(sets["scored"])
    graded = {r["instance_id"] for r in csv.DictReader(GOLD.open())}
    rows = list(csv.DictReader(GOLD2.open())) if GOLD2.exists() else []
    new = not GOLD2.exists()
    with GOLD2.open("a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["instance_id", "gold_resolved", "reason"])
        left = todo(order, graded | {r["instance_id"] for r in rows}, used)
        while len(pick(order, rows, used)) < N and left:
            for img in local_images():  # graded images go; rmi fails harmlessly on ones in use
                subprocess.run(["docker", "rmi", img], capture_output=True)
            batch, left = left[:BATCH], left[BATCH:]
            prefetch(batch, max_on_disk=BATCH, log=OUT / "pull_log2.csv")
            res = gold(batch, f"gold2-{batch[0]}")
            errs = [i for i in batch if res[i]["resolved"] is None]
            if errs:  # one retry on harness errors, as in gold.py
                res.update(gold(errs, f"gold2-{batch[0]}-retry"))
            for i in batch:
                r = res[i]["resolved"]
                row = [i, r if r is not None else "error", res[i]["error"] or ("" if r else "gold patch did not resolve")]
                w.writerow(row)
                rows.append(dict(zip(["instance_id", "gold_resolved", "reason"], map(str, row))))
            f.flush()
    for img in local_images():
        subprocess.run(["docker", "rmi", img], capture_output=True)
    ids = pick(order, rows, used)
    if len(ids) == N:
        TUNE2.write_text(json.dumps({"ids": ids, "sha256": hashlib.sha256("\n".join(ids).encode()).hexdigest()},
                                    indent=1) + "\n")
    print(f"tune2 {len(ids)}/{N}")


if __name__ == "__main__":
    if sys.argv[1:] == ["--check"]:
        order = ["a", "b", "c", "d", "e"]
        assert todo(order, {"a"}, {"b"}) == ["c", "d", "e"]
        rows = [{"instance_id": i, "gold_resolved": g} for i, g in (("e", "True"), ("c", "False"), ("d", "True"))]
        assert pick(order, rows, {"a"}, 1) == ["d"]  # order.json order, not grading order
        try:
            pick(order, rows, {"d"}, 2)
            raise SystemExit("overlap not caught")
        except AssertionError:
            pass
        print("tune2 self-check ok")
        sys.exit()
    main()
