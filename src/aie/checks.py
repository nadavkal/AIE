"""Sandboxed check runner and merge outcome (SPECS section 4). Check commands are LLM-written: untrusted."""
import contextlib
import hashlib
import os
import re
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
CONTAINER = None  # name of the running bench check container, for the same handler
CHECK_ENV = ("PATH", "HOME", "LANG", "TERM")  # plus TMPDIR, PWD, GIT_CONFIG_GLOBAL and NODE_OPTIONS below
NODE_OPTIONS = "--max-old-space-size=4096"  # whole-project tsc on big monorepos ran out of Node's default heap (exit 134)
ANSI = re.compile(r"\x1b\[[0-9;]*m")
TSC = re.compile(r"^(\S+?)(?:\(\d+,\d+\)|:\d+:\d+)\s*[:-]?\s*error (TS\d+): (.*)$")
ESLINT = re.compile(r"^\s+\d+:\d+\s+error\s+(.*)$")


def diagnostics(out: str) -> list[str]:
    """tsc and ESLint errors without line/column, so the same error still matches after lines shift."""
    found, file = [], ""
    for line in ANSI.sub("", out).splitlines():
        if m := TSC.match(line):
            found.append(f"{m[1]} {m[2]} {m[3].strip()}")
        elif m := ESLINT.match(line):
            found.append(f"{file} {' '.join(m[1].split())}")
        elif line and not line[0].isspace() and "/" in line:
            file = line.strip()  # ESLint's stylish format: the file on its own line, then its errors
    return found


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
           "GIT_CONFIG_GLOBAL": "/dev/null",  # ~/.gitconfig is unreadable in the sandbox and git aborts on it
           "NODE_OPTIONS": NODE_OPTIONS}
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
        text = out.decode(errors="replace")
        evidence.append({"sha": sha, "cmd": c["cmd"], "exit": code, "tail": text[-2000:], "base": base,
                         "errors": diagnostics(text)})
    return evidence


UTF8 = ("-e", "LANG=C.UTF-8", "-e", "LC_ALL=C.UTF-8", "-e", "PYTHONIOENCODING=utf-8",  # task images default to ASCII
        "-e", f"NODE_OPTIONS={NODE_OPTIONS}")


CONDA = "source /opt/miniconda3/bin/activate testbed"  # SWE-bench image layout: repo in /testbed, conda env


def run_container(patch: str, checks: list[dict], image: str, base: bool = False, timeout_s: int = 600,
                  workdir: str = "/testbed", setup: str = CONDA, network: bool = False) -> list[dict]:
    """checks.run for benchmark tasks: each check in a fresh container of the task image, no network, the patch
    applied inside first (on stdin). Evidence sha = sha256 of the applied patch (there is no host commit)."""
    data = patch.encode(errors="surrogateescape")  # bytes as git produced them (see workspace.container_patch)
    sha = hashlib.sha256(data).hexdigest()
    # a patch that doesn't apply is no evidence either way: 126 = could not run (never "failed on base")
    apply = "git apply --whitespace=nowarn - || exit 126; " if patch.strip() else ""
    global CHILD, CONTAINER
    evidence = []
    for c in checks:
        name = f"aie-check-{secrets.token_hex(6)}"
        net = [] if network else ["--network", "none"]  # network: Pro only, as its official grader (no agent runs here)
        p = subprocess.Popen(["docker", "run", "--rm", "-i", "--name", name, *net, "--platform",
                              "linux/amd64", *UTF8, "--entrypoint", "bash", image, "-c",
                              f"cd {workdir} && {apply}{setup + ' && ' if setup else ''}{c['cmd']}"],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             start_new_session=True)
        CHILD, CONTAINER = p.pid, name
        try:
            out, code = p.communicate(data, timeout=timeout_s)[0], p.returncode
        except subprocess.TimeoutExpired:
            subprocess.run(["docker", "kill", name], capture_output=True)
            try:
                out = p.communicate(timeout=30)[0]
            except subprocess.TimeoutExpired as e:
                _kill_group(p.pid)
                out = (e.output or b"") + p.communicate()[0]
            code = None  # timed out: neither a pass nor a fail on base
        _kill_group(p.pid)
        CHILD = CONTAINER = None
        text = out.decode(errors="replace")
        evidence.append({"sha": sha, "cmd": c["cmd"], "exit": code, "tail": text[-2000:], "base": base,
                         "errors": diagnostics(text)})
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
