"""Key-hiding proxy: dummy token in, 9Router key out, DeepSeek models only (SPECS section 5). Experiment-only, off by
default: models under claude_prefix go to Anthropic on the operator's own Claude Code login (never through 9Router)."""
import hmac
import http.client
import json
import subprocess
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PATHS = ("/v1/messages", "/v1/messages?beta=true")
PASS = ("anthropic-version", "anthropic-beta", "content-type", "accept")
CLAUDE_UPSTREAM = "https://api.anthropic.com"
OAUTH_BETA = "oauth-2025-04-20"


def read_key(item: str) -> str:
    out = subprocess.run(["security", "find-generic-password", "-s", item, "-w"], capture_output=True, text=True)
    if out.returncode != 0:
        raise RuntimeError(f"keychain item {item!r} not readable")  # never include stdout
    return out.stdout.strip()


def claude_login_token(item: str = "Claude Code-credentials") -> str:
    """The operator's Claude Code login (the CLI keeps it fresh in Keychain). Read per request; never logged."""
    try:
        return json.loads(read_key(item))["claudeAiOauth"]["accessToken"]
    except (ValueError, KeyError, TypeError):
        raise RuntimeError("Claude login not readable") from None  # never include the item's contents


def _usage(data: bytes, ctype: str):
    if "json" in ctype:
        try:
            return json.loads(data).get("usage") or {}
        except (ValueError, AttributeError):
            return {}
    usage = {}
    for line in data.splitlines():
        if not line.startswith(b"data:"):
            continue
        try:
            ev = json.loads(line[5:])
        except ValueError:
            continue
        if not isinstance(ev, dict):
            continue
        if ev.get("type") == "message_start":
            usage.update(ev.get("message", {}).get("usage") or {})
        elif ev.get("type") == "message_delta":
            usage.update(ev.get("usage") or {})
    return usage


def serve(port: int, upstream: str, key: str, dummy_token: str, prefix: str, usage_log: Path,
          bind: str = "127.0.0.1", claude_prefix: str = "", claude_token=claude_login_token,
          claude_upstream: str = CLAUDE_UPSTREAM) -> ThreadingHTTPServer:
    key = key.strip()
    lock = threading.Lock()

    def conn_for(url):
        u = urllib.parse.urlsplit(url)
        return (http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection), u

    class Handler(BaseHTTPRequestHandler):
        def _fail(self, code, msg):
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"type": "error", "error": {"message": msg}}).encode())

        def do_POST(self):
            if self.path not in PATHS:
                return self._fail(404, "not found")
            auth = self.headers.get("Authorization", "")
            if not hmac.compare_digest(auth.encode(), f"Bearer {dummy_token}".encode()):
                return self._fail(401, "bad token")
            try:
                n = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(n) if n >= 0 else b"x"
                model = json.loads(body).get("model")
            except (ValueError, AttributeError):
                return self._fail(400, "body must be a JSON object")
            claude = bool(claude_prefix) and isinstance(model, str) and model.startswith(claude_prefix)
            if not claude and (not isinstance(model, str) or not model.startswith(prefix)):
                return self._fail(403, "model not allowed")
            hdrs = {h: self.headers[h] for h in PASS if self.headers.get(h)}
            if claude:
                try:
                    hdrs["Authorization"] = f"Bearer {claude_token()}"
                except RuntimeError:
                    return self._fail(502, "Claude login not readable")
                betas = [b for b in hdrs.get("anthropic-beta", "").split(",") if b.strip()]
                hdrs["anthropic-beta"] = ",".join(betas + [OAUTH_BETA])
            else:
                hdrs["Authorization"] = f"Bearer {key}"
            conn_cls, up = conn_for(claude_upstream if claude else upstream)
            conn = conn_cls(up.hostname, up.port, timeout=600)
            try:
                conn.request("POST", up.path.rstrip("/") + self.path, body=body, headers=hdrs)
                resp = conn.getresponse()
            except Exception:  # http.client errors may echo header values (the key): fixed text only
                conn.close()
                return self._fail(502, "upstream unreachable")
            ctype = resp.getheader("Content-Type", "")
            self.send_response(resp.status)
            self.send_header("Content-Type", ctype)
            self.end_headers()  # HTTP/1.0 response: the body ends when the connection closes
            data = bytearray()
            try:
                while chunk := resp.read1(65536):
                    data += chunk
                    self.wfile.write(chunk)
                    self.wfile.flush()
            finally:
                conn.close()
                rec = {"ts": time.time(), "model": model, "status": resp.status, "usage": _usage(bytes(data), ctype)}
                with lock, open(usage_log, "a") as f:
                    f.write(json.dumps(rec) + "\n")

        def do_GET(self):
            self._fail(404, "not found")

        do_PUT = do_DELETE = do_PATCH = do_HEAD = do_OPTIONS = do_GET

        def log_message(self, *a):
            pass

    srv = ThreadingHTTPServer((bind, port), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv
