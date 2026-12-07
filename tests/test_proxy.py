import json
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from aie import proxy

SSE = (
    b'event: message_start\ndata: {"type":"message_start","message":{"usage":{"input_tokens":10,"output_tokens":1}}}\n\n'
    b'event: content_block_delta\ndata: {"type":"content_block_delta","delta":{"type":"text_delta","text":"hi"}}\n\n'
    b'event: message_delta\ndata: {"type":"message_delta","usage":{"output_tokens":7}}\n\n'
    b'event: message_stop\ndata: {"type":"message_stop"}\n\n'
)
MODEL = "openrouter/deepseek/deepseek-v4.1-flash-1017"


def _fake_upstream():
    seen = []

    class Upstream(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            seen.append({"auth": self.headers.get("Authorization"), "xkey": self.headers.get("x-api-key"),
                         "beta": self.headers.get("anthropic-beta"), "path": self.path, "body": body})
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            self.wfile.write(SSE)

        def log_message(self, *a):
            pass

    up = ThreadingHTTPServer(("127.0.0.1", 0), Upstream)
    threading.Thread(target=up.serve_forever, daemon=True).start()
    return up, seen


@pytest.fixture
def env(tmp_path):
    up, seen = _fake_upstream()
    log = tmp_path / "usage.jsonl"
    srv = proxy.serve(0, f"http://127.0.0.1:{up.server_address[1]}", "REALKEY", "DUMMY", "openrouter/deepseek/", log)
    yield f"http://127.0.0.1:{srv.server_address[1]}", seen, log
    srv.shutdown()
    up.shutdown()


def post(base, model, token="DUMMY", path="/v1/messages?beta=true"):
    body = json.dumps({"model": model, "stream": True, "messages": []}).encode()
    req = urllib.request.Request(base + path, data=body, method="POST", headers={
        "Authorization": f"Bearer {token}", "x-api-key": token,
        "content-type": "application/json", "anthropic-version": "2023-06-01"})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, r.read(), body
    except urllib.error.HTTPError as e:
        return e.code, e.read(), body


def test_rejects_non_deepseek_and_never_calls_upstream(env):
    base, seen, log = env
    assert post(base, "claude-sonnet-5-5")[0] == 403
    assert seen == [] and not log.exists()


def test_rejects_wrong_token(env):
    base, seen, _ = env
    assert post(base, MODEL, token="nope")[0] == 401
    assert post(base, MODEL, path="/v1/complete")[0] == 404
    assert seen == []


def test_forwards_with_real_key_and_logs_usage(env):
    base, seen, log = env
    status, data, body = post(base, MODEL)
    assert status == 200 and data == SSE
    assert len(seen) == 1 and seen[0]["auth"] == "Bearer REALKEY" and seen[0]["xkey"] is None
    assert seen[0]["body"] == body and seen[0]["path"] == "/v1/messages?beta=true"
    text = log.read_text()
    lines = text.splitlines()
    assert len(lines) == 1 and "REALKEY" not in text
    rec = json.loads(lines[0])
    assert rec["model"] == MODEL and rec["usage"] == {"input_tokens": 10, "output_tokens": 7} and rec["ts"]
    assert rec["status"] == 200  # the pipeline counts 2xx replies to tell an outage from a coder failure


def test_claude_route_is_off_by_default_and_uses_login_when_on(tmp_path, env):
    base, _, _ = env
    assert post(base, "claude-haiku-5-5")[0] == 403  # default proxy: no Claude at all
    up, seen = _fake_upstream()  # stands in for Anthropic
    srv = proxy.serve(0, "http://127.0.0.1:9", "REALKEY", "DUMMY", "openrouter/deepseek/", tmp_path / "u.jsonl",
                      claude_prefix="claude-haiku-", claude_token=lambda: "LOGIN",
                      claude_upstream=f"http://127.0.0.1:{up.server_address[1]}")
    try:
        b = f"http://127.0.0.1:{srv.server_address[1]}"
        assert post(b, "claude-sonnet-5-5")[0] == 403  # only the configured prefix
        assert post(b, "claude-haiku-5-5")[0] == 200
        assert seen[-1]["auth"] == "Bearer LOGIN" and seen[-1]["xkey"] is None
        assert proxy.OAUTH_BETA in seen[-1]["beta"] and len(seen) == 1
        assert json.loads((tmp_path / "u.jsonl").read_text())["model"] == "claude-haiku-5-5"
    finally:
        srv.shutdown()
        up.shutdown()
