"""SWE-bench Pro v1 (public, 731 tasks) adapter: tickets, images, history cleanup, official local grading.
Usage: python -m bench.pro order | sanity N | run N [--parallel 2] [--out FILE] [--from K] | score N FILE [--from K] | --check
Writes only bench/out/pro_*. The Ambig-SWE files stay untouched."""
import ast
import csv
import hashlib
import json
import random
import re
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).parent
OUT, DATA = HERE / "out", HERE / "data" / "pro_v1.json"
VENDOR = HERE / "vendor" / "SWE-bench_Pro-os"
VENDOR_COMMIT = "66f92766bba642462d4bbe5479e83f91f9211862"
VENV_PY = HERE / "vendor" / ".venv" / "bin" / "python"
HF_REV = "2d52cb3df914a3fcf80c7f66738b3a88ae37fc50"
SEED = 20261204
ORDER, SANITY = OUT / "pro_order.json", OUT / "pro_sanity.csv"
COST_STOP = 1.0  # operator rule: stop the trial when the average proxy spend (DeepSeek + Haiku coder) per task passes $1
BUDGET = 2.0  # per ticket; AIE's local default

# One-time cleanup of /app in a fresh container: v1 images ship the full upstream history, including the fixing
# commit. Keep only HEAD (= base_commit) and its ancestors, drop every ref, stash, reflog and hook, then gc so newer
# objects are gone. Untracked files already in the image (e.g. redis data) go to info/exclude, so they never
# enter a patch. The config is reset so no remote or core.* setting survives.
PREP = r"""set -e
cd /app
git status --porcelain --untracked-files=normal | sed -n 's/^?? //p' >> .git/info/exclude
git checkout -q --detach HEAD
git for-each-ref --format='%(refname)' | while read -r r; do git update-ref --no-deref -d "$r"; done
git stash clear 2>/dev/null || true
rm -rf .git/hooks .git/logs .git/FETCH_HEAD .git/ORIG_HEAD .git/MERGE_HEAD .git/refs/original
printf '[core]\n\trepositoryformatversion = 0\n\tfilemode = true\n\tbare = false\n' > .git/config
git reflog expire --expire=now --all
git gc -q --prune=now
"""


def leak_cmd(base, fix):
    """Fails (exit 1) if the fixing commit or any commit not an ancestor of base is still reachable or stored."""
    return (f"cd /app && test \"$(git rev-parse HEAD)\" = {base} && ! git cat-file -e {fix}^{{commit}} 2>/dev/null"
            f" && test \"$(git rev-list --all | wc -l)\" = \"$(git rev-list {base} | wc -l)\"")


def rows():
    if not DATA.exists():
        from datasets import load_dataset
        ds = load_dataset("ScaleAI/SWE-bench_Pro", "v1", split="test", revision=HF_REV)
        DATA.parent.mkdir(exist_ok=True)
        DATA.write_text(json.dumps(list(ds)))
    return {r["instance_id"]: r for r in json.loads(DATA.read_text())}


def task(iid):
    return rows()[iid]


def fix_commit(iid):
    return re.search(r"-([0-9a-f]{40})(?:-v|$)", iid).group(1)  # instance_<org>__<repo>-<fix sha>[-v<...>]


def image_name(iid):
    return f"jefzda/sweap-images:{task(iid)['dockerhub_tag']}"


def claude_bin(iid) -> Path:
    """The glibc claude build, or the musl one for Alpine-based images (bench.claude_bin --musl installs it)."""
    from .claude_bin import DEST, DEST_MUSL
    musl = _docker("run", "--rm", "--network", "none", "--platform", "linux/amd64", "--entrypoint", "sh",
                   image_name(iid), "-c", "test -e /lib/ld-musl-x86_64.so.1").returncode == 0
    return DEST_MUSL if musl else DEST


def ticket_text(r):
    unq = lambda s: json.loads(s) if s.startswith('"') else s  # some fields are JSON-quoted strings
    return (f"{unq(r['problem_statement']).strip()}\n\n## Requirements\n{unq(r['requirements']).strip()}\n\n"
            f"## Interface\n{unq(r['interface']).strip()}\n")


def make_order(ids, seed=SEED):
    order = sorted(ids)
    random.Random(seed).shuffle(order)
    return order


def _docker(*a, **kw):
    return subprocess.run(["docker", *a], capture_output=True, text=True, **kw)


def clean_git(iid, dest=None, claude_bin=None) -> dict:
    """Run PREP + the leak check in a fresh container. Optionally copy the cleaned .git to dest and check that the
    Linux claude binary starts in this image. Returns {"leak": "", "claude": ""} ("" = ok, else the problem)."""
    r = task(iid)
    mount = ["-v", f"{Path(claude_bin).resolve()}:/usr/local/bin/claude:ro"] if claude_bin else []
    name = f"aie-pro-prep-{iid[-12:]}"
    _docker("rm", "-f", name)
    _docker("run", "-d", "--platform", "linux/amd64", "--network", "none", "--name", name, *mount,
            "--entrypoint", "sleep", image_name(iid), "infinity", check=True)
    try:
        p = _docker("exec", name, "bash", "-c", PREP)
        if p.returncode:
            return {"leak": f"prep failed: {p.stderr[-200:]}", "claude": "not checked"}
        leak = "" if _docker("exec", name, "bash", "-c", leak_cmd(r["base_commit"], fix_commit(iid))).returncode == 0 \
            else "fix commit or newer history still reachable"
        out = {"leak": leak, "claude": "not checked"}
        if claude_bin:
            v = _docker("exec", name, "claude", "--version")
            out["claude"] = "" if v.returncode == 0 else f"exit {v.returncode}: {(v.stderr or v.stdout)[-150:]}"
        if dest is not None:
            import shutil
            dest = Path(dest)
            shutil.rmtree(dest, ignore_errors=True)
            dest.mkdir(parents=True)
            _docker("cp", f"{name}:/app/.git", str(dest / ".git"), check=True)  # history only: snapshots clone it
        return out
    finally:
        _docker("rm", "-f", name)


# NodeBB tests need Redis, as the official run_scripts' prepare_test_environment starts it (npm install there skipped:
# deps are in the image). config.json only where the image has none, with the official script's test values.
NODEBB_SETUP = ("{ redis-cli ping >/dev/null 2>&1 || redis-server --daemonize yes --protected-mode no --appendonly yes "
                ">/dev/null; } && until redis-cli ping >/dev/null 2>&1; do sleep 1; done && mkdir -p logs && "
                "touch logs/output.log && { [ -f config.json ] || echo '{\"url\":\"http://localhost:4568\",\"secret\":"
                "\"test-secret\",\"database\":\"redis\",\"redis\":{\"host\":\"127.0.0.1\",\"port\":6379,\"password\":"
                "\"\",\"database\":1},\"test_database\":{\"host\":\"127.0.0.1\",\"port\":\"6379\",\"password\":\"\","
                "\"database\":\"1\"},\"port\":\"4568\"}' > config.json; }")


def make_ticket(iid):
    from aie import pipeline, ticket
    repo = Path.home() / ".aie" / "work" / "bench-repos" / iid
    chk = clean_git(iid, dest=repo)
    if chk["leak"]:
        raise RuntimeError(f"{iid}: {chk['leak']}")  # a harness row, never scored
    d = ticket.new(ticket_text(task(iid)), str(repo), mode="bench", budget=BUDGET)
    st = ticket.load(d)
    assert st["base_sha"] == task(iid)["base_commit"], st["base_sha"]
    st["ask_rounds"] = 2  # operator ruling: no questions on Pro (no reporter; other agents can't ask either)
    st["bench"] = {"instance_id": iid, "image": image_name(iid), "workdir": "/app",
                   "setup": NODEBB_SETUP if "__NodeBB-" in iid else "", "path": None,
                   "prep": PREP, "claude_bin": str(claude_bin(iid)), "check_network": True}
    ticket.save(d, st)
    (d / "review_gaps.json").write_text(json.dumps([pipeline.NO_MORE_ASKS]))
    return d


def grade(preds: dict, run_id: str) -> dict:
    """Official v1 grading (vendored swe_bench_pro_eval.py, local Docker). Resolved = every fail_to_pass and
    pass_to_pass test PASSED, as the script itself decides. No output.json = harness error (None), not a fail."""
    out_dir = (HERE / "logs" / "pro" / run_id).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "samples.jsonl").write_text("".join(json.dumps(task(i)) + "\n" for i in preds))
    (out_dir / "patches.json").write_text(json.dumps(
        [{"instance_id": i, "patch": p, "prefix": "aie"} for i, p in preds.items()]))
    p = subprocess.run([str(VENV_PY), "swe_bench_pro_eval.py", "--raw_sample_path", str(out_dir / "samples.jsonl"),
                        "--patch_path", str(out_dir / "patches.json"), "--output_dir", str(out_dir),
                        "--scripts_dir", "run_scripts", "--use_local_docker", "--docker_platform", "linux/amd64",
                        "--num_workers", "1", "--dockerhub_username", "jefzda", "--redo"],
                       cwd=VENDOR, capture_output=True, text=True)
    (out_dir / "eval.log").write_text(p.stdout[-20000:] + "\n--- stderr\n" + p.stderr[-20000:])
    res = {}
    for i in preds:
        f = out_dir / i / "aie_output.json"
        if not f.exists():
            res[i] = {"resolved": None, "error": f"no output.json (eval rc={p.returncode})"}
            continue
        passed = {t["name"] for t in json.loads(f.read_text())["tests"] if t["status"] == "PASSED"}
        need = set(ast.literal_eval(task(i)["fail_to_pass"])) | set(ast.literal_eval(task(i)["pass_to_pass"]))  # as the script
        res[i] = {"resolved": need <= passed, "error": None}
    return res


def order():
    ids = make_order(rows())
    ORDER.write_text(json.dumps({"seed": SEED, "hf_rev": HF_REV, "ids": ids,
                                 "sha256": hashlib.sha256("\n".join(ids).encode()).hexdigest()}, indent=1) + "\n")
    print(f"{len(ids)} ids, first: {ids[:3]}")


def _ids(n, start=1):
    """Order IDs start..n (1-based, inclusive)."""
    return json.loads(ORDER.read_text())["ids"][start - 1:n]


def _last_rows(path) -> dict:
    """instance_id -> its last row (a resumed run appends; the last row is the final one)."""
    return {r["instance_id"]: r for r in csv.DictReader(path.open())} if path.exists() else {}


def _done(path) -> set:
    """IDs with a final row; harness/auth/grader rows run again (run.RERUN)."""
    return {i for i, r in _last_rows(path).items() if r.get("failure_category") not in ("harness", "auth", "grader")}


def sanity(n):
    """$0 model spend: gold patch resolves, empty patch does not, history is clean, claude starts in the image.
    Resumable: appends, skips IDs already checked."""
    have, new = _last_rows(SANITY), not SANITY.exists()
    with SANITY.open("a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["instance_id", "language", "gold_resolved", "empty_resolved", "leak", "claude", "error"])
        pre = set(_docker("images", "--format", "{{.Repository}}:{{.Tag}}").stdout.split())
        for i in [i for i in _ids(n) if i not in have]:
            r = task(i)
            _docker("pull", "-q", "--platform", "linux/amd64", image_name(i))
            chk = clean_git(i, claude_bin=claude_bin(i))
            g = grade({i: r["patch"]}, f"gold-{i[-20:]}")[i]
            e = grade({i: ""}, f"empty-{i[-20:]}")[i]
            w.writerow([i, r["repo_language"], g["resolved"], e["resolved"], chk["leak"], chk["claude"],
                        g["error"] or e["error"] or ""])
            f.flush()
            print(i, r["repo_language"], "gold", g["resolved"], "empty", e["resolved"], chk, flush=True)
            if not _keep(image_name(i), pre):  # an image already on disk may be another job's
                _docker("rmi", image_name(i))


def proxy_usd(row: dict) -> float:
    """What went through AIE's proxy for this row's ticket: DeepSeek and the Haiku coder."""
    from aie import config, cost
    u = config.home() / "tickets" / (row.get("ticket") or "-") / "usage.jsonl"
    return cost.deepseek_usd(u) + cost.deepseek_usd(u, claude=True)


def run_trial(n, parallel=2, out=OUT / "pro_trial.csv", only="", start=1):
    """AIE on order IDs start..n that passed sanity (and contain one of the comma-separated `only`).
    Stops starting new tasks once avg cost > COST_STOP."""
    from . import run
    # ponytail: swap run.py's task hooks to Pro; a suite object if a third benchmark ever comes
    run.image_name, run.make_ticket, run.grade, run.WORKDIR, run.RESULTS = image_name, make_ticket, grade, "/app", out
    ok = {r["instance_id"] for r in csv.DictReader(SANITY.open())
          if r["gold_resolved"] == "True" and r["empty_resolved"] == "False" and not r["leak"] and not r["claude"]}
    done = _done(out)  # resume: finished IDs are skipped
    ids = [i for i in _ids(n, start) if i in ok and i not in done and any(o in i for o in only.split(","))]
    stop, lock, costs = threading.Event(), threading.Lock(), []
    pre = set(_docker("images", "--format", "{{.Repository}}:{{.Tag}}").stdout.split())
    free = run._free_image
    # operator rule: an image already on disk may belong to another job; only images this run pulled are deleted
    run._free_image = lambda i: None if _keep(image_name(i), pre) else free(i)

    def one(i):
        if stop.is_set():
            return None
        row = run.run_task(i, "pro_trial")
        if row.get("failure_category") in run.RERUN:
            row = run.run_task(i, "pro_trial", rerun_of=row.get("ticket") or "(no ticket)")
        with lock:
            costs.append(proxy_usd(row))  # planner/reviewers: reported, capped per ticket by the budget, not counted here
            if sum(costs) / len(costs) > COST_STOP:
                stop.set()
        print(row, flush=True)
        return row

    with ThreadPoolExecutor(parallel) as ex:
        list(ex.map(one, ids))
    print(f"done {len(costs)}/{len(ids)}, avg ${sum(costs) / max(len(costs), 1):.2f}" +
          (" (stopped: cost)" if stop.is_set() else ""))


def _keep(img, pre) -> bool:
    return img.removeprefix("docker.io/") in {p.removeprefix("docker.io/") for p in pre}


def score(n, path, start=1):
    """Headline = resolved / (n - start + 1) over order IDs start..n. Missing, sanity-failed or harness rows count as not
    resolved and are listed, so nothing leaves the denominator."""
    ids, rows_, san = _ids(n, start), _last_rows(Path(path)), _last_rows(SANITY)
    res = [i for i in ids if rows_.get(i, {}).get("resolved") == "True"]
    missing = [i for i in ids if i not in rows_]
    mr = [i for i in ids if rows_.get(i, {}).get("aie_outcome") == "merge_ready"]
    out = {"n": len(ids), "resolved": len(res), "missing": missing,
           "sanity_failed": [i for i in ids if i in san and not (san[i]["gold_resolved"] == "True" and
                                                                san[i]["empty_resolved"] == "False")],
           "merge_ready": len(mr), "merge_ready_resolved": len(set(mr) & set(res)),
           "outcomes": {}, "by_lang": {},
           "deepseek_usd": round(sum(float(r.get("deepseek_usd") or 0) for r in rows_.values() if r["instance_id"] in ids), 4),
           "claude_usd": round(sum(float(r.get("claude_usd") or 0) for r in rows_.values() if r["instance_id"] in ids), 2)}
    for i in ids:
        o = rows_.get(i, {}).get("aie_outcome") or "not run"
        out["outcomes"][o] = out["outcomes"].get(o, 0) + 1
        lang = san.get(i, {}).get("language") or "?"
        a, b = out["by_lang"].get(lang, (0, 0))
        out["by_lang"][lang] = (a + (i in res), b + 1)
    return out


def _check():
    import tempfile
    sys.path.insert(0, str(VENDOR))
    from helper_code.image_uri import get_dockerhub_image_uri
    sys.path.pop(0)
    rs = rows()
    assert len(rs) == 731
    for i, r in list(rs.items())[:731]:  # our image name == the grader's
        assert image_name(i) == get_dockerhub_image_uri(i, "jefzda", r["repo"]), i
        assert len(fix_commit(i)) == 40 and r["base_commit"] != fix_commit(i), i
    assert make_order(rs) == make_order(list(reversed(list(rs)))) and len(set(make_order(rs))) == 731
    r = rs[make_order(rs)[0]]
    t = ticket_text(r)
    assert "## Requirements" in t and "## Interface" in t and not t.startswith('"')
    added = [l[1:] for p in (r["patch"], r["test_patch"]) for l in p.splitlines()
             if l.startswith("+") and not l.startswith("+++") and len(l) > 30]
    assert not any(a in t for a in added), "gold/test patch line in the ticket"
    # PREP + leak check on a throwaway repo: a newer commit on a branch and a stash must be gone afterwards
    with tempfile.TemporaryDirectory() as tmp:
        g = lambda *a: subprocess.run(["git", "-C", tmp + "/app", "-c", "user.name=t", "-c", "user.email=t@t", *a],
                                      check=True, capture_output=True, text=True).stdout.strip()
        Path(tmp, "app").mkdir()
        g("init", "-q"); Path(tmp, "app", "a").write_text("1"); g("add", "a"); g("commit", "-qm", "base")
        base = g("rev-parse", "HEAD")
        g("checkout", "-qb", "fix"); Path(tmp, "app", "a").write_text("2"); g("commit", "-qam", "fix")
        fix = g("rev-parse", "HEAD")
        g("checkout", "-q", base); Path(tmp, "app", "junk").write_text("x")
        g("symbolic-ref", "refs/remotes/origin/HEAD", "refs/heads/fix")  # a symref whose target goes first
        leak = leak_cmd(base, fix).replace("cd /app", f"cd {tmp}/app")
        assert subprocess.run(["bash", "-c", leak]).returncode != 0  # leak present before cleanup
        assert subprocess.run(["bash", "-c", PREP.replace("cd /app", f"cd {tmp}/app")]).returncode == 0
        assert subprocess.run(["bash", "-c", leak]).returncode == 0, "leak survived PREP"
        assert "junk" in Path(tmp, "app", ".git", "info", "exclude").read_text()
    # cost stop counts the Haiku coder as well as DeepSeek
    with tempfile.TemporaryDirectory() as tmp:
        import os
        old, os.environ["AIE_HOME"] = os.environ.get("AIE_HOME"), tmp
        u = Path(tmp, "tickets", "t1"); u.mkdir(parents=True)
        mtok = {"input_tokens": 1_000_000, "output_tokens": 1_000_000}
        u.joinpath("usage.jsonl").write_text(json.dumps({"model": "claude-haiku-5-5", "usage": mtok}) + "\n" +
                                             json.dumps({"model": "openrouter/deepseek/x", "usage": mtok}) + "\n")
        assert abs(proxy_usd({"ticket": "t1"}) - 0.82) < 1e-9, proxy_usd({"ticket": "t1"})  # Haiku 0.60 + DeepSeek 0.22
        assert proxy_usd({"ticket": ""}) == 0.0
        os.environ.pop("AIE_HOME") if old is None else os.environ.__setitem__("AIE_HOME", old)
    # resume + score on synthetic rows: last row wins, harness reruns, denominator stays n
    with tempfile.TemporaryDirectory() as tmp:
        global ORDER, SANITY
        o, s_ = ORDER, SANITY
        ORDER, SANITY = Path(tmp, "o.json"), Path(tmp, "s.csv")
        ORDER.write_text(json.dumps({"ids": ["a", "b", "c", "d"]}))
        SANITY.write_text("instance_id,language,gold_resolved,empty_resolved,leak,claude,error\n"
                          "a,go,True,False,,,\nb,js,True,False,,,\nc,go,False,False,,,\n")
        f = Path(tmp, "r.csv")
        f.write_text("instance_id,resolved,aie_outcome,failure_category,deepseek_usd,claude_usd\n"
                     "a,False,blocked,harness,0,0\na,True,merge_ready,,0.1,1\nb,False,merge_ready,harness,0,0\n")
        assert _done(f) == {"a"}, _done(f)
        sc = score(4, f)
        assert sc["n"] == 4 and sc["resolved"] == 1 and sc["missing"] == ["c", "d"] and sc["sanity_failed"] == ["c"]
        assert sc["merge_ready"] == 2 and sc["merge_ready_resolved"] == 1 and sc["by_lang"]["go"] == (1, 2)
        ORDER, SANITY = o, s_
    assert _keep("jefzda/sweap-images:x", {"docker.io/jefzda/sweap-images:x"}) and not _keep("jefzda/sweap-images:y", {"jefzda/sweap-images:x"})
    print("pro self-check ok")


if __name__ == "__main__":
    cmd = sys.argv[1:2]
    if cmd == ["--check"]:
        _check()
    elif cmd == ["order"]:
        order()
    elif cmd == ["sanity"]:
        sanity(int(sys.argv[2]))
    elif cmd == ["run"]:
        a = sys.argv[3:]
        opt = lambda k, d: a[a.index(k) + 1] if k in a else d
        run_trial(int(sys.argv[2]), int(opt("--parallel", 2)), out=Path(opt("--out", OUT / "pro_trial.csv")),
                  only=opt("--only", ""), start=int(opt("--from", 1)))
    elif cmd == ["score"]:
        a = sys.argv[4:]
        start = int(a[a.index("--from") + 1]) if "--from" in a else 1
        print(json.dumps(score(int(sys.argv[2]), sys.argv[3], start), indent=1))
    else:
        sys.exit(__doc__)
