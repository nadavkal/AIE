"""Sandboxed check runner and merge outcome (SPECS section 4). Check commands are LLM-written: untrusted."""
import contextlib
import os
import secrets
import signal
import subprocess
import tempfile
from pathlib import Path

# shortcut: sandbox-exec (macOS only, deprecated); bubblewrap on Linux when Linux support lands
# Operation names must match exactly: an allow of file-read* does not undo a deny of file-read-data (probe-verified).
# Reads of ~ are denied except wt; metadata (stat) stays allowed or pytest's config search up the tree crashes.
# No mach-lookup: blocks Keychain/securityd and other daemons; Apple Events are refused too.
# No /dev/tty*: they are the operator's terminals; checks have no controlling tty (start_new_session).
# Signals only within the sandbox: (target others) parses but does not block (probe-verified).
PROFILE = """(version 1)
(allow default)
(deny network*)
(deny mach-lookup)
(deny appleevent-send)
(deny signal)
(allow signal (target same-sandbox))
(deny file-read-data file-read-xattr (subpath (param "HOME")))
(allow file-read-data file-read-metadata file-read-xattr (subpath (param "WT")))
(deny file-write*)
(allow file-write* (subpath (param "WT")) (subpath "/private/tmp") (subpath "/private/var/tmp") (subpath (param "TMP"))
       (literal "/dev/null") (regex #"^/dev/fd/"))
"""
CHILD = None  # pgid of the running check, for the runner's SIGTERM handler
CHECK_ENV = ("PATH", "HOME", "LANG", "TERM")  # plus TMPDIR, PWD and GIT_CONFIG_GLOBAL below


def run(wt: Path, checks: list[dict], sha: str, base: bool = False, timeout_s: int = 600) -> list[dict]:
    """Run each check in wt under the sandbox. wt must be a trusted clone already at sha that no check has run in:
    git runs here first to bind the evidence to sha. Never call twice on the same dir."""
    wt = Path(os.path.realpath(wt))
    head = subprocess.run(["git", "-C", str(wt), "rev-parse", "HEAD"],
                          check=True, capture_output=True, text=True).stdout.strip()
    if head != sha:
        raise ValueError(f"{wt} is at {head}, not {sha}")
    home = os.path.realpath(os.environ.get("HOME") or Path.home())
    tmp = tempfile.gettempdir()
    env = {**{k: os.environ[k] for k in CHECK_ENV if k in os.environ}, "TMPDIR": tmp, "PWD": str(wt),
           "GIT_CONFIG_GLOBAL": "/dev/null"}  # ~/.gitconfig is unreadable in the sandbox and git aborts on it
    sandbox = ["sandbox-exec", "-D", f"HOME={home}", "-D", f"WT={wt}", "-D", f"TMP={os.path.realpath(tmp)}",
               "-p", PROFILE, "/bin/bash", "-c"]  # not -l: /etc/profile path_helper puts /usr/bin first
    global CHILD
    evidence = []
    for c in checks:
        p = subprocess.Popen([*sandbox, c["cmd"]], cwd=wt, env=env, stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
        CHILD = p.pid
        try:
            out, code = p.communicate(timeout=timeout_s)[0], p.returncode
        except subprocess.TimeoutExpired:
            _kill_group(p.pid)
            try:
                out = p.communicate(timeout=10)[0]
            except subprocess.TimeoutExpired as e:  # a child left the group and still holds the pipe
                out = e.output or b""
                p.wait()
            code = None  # timed out: neither a pass nor a fail on base
        _kill_group(p.pid)  # background jobs (nohup ... &) must not outlive the check
        CHILD = None
        evidence.append({"sha": sha, "cmd": c["cmd"], "exit": code,
                         "tail": out.decode(errors="replace")[-2000:], "base": base})
    return evidence


def run_container(wt: Path, checks: list[dict], sha: str, image: str, base: bool = False,
                  timeout_s: int = 600) -> list[dict]:
    """checks.run for benchmark tasks: each check in the task's own container, no network. Same rules on wt."""
    wt = Path(os.path.realpath(wt))
    head = subprocess.run(["git", "-C", str(wt), "rev-parse", "HEAD"],
                          check=True, capture_output=True, text=True).stdout.strip()
    if head != sha:
        raise ValueError(f"{wt} is at {head}, not {sha}")
    global CHILD
    evidence = []
    for c in checks:
        name = f"aie-check-{secrets.token_hex(6)}"
        p = subprocess.Popen(["docker", "run", "--rm", "--name", name, "--network", "none", "--platform",
                              "linux/amd64", "-v", f"{wt}:/testbed", "-w", "/testbed", image, "bash", "-c",
                              f"source /opt/miniconda3/bin/activate testbed && {c['cmd']}"],
                             stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             start_new_session=True)
        CHILD = p.pid
        try:
            out, code = p.communicate(timeout=timeout_s)[0], p.returncode
        except subprocess.TimeoutExpired:
            subprocess.run(["docker", "kill", name], capture_output=True)
            out, code = p.communicate()[0], None  # timed out: neither a pass nor a fail on base
        _kill_group(p.pid)
        CHILD = None
        evidence.append({"sha": sha, "cmd": c["cmd"], "exit": code,
                         "tail": out.decode(errors="replace")[-2000:], "base": base})
    return evidence


def _kill_group(pgid: int) -> None:
    # shortcut: a child that calls setsid leaves the group and survives; a per-check sandbox uid/jail would fix it
    with contextlib.suppress(ProcessLookupError):
        os.killpg(pgid, signal.SIGKILL)


def outcome(evidence: list[dict], plan: dict) -> str:
    """merge_ready only if every plan check passed (non-base, exit 0) and every fails_on_base check failed on base.
    Missing evidence fails closed."""
    def seen(cmd, base):
        return [e["exit"] for e in evidence if e["cmd"] == cmd and e["base"] is base]
    passed = all(e["exit"] == 0 for e in evidence if not e["base"])
    for c in plan.get("checks") or []:
        passed = passed and bool(seen(c["cmd"], False))
        if c.get("fails_on_base"):
            passed = passed and any(x not in (0, None) for x in seen(c["cmd"], True))
    return "merge_ready" if passed and plan.get("checks") else "needs_verification"
