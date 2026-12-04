"""Playlists other instances shared with this account, read-only.

They are references: the metadata lives here, the playlist and its audio stay on
the source instance. Refresh asks the source, and a source that no longer shares
the playlist makes this copy disappear instead of leaving stale access.
"""

import json
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.deps import current_user, db_session
from apps.api.infrastructure.federation import identity
from apps.api.infrastructure.federation import playlists as wire
from apps.api.infrastructure.federation.friendship import (
    RemoteDeliveryError,
    deliver,
)
from apps.api.models import RemoteInstance, SharedRemotePlaylist, User, normalize_utc

router = APIRouter()


def _row(db: Session, row_id: int, user: User) -> SharedRemotePlaylist:
    row = db.get(SharedRemotePlaylist, row_id)
    if row is None or row.user_id != user.id:
        raise HTTPException(status_code=404, detail="Remote playlist not found")
    return row


def _serialize(db: Session, row: SharedRemotePlaylist, with_tracks: bool) -> dict:
    remote = db.scalar(
        select(RemoteInstance).where(
            RemoteInstance.instance_id == row.instance_id
        )
    )
    body = {
        "id": row.id,
        "name": row.name,
        "role": row.role,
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
        "updated_at": (
            normalize_utc(row.updated_at).isoformat() if row.updated_at else None
        ),
    }
    if with_tracks:
        body["tracks"] = json.loads(row.tracks or "[]")
    return body


def _apply(row: SharedRemotePlaylist, body: dict) -> None:
    if body.get("name"):
        row.name = str(body["name"])[: wire.NAME_LIMIT]
    if body.get("owner_username"):
        row.owner_username = str(body["owner_username"])[:64]
    if body.get("owner_display_name"):
        row.owner_display_name = str(body["owner_display_name"])[:120]
    if body.get("role"):
        row.role = str(body["role"])[:16]
    tracks = body.get("tracks")
    if isinstance(tracks, list):
        row.tracks = json.dumps(tracks)
        row.track_count = len(tracks)
    row.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)


@router.get("/api/remote-playlists")
def list_remote_playlists(
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    rows = db.scalars(
        select(SharedRemotePlaylist)
        .where(SharedRemotePlaylist.user_id == user.id)
        .order_by(SharedRemotePlaylist.name)
    ).all()
    return [_serialize(db, row, with_tracks=False) for row in rows]


@router.get("/api/remote-playlists/{row_id}")
def read_remote_playlist(
    row_id: int,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    return _serialize(db, _row(db, row_id, user), with_tracks=True)


@router.post("/api/remote-playlists/{row_id}/refresh")
def refresh_remote_playlist(
    row_id: int,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    """Ask the source for the current metadata; a revoked share disappears."""
    row = _row(db, row_id, user)
    remote = db.scalar(
        select(RemoteInstance).where(
            RemoteInstance.instance_id == row.instance_id
        )
    )
    if remote is None or not remote.secret:
        raise HTTPException(status_code=409, detail="That instance is no longer paired")
    try:
        status, body = deliver(
            db,
            remote,
            wire.FETCH_PATH,
            {
                "from_key": identity.user_federation_key(db, user),
                "playlist_id": row.remote_playlist_id,
            },
        )
    except RemoteDeliveryError as error:
        raise HTTPException(
            status_code=502, detail=f"Could not reach that instance: {error}"
        ) from error
    if status == 404:
        db.delete(row)
        db.commit()
        raise HTTPException(
            status_code=404, detail="That playlist is no longer shared with you"
        )
    if status != 200:
        raise HTTPException(status_code=502, detail="That instance refused the refresh")
    _apply(row, body.get("playlist") or {})
    db.commit()
    return _serialize(db, row, with_tracks=True)


@router.delete("/api/remote-playlists/{row_id}")
def forget_remote_playlist(
    row_id: int,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    """Remove a reference from this account's list; the source keeps its share."""
    row = _row(db, row_id, user)
    db.delete(row)
    db.commit()
    return {"removed": row_id}
