"""The identity this instance presents to the rest of the federation.

The id and the secret live in ``instance_settings`` so they survive restarts and
redeploys. Rotating the id would orphan every pairing and rotating the secret
would break every instance already paired with this one, so both are created
once and then read back.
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

# Bumped only when a change cannot be read by the previous protocol.
PROTOCOL_VERSION = 1

SECRET_BYTES = 32
MIN_SECRET_LENGTH = 32
NAME_LIMIT = 120
DEFAULT_NAME = "Auralith"


def federation_enabled() -> bool:
    """Federation is opt-in: nothing is signed or accepted until the owner enables it."""
    return os.getenv("AURALITH_FEDERATION_ENABLED", "false").strip().lower() in {
        "1",
        "true",
        "yes",
    }


def instance_name() -> str:
    name = os.getenv("AURALITH_INSTANCE_NAME", DEFAULT_NAME).strip() or DEFAULT_NAME
    return name[:NAME_LIMIT]


def new_shared_secret() -> str:
    """A secret to hand to another instance's owner when pairing."""
    return secrets.token_urlsafe(SECRET_BYTES)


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


def public_identity(db: "Session") -> dict:
    """What another instance may learn without pairing: no secret, ever."""
    enabled = federation_enabled()
    return {
        "protocol": PROTOCOL_VERSION,
        "instance_id": instance_id(db),
        "name": instance_name(),
        "federation": enabled,
        "features": ["signed-requests", "replay-protection"] if enabled else [],
    }
