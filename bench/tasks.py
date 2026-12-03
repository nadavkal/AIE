"""Ambig-SWE task loading and the committed, seeded task order."""
import hashlib
import json
import functools
import random
import shutil
import subprocess
from pathlib import Path

HERE = Path(__file__).parent
SEED = 20261203


def load_tasks(path=HERE / "data" / "summ.xlsx"):
    import openpyxl
    ws = openpyxl.load_workbook(path, read_only=True).active
    rows = ws.iter_rows(values_only=True)
    header = next(rows)
    return [dict(zip(header, r)) for r in rows if r and r[0]]


@functools.lru_cache(maxsize=None)
def _all():
    return {t["instance_id"]: t for t in load_tasks()}


def task(instance_id):
    return _all()[instance_id]


def extract_repo(instance_id, dest):
    """Copy the image's /testbed to dest (host copy: read-only snapshot source + base_sha)."""
    from .images import image_name
    dest = Path(dest)
    if dest.exists():
        shutil.rmtree(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    cid = subprocess.run(["docker", "create", "--platform", "linux/amd64", image_name(instance_id)],
                         check=True, capture_output=True, text=True).stdout.strip()
    try:
        subprocess.run(["docker", "cp", f"{cid}:/testbed", str(dest)], check=True, capture_output=True)
    finally:
        subprocess.run(["docker", "rm", cid], capture_output=True)
    shutil.rmtree(dest / ".git" / "hooks", ignore_errors=True)
    def rev(r):
        return subprocess.run(["git", "-C", str(dest), "rev-parse", r], check=True,
                              capture_output=True, text=True).stdout.strip()
    base = task(instance_id)["base_commit"]
    # images add one mode-only "SWE-bench" setup commit on top of base_commit; drop it
    if rev("HEAD") != base and rev("HEAD^") == base:
        subprocess.run(["git", "-C", str(dest), "reset", "--hard", "-q", base], check=True)
    if rev("HEAD") != base:
        raise RuntimeError(f"{instance_id}: /testbed HEAD {rev('HEAD')} != base_commit {base}")
    return dest


def make_ticket(instance_id):
    from aie import ticket
    from .images import image_name
    repo = extract_repo(instance_id, Path.home() / ".aie" / "work" / "bench-repos" / instance_id)
    d = ticket.new(task(instance_id)["problem_statement"], repo, mode="bench", budget=1.0)
    st = ticket.load(d)
    st["bench"] = {"instance_id": instance_id, "image": image_name(instance_id),
                   "claude_bin": str(Path.home() / ".aie" / "bin" / "claude-linux-x64")}
    ticket.save(d, st)
    return d


def make_order(ids, seed=SEED):
    order = sorted(ids)
    random.Random(seed).shuffle(order)
    return order


def order_sha(ids):
    return hashlib.sha256("\n".join(ids).encode()).hexdigest()


def _check(iid):
    t = task(iid)
    d = make_ticket(iid)
    from aie import ticket
    st = ticket.load(d)
    assert st["mode"] == "bench" and st["base_sha"] == t["base_commit"], st
    needles = [t["original_issue"][:60]]
    added = [l[1:] for l in t["patch"].splitlines() if l.startswith("+") and not l.startswith("+++")]
    needles += sorted(added, key=len)[-2:]  # longest added lines are the most distinctive
    for n in needles:
        assert subprocess.run(["grep", "-rF", "--", n, str(d)], capture_output=True).returncode == 1, f"LEAK {n!r} in ticket"
    # added lines may legitimately exist pre-fix in the repo, so test the repo for the applied fix instead
    assert subprocess.run(["grep", "-rF", "--", needles[0], st["repo"]], capture_output=True).returncode == 1
    r = subprocess.run(["git", "-C", st["repo"], "apply", "-R", "--check", "-"], input=t["patch"], text=True, capture_output=True)
    assert r.returncode != 0, "gold patch already applied in repo copy"
    assert not (Path(st["repo"]) / ".git" / "hooks").exists()
    print("ok", d, st["bench"])


if __name__ == "__main__":
    import sys
    if sys.argv[1:2] == ["--check"]:
        _check(sys.argv[2])
        sys.exit()
    ids = make_order([t["instance_id"] for t in load_tasks()])
    assert len(ids) == len(set(ids)) == 500, len(ids)
    out = {"seed": SEED, "ids": ids, "sha256": order_sha(ids)}
    (HERE / "out" / "order.json").write_text(json.dumps(out, indent=1) + "\n")
    print(out["sha256"], ids[:3])
