"""Run a claude role and render role prompts."""
import json
import os
import re
import signal
import subprocess
from pathlib import Path

PROMPTS = Path(__file__).parents[2] / "prompts"
CHILD = None  # pgid of the running claude call, for the runner's SIGTERM handler
_AUTH = ("expired", "authentication_error", "usage limit", "rate limit", "re-authenticate")


class AuthPaused(Exception):
    """claude login/auth/usage-limit problem: pause the ticket, never count as a failure."""
    result = None  # the parsed claude JSON, when there was one: its cost still counts


class RoleError(Exception):
    result = None


def _raise(exc, result):
    exc.result = result
    raise exc


def _classify(result, stderr, returncode=None):
    """Auth keywords are looked for only in a failed call: a successful reply about rate limits is not a pause.
    returncode None (unknown) counts stderr in."""
    failed = result is None or bool(result.get("is_error"))
    if not failed:
        return
    text = f"{(result or {}).get('result', '')}\n{stderr if returncode != 0 else ''}".lower()
    if any(k in text for k in _AUTH):
        _raise(AuthPaused(text.strip()[:300]), result)
    if result is not None:
        _raise(RoleError(str(result.get("result", "claude reported an error"))), result)


def _killpg(pid):
    try:
        os.killpg(pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def run_claude(role, prompt, cwd, model, extra_args=(), env=None, timeout_s=1200, inherit_env=True):
    """inherit_env=False: the child sees only `env` (the coder must not inherit the runner's environment)."""
    global CHILD
    # prompt on stdin, not argv: argv is visible in `ps` and size-limited; claude -p reads stdin with no prompt arg
    cmd = ["claude", "-p", "--model", model, "--output-format", "json", *extra_args]
    p = subprocess.Popen(cmd, cwd=cwd, env={**(os.environ if inherit_env else {}), **(env or {})},
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                         start_new_session=True)
    CHILD = p.pid
    try:
        stdout, stderr = p.communicate(prompt, timeout=timeout_s)
    except subprocess.TimeoutExpired as e:
        _killpg(p.pid)
        p.communicate()
        raise RoleError(f"{role}: timed out after {timeout_s}s") from e
    finally:
        _killpg(p.pid)  # leftover children (background shells) die with the session
        CHILD = None
    try:
        result = json.loads(stdout)
    except ValueError:
        result = None
    _classify(result, stderr, p.returncode)
    if result is None:
        raise RoleError(f"{role}: no JSON on stdout (exit {p.returncode}): {stderr[:300]}")
    return result


def json_block(text):
    blocks = re.findall(r"```json\s*(.*?)```", text or "", re.S)
    try:
        return json.loads(blocks[-1]) if blocks else None
    except ValueError:
        return None


class _Keep(dict):
    def __missing__(self, k):
        return "{" + k + "}"


def render(role, **vars):
    return (PROMPTS / f"{role}.md").read_text().format_map(_Keep(vars))
