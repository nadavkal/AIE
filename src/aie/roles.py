"""Run a claude role and render role prompts."""
import json
import os
import re
import subprocess
from pathlib import Path

PROMPTS = Path(__file__).parents[2] / "prompts"
_AUTH = ("expired", "authentication_error", "usage limit", "rate limit", "re-authenticate")


class AuthPaused(Exception):
    """claude login/auth/usage-limit problem: pause the ticket, never count as a failure."""


class RoleError(Exception):
    pass


def _classify(result, stderr):
    text = f"{(result or {}).get('result', '')}\n{stderr or ''}".lower()
    if any(k in text for k in _AUTH):
        raise AuthPaused(text.strip()[:300])
    if result and result.get("is_error"):
        raise RoleError(str(result.get("result", "claude reported an error")))


def run_claude(role, prompt, cwd, model, extra_args=(), env=None, timeout_s=1200):
    cmd = ["claude", "-p", prompt, "--model", model, "--output-format", "json", *extra_args]
    try:
        p = subprocess.run(cmd, cwd=cwd, env={**os.environ, **(env or {})},
                           capture_output=True, text=True, timeout=timeout_s)
    except subprocess.TimeoutExpired as e:
        raise RoleError(f"{role}: timed out after {timeout_s}s") from e
    try:
        result = json.loads(p.stdout)
    except ValueError:
        result = None
    _classify(result, p.stderr)
    if result is None:
        raise RoleError(f"{role}: no JSON on stdout (exit {p.returncode}): {p.stderr[:300]}")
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
