import copy
import os
import tomllib
from pathlib import Path

DEFAULTS = {
    "roles": {
        "planner": {"harness": "claude", "model": "claude-opus-5-5"},
        "plan_reviewer": {"harness": "claude", "model": "claude-sonnet-5-5"},
        "code_reviewer": {"harness": "claude", "model": "claude-sonnet-5-5"},
        "coder": {"harness": "claude", "model": "openrouter/deepseek/deepseek-v4.1-flash-1017", "via": "proxy"},
        "reporter": {"model": "openrouter/deepseek/deepseek-v4.1-flash-1017", "via": "proxy"},
    },
    "budget": {"local_usd": 2.0, "bench_usd": 1.0},
    "limits": {"coder_max_turns": 60, "coder_max_minutes": 20},
    "contacts": {"default": "operator"},
    "proxy": {
        "upstream": "http://localhost:20128",
        "keychain_item": "9router-local-client-key",
        "allowed_model_prefix": "openrouter/deepseek/",
        "claude_model_prefix": "",  # experiment-only: e.g. "claude-haiku-" sends those to the operator's Claude login
    },
}


class ConfigError(Exception):
    pass


def home() -> Path:
    return Path(os.environ.get("AIE_HOME") or Path.home() / ".aie")


def load(path: Path | None = None) -> dict:
    path = path or Path(os.environ.get("AIE_CONFIG") or home() / "aie.toml")
    cfg = copy.deepcopy(DEFAULTS)
    if path.exists():
        for sec, vals in tomllib.loads(path.read_text()).items():
            if isinstance(vals, dict):
                cfg.setdefault(sec, {}).update(vals)  # roles replace whole role by name
            else:
                cfg[sec] = vals
    prefix, cprefix = cfg["proxy"]["allowed_model_prefix"], cfg["proxy"].get("claude_model_prefix", "")
    for name, r in cfg["roles"].items():
        if r.get("via") == "proxy":
            if cprefix and r["model"].startswith(cprefix):
                continue  # to Anthropic on the operator's login, never 9Router
            if "claude" in r["model"].lower():
                raise ConfigError(f"role {name}: claude model via proxy: {r['model']}")
            if not r["model"].startswith(prefix):
                raise ConfigError(f"role {name}: proxy model must start with {prefix}")
    return cfg
