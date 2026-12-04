"""Read another instance's public identity without becoming an SSRF proxy.

Only HTTPS is accepted, credentials and query strings are refused, redirects are
never followed, and the host is resolved right before the request so a name that
points at loopback, a private range, link-local metadata or a reserved address is
rejected instead of fetched.
"""

import ipaddress
import json
import socket
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

from apps.api.infrastructure.federation.identity import PROTOCOL_VERSION

WELL_KNOWN_PATH = "/.well-known/auralith"
TIMEOUT_SECONDS = 5
MAX_BODY_BYTES = 16 * 1024
INSTANCE_ID_MIN = 8
INSTANCE_ID_MAX = 64
NAME_LIMIT = 120


class DiscoveryError(Exception):
    """The remote URL is unsupported, unreachable or not an Auralith instance."""


def normalize_base_url(raw: str) -> str:
    text = str(raw or "").strip()
    if not text:
        raise DiscoveryError("An instance URL is required")
    parsed = urlparse(text)
    if parsed.scheme.lower() != "https":
        raise DiscoveryError("Instance URLs must use HTTPS")
    if not parsed.hostname:
        raise DiscoveryError("Instance URL has no host")
    if parsed.username or parsed.password:
        raise DiscoveryError("Instance URL must not include credentials")
    if parsed.query or parsed.fragment:
        raise DiscoveryError("Instance URL must not include a query or fragment")
    host = parsed.hostname.lower()
    port = f":{parsed.port}" if parsed.port and parsed.port != 443 else ""
    return f"https://{host}{port}{parsed.path.rstrip('/')}"


def is_public_address(value: str) -> bool:
    try:
        address = ipaddress.ip_address(value.split("%")[0])
    except ValueError:
        return False
    return address.is_global and not address.is_multicast


def assert_public_host(hostname: str | None) -> None:
    if not hostname:
        raise DiscoveryError("Instance URL has no host")
    try:
        infos = socket.getaddrinfo(hostname, None)
    except OSError as error:
        raise DiscoveryError("Could not resolve the instance host") from error
    addresses = {info[4][0] for info in infos if info[4]}
    if not addresses:
        raise DiscoveryError("Could not resolve the instance host")
    for value in addresses:
        if not is_public_address(value):
            raise DiscoveryError("Instance URL points to a private or reserved address")


class _RejectRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # A redirect could point at an internal address that was never checked.
        return None


def _open(request: Request, timeout: int = TIMEOUT_SECONDS):
    return build_opener(_RejectRedirects()).open(request, timeout=timeout)


def validate_identity(payload, base_url: str) -> dict:
    if not isinstance(payload, dict):
        raise DiscoveryError("Instance discovery did not return a JSON object")
    instance_id = str(payload.get("instance_id") or "").strip()
    if not INSTANCE_ID_MIN <= len(instance_id) <= INSTANCE_ID_MAX:
        raise DiscoveryError("Instance discovery returned an invalid instance id")
    if not all(character.isalnum() or character in "-_" for character in instance_id):
        raise DiscoveryError("Instance discovery returned an invalid instance id")
    if payload.get("federation") is not True:
        raise DiscoveryError("That instance has federation disabled")
    protocol = payload.get("protocol", PROTOCOL_VERSION)
    if not isinstance(protocol, int) or protocol < 1:
        raise DiscoveryError("Instance discovery returned an invalid protocol")
    if protocol > PROTOCOL_VERSION:
        raise DiscoveryError(
            f"That instance speaks federation protocol {protocol}; this one speaks {PROTOCOL_VERSION}"
        )
    name = str(payload.get("name") or "").strip()[:NAME_LIMIT] or "Auralith"
    return {
        "instance_id": instance_id,
        "base_url": base_url,
        "name": name,
        "protocol": protocol,
    }


def fetch_identity(raw_url: str) -> dict:
    """Read ``/.well-known/auralith`` from the instance at ``raw_url``."""
    base_url = normalize_base_url(raw_url)
    assert_public_host(urlparse(base_url).hostname)
    request = Request(
        base_url + WELL_KNOWN_PATH,
        headers={"Accept": "application/json", "User-Agent": "Auralith-federation/1"},
    )
    try:
        response = _open(request)
    except HTTPError as error:
        raise DiscoveryError(f"Instance discovery failed with HTTP {error.code}") from error
    except (URLError, OSError) as error:
        raise DiscoveryError("Could not reach that instance") from error
    with response:
        body = response.read(MAX_BODY_BYTES + 1)
    if len(body) > MAX_BODY_BYTES:
        raise DiscoveryError("Instance discovery response is too large")
    try:
        payload = json.loads(body)
    except (ValueError, UnicodeDecodeError) as error:
        raise DiscoveryError("Instance discovery did not return JSON") from error
    return validate_identity(payload, base_url)
