"""Remote friends between paired instances: the receiving half.

Only the five paths in ``infrastructure/federation/friendship.py`` are spoken, all
of them signed and refused unless the caller is a paired instance. A request
carries opaque federation keys, never a local numeric id, and every endpoint
resolves the local account by key. Being friends grants nothing by itself: a
playlist still has to be shared explicitly, one at a time.
"""

import logging
import re
from datetime import datetime, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from apps.api.deps import db_session
from apps.api.infrastructure.federation import friendship
from apps.api.infrastructure.federation import items as item_wire
from apps.api.infrastructure.federation import library as library_wire
from apps.api.infrastructure.federation import playlists as playlist_wire
from apps.api.models import RemoteFriendship, RemoteInstance, User
from apps.api.routers.federation import signed_instance

logger = logging.getLogger(__name__)

router = APIRouter()

KEY_PATTERN = r"^[A-Za-z0-9_-]+$"
BLOCKED_STATUSES = {"blocked", "remote_blocked"}


class LookupPayload(BaseModel):
    username: str = Field(min_length=1, max_length=friendship.MAX_USERNAME_LENGTH)


class IncomingRequest(BaseModel):
    to_key: str = Field(min_length=8, max_length=64, pattern=KEY_PATTERN)
    from_key: str = Field(min_length=8, max_length=64, pattern=KEY_PATTERN)
    from_username: str = Field(min_length=1, max_length=64)
    from_display_name: str | None = Field(default=None, max_length=120)


class RespondPayload(BaseModel):
    to_key: str = Field(min_length=8, max_length=64, pattern=KEY_PATTERN)
    from_key: str = Field(min_length=8, max_length=64, pattern=KEY_PATTERN)
    action: Literal["accept", "decline"]


class PairPayload(BaseModel):
    to_key: str = Field(min_length=8, max_length=64, pattern=KEY_PATTERN)
    from_key: str = Field(min_length=8, max_length=64, pattern=KEY_PATTERN)
    # Only so a block can show a name instead of a key; never trusted for access.
    from_username: str | None = Field(default=None, max_length=64)


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _user_by_key(db: Session, key: str) -> User:
    user = db.scalar(select(User).where(User.federation_key == key))
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    return user


def _row(
    db: Session, user_id: int, instance_id: str, remote_key: str
) -> RemoteFriendship | None:
    return db.scalar(
        select(RemoteFriendship).where(
            RemoteFriendship.user_id == user_id,
            RemoteFriendship.instance_id == instance_id,
            RemoteFriendship.remote_key == remote_key,
        )
    )


def _is_blocked(row: RemoteFriendship | None) -> bool:
    return bool(row and row.status in BLOCKED_STATUSES)


@router.post(friendship.LOOKUP_PATH)
def lookup_account(
    payload: LookupPayload,
    remote: Annotated[RemoteInstance, Depends(signed_instance)],
    db: Annotated[Session, Depends(db_session)],
):
    """Resolve an exact username to the key another instance may address it by."""
    clean = re.sub(r"[\x00-\x1f\x7f]", "", payload.username).strip().lstrip("@")
    clean = clean[: friendship.MAX_USERNAME_LENGTH]
    user = None
    if clean:
        user = db.scalar(select(User).where(func.lower(User.username) == clean.lower()))
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    return {
        "key": _ensure_key(db, user),
        "username": user.username,
        "display_name": user.display_name or user.username,
    }


def _ensure_key(db: Session, user: User) -> str:
    from apps.api.infrastructure.federation import identity

    return identity.user_federation_key(db, user)


@router.post(friendship.REQUEST_PATH)
def receive_request(
    payload: IncomingRequest,
    remote: Annotated[RemoteInstance, Depends(signed_instance)],
    db: Annotated[Session, Depends(db_session)],
):
    """Queue a friendship request from a paired instance for the local account."""
    target = _user_by_key(db, payload.to_key)
    row = _row(db, target.id, remote.instance_id, payload.from_key)
    if _is_blocked(row):
        raise HTTPException(
            status_code=403, detail="This account does not accept requests from you"
        )
    if row is not None:
        # Idempotent: a repeated request, or one this side already answered.
        row.remote_username = payload.from_username
        row.remote_display_name = payload.from_display_name
        db.commit()
        return {"result": "accepted" if row.status == "accepted" else "requested"}

    db.add(
        RemoteFriendship(
            user_id=target.id,
            instance_id=remote.instance_id,
            remote_key=payload.from_key,
            remote_username=payload.from_username,
            remote_display_name=payload.from_display_name,
            status="pending_in",
        )
    )
    db.commit()
    logger.info(
        "Remote friend request from %s on %s for account %s",
        payload.from_username,
        remote.instance_id,
        target.id,
    )
    return {"result": "requested"}


@router.post(friendship.RESPOND_PATH)
def receive_response(
    payload: RespondPayload,
    remote: Annotated[RemoteInstance, Depends(signed_instance)],
    db: Annotated[Session, Depends(db_session)],
):
    """The other side answered a request this instance sent."""
    target = _user_by_key(db, payload.to_key)
    row = _row(db, target.id, remote.instance_id, payload.from_key)
    if row is None or row.status != "pending_out":
        raise HTTPException(status_code=404, detail="Request not found")
    if payload.action == "accept":
        row.status = "accepted"
        row.responded_at = _now()
    else:
        db.delete(row)
    db.commit()
    return {"ok": True, "status": payload.action}


@router.post(friendship.REMOVE_PATH)
def receive_removal(
    payload: PairPayload,
    remote: Annotated[RemoteInstance, Depends(signed_instance)],
    db: Annotated[Session, Depends(db_session)],
):
    """The other side withdrew a request, ended a friendship or unblocked us."""
    target = _user_by_key(db, payload.to_key)
    row = _row(db, target.id, remote.instance_id, payload.from_key)
    playlist_wire.purge_pair(db, target.id, remote.instance_id, payload.from_key)
    library_wire.purge_pair(db, target.id, remote.instance_id, payload.from_key)
    item_wire.purge_pair(db, target.id, remote.instance_id, payload.from_key)
    if row is not None:
        db.delete(row)
    db.commit()
    return {"ok": True}


@router.post(friendship.BLOCK_PATH)
def receive_block(
    payload: PairPayload,
    remote: Annotated[RemoteInstance, Depends(signed_instance)],
    db: Annotated[Session, Depends(db_session)],
):
    """The other side blocked this account, so this side stops asking."""
    target = _user_by_key(db, payload.to_key)
    row = _row(db, target.id, remote.instance_id, payload.from_key)
    playlist_wire.purge_pair(db, target.id, remote.instance_id, payload.from_key)
    library_wire.purge_pair(db, target.id, remote.instance_id, payload.from_key)
    item_wire.purge_pair(db, target.id, remote.instance_id, payload.from_key)
    if row is None:
        db.add(
            RemoteFriendship(
                user_id=target.id,
                instance_id=remote.instance_id,
                remote_key=payload.from_key,
                remote_username=payload.from_username or payload.from_key[:64],
                status="remote_blocked",
            )
        )
    else:
        row.status = "remote_blocked"
        if payload.from_username:
            row.remote_username = payload.from_username
        row.responded_at = _now()
    db.commit()
    logger.info(
        "Instance %s blocked account %s", remote.instance_id, target.id
    )
    return {"ok": True}
