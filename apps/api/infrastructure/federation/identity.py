"""The identity this instance presents to the rest of the federation.

The id and the secret live in ``instance_settings`` so they survive restarts and
redeploys. Rotating the id would orphan every pairing and rotating the secret
would break every instance already paired with this one, so both are created
once and then read back.

The owner also chooses whether the instance is private or federated from the
profile page. That choice is stored too, so it beats the environment: the env
variable is only the starting point of a fresh install.
"""

import os
import secrets
import uuid
from typing import TYPE_CHECKING

from sqlalchemy.exc import IntegrityError

from apps.api.instance_settings import get_setting, set_setting

if TYPE_CHECKING:  # pragma: no cover - typing only
    from sqlalchemy.orm import Session

INSTANCE_ID_KEY = "federation_instance_id"
INSTANCE_SECRET_KEY = "federation_secret"
# What the owner picked in the profile page, which overrides the env default.
FEDERATION_MODE_KEY = "federation_mode"

# Bumped only when a change cannot be read by the previous protocol.
# 2 adds the signed unpair request, so a peer has to know it before a removal
# can be propagated instead of silently leaving a one-sided pair behind.
# 3 adds the signed remote-friendship endpoints.
# 4 makes an unsolicited pairing wait for the receiving owner's approval, so a
# fake instance can no longer turn itself into a peer and churn the table.
# 5 adds the signed read-only remote-playlist endpoints.
PROTOCOL_VERSION = 5

MODE_PRIVATE = "private"
MODE_FEDERATED = "federated"
MODES = (MODE_PRIVATE, MODE_FEDERATED)

SECRET_BYTES = 32
MIN_SECRET_LENGTH = 32
NAME_LIMIT = 120
DEFAULT_NAME = "Auralith"
# The URL other instances should use to reach this one. Behind a proxy the
# request scheme and host are not always what the peer can reach, so this is
# explicit in production; without it the request origin is used.
PUBLIC_URL_ENV = "AURALITH_PUBLIC_URL"


def default_mode() -> str:
    """What a fresh install does before the owner chooses: federation is opt-in."""
    opted_in = os.getenv("AURALITH_FEDERATION_ENABLED", "false").strip().lower()
    return MODE_FEDERATED if opted_in in {"1", "true", "yes"} else MODE_PRIVATE


def federation_mode(db: "Session") -> str:
    stored = get_setting(db, FEDERATION_MODE_KEY)
    return stored if stored in MODES else default_mode()


def federation_enabled(db: "Session") -> bool:
    return federation_mode(db) == MODE_FEDERATED


def instance_name() -> str:
    name = os.getenv("AURALITH_INSTANCE_NAME", DEFAULT_NAME).strip() or DEFAULT_NAME
    return name[:NAME_LIMIT]


def new_shared_secret() -> str:
    """A secret to hand to another instance's owner when pairing."""
    return secrets.token_urlsafe(SECRET_BYTES)


def public_base_url(request) -> str:
    """The URL this instance advertises when it initiates a pairing."""
    configured = os.getenv(PUBLIC_URL_ENV, "").strip().rstrip("/")
    if configured:
        return configured
    return str(request.base_url).rstrip("/")


def _stored_or_new(db: "Session", key: str, make) -> str:
    existing = get_setting(db, key)
    if existing:
        return existing
    value = make()
    # Two workers can create the row at the same time: the loser of the race
    # reads what the winner stored instead of failing the request.
    savepoint = db.begin_nested()
    try:
        set_setting(db, key, value)
        savepoint.commit()
    except IntegrityError:
        savepoint.rollback()
        return get_setting(db, key) or value
    db.commit()
    return value


def instance_id(db: "Session") -> str:
    return _stored_or_new(db, INSTANCE_ID_KEY, lambda: uuid.uuid4().hex)


def instance_secret(db: "Session") -> str:
    return _stored_or_new(db, INSTANCE_SECRET_KEY, lambda: new_shared_secret())


def user_federation_key(db: "Session", user) -> str:
    """The opaque key another instance addresses one local account by.

    Created on first use, so accounts that predate federation need no backfill,
    and unique, so a key can never point at two people.
    """
    if user.federation_key:
        return user.federation_key
    for _ in range(3):
        value = uuid.uuid4().hex
        savepoint = db.begin_nested()
        try:
            user.federation_key = value
            db.flush()
            savepoint.commit()
        except IntegrityError:
            savepoint.rollback()
            db.refresh(user)
            if user.federation_key:
                return user.federation_key
            continue
        db.commit()
        return value
    raise RuntimeError("Could not assign a federation key")


def public_identity(db: "Session") -> dict:
    """What another instance may learn without pairing: no secret, ever."""
    enabled = federation_enabled(db)
    return {
        "protocol": PROTOCOL_VERSION,
        "instance_id": instance_id(db),
        "name": instance_name(),
        "federation": enabled,
        "features": (
            [
                "signed-requests",
                "replay-protection",
                "symmetric-pairing",
                "signed-unpair",
                "remote-friends",
        "remote-playlists",
                "approved-pairing",
            ]
            if enabled
            else []
        ),
    }
