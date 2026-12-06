"""HTTP connections pinned to addresses that passed federation URL checks."""

import http.client
import socket
from urllib.request import (
    HTTPHandler,
    HTTPRedirectHandler,
    HTTPSHandler,
    ProxyHandler,
    Request,
    build_opener,
)


class _RejectRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def open_pinned(request: Request, addresses: tuple[str, ...], timeout: int):
    """Open a URL through one of its already-validated IP addresses.

    The URL keeps its hostname, so HTTP Host and TLS certificate checks still
    use the peer's public name while the TCP connection cannot re-resolve it.
    Environment proxies are disabled because they would resolve the name again
    on another machine and bypass this pin.
    """
    if not addresses:
        raise OSError("No validated addresses for federation peer")

    class PinnedHTTPConnection(http.client.HTTPConnection):
        def connect(self):
            self.sock = _connect(
                addresses, self.port, self.timeout, self.source_address
            )

    class PinnedHTTPSConnection(http.client.HTTPSConnection):
        def connect(self):
            raw = _connect(addresses, self.port, self.timeout, self.source_address)
            try:
                self.sock = self._context.wrap_socket(raw, server_hostname=self.host)
            except Exception:
                raw.close()
                raise

    class PinnedHTTPHandler(HTTPHandler):
        def http_open(self, req):
            return self.do_open(PinnedHTTPConnection, req)

    class PinnedHTTPSHandler(HTTPSHandler):
        def https_open(self, req):
            return self.do_open(PinnedHTTPSConnection, req)

    opener = build_opener(
        ProxyHandler({}),
        _RejectRedirects(),
        PinnedHTTPHandler(),
        PinnedHTTPSHandler(),
    )
    return opener.open(request, timeout=timeout)


def _connect(
    addresses: tuple[str, ...], port: int, timeout: int, source_address
) -> socket.socket:
    last_error = None
    for address in addresses:
        try:
            return socket.create_connection(
                (address, port), timeout=timeout, source_address=source_address
            )
        except OSError as error:
            last_error = error
    if last_error is not None:
        raise last_error
    raise OSError("Could not connect to any validated federation address")
