"""Call another instance, signed with the secret the pair exchanged.

Every outbound federation request goes through here so the same rules apply in
one place: the URL is normalised and its host resolved before connecting, plain
HTTP and private addresses are refused (except an explicitly listed test origin),
and redirects are never followed, because one could point at an address that was
never checked.
"""

import json
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

from apps.api.infrastructure.federation import discovery, signing

TIMEOUT_SECONDS = 5
MAX_BODY_BYTES = 64 * 1024
USER_AGENT = "Auralith-federation/1"


class FederationClientError(Exception):
    """The peer could not be reached or answered something unusable."""


class _RejectRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _open(request: Request, timeout: int):
    return build_opener(_RejectRedirects()).open(request, timeout=timeout)


def _read_body(response, max_bytes: int = MAX_BODY_BYTES) -> dict:
    with response:
        raw = response.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise FederationClientError("The other instance answered too much data")
    if not raw:
        return {}
    try:
        payload = json.loads(raw)
    except (ValueError, UnicodeDecodeError) as error:
        raise FederationClientError("The other instance did not answer JSON") from error
    return payload if isinstance(payload, dict) else {}


def _check_target(base_url: str) -> str:
    """Normalise and vet a peer URL, reporting every refusal the same way."""
    try:
        url = discovery.normalize_base_url(base_url)
        parsed = urlparse(url)
        discovery.assert_public_host(
            parsed.hostname, test_origin=discovery.is_test_origin(parsed)
        )
    except discovery.DiscoveryError as error:
        raise FederationClientError(str(error)) from error
    return url


def post_json(
    base_url: str,
    path: str,
    payload: dict | None = None,
    timeout: int = TIMEOUT_SECONDS,
) -> tuple[int, dict]:
    """POST a JSON body without a signature (pairing is the only such call)."""
    url = _check_target(base_url)
    body = json.dumps(payload or {}).encode("utf-8")
    request = Request(
        url + path,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        },
    )
    try:
        response = _open(request, timeout)
    except HTTPError as error:
        return error.code, _safe_error_body(error)
    except (URLError, OSError) as error:
        raise FederationClientError("Could not reach that instance") from error
    return response.status, _read_body(response)


def post_signed(
    base_url: str,
    path: str,
    payload: dict | None = None,
    secret: str = "",
    instance_id: str = "",
    timeout: int = TIMEOUT_SECONDS,
    max_bytes: int = MAX_BODY_BYTES,
) -> tuple[int, dict]:
    """POST a JSON body with the federation signature headers of this instance."""
    url = _check_target(base_url)
    body = json.dumps(payload or {}).encode("utf-8")
    headers = signing.signature_headers(secret, instance_id, "POST", path, body)
    headers.update(
        {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        }
    )
    request = Request(url + path, data=body, method="POST", headers=headers)
    try:
        response = _open(request, timeout)
    except HTTPError as error:
        return error.code, _safe_error_body(error)
    except (URLError, OSError) as error:
        raise FederationClientError("Could not reach that instance") from error
    return response.status, _read_body(response, max_bytes)


def _safe_error_body(error: HTTPError) -> dict:
    """A peer's own error body, when it is small JSON; otherwise just the code."""
    try:
        raw = error.read(MAX_BODY_BYTES + 1)
    except OSError:
        return {}
    if not raw or len(raw) > MAX_BODY_BYTES:
        return {}
    try:
        payload = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}
