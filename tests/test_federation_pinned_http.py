from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from urllib.request import Request

from apps.api.infrastructure.federation import pinned_http


def test_pinned_connection_uses_the_validated_ip_and_keeps_the_host(monkeypatch):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = self.headers["Host"].encode("ascii")
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    real_create_connection = pinned_http.socket.create_connection
    connected_to = []

    def record_connection(address, timeout=None, source_address=None):
        connected_to.append(address)
        return real_create_connection(address, timeout, source_address)

    monkeypatch.setattr(pinned_http.socket, "create_connection", record_connection)
    host = f"peer.invalid:{server.server_port}"
    try:
        with pinned_http.open_pinned(
            Request(f"http://{host}/"), ("127.0.0.1",), timeout=2
        ) as response:
            assert response.read().decode("ascii") == host
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert connected_to == [("127.0.0.1", server.server_port)]
