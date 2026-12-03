"""Gold filter: walk order.json, grade the gold patch, freeze the first 20 resolving tasks as the tuning set."""
import csv
import hashlib
import json
import subprocess
from pathlib import Path

from bench.grade import gold
from bench.images import local_images, prefetch

OUT = Path(__file__).parent / "out"
CSV = OUT / "gold.csv"
MAX_IMAGES = 10


def _rows():
    return list(csv.DictReader(CSV.open())) if CSV.exists() else []


def main(target_tune: int = 20):
    ids = json.loads((OUT / "order.json").read_text())["ids"]
    rows = _rows()
    seen = {r["instance_id"] for r in rows}
    tune = [r["instance_id"] for r in rows if r["gold_resolved"] == "True"]
    new = not CSV.exists()
    with CSV.open("a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["instance_id", "gold_resolved", "reason"])
        todo = [i for i in ids if i not in seen]
        while len(tune) < target_tune and todo:
            # free disk: graded images go too (re-pulls are fast); rmi fails, harmlessly, on images a container still uses
            for img in local_images():
                subprocess.run(["docker", "rmi", img], capture_output=True)
            batch, todo = todo[:MAX_IMAGES], todo[MAX_IMAGES:]
            prefetch(batch, max_on_disk=MAX_IMAGES)
            res = gold(batch, f"gold-{batch[0]}")
            errs = [i for i in batch if res[i]["resolved"] is None]
            if errs:  # scoring ruling: a harness error is retried once (fresh run_id) before exclusion
                res.update(gold(errs, f"gold-{batch[0]}-retry"))
            for i in batch:
                r = res[i]
                if r["resolved"]:
                    tune.append(i)
                    w.writerow([i, True, ""])
                else:
                    w.writerow([i, r["resolved"] if r["resolved"] is not None else "error",
                                r["error"] or "gold patch did not resolve (network tests or environment)"])
                f.flush()
                if len(tune) >= target_tune:
                    break
    tune = tune[:target_tune]
    if len(tune) == target_tune:
        sha = hashlib.sha256("\n".join(tune).encode()).hexdigest()
        (OUT / "sets.json").write_text(json.dumps({"tune": tune, "tune_sha256": sha}, indent=1) + "\n")
    print(f"tune {len(tune)}/{target_tune}")


if __name__ == "__main__":
    main()
