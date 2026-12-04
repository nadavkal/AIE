"""The bench coder's network: from OFFLINE_NET only the relay (and through it the host proxy) is reachable.
Needs Docker; skipped without it."""
import http.server
import subprocess
import threading

import pytest

from aie import workspace

PROBE = """
import socket, urllib.request
def ok(f):
    try:
        f(); return "open"
    except Exception:
        return "blocked"
print(ok(lambda: urllib.request.urlopen("{relay}/", timeout=10).read()),
      ok(lambda: urllib.request.urlopen("https://github.com", timeout=10)),
      ok(lambda: socket.gethostbyname("proxy.golang.org")),
      ok(lambda: urllib.request.urlopen("http://host.docker.internal:{port}/", timeout=10)),
      ok(lambda: socket.create_connection(("1.1.1.1", 443), timeout=5)))
"""


@pytest.mark.skipif(subprocess.run(["docker", "info"], capture_output=True).returncode != 0, reason="no docker")
def test_offline_coder_reaches_only_the_relay():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), http.server.SimpleHTTPRequestHandler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    name = "aie-relay-pytest"
    try:
        relay = workspace.start_relay(name, srv.server_address[1])
        out = subprocess.run(["docker", "run", "--rm", "--network", workspace.OFFLINE_NET, workspace.RELAY_IMAGE,
                              "python", "-c", PROBE.format(relay=relay, port=srv.server_address[1])],
                             capture_output=True, text=True, timeout=120).stdout.split()
        assert out == ["open", "blocked", "blocked", "blocked", "blocked"], out  # relay | github, dns, host, raw ip
    finally:
        workspace.stop_relay(name)
        srv.shutdown()
