"""Pre-pull SWE-bench task images in the committed order, logging throughput."""
import csv
import json
import subprocess
import time
from pathlib import Path

OUT = Path(__file__).parent / "out"


def image_name(instance_id):
    return f"swebench/sweb.eval.x86_64.{instance_id.replace('__', '_1776_')}:latest".lower()


def local_images():
    r = subprocess.run(["docker", "images", "--format", "{{.Repository}}:{{.Tag}}"],
                       capture_output=True, text=True, check=True)
    return {l for l in r.stdout.split() if l.startswith("swebench/sweb.eval.")}


def prefetch(ids, max_on_disk=10, log=OUT / "pull_log.csv"):
    new = not log.exists()
    with log.open("a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["instance_id", "start", "seconds", "ok"])
        for iid in ids:
            have = local_images()
            if image_name(iid) in have:
                continue
            if len(have) >= max_on_disk:
                return
            t0 = time.time()
            ok = subprocess.run(["docker", "pull", "-q", "--platform", "linux/amd64", image_name(iid)],
                                capture_output=True).returncode == 0
            w.writerow([iid, time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t0)), round(time.time() - t0), ok])
            f.flush()


if __name__ == "__main__":
    assert image_name("psf__requests-2317") == "swebench/sweb.eval.x86_64.psf_1776_requests-2317:latest"
    prefetch(json.loads((OUT / "order.json").read_text())["ids"])
