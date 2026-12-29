"""The browser's proxy, over real local sockets. "good.example" stands for a public site."""

import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from core import public_proxy


@pytest.fixture
def site():
    hits = []

    class Site(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            hits.append((self.path, self.headers.get("Host"), self.headers.get("Proxy-Authorization")))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"hello")

    server = ThreadingHTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_port, hits
    server.shutdown()


@pytest.fixture
def proxy(monkeypatch):
    real = public_proxy.public_addresses
    monkeypatch.setattr(public_proxy, "public_addresses", lambda host, port: ["127.0.0.1"] if host == "good.example" else real(host, port))
    server, url = public_proxy.start_public_proxy()
    yield int(url.rsplit(":", 1)[1])
    server.shutdown()


def talk(port, *messages):
    answer = b""
    with socket.create_connection(("127.0.0.1", port), timeout=5) as conn:
        for message in messages:
            conn.sendall(message.encode())
            answer = conn.recv(4096) if message is not messages[-1] else b"".join(iter(lambda: conn.recv(4096), b""))
    return answer


def test_public_pages_pass(proxy, site):
    port, hits = site
    answer = talk(proxy, f"GET http://good.example:{port}/a?b=1 HTTP/1.1\r\nHost: good.example\r\nProxy-Authorization: x\r\n\r\n")
    assert answer.endswith(b"hello") and hits == [("/a?b=1", "good.example", None)]


def test_tunnels_pass(proxy, site):
    port, hits = site
    answer = talk(proxy, f"CONNECT good.example:{port} HTTP/1.1\r\n\r\n", "GET /t HTTP/1.0\r\n\r\n")
    assert answer.endswith(b"hello") and hits[0][0] == "/t"


@pytest.mark.parametrize("request_line", ["GET http://127.0.0.1:{}/x HTTP/1.1", "CONNECT 127.0.0.1:{} HTTP/1.1", "CONNECT localhost:{} HTTP/1.1"])
def test_local_addresses_are_never_contacted(proxy, site, request_line):
    port, hits = site
    answer = talk(proxy, request_line.format(port) + "\r\n\r\n")
    assert b" 403 " in answer.splitlines()[0] and hits == []


@pytest.mark.parametrize("request_line", ["GET /x HTTP/1.1", "GET file:///etc/passwd HTTP/1.1", "CONNECT a:b HTTP/1.1"])
def test_other_requests_are_refused(proxy, request_line):
    assert b" 400 " in talk(proxy, request_line + "\r\n\r\n").splitlines()[0]
