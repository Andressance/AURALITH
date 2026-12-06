"""Short-lived playback grants for remote audio.

A grant is a capability, never a copy: the audio stays on the instance that owns
it, and the listener's browser fetches it directly from there. The token travels
in the URL path because a media element cannot send an Authorization header, so
it is opaque, single-resource and short-lived; only its digest is stored, which
means a leaked database cannot mint a working URL.

The receiver never persists a grant. It asks the source, signed, for one grant
per track and hands the URL to the browser. A grant points at exactly one
resource: a shared playlist, a granted library or a shared track/album.
Blocking, unfriending, revoking the share or unpairing therefore takes effect on
the source side, where this table lives, without waiting for the token to
expire.
"""

import hashlib
import logging
import os
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from apps.api.models import RemoteAudioGrant, normalize_utc

GRANT_PATH = "/api/federation/audio/grant"
STREAM_PREFIX = "/api/federation/audio/"

DEFAULT_GRANT_TTL_SECONDS = 120
MIN_GRANT_TTL_SECONDS = 60
MAX_GRANT_TTL_SECONDS = 600
# A development instance may use a one-second TTL so the two-instance suite can
# prove expiry without sleeping for minutes. Production is clamped to a floor.
GRANT_TTL_ENV = "AURALITH_FEDERATION_AUDIO_GRANT_TTL_SECONDS"

TOKEN_BYTES = 32
TOKEN_MIN_LENGTH = 20
TOKEN_MAX_LENGTH = 128
# One seek produces several Range requests, so this is deliberately generous.
# It is a backstop against turning a grant into an unlimited download link, not
# a limit on normal playback.
MAX_GRANT_REQUESTS = 600
# A new grant replaces the older ones for the same listener and track, so a
# retry or a re-open never piles up rows.
MAX_GRANTS_PER_RESOURCE = 3
# The table is pruned on every issue; these bound it even under a flood.
MAX_ACTIVE_GRANTS = 5000
EXPIRED_RETENTION_SECONDS = 3600
REDACTED = "<redacted>"


def redact_stream_path(path: str) -> str:
    """Hide the token in an access-log path; the path is the credential.

    ``/api/federation/audio/grant`` is a normal endpoint name, not a token, so it
    is left alone. Anything after the prefix (and before a query string) is
    replaced, whatever its shape.
    """
    value = str(path or "")
    index = value.find(STREAM_PREFIX)
    if index == -1:
        return value
    head = value[: index + len(STREAM_PREFIX)]
    token = value[index + len(STREAM_PREFIX) :].split("?", 1)[0]
    if not token or token == "grant":
        return value
    return head + REDACTED


class AccessLogFilter(logging.Filter):
    """Redact granted tokens from ``uvicorn.access`` records."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, tuple) and len(args) >= 3 and isinstance(args[2], str):
            redacted = redact_stream_path(args[2])
            if redacted != args[2]:
                values = list(args)
                values[2] = redacted
                record.args = tuple(values)
        return True


def _now(now: datetime | None = None) -> datetime:
    current = now or datetime.now(timezone.utc)
    return normalize_utc(current).replace(tzinfo=None)


def _naive(value: datetime) -> datetime:
    return normalize_utc(value).replace(tzinfo=None)


def grant_ttl_seconds() -> int:
    """How long a grant stays valid, clamped so it can never be permanent."""
    raw = os.getenv(GRANT_TTL_ENV, "").strip()
    try:
        configured = int(raw) if raw else DEFAULT_GRANT_TTL_SECONDS
    except ValueError:
        configured = DEFAULT_GRANT_TTL_SECONDS
    development = os.getenv("AURALITH_ENV", "production").strip().lower() == "development"
    floor = 1 if development else MIN_GRANT_TTL_SECONDS
    return max(floor, min(configured, MAX_GRANT_TTL_SECONDS))


def new_token() -> str:
    return secrets.token_urlsafe(TOKEN_BYTES)


def token_digest(token: str) -> str:
    return hashlib.sha256(str(token).encode("utf-8")).hexdigest()


def prune(db: Session, now: datetime | None = None) -> None:
    """Drop grants that are long expired, then trim the table to its ceiling.

    Called before every issue, the same way federation nonces are pruned, so the
    table stays proportional to recent traffic instead of the instance's life.
    """
    current = _now(now)
    cutoff = current - timedelta(seconds=EXPIRED_RETENTION_SECONDS)
    db.execute(
        delete(RemoteAudioGrant).where(RemoteAudioGrant.expires_at < cutoff)
    )
    total = db.scalar(select(func.count()).select_from(RemoteAudioGrant)) or 0
    excess = total - MAX_ACTIVE_GRANTS
    if excess > 0:
        stale = db.scalars(
            select(RemoteAudioGrant.id)
            .order_by(RemoteAudioGrant.expires_at, RemoteAudioGrant.id)
            .limit(excess)
        ).all()
        if stale:
            db.execute(delete(RemoteAudioGrant).where(RemoteAudioGrant.id.in_(stale)))
    db.flush()


def issue(
    db: Session,
    *,
    user_id: int,
    instance_id: str,
    listener_key: str,
    track_id: int,
    playlist_id: int | None = None,
    library_owner_key: str | None = None,
    item_share_id: int | None = None,
    download: bool = False,
    now: datetime | None = None,
    ttl_seconds: int | None = None,
) -> tuple[RemoteAudioGrant, str]:
    """Mint a grant for one listener and one track, and return its token once.

    The resource is a playlist, a granted library or a shared item, never more
    than one: the stream endpoint uses it to know which permission to re-check.
    """
    resources = [playlist_id, library_owner_key, item_share_id]
    if sum(value is not None for value in resources) != 1:
        raise ValueError("A grant needs exactly one resource")
    current = _now(now)
    prune(db, now=current)
    conditions = [
        RemoteAudioGrant.user_id == user_id,
        RemoteAudioGrant.instance_id == instance_id,
        RemoteAudioGrant.listener_key == listener_key,
        RemoteAudioGrant.track_id == track_id,
        RemoteAudioGrant.download.is_(bool(download)),
    ]
    if playlist_id is not None:
        conditions.append(RemoteAudioGrant.playlist_id == playlist_id)
    elif library_owner_key is not None:
        conditions.append(
            RemoteAudioGrant.library_owner_key == library_owner_key
        )
    else:
        conditions.append(RemoteAudioGrant.item_share_id == item_share_id)
    previous = db.scalars(
        select(RemoteAudioGrant)
        .where(*conditions)
        .order_by(RemoteAudioGrant.created_at, RemoteAudioGrant.id)
    ).all()
    excess = len(previous) - (MAX_GRANTS_PER_RESOURCE - 1)
    for row in previous[: max(0, excess)]:
        db.delete(row)

    ttl = grant_ttl_seconds() if ttl_seconds is None else int(ttl_seconds)
    ttl = max(1, min(ttl, MAX_GRANT_TTL_SECONDS))
    token = new_token()
    grant = RemoteAudioGrant(
        token_hash=token_digest(token),
        instance_id=instance_id,
        user_id=user_id,
        listener_key=listener_key,
        playlist_id=playlist_id,
        library_owner_key=library_owner_key,
        item_share_id=item_share_id,
        track_id=track_id,
        created_at=current,
        expires_at=current + timedelta(seconds=ttl),
        requests=0,
        download=bool(download),
    )
    db.add(grant)
    db.commit()
    db.refresh(grant)
    return grant, token


def find(db: Session, token: str, now: datetime | None = None) -> RemoteAudioGrant | None:
    """Resolve a token to a live grant; unknown, malformed and expired are None."""
    value = str(token or "")
    if not TOKEN_MIN_LENGTH <= len(value) <= TOKEN_MAX_LENGTH:
        return None
    grant = db.scalar(
        select(RemoteAudioGrant).where(
            RemoteAudioGrant.token_hash == token_digest(value)
        )
    )
    if grant is None or _naive(grant.expires_at) <= _now(now):
        return None
    return grant


def claim_request(
    db: Session, grant: RemoteAudioGrant, now: datetime | None = None
) -> bool:
    """Atomically count one use; ``False`` when expired or already used up."""
    current = _now(now)
    claimed = db.execute(
        update(RemoteAudioGrant)
        .where(
            RemoteAudioGrant.id == grant.id,
            RemoteAudioGrant.expires_at > current,
            RemoteAudioGrant.requests < MAX_GRANT_REQUESTS,
        )
        .values(requests=RemoteAudioGrant.requests + 1)
    )
    db.commit()
    if claimed.rowcount != 1:
        return False
    # Keep callers and in-memory checks in sync with concurrent successful uses.
    db.refresh(grant)
    return True
