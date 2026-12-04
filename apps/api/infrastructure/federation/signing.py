"""Signed requests between paired instances.

The two owners exchange one secret when they pair, and from then on every
request carries four headers: the sender's instance id, a unix timestamp, a
single-use nonce and an HMAC-SHA256 over the request. The signature covers the
method, the path, the timestamp, the nonce and a hash of the body, so a captured
request cannot be replayed with another payload or against another route.

Replay protection is the nonce: the receiver remembers every nonce it accepted
for twice the allowed clock skew and refuses a second use. The timestamp is
checked against the same window, so a capture older than the window is refused
even after its nonce has been pruned from the table.
"""

import hashlib
import hmac
import secrets
import time
from datetime import datetime, timedelta, timezone
from typing import Mapping
from urllib.parse import urlsplit

from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from apps.api.models import FederationNonce

INSTANCE_HEADER = "X-Auralith-Instance"
TIMESTAMP_HEADER = "X-Auralith-Timestamp"
NONCE_HEADER = "X-Auralith-Nonce"
SIGNATURE_HEADER = "X-Auralith-Signature"

MAX_SKEW_SECONDS = 300
NONCE_BYTES = 18
NONCE_RETENTION_SECONDS = MAX_SKEW_SECONDS * 2
SIGNATURE_HEX_LENGTH = 64
# The pairing secret the initiator generates and both instances keep.
MIN_PAIRING_SECRET_LENGTH = 32
PAIRING_PROOF_PREFIX = "auralith-pair-v1"


class FederationAuthError(Exception):
    """A signed request is missing, stale, replayed or badly signed."""


def _path_of(path: str) -> str:
    return urlsplit(path or "/").path or "/"


def canonical_request(method: str, path: str, timestamp: int, nonce: str, body: bytes = b"") -> str:
    body_hash = hashlib.sha256(body or b"").hexdigest()
    return "\n".join(
        [str(method).upper(), _path_of(path), str(timestamp), str(nonce), body_hash]
    )


def sign(
    secret: str,
    method: str,
    path: str,
    timestamp: int,
    nonce: str,
    body: bytes = b"",
) -> str:
    message = canonical_request(method, path, timestamp, nonce, body).encode("utf-8")
    return hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()


def signature_headers(
    secret: str,
    instance_id: str,
    method: str,
    path: str,
    body: bytes = b"",
    timestamp: int | None = None,
    nonce: str | None = None,
) -> dict[str, str]:
    """Everything a sender needs to call a paired instance."""
    signed_at = int(time.time()) if timestamp is None else int(timestamp)
    value = nonce or secrets.token_urlsafe(NONCE_BYTES)
    return {
        INSTANCE_HEADER: str(instance_id),
        TIMESTAMP_HEADER: str(signed_at),
        NONCE_HEADER: value,
        SIGNATURE_HEADER: sign(secret, method, path, signed_at, value, body),
    }


def pairing_proof(
    secret: str,
    instance_id: str,
    base_url: str,
    timestamp: int,
    nonce: str,
) -> str:
    """Proof that the initiator of a pairing holds the secret it is sending.

    A symmetric pairing carries the new shared secret to the other instance in
    one request. The proof binds that secret to the sender's id, its public URL
    and a fresh timestamp, so the fields cannot be swapped for another instance's
    or replayed long after they were sent. It is not an authentication of a
    stranger: pairing alone grants no access to anything.
    """
    message = "\n".join(
        [
            PAIRING_PROOF_PREFIX,
            str(instance_id),
            str(base_url),
            str(timestamp),
            str(nonce),
        ]
    ).encode("utf-8")
    return hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()


def verify_pairing_proof(
    secret: str,
    instance_id: str,
    base_url: str,
    timestamp: int,
    nonce: str,
    proof: str,
    now: float | None = None,
    max_skew: int = MAX_SKEW_SECONDS,
) -> None:
    """Raise ``FederationAuthError`` unless a pairing proof is fresh and valid."""
    if len(secret) < MIN_PAIRING_SECRET_LENGTH:
        raise FederationAuthError("Pairing secret is too short")
    try:
        signed_at = int(timestamp)
    except (TypeError, ValueError) as error:
        raise FederationAuthError("Invalid pairing timestamp") from error
    current = int(time.time() if now is None else now)
    if abs(current - signed_at) > max_skew:
        raise FederationAuthError("Pairing request is outside the allowed window")
    if not 16 <= len(nonce) <= 64:
        raise FederationAuthError("Invalid pairing nonce")
    expected = pairing_proof(secret, instance_id, base_url, signed_at, nonce)
    if not hmac.compare_digest(expected, str(proof or "")):
        raise FederationAuthError("Invalid pairing proof")


def _header(headers: Mapping[str, str], name: str) -> str | None:
    value = headers.get(name)
    if value is None:
        value = headers.get(name.lower())
    if not isinstance(value, str):
        return None
    return value.strip() or None


def verify_request(
    secret: str,
    headers: Mapping[str, str],
    method: str,
    path: str,
    body: bytes = b"",
    now: float | None = None,
    max_skew: int = MAX_SKEW_SECONDS,
) -> str:
    """Check a signed request and return the nonce the caller must remember."""
    instance = _header(headers, INSTANCE_HEADER)
    timestamp = _header(headers, TIMESTAMP_HEADER)
    nonce = _header(headers, NONCE_HEADER)
    signature = _header(headers, SIGNATURE_HEADER)
    if not (instance and timestamp and nonce and signature):
        raise FederationAuthError("Signed request headers are missing")
    try:
        signed_at = int(timestamp)
    except (TypeError, ValueError) as error:
        raise FederationAuthError("Invalid request timestamp") from error
    current = int(time.time() if now is None else now)
    if abs(current - signed_at) > max_skew:
        raise FederationAuthError("Request timestamp is outside the allowed window")
    if not 16 <= len(nonce) <= 64:
        raise FederationAuthError("Invalid request nonce")
    if len(signature) != SIGNATURE_HEX_LENGTH:
        raise FederationAuthError("Invalid request signature")
    expected = sign(secret, method, path, signed_at, nonce, body)
    if not hmac.compare_digest(expected, signature):
        raise FederationAuthError("Invalid request signature")
    return nonce


def remember_nonce(
    db: Session,
    instance_id: str,
    nonce: str,
    now: datetime | None = None,
    retention_seconds: int = NONCE_RETENTION_SECONDS,
) -> bool:
    """Store a nonce; ``False`` means it was already used, so this is a replay."""
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).replace(tzinfo=None)
    cutoff = current - timedelta(seconds=retention_seconds)
    # Pruning on every call keeps the table proportional to the traffic of one
    # window instead of the lifetime of the instance.
    db.execute(delete(FederationNonce).where(FederationNonce.seen_at < cutoff))
    db.add(FederationNonce(instance_id=instance_id, nonce=nonce, seen_at=current))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return False
    return True
