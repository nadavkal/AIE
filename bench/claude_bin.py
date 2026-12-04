"""Linux x86-64 Claude Code binaries for the benchmark coder, mounted read-only into task containers: the glibc
build, and the musl build for Alpine-based task images (some SWE-bench Pro images)."""
import subprocess
import sys
from pathlib import Path

VERSION = "2.1.335"  # pinned: the sandbox flags were verified on this version (SPECS section 4)
DEST = Path.home() / ".aie" / "bin" / "claude-linux-x64"
DEST_MUSL = Path.home() / ".aie" / "bin" / "claude-linux-x64-musl"
# the official install script picks the musl build on Alpine; these are the runtime libs its docs list for Alpine
ALPINE_DEPS = "apk add -q bash curl libgcc libstdc++ ripgrep"


def _vtuple(v: str) -> tuple:
    return tuple(int(x) for x in v.split("."))


def version(binary: Path, musl: bool = False) -> str:
    run = ["alpine:3.20", "sh", "-c", f"{ALPINE_DEPS} >/dev/null && /c --version"] if musl else \
        ["debian:bookworm-slim", "/c", "--version"]
    out = subprocess.run(["docker", "run", "--rm", "--platform", "linux/amd64", "-v", f"{binary}:/c:ro", *run],
                         capture_output=True, text=True, check=True)
    return out.stdout.split()[0]


def ensure(dest: Path = DEST, musl: bool = False) -> Path:
    """Runs once: the official install script in a linux/amd64 debian (or alpine) container, then docker cp of the
    native binary."""
    if not dest.exists():
        name = "aie-claude-bin"
        subprocess.run(["docker", "rm", "-f", name], capture_output=True)
        deps = f"{ALPINE_DEPS} && " if musl else \
            "apt-get update -qq && apt-get install -y -qq curl ca-certificates >/dev/null && "
        script = (deps +
                  f"curl -fsSL https://claude.ai/install.sh | bash -s {VERSION} && "
                  "cp \"$(readlink -f /root/.local/bin/claude)\" /claude")
        try:
            base = ["alpine:3.20", "sh"] if musl else ["debian:bookworm-slim", "bash"]
            subprocess.run(["docker", "run", "--name", name, "--platform", "linux/amd64", *base, "-c", script],
                           check=True)
            dest.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(["docker", "cp", f"{name}:/claude", str(dest)], check=True)
        finally:
            subprocess.run(["docker", "rm", "-f", name], capture_output=True)
    v = version(dest, musl)
    print(f"claude {v} at {dest}")
    if v != VERSION or _vtuple(v) < (2, 1, 335):
        raise RuntimeError(f"{dest} is claude {v}, want {VERSION} (>= 2.1.335)")
    return dest


if __name__ == "__main__":
    assert _vtuple("2.1.335") >= (2, 1, 335) > _vtuple("2.1.99")
    if sys.argv[1:] == ["--musl"]:
        ensure(DEST_MUSL, musl=True)
    else:
        ensure(Path(sys.argv[1]) if len(sys.argv) > 1 else DEST)
