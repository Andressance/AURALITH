"""Shared tracks and albums: the receiving half.

The source pushes one reference when it shares a track or an album, and the
receiver can ask for a fresh snapshot when the account opens it. Only an
accepted remote friend of the target account can create that reference, and no
audio, file name or storage path is ever sent. A revocation removes it.
"""

import json
import logging
from datetime import datetime, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.deps import db_session
from apps.api.infrastructure.federation import items as wire
from apps.api.infrastructure.federation.friendship import accepted_friend
from apps.api.models import RemoteInstance, RemoteItemShare, SharedRemoteItem, User
from apps.api.routers.federation import signed_instance

logger = logging.getLogger(__name__)

router = APIRouter()

KEY_PATTERN = r"^[A-Za-z0-9_-]+$"
ITEM_KEY_PATTERN = r"^[A-Za-z0-9:_-]+$"


class ItemTrack(BaseModel):
    id: int
    position: int = 0
    title: str = Field(min_length=1, max_length=500)
    artist: str | None = Field(default=None, max_length=500)
    album: str | None = Field(default=None, max_length=500)
    year: int | None = None
    genre: str | None = Field(default=None, max_length=200)
    duration: int | None = None


class ItemGrantPayload(BaseModel):
    to_key: str = Field(min_length=8, max_length=64, pattern=KEY_PATTERN)
    owner_key: str = Field(min_length=8, max_length=64, pattern=KEY_PATTERN)
    owner_username: str = Field(min_length=1, max_length=64)
    owner_display_name: str | None = Field(default=None, max_length=120)
    item_key: str = Field(min_length=3, max_length=wire.NAME_LIMIT, pattern=ITEM_KEY_PATTERN)
    kind: Literal["track", "album"]
    name: str = Field(min_length=1, max_length=wire.NAME_LIMIT)
    artist: str | None = Field(default=None, max_length=wire.ALBUM_LIMIT)
    album: str | None = Field(default=None, max_length=wire.ALBUM_LIMIT)
    track_count: int = Field(default=0, ge=0)
    tracks: list[ItemTrack] = Field(default_factory=list, max_length=wire.MAX_TRACKS)


class ItemRef(BaseModel):
    to_key: str = Field(min_length=8, max_length=64, pattern=KEY_PATTERN)
    item_key: str = Field(min_length=3, max_length=wire.NAME_LIMIT, pattern=ITEM_KEY_PATTERN)


class FetchPayload(BaseModel):
    from_key: str = Field(min_length=8, max_length=64, pattern=KEY_PATTERN)
    owner_key: str = Field(min_length=8, max_length=64, pattern=KEY_PATTERN)
    item_key: str = Field(min_length=3, max_length=wire.NAME_LIMIT, pattern=ITEM_KEY_PATTERN)


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _user_by_key(db: Session, key: str) -> User:
    user = db.scalar(select(User).where(User.federation_key == key))
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    return user


@router.post(wire.GRANT_PATH)
def receive_grant(
    payload: ItemGrantPayload,
    remote: Annotated[RemoteInstance, Depends(signed_instance)],
    db: Annotated[Session, Depends(db_session)],
):
    """Store or refresh a read-only reference to one shared track or album."""
    user = _user_by_key(db, payload.to_key)
    if not accepted_friend(db, user.id, remote.instance_id, payload.owner_key):
        raise HTTPException(
            status_code=403, detail="That account is not a friend of yours"
        )
    encoded = json.dumps([track.model_dump() for track in payload.tracks])
    if len(encoded.encode("utf-8")) > wire.TRACKS_BYTES:
        raise HTTPException(status_code=413, detail="That item is too large to share")
    row = db.scalar(
        select(SharedRemoteItem).where(
            SharedRemoteItem.user_id == user.id,
            SharedRemoteItem.instance_id == remote.instance_id,
            SharedRemoteItem.owner_key == payload.owner_key,
            SharedRemoteItem.item_key == payload.item_key,
        )
    )
    if row is None:
        row = SharedRemoteItem(
            user_id=user.id,
            instance_id=remote.instance_id,
            owner_key=payload.owner_key,
            owner_username=payload.owner_username,
            item_key=payload.item_key,
            kind=payload.kind,
            name=payload.name,
        )
        db.add(row)
    row.owner_username = payload.owner_username
    row.owner_display_name = payload.owner_display_name
    row.kind = payload.kind
    row.name = payload.name[: wire.NAME_LIMIT]
    row.artist = payload.artist
    row.album = payload.album
    row.tracks = encoded
    row.track_count = len(payload.tracks)
    row.updated_at = _now()
    db.commit()
    logger.info(
        "Received %s %s from %s for account %s",
        payload.kind,
        payload.item_key,
        remote.instance_id,
        user.id,
    )
    return {"ok": True, "track_count": row.track_count}


@router.post(wire.REVOKE_PATH)
def receive_revocation(
    payload: ItemRef,
    remote: Annotated[RemoteInstance, Depends(signed_instance)],
    db: Annotated[Session, Depends(db_session)],
):
    """Drop a reference the source no longer shares with this account."""
    user = _user_by_key(db, payload.to_key)
    row = db.scalar(
        select(SharedRemoteItem).where(
            SharedRemoteItem.user_id == user.id,
            SharedRemoteItem.instance_id == remote.instance_id,
            SharedRemoteItem.item_key == payload.item_key,
        )
    )
    if row is not None:
        db.delete(row)
        db.commit()
    return {"ok": True}


@router.post(wire.FETCH_PATH)
def fetch_item(
    payload: FetchPayload,
    remote: Annotated[RemoteInstance, Depends(signed_instance)],
    db: Annotated[Session, Depends(db_session)],
):
    """Answer with a fresh snapshot only while that item is still shared."""
    owner = _user_by_key(db, payload.owner_key)
    share = db.scalar(
        select(RemoteItemShare).where(
            RemoteItemShare.user_id == owner.id,
            RemoteItemShare.instance_id == remote.instance_id,
            RemoteItemShare.remote_key == payload.from_key,
            RemoteItemShare.item_key == payload.item_key,
        )
    )
    if share is None or not accepted_friend(
        db, owner.id, remote.instance_id, payload.from_key
    ):
        raise HTTPException(status_code=404, detail="That item is not shared with you")
    try:
        body = wire.snapshot(db, share)
    except Exception as error:  # noqa: BLE001 - a deleted track is a plain 404
        logger.info("Shared item %s is no longer available: %s", share.item_key, error)
        raise HTTPException(
            status_code=404, detail="That item is no longer available"
        ) from None
    body.pop("to_key", None)
    return {"item": body}
