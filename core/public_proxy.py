"""A small proxy on this computer that lets the browser reach the public internet and nothing else.

The browser sends every connection through it: pages, their contents, redirects and
WebSockets. For each one it looks the name up, refuses private and local addresses, and
connects to the very address it checked. A redirect or a changing DNS answer therefore
cannot lead the browser to a service on your machine or network.
"""

import logging
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from core.safe_urls import public_addresses

logger = logging.getLogger(__name__)

CONNECT_TIMEOUT = 10
IDLE_TIMEOUT = 60


def _connect(host: str, port: int) -> socket.socket:
    problem: OSError = OSError("no address")
    for address in public_addresses(host, port):
        try:
            return socket.create_connection((address, port), timeout=CONNECT_TIMEOUT)
        except OSError as exc:
            problem = exc
    raise problem


def _copy(source: socket.socket, target: socket.socket) -> None:
    try:
        while data := source.recv(65536):
            target.sendall(data)
    except OSError:
        pass
    finally:
        for end, how in ((source, socket.SHUT_RD), (target, socket.SHUT_WR)):
            try:
                end.shutdown(how)
            except OSError:
                pass


class _Handler(BaseHTTPRequestHandler):
    rbufsize = 0  # nothing of a tunnel may get stuck in a read buffer
    timeout = IDLE_TIMEOUT

    def log_message(self, *args):
        pass  # addresses of visited pages stay out of the logs

    def _open(self, host: str | None, port: int) -> socket.socket | None:
        try:
            if not host:
                raise ValueError("no host")
            remote = _connect(host, port)
        except ValueError:
            self.send_error(403, "Blocked: not a public address")
            return None
        except OSError:
            self.send_error(502, "Could not connect")
            return None
        remote.settimeout(IDLE_TIMEOUT)
        return remote

    def _relay(self, remote: socket.socket) -> None:
        self.close_connection = True
        with remote:
            back = threading.Thread(target=_copy, args=(remote, self.connection), daemon=True)
            back.start()
            _copy(self.connection, remote)
            back.join()

    def do_CONNECT(self):
        try:
            target = urlsplit(f"//{self.path}")
            host, port = target.hostname, target.port or 443
        except ValueError:
            self.send_error(400)
            return
        if remote := self._open(host, port):
            self.wfile.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
            self._relay(remote)

    def _forward(self):
        try:
            target = urlsplit(self.path)
            host, port = target.hostname, target.port or 80
        except ValueError:
            self.send_error(400)
            return
        if target.scheme != "http":
            self.send_error(400)
            return
        if remote := self._open(host, port):
            path = (target.path or "/") + (f"?{target.query}" if target.query else "")
            lines = [f"{self.command} {path} HTTP/1.1"]
            # One request per connection, so the next one is checked again.
            lines += [f"{k}: {v}" for k, v in self.headers.items() if k.lower() not in {"connection", "proxy-connection", "proxy-authorization", "keep-alive"}]
            lines += ["Connection: close", "", ""]
            remote.sendall("\r\n".join(lines).encode("latin-1", "replace"))
            self._relay(remote)

    do_GET = do_HEAD = do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = _forward


class _Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        logger.debug("The browser proxy dropped a connection", exc_info=True)


def start_public_proxy() -> tuple[ThreadingHTTPServer, str]:
    """Starts it on a free local port. Returns the server and its address."""
    server = _Server(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, name="jarvis-browser-proxy", daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_port}"
