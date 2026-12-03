"""Read-only snapshot, git worktree and the sandboxed DeepSeek coder (SPECS section 4, DESIGN section 5)."""
import json
import subprocess
import urllib.parse
from pathlib import Path

from aie.roles import run_claude

TOOLS = "Bash Edit Read Write Glob Grep"


def snapshot(repo: Path, sha: str, dest: Path) -> Path:
    dest.mkdir(parents=True)
    git = subprocess.Popen(["git", "-C", str(repo), "archive", sha], stdout=subprocess.PIPE)
    subprocess.run(["tar", "-x", "-C", str(dest)], stdin=git.stdout, check=True)
    git.stdout.close()
    if git.wait():
        raise subprocess.CalledProcessError(git.returncode, "git archive")
    subprocess.run(["chmod", "-R", "a-w", str(dest)], check=True)
    return dest


def worktree(repo: Path, sha: str, branch: str, dest: Path) -> Path:
    subprocess.run(["git", "-C", str(repo), "worktree", "add", "-b", branch, str(dest), sha],
                   check=True, capture_output=True)
    return dest


def sandbox_settings(wt: Path, proxy_host: str) -> Path:
    """Bash: OS sandbox, reads of ~ denied except the worktree and its .git, writes only in cwd (+ tmp), network = proxy host.
    File tools: --restricted confines them to cwd; dontAsk denies anything not allowed below.
    No permission deny on ~/**: deny beats allow, so it would also block the worktree (probe-verified)."""
    wt = wt.resolve()
    git_dir = subprocess.run(["git", "-C", str(wt), "rev-parse", "--path-format=absolute", "--git-common-dir"],
                             check=True, capture_output=True, text=True).stdout.strip()  # main repo .git: read-only
    w = f"/{wt}/**"  # "//abs/path" is an absolute path in permission rules; Edit rules also cover Write
    settings = {
        "sandbox": {"enabled": True, "autoAllowBashIfSandboxed": True, "allowUnsandboxedCommands": False,
                    "network": {"allowedDomains": [proxy_host]},
                    "filesystem": {"denyRead": ["~"], "allowRead": [str(wt), git_dir]}},
        "permissions": {"defaultMode": "dontAsk", "allow": [f"Read({w})", f"Edit({w})"]},
    }
    path = wt.parent / f"{wt.name}.sandbox.json"  # outside the worktree: the coder can't edit it
    path.write_text(json.dumps(settings, indent=2))
    return path


def run_coder(wt: Path, prompt: str, proxy_url: str, dummy: str, model: str, max_turns: int,
              timeout_s: int) -> dict:
    host = urllib.parse.urlsplit(proxy_url).hostname
    args = ["--max-turns", str(max_turns), "--settings", str(sandbox_settings(wt, host)),
            "--allowedTools", TOOLS,
            # ignore user/project/local settings (hooks, plugins, auto mode), no MCP servers, file tools in cwd only
            "--restricted", "--tools", TOOLS.replace(" ", ","), "--strict-mcp-config"]
    env = {"ANTHROPIC_BASE_URL": proxy_url, "ANTHROPIC_AUTH_TOKEN": dummy, "DISABLE_TELEMETRY": "1",
           "GIT_CONFIG_GLOBAL": "/dev/null",  # ~/.gitconfig is unreadable in the sandbox and git aborts on it
           **{f"ANTHROPIC_{k}": model for k in ("MODEL", "SMALL_FAST_MODEL", "DEFAULT_HAIKU_MODEL",
                                                 "DEFAULT_SONNET_MODEL", "DEFAULT_OPUS_MODEL")}}
    return run_claude("coder", prompt, wt, model, args, env, timeout_s)
