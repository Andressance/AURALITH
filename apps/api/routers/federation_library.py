"""Read-only remote libraries: the receiving half.

Only the three paths in ``infrastructure/federation/library.py`` are spoken, all
of them signed and refused unless the caller is a paired instance. A grant is
stored for the account it names, and a fetch answers only while that grant and
the friendship behind it still exist. No audio, file name or storage path is
ever included.
"""

import logging
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.deps import db_session
from apps.api.infrastructure.federation import library as wire
from apps.api.infrastructure.federation.friendship import accepted_friend
from apps.api.models import (
    RemoteInstance,
    RemoteLibraryShare,
    SharedRemoteLibrary,
    User,
)
from apps.api.routers.federation import signed_instance

logger = logging.getLogger(__name__)

router = APIRouter()

KEY_PATTERN = r"^[A-Za-z0-9_-]+$"


class GrantPayload(BaseModel):
    """The source tells a granted instance that one library may be browsed."""

    to_key: str = Field(min_length=8, max_length=64, pattern=KEY_PATTERN)
    owner_key: str = Field(min_length=8, max_length=64, pattern=KEY_PATTERN)
    owner_username: str = Field(min_length=1, max_length=64)
    owner_display_name: str | None = Field(default=None, max_length=120)
    track_count: int = Field(default=0, ge=0)
    artist_count: int = Field(default=0, ge=0)
    album_count: int = Field(default=0, ge=0)


class RevokePayload(BaseModel):
    to_key: str = Field(min_length=8, max_length=64, pattern=KEY_PATTERN)
    owner_key: str = Field(min_length=8, max_length=64, pattern=KEY_PATTERN)


class FetchPayload(BaseModel):
    # The remote account asking, and the local account whose library it wants.
    from_key: str = Field(min_length=8, max_length=64, pattern=KEY_PATTERN)
    owner_key: str = Field(min_length=8, max_length=64, pattern=KEY_PATTERN)


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _user_by_key(db: Session, key: str) -> User:
    user = db.scalar(select(User).where(User.federation_key == key))
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    return user


@router.post(wire.GRANT_PATH)
def receive_grant(
    payload: GrantPayload,
    remote: Annotated[RemoteInstance, Depends(signed_instance)],
    db: Annotated[Session, Depends(db_session)],
):
    """Store or refresh the reference to a library a friend made readable."""
    user = _user_by_key(db, payload.to_key)
    if not accepted_friend(db, user.id, remote.instance_id, payload.owner_key):
        raise HTTPException(
            status_code=403, detail="That account is not a friend of yours"
        )
    row = db.scalar(
        select(SharedRemoteLibrary).where(
            SharedRemoteLibrary.user_id == user.id,
            SharedRemoteLibrary.instance_id == remote.instance_id,
            SharedRemoteLibrary.owner_key == payload.owner_key,
        )
    )
    if row is None:
        row = SharedRemoteLibrary(
            user_id=user.id,
            instance_id=remote.instance_id,
            owner_key=payload.owner_key,
            owner_username=payload.owner_username,
        )
        db.add(row)
    row.owner_username = payload.owner_username
    row.owner_display_name = payload.owner_display_name
    row.track_count = payload.track_count
    row.artist_count = payload.artist_count
    row.album_count = payload.album_count
    row.updated_at = _now()
    db.commit()
    logger.info(
        "Received library grant from %s for account %s",
        remote.instance_id,
        user.id,
    )
    return {"ok": True, "track_count": row.track_count}


@router.post(wire.REVOKE_PATH)
def receive_revocation(
    payload: RevokePayload,
    remote: Annotated[RemoteInstance, Depends(signed_instance)],
    db: Annotated[Session, Depends(db_session)],
):
    """Drop a reference the source no longer shares with this account."""
    user = _user_by_key(db, payload.to_key)
    row = db.scalar(
        select(SharedRemoteLibrary).where(
            SharedRemoteLibrary.user_id == user.id,
            SharedRemoteLibrary.instance_id == remote.instance_id,
            SharedRemoteLibrary.owner_key == payload.owner_key,
        )
    )
    if row is not None:
        db.delete(row)
        db.commit()
    return {"ok": True}


@router.post(wire.FETCH_PATH)
def fetch_library(
    payload: FetchPayload,
    remote: Annotated[RemoteInstance, Depends(signed_instance)],
    db: Annotated[Session, Depends(db_session)],
):
    """Answer with the visible library, only while its owner shared it."""
    owner = _user_by_key(db, payload.owner_key)
    share = db.scalar(
        select(RemoteLibraryShare).where(
            RemoteLibraryShare.user_id == owner.id,
            RemoteLibraryShare.instance_id == remote.instance_id,
            RemoteLibraryShare.remote_key == payload.from_key,
        )
    )
    if share is None or not accepted_friend(
        db, owner.id, remote.instance_id, payload.from_key
    ):
        # Same answer whether the grant never existed or was revoked, so a peer
        # cannot use this endpoint to probe what somebody else shared.
        raise HTTPException(status_code=404, detail="Library not shared with you")
    # ``audio`` is the owner's per-grant switch, not a capability: the catalogue
    # is readable either way, but the listener may only mint track grants when
    # this is on.
    return {"library": wire.snapshot(db, owner), "audio": bool(share.allow_audio)}
