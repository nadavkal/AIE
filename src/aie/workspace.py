"""Read-only snapshot, private coder clone, patch extraction, verified checkout and the sandboxed DeepSeek coder
(SPECS section 4, DESIGN section 5)."""
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import urllib.parse
from pathlib import Path

from aie import roles
from aie.roles import RoleError, run_claude

TOOLS = "Bash Edit Read Write Glob Grep"
JUNK = (".git", ".pytest_cache", "__pycache__", "*.egg-info", ".mypy_cache", ".ruff_cache")  # never in a patch
HOST_ENV = ("PATH", "HOME", "USER", "LOGNAME", "TMPDIR", "LANG", "LC_ALL", "TERM")  # all the coder inherits


def _git(*args, **kw):
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True, **kw).stdout.strip()


def snapshot(repo: Path, sha: str, dest: Path) -> Path:
    """Read-only copy of the repo at sha. A clone like coder_dir (not `git archive`, which applies export-subst and
    drops export-ignore files), so an unedited coder dir diffs to nothing."""
    _clone(repo, sha, dest)
    shutil.rmtree(dest / ".git")
    subprocess.run(["chmod", "-R", "a-w", str(dest)], check=True)
    return dest


def check_repo_location(repo: Path) -> None:
    """The sandbox always lets Bash write the temp dirs, so a repo there is writable by the coder."""
    temps = ["/tmp", "/private/tmp", "/var/tmp", "/private/var/tmp", tempfile.gettempdir()]
    if os.environ.get("TMPDIR"):
        temps.append(os.environ["TMPDIR"])
    real = Path(os.path.realpath(repo))
    if any(real.is_relative_to(os.path.realpath(t)) for t in temps):
        raise ValueError("repo under a temp dir is writable by the sandboxed coder; move it outside temp")


def _clone(repo: Path, sha: str, dest: Path) -> Path:
    # --no-hardlinks: hardlinked objects share inodes with the real repo; a chmod+write in dest would corrupt it
    _git("clone", "--quiet", "--local", "--no-hardlinks", "--no-checkout", str(repo), str(dest))
    _git("-C", str(dest), "checkout", "--quiet", "--detach", sha)
    return dest


def coder_dir(repo: Path, sha: str, dest: Path) -> Path:
    """Private clone for the coder. Trusted only until the coder runs; the host never runs git in it after."""
    check_repo_location(repo)
    return _clone(repo, sha, dest)


def extract_patch(snapshot: Path, coder_dir: Path) -> str:
    """Diff of the coder's files against the read-only snapshot, with a/ and b/ paths for `git apply -p1`."""
    for root, dirs, files in os.walk(coder_dir, followlinks=False):
        dirs[:] = [x for x in dirs if x != ".git"]  # matches diff's --exclude=.git at any depth
        for name in files:
            st = os.lstat(os.path.join(root, name))
            if stat.S_ISLNK(st.st_mode):
                continue
            if not stat.S_ISREG(st.st_mode):  # FIFO, socket, device: diff could block on or read through it
                raise ValueError(f"non-regular file in coder dir: {os.path.join(root, name)}")
            if st.st_nlink > 1:  # a hardlink could smuggle a host file's content into the patch
                raise ValueError(f"hardlinked file in coder dir: {os.path.join(root, name)}")
    # shortcut: text-only diff; binary changes dropped. --no-dereference: symlinks are never followed
    # (a coder symlink to ~/.ssh/... would otherwise be read into the patch); symlink changes are dropped too.
    p = subprocess.run(["diff", "-ruN", "--no-dereference", *(f"--exclude={x}" for x in JUNK), str(snapshot),
                        str(coder_dir)],
                       capture_output=True, text=True)
    if p.returncode > 1:
        raise RuntimeError(f"diff failed: {p.stderr[:300]}")
    old, new = f"--- {snapshot}/", f"+++ {coder_dir}/"
    out = []
    for line in p.stdout.splitlines(keepends=True):
        if line.startswith(("diff ", "Binary files ")):
            continue
        if line.startswith((old, new)):  # drop the timestamp; a missing side is /dev/null (create/delete)
            side, root = ("a", snapshot) if line.startswith(old) else ("b", coder_dir)
            rel = line[len(old) if side == "a" else len(new):].split("\t")[0].rstrip("\n")
            path = f"{side}/{rel}" if os.path.lexists(root / rel) else "/dev/null"
            line = f"{line[:3]} {path}\n"
        out.append(line)
    return "".join(out)


def verify_checkout(repo: Path, base_sha: str, patch: str, branch: str, dest: Path, message: str) -> str:
    """Fresh trusted clone + patch + commit, then the branch is fetched into the real repo. Returns the commit SHA.
    Runs before any untrusted check command touches dest."""
    check_repo_location(repo)
    _clone(repo, base_sha, dest)
    _git("-C", str(dest), "apply", "--whitespace=nowarn", "-", input=patch)  # CalledProcessError if it doesn't apply
    _git("-C", str(dest), "add", "-A")
    _git("-C", str(dest), "-c", "user.name=AIE", "-c", "user.email=aie@localhost", "-c", "commit.gpgsign=false",
         "commit", "--quiet", "--no-verify", "-m", message)
    sha = _git("-C", str(dest), "rev-parse", "HEAD")
    force = "+" if branch.startswith("aie/") else ""
    try:
        _git("-C", str(repo), "fetch", "--quiet", str(dest), f"{force}HEAD:refs/heads/{branch}")
    except subprocess.CalledProcessError as e:
        if "checked out" in (e.stderr or ""):  # RoleError: paused(operator), resumable once they switch
            raise RoleError(f"{branch} is checked out in your repo; switch branches") from e
        raise
    _git("-C", str(dest), "clean", "-fdxq")  # ignored files the patch carried: the checked tree must equal the commit
    return sha


def sandbox_settings(wt: Path, proxy_host: str) -> Path:
    """Bash: OS sandbox, reads of ~ denied except the coder dir, writes only in cwd (+ tmp), network = proxy host.
    File tools: --restricted confines them to cwd; dontAsk denies anything not allowed below.
    No permission deny on ~/**: deny beats allow, so it would also block the coder dir under ~/.aie/work (probe-verified)."""
    wt = wt.resolve()
    w = f"/{wt}/**"  # "//abs/path" is an absolute path in permission rules; Edit rules also cover Write
    settings = {
        "sandbox": {"enabled": True, "autoAllowBashIfSandboxed": True, "allowUnsandboxedCommands": False,
                    "network": {"allowedDomains": [proxy_host]},
                    "filesystem": {"denyRead": ["~"], "allowRead": [str(wt)]}},
        "permissions": {"defaultMode": "dontAsk", "allow": [f"Read({w})", f"Edit({w})"]},
    }
    path = wt.parent / f"{wt.name}.sandbox.json"  # outside the coder dir: the coder can't edit it
    path.write_text(json.dumps(settings, indent=2))
    return path


def run_coder(wt: Path, prompt: str, proxy_url: str, dummy: str, model: str, max_turns: int,
              timeout_s: int) -> dict:
    host = urllib.parse.urlsplit(proxy_url).hostname
    args = ["--max-turns", str(max_turns), "--settings", str(sandbox_settings(wt, host)),
            "--allowedTools", TOOLS,
            # ignore user/project/local settings (hooks, plugins, auto mode), no MCP servers, file tools in cwd only
            "--restricted", "--tools", TOOLS.replace(" ", ","), "--strict-mcp-config"]
    env = {**{k: os.environ[k] for k in HOST_ENV if k in os.environ},
           "ANTHROPIC_BASE_URL": proxy_url, "ANTHROPIC_AUTH_TOKEN": dummy, "DISABLE_TELEMETRY": "1",
           "GIT_CONFIG_GLOBAL": "/dev/null",  # ~/.gitconfig is unreadable in the sandbox and git aborts on it
           **{f"ANTHROPIC_{k}": model for k in ("MODEL", "SMALL_FAST_MODEL", "DEFAULT_HAIKU_MODEL",
                                                 "DEFAULT_SONNET_MODEL", "DEFAULT_OPUS_MODEL")}}
    return run_claude("coder", prompt, wt, model, args, env, timeout_s, inherit_env=False)


DOCKER_ENV = ("PATH", "HOME", "USER", "TMPDIR", "DOCKER_HOST", "DOCKER_CONFIG", "DOCKER_CONTEXT")  # for the CLI only
TESTBED_PATH = "/opt/miniconda3/envs/testbed/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
# every process but PID 1 (sleep infinity, so no --init) and this shell: a coder left by a killed runner or past its
# timeout. shortcut: sleep never reaps, killed processes stay as zombies; harmless for a per-ticket container
KILL_ALL = 'for p in /proc/[0-9]*; do p=${p#/proc/}; [ "$p" = 1 ] || [ "$p" = $$ ] || kill -9 $p 2>/dev/null; done; true'
OFFLINE_NET = "aie-offline"  # internal Docker network: no route out, no outside DNS
RELAY_IMAGE = "python:3.13-alpine@sha256:9ef1a599f863231c3d91e941389bfdc4a2d6070557243d54df1a4e57015b960e"
RELAY_PORT = 8080
PATCH_JUNK = (".pytest_cache", "**/__pycache__", "*.egg-info")


def _docker(*args, **kw):
    return subprocess.run(["docker", *args], capture_output=True, text=True, **kw)


def coder_container(name: str, image: str, claude_bin: Path, prep: str = "") -> str:
    """The ticket's long-lived coder container: the image's own /testbed (with its build artifacts), kept across
    attempts. Created if absent, restarted if stopped. `prep` runs once, on creation (e.g. strip git history)."""
    running = _docker("inspect", "-f", "{{.State.Running}}", name)
    if running.returncode != 0:
        offline_net()
        _docker("run", "-d", "--platform", "linux/amd64", "--name", name, "--network", OFFLINE_NET,
                "-v", f"{Path(claude_bin).resolve()}:/usr/local/bin/claude:ro", "--entrypoint", "sleep", image,
                "infinity", check=True)
        if prep:
            _docker("exec", name, "bash", "-c", prep, check=True)
    elif running.stdout.strip() != "true":
        _docker("start", name, check=True)
    return name


def offline_net() -> None:
    if _docker("network", "inspect", OFFLINE_NET).returncode != 0:
        _docker("network", "create", "--internal", OFFLINE_NET, check=True)


def start_relay(name: str, proxy_port: int) -> str:
    """The offline coder's only way out: a relay on OFFLINE_NET + the default bridge that forwards to the host proxy
    (Docker Desktop maps host.docker.internal to the 127.0.0.1 bind). Returns the base URL the coder uses."""
    offline_net()
    _docker("rm", "-f", name)
    _docker("run", "-d", "--rm", "--name", name, "-v", f"{Path(__file__).parent / 'relay.py'}:/relay.py:ro",
            RELAY_IMAGE, "python", "/relay.py", str(RELAY_PORT), "host.docker.internal", str(proxy_port), check=True)
    _docker("network", "connect", OFFLINE_NET, name, check=True)
    return f"http://{name}:{RELAY_PORT}"


def stop_relay(name: str) -> None:
    _docker("rm", "-f", name)


def rm_container(name: str, transcript: Path | None = None) -> None:
    """Remove the coder container, first copying its Claude transcript out for the bench network audit."""
    if transcript is not None and not Path(transcript).exists():
        _docker("cp", f"{name}:/root/.claude/projects", str(transcript))  # errors ignored: no container, no transcript
    _docker("rm", "-f", name)


def run_coder_container(name: str, image: str, claude_bin: Path, prompt: str, proxy_url: str, dummy: str,
                        model: str, max_turns: int, timeout_s: int, workdir: str = "/testbed",
                        path: str | None = TESTBED_PATH, prep: str = "") -> dict:
    """Benchmark coder (DESIGN section 5): claude via `docker exec` in the ticket's container, binary mounted read-only.
    Only the -e names below enter the container; their values come from `env`, which never holds the 9Router key."""
    coder_container(name, image, claude_bin, prep)
    _docker("exec", name, "bash", "-c", KILL_ALL)  # a claude left by a killed runner must not keep editing
    passed = {"ANTHROPIC_BASE_URL": proxy_url, "ANTHROPIC_AUTH_TOKEN": dummy,
              **{f"ANTHROPIC_{k}": model for k in ("MODEL", "SMALL_FAST_MODEL", "DEFAULT_HAIKU_MODEL")}}
    cmd = ["docker", "exec", "-i", "-w", workdir, *(x for k in passed for x in ("-e", k)),
           "-e", "IS_SANDBOX=1", "-e", "DISABLE_TELEMETRY=1", *(("-e", f"PATH={path}") if path else ()),
           "-e", "LANG=C.UTF-8", "-e", "LC_ALL=C.UTF-8", "-e", "PYTHONIOENCODING=utf-8", name,
           "claude", "-p", "--model", model, "--max-turns", str(max_turns), "--output-format", "json",
           "--permission-mode", "bypassPermissions", "--strict-mcp-config",
           "--tools", TOOLS.replace(" ", ",")]  # no WebFetch/WebSearch: the upstream fix is one fetch away
    env = {**{k: os.environ[k] for k in DOCKER_ENV if k in os.environ}, **passed}
    p = subprocess.Popen(cmd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         text=True, start_new_session=True)
    roles.CHILD = p.pid
    try:
        stdout, stderr = p.communicate(prompt, timeout=timeout_s)
    except subprocess.TimeoutExpired as e:
        _docker("exec", name, "bash", "-c", KILL_ALL)  # killing the exec CLI alone leaves claude running inside
        try:
            p.communicate(timeout=30)
        except subprocess.TimeoutExpired:
            roles._killpg(p.pid)
            p.communicate()
        raise RoleError(f"coder: timed out after {timeout_s}s") from e
    finally:
        roles._killpg(p.pid)
        roles.CHILD = None
    try:
        result = json.loads(stdout)
    except ValueError:
        result = None
    roles._classify(result, stderr, p.returncode)
    if result is None:
        raise RoleError(f"coder: no JSON on stdout (exit {p.returncode}): {stderr[:300]}")
    return result


def container_patch(name: str, image: str, workdir: str = "/testbed") -> str:
    """The coder's change, diffed INSIDE its disposable container (the host never runs git on coder-touched files).
    Against the image's own HEAD, read from a fresh container (the coder can't move it; staged or committed changes
    are included). Not the host base_sha: the image's extra "SWE-bench" commit differs from it. Untrusted text."""
    base = _docker("run", "--rm", "--network", "none", "--platform", "linux/amd64", "--entrypoint", "git", image,
                   "-C", workdir, "rev-parse", "HEAD").stdout.strip()
    if not re.fullmatch(r"[0-9a-f]{40}", base):  # goes into a shell line
        raise ValueError(f"no base commit in {image}: {base[:100]!r}")
    git = f"git -c core.quotePath=false -C {workdir}"
    excl = " ".join(f"':(exclude){x}'" for x in PATCH_JUNK)
    # no --binary: a binary shows as "Binary files ... differ" and pipeline._trim_patch leaves it out
    script = (f"{git} add -A -N && {git} diff --no-renames --no-textconv --no-ext-diff --no-color "
              f"--src-prefix=a/ --dst-prefix=b/ "
              f"{base} -- . {excl}")
    out = subprocess.run(["docker", "exec", name, "bash", "-c", script], capture_output=True)
    if out.returncode != 0:
        raise ValueError(f"git diff in {name} failed: {out.stderr.decode(errors='replace')[:300]}")
    # surrogateescape: non-UTF-8 bytes in a hunk survive the str round trip (pipeline writes/reads the same way)
    return out.stdout.decode(errors="surrogateescape")
