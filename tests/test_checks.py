import os
import shutil
import subprocess
import time

import pytest

from aie import checks

macos = pytest.mark.skipif(not shutil.which("sandbox-exec"), reason="sandbox-exec is macOS only")


def make_repo(path):
    path.mkdir(parents=True)
    g = lambda *a: subprocess.run(["git", "-C", str(path), *a], check=True, capture_output=True, text=True).stdout.strip()
    g("init", "-q")
    for msg in ("one", "two"):
        g("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", msg)
    return g


@macos
def test_evidence_bound_to_sha(tmp_path):
    g = make_repo(tmp_path / "repo")
    sha1, sha2 = g("rev-parse", "HEAD~1"), g("rev-parse", "HEAD")
    g("checkout", "-q", "--detach", sha1)
    ev = checks.run(tmp_path / "repo", [{"cmd": "git rev-parse HEAD"}], sha1)
    assert ev[0]["sha"] == sha1 and ev[0]["exit"] == 0 and ev[0]["tail"].startswith(sha1)
    assert ev[0]["base"] is False and ev[0]["cmd"] == "git rev-parse HEAD"
    with pytest.raises(ValueError):  # dir not at the claimed sha: refused before any command runs
        checks.run(tmp_path / "repo", [{"cmd": "touch ran"}], sha2)
    assert not (tmp_path / "repo" / "ran").exists()


@macos
def test_check_has_no_network(tmp_path):
    make_repo(tmp_path / "repo")
    sha = subprocess.run(["git", "-C", str(tmp_path / "repo"), "rev-parse", "HEAD"],
                         check=True, capture_output=True, text=True).stdout.strip()
    ev = checks.run(tmp_path / "repo", [{"cmd": "echo ok > f && cat f"}, {"cmd": "curl -sS -m 3 https://example.com"}], sha)
    assert ev[0]["exit"] == 0 and ev[0]["tail"] == "ok\n"  # positive control: the sandbox itself works
    assert ev[1]["exit"] in (6, 7)  # curl: could not resolve / could not connect, not a missing curl


@macos
def test_check_cannot_read_home_outside_wt(tmp_path, monkeypatch):
    home = tmp_path / "home"
    make_repo(home / "wt")
    (home / "canary").write_text("secret")
    (home / "wt" / "f").write_text("fine")
    monkeypatch.setenv("HOME", str(home))
    sha = subprocess.run(["git", "-C", str(home / "wt"), "rev-parse", "HEAD"],
                         check=True, capture_output=True, text=True).stdout.strip()
    ev = checks.run(home / "wt", [{"cmd": "cat f"}, {"cmd": "cat ../canary"}], sha)
    assert ev[0]["exit"] == 0 and ev[0]["tail"] == "fine"
    assert ev[1]["exit"] != 0 and "secret" not in ev[1]["tail"]


@macos
def test_background_job_killed_after_check(tmp_path):
    make_repo(tmp_path / "repo")
    sha = subprocess.run(["git", "-C", str(tmp_path / "repo"), "rev-parse", "HEAD"],
                         check=True, capture_output=True, text=True).stdout.strip()
    checks.run(tmp_path / "repo", [{"cmd": "nohup sleep 300 >/dev/null 2>&1 & echo $! > pid"}], sha)
    pid = int((tmp_path / "repo" / "pid").read_text())
    time.sleep(0.2)
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


def test_base_must_fail():
    plan = {"checks": [{"cmd": "pytest t.py", "proves": "x", "fails_on_base": True}]}
    ok = {"sha": "s", "cmd": "pytest t.py", "exit": 0, "tail": "", "base": False}
    assert checks.outcome([ok, {**ok, "sha": "b", "base": True}], plan) == "needs_verification"
    assert checks.outcome([ok, {**ok, "sha": "b", "base": True, "exit": 1}], plan) == "merge_ready"
    assert checks.outcome([ok], plan) == "needs_verification"  # no base evidence: fail closed
    assert checks.outcome([], plan) == "needs_verification"
