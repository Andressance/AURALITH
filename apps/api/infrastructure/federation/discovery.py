"""Read another instance's public identity without becoming an SSRF proxy.

Only HTTPS is accepted, credentials and query strings are refused, redirects are
never followed, and the host is resolved right before the request so a name that
points at loopback, a private range, link-local metadata or a reserved address is
rejected instead of fetched.
"""

import ipaddress
import json
import os
import socket
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request

from apps.api.infrastructure.federation.pinned_http import open_pinned
from apps.api.infrastructure.federation.identity import (
    PROTOCOL_VERSION,
    clean_features,
)

WELL_KNOWN_PATH = "/.well-known/auralith"
TIMEOUT_SECONDS = 5
MAX_BODY_BYTES = 16 * 1024
INSTANCE_ID_MIN = 8
INSTANCE_ID_MAX = 64
NAME_LIMIT = 120


TEST_LOOPBACK_ENV = "AURALITH_FEDERATION_TEST_LOOPBACK"
TEST_HOSTS_ENV = "AURALITH_FEDERATION_TEST_HOSTS"
LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost"}


class DiscoveryError(Exception):
    """The remote URL is unsupported, unreachable or not an Auralith instance."""


def test_hosts() -> set[str]:
    """Loopback origins a test explicitly listed, and nothing else.

    Federation refuses plain HTTP and private addresses so an instance cannot be
    turned into an SSRF proxy. The two-instance suite runs on loopback, so it can
    opt in to exact ``host:port`` origins. The flag is ignored outside a
    development instance and when no hosts are listed, so production behaviour is
    unchanged.
    """
    if os.getenv("AURALITH_ENV", "production").strip().lower() != "development":
        return set()
    enabled = os.getenv(TEST_LOOPBACK_ENV, "false").strip().lower()
    if enabled not in {"1", "true", "yes"}:
        return set()
    raw = os.getenv(TEST_HOSTS_ENV, "")
    return {item.strip().lower() for item in raw.split(",") if item.strip()}


def is_test_origin(parsed) -> bool:
    """True only for a loopback origin that a development instance listed."""
    if (parsed.hostname or "").lower() not in LOOPBACK_HOSTS:
        return False
    try:
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
    except ValueError:
        return False
    return f"{(parsed.hostname or '').lower()}:{port}" in test_hosts()


def normalize_base_url(raw: str) -> str:
    text = str(raw or "").strip()
    if not text:
        raise DiscoveryError("An instance URL is required")
    parsed = urlparse(text)
    scheme = parsed.scheme.lower()
    try:
        port_number = parsed.port
    except ValueError as error:
        raise DiscoveryError("Instance URL has an invalid port") from error
    if not parsed.hostname:
        raise DiscoveryError("Instance URL has no host")
    if parsed.username or parsed.password:
        raise DiscoveryError("Instance URL must not include credentials")
    if parsed.query or parsed.fragment:
        raise DiscoveryError("Instance URL must not include a query or fragment")
    if scheme != "https" and not (scheme == "http" and is_test_origin(parsed)):
        raise DiscoveryError("Instance URLs must use HTTPS")
    host = parsed.hostname.lower()
    default_port = 443 if scheme == "https" else 80
    port = f":{port_number}" if port_number and port_number != default_port else ""
    return f"{scheme}://{host}{port}{parsed.path.rstrip('/')}"


def is_public_address(value: str) -> bool:
    try:
        address = ipaddress.ip_address(value.split("%")[0])
    except ValueError:
        return False
    return address.is_global and not address.is_multicast


def assert_public_host(
    hostname: str | None, test_origin: bool = False
) -> tuple[str, ...]:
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
        address = ipaddress.ip_address(value.split("%")[0])
        if test_origin:
            if not address.is_loopback:
                raise DiscoveryError("Test instance URL must resolve to loopback")
        elif not is_public_address(value):
            raise DiscoveryError("Instance URL points to a private or reserved address")
    # Keep resolver order for sensible IPv4/IPv6 fallback, while pinning every
    # candidate so the socket cannot resolve the hostname a second time.
    return tuple(dict.fromkeys(info[4][0] for info in infos if info[4]))


def _open(
    request: Request, timeout: int, addresses: tuple[str, ...]
):
    return open_pinned(request, addresses, timeout)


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
        # Only a hint of what the peer offers; every action still checks its own
        # permissions. Sanitised here because it comes from the network.
        "features": clean_features(payload.get("features")),
    }


def fetch_identity(raw_url: str) -> dict:
    """Read ``/.well-known/auralith`` from the instance at ``raw_url``."""
    base_url = normalize_base_url(raw_url)
    parsed = urlparse(base_url)
    addresses = assert_public_host(
        parsed.hostname, test_origin=is_test_origin(parsed)
    )
    request = Request(
        base_url + WELL_KNOWN_PATH,
        headers={"Accept": "application/json", "User-Agent": "Auralith-federation/1"},
    )
    try:
        response = _open(request, TIMEOUT_SECONDS, addresses)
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
