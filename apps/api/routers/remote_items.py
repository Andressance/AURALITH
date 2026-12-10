"""Tracks and albums other instances shared with this account.

They are references: opening one asks the source for a fresh snapshot, so no
catalogue is cached here and a revoked or deleted item disappears. Playback uses
the same short-lived grant as shared playlists and libraries: the browser gets a
URL on the source instance and streams directly from there. Nothing is copied.
"""

import json
import logging
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.deps import current_user, db_session
from apps.api.infrastructure.federation import audio as audio_wire
from apps.api.infrastructure.federation import identity
from apps.api.infrastructure.federation import items as wire
from apps.api.infrastructure.federation.friendship import (
    RemoteDeliveryError,
    deliver,
)
from apps.api.models import RemoteInstance, SharedRemoteItem, User, normalize_utc
from apps.api.routers.remote_playlists import trusted_stream_url

logger = logging.getLogger(__name__)

router = APIRouter()


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _remote_of(db: Session, instance_id: str) -> RemoteInstance | None:
    return db.scalar(
        select(RemoteInstance).where(RemoteInstance.instance_id == instance_id)
    )


def _row(db: Session, row_id: int, user: User) -> SharedRemoteItem:
    row = db.get(SharedRemoteItem, row_id)
    if row is None or row.user_id != user.id:
        raise HTTPException(status_code=404, detail="Shared item not found")
    return row


def _tracks(row: SharedRemoteItem) -> list[dict]:
    try:
        value = json.loads(row.tracks or "[]")
    except ValueError:
        return []
    return value if isinstance(value, list) else []


def _entry(db: Session, row: SharedRemoteItem) -> dict:
    remote = _remote_of(db, row.instance_id)
    return {
        "id": row.id,
        "kind": row.kind,
        "item_key": row.item_key,
        "name": row.name,
        "artist": row.artist,
        "album": row.album,
        "track_count": row.track_count,
        "owner": {
            "key": row.owner_key,
            "username": row.owner_username,
            "display_name": row.owner_display_name or row.owner_username,
        },
        "instance": {
            "id": row.instance_id,
            "name": remote.name if remote and remote.name else row.instance_id,
            "url": remote.base_url if remote else None,
        },
        "can_stream": bool(
            remote and identity.supports(remote, "remote-items")
        ),
        "updated_at": (
            normalize_utc(row.updated_at).isoformat() if row.updated_at else None
        ),
    }


@router.get("/api/remote-items")
def list_remote_items(
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    """Tracks and albums remote friends shared with this account."""
    rows = db.scalars(
        select(SharedRemoteItem)
        .where(SharedRemoteItem.user_id == user.id)
        .order_by(SharedRemoteItem.updated_at.desc(), SharedRemoteItem.id.desc())
    ).all()
    return [_entry(db, row) for row in rows]


@router.get("/api/remote-items/{row_id}")
def read_remote_item(
    row_id: int,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    """Ask the source for the current snapshot; a revoked item disappears."""
    row = _row(db, row_id, user)
    remote = _remote_of(db, row.instance_id)
    if remote is None or not remote.secret:
        db.delete(row)
        db.commit()
        raise HTTPException(status_code=409, detail="That instance is no longer paired")
    if not identity.supports(remote, "remote-items"):
        raise HTTPException(
            status_code=409, detail="That instance cannot share tracks yet"
        )
    try:
        status, body = wire.fetch(
            db,
            remote,
            identity.user_federation_key(db, user),
            row.owner_key,
            row.item_key,
        )
    except RemoteDeliveryError as error:
        raise HTTPException(
            status_code=502, detail=f"Could not reach that instance: {error}"
        ) from error
    if status in {401, 403, 404}:
        # A signed refusal is final: the share or the track is gone.
        db.delete(row)
        db.commit()
        raise HTTPException(
            status_code=404, detail="That item is no longer shared with you"
        )
    if status != 200:
        raise HTTPException(status_code=502, detail="That instance refused the item")
    item = body.get("item") or {}
    if not isinstance(item, dict):
        raise HTTPException(status_code=502, detail="That instance answered unusably")
    tracks = item.get("tracks")
    if not isinstance(tracks, list):
        tracks = []
    row.kind = str(item.get("kind") or row.kind)[:8]
    row.name = str(item.get("name") or row.name)[: wire.NAME_LIMIT]
    row.artist = item.get("artist")
    row.album = item.get("album")
    row.tracks = json.dumps(tracks)
    row.track_count = len(tracks)
    row.updated_at = _now()
    db.commit()
    return {
        **_entry(db, row),
        "tracks": tracks,
        "can_stream": identity.supports(remote, "remote-items"),
    }


@router.post("/api/remote-items/{row_id}/tracks/{track_id}/stream-url")
def remote_item_track_stream_url(
    row_id: int,
    track_id: int,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    """Ask the source for a short-lived URL to stream one shared track."""
    row = _row(db, row_id, user)
    if not any(
        isinstance(track, dict) and track.get("id") == track_id
        for track in _tracks(row)
    ):
        raise HTTPException(
            status_code=404, detail="That track is not part of this item"
        )
    remote = _remote_of(db, row.instance_id)
    if remote is None or not remote.secret:
        raise HTTPException(status_code=409, detail="That instance is no longer paired")
    if not identity.supports(remote, "remote-items"):
        raise HTTPException(
            status_code=409, detail="That instance does not allow remote audio playback"
        )
    try:
        status, body = deliver(
            db,
            remote,
            audio_wire.GRANT_PATH,
            {
                "listener_key": identity.user_federation_key(db, user),
                "item_key": row.item_key,
                "kind": row.kind,
                "track_id": track_id,
            },
        )
    except RemoteDeliveryError as error:
        raise HTTPException(
            status_code=502, detail=f"Could not reach that instance: {error}"
        ) from error
    if status in {403, 404}:
        raise HTTPException(
            status_code=404, detail="That item is no longer shared with you"
        )
    if status == 429:
        raise HTTPException(
            status_code=429, detail="Too many audio requests, try again shortly"
        )
    if status != 200:
        raise HTTPException(status_code=502, detail="That instance refused the audio")
    return {
        "stream_url": trusted_stream_url(remote, body),
        "expires_at": body.get("expires_at"),
        "expires_in": body.get("expires_in"),
    }


@router.delete("/api/remote-items/{row_id}")
def forget_remote_item(
    row_id: int,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    """Remove a reference from this account's list; the source keeps its share."""
    row = _row(db, row_id, user)
    db.delete(row)
    db.commit()
    return {"removed": row_id}
