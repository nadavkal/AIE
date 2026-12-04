"""TCP relay for the offline bench coder: listens on LISTEN_PORT, forwards every connection to TARGET_HOST:TARGET_PORT
(AIE's model proxy on the host). Runs in its own container on the internal network + the default bridge; the coder
reaches only this. Stdlib only. Usage: python relay.py LISTEN_PORT TARGET_HOST TARGET_PORT"""
import socket
import sys
import threading


def pipe(src, dst):
    try:
        while data := src.recv(65536):
            dst.sendall(data)
    except OSError:
        pass
    finally:
        for s in (src, dst):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


def serve(listen_port: int, host: str, port: int) -> None:
    srv = socket.create_server(("0.0.0.0", listen_port), reuse_port=False)
    while True:
        client, _ = srv.accept()
        try:
            upstream = socket.create_connection((host, port), timeout=30)
            upstream.settimeout(None)
        except OSError:
            client.close()
            continue
        for a, b in ((client, upstream), (upstream, client)):
            threading.Thread(target=pipe, args=(a, b), daemon=True).start()


if __name__ == "__main__":
    serve(int(sys.argv[1]), sys.argv[2], int(sys.argv[3]))
