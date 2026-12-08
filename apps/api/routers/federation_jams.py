"""Signed endpoints used by remote guests in a playlist-bound jam."""

from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.deps import db_session
from apps.api.infrastructure.federation.friendship import accepted_friend
from apps.api.models import (
    Jam,
    JamParticipant,
    JamQueueItem,
    JamRemoteParticipant,
    Playlist,
    PlaylistTrack,
    RemoteJam,
    RemoteInstance,
    RemotePlaylistShare,
    SharedRemotePlaylist,
    Track,
    User,
    normalize_utc,
)
from apps.api.routers import jams as local_jams
from apps.api.routers.federation import signed_instance

router = APIRouter()
MAX_REMOTE_JAM_QUEUE = 500


class JamInvite(BaseModel):
    to_key: str = Field(min_length=8, max_length=32)
    owner_key: str = Field(min_length=8, max_length=32)
    code: str = Field(min_length=6, max_length=12)
    playlist_id: int = Field(ge=1)
    host_username: str = Field(min_length=1, max_length=64)
    host_display_name: str | None = Field(default=None, max_length=120)
    playlist_name: str = Field(min_length=1, max_length=255)


class JamPeerRequest(BaseModel):
    code: str = Field(min_length=6, max_length=12)
    listener_key: str = Field(min_length=8, max_length=32)


class JamControl(BaseModel):
    code: str = Field(min_length=6, max_length=12)
    listener_key: str = Field(min_length=8, max_length=32)
    action: str = Field(min_length=1, max_length=16)
    track_id: int | None = Field(default=None, ge=1)
    position: float | None = Field(default=None, ge=0, le=86400)
    expected_track_id: int | None = Field(default=None, ge=1)
    item_id: int | None = Field(default=None, ge=1)
    direction: str | None = Field(default=None, max_length=8)
    front: bool = False


def _authorized_jam(db: Session, remote, code: str, listener_key: str) -> Jam:
    jam = db.scalar(select(Jam).where(Jam.code == code.upper(), Jam.status == "active"))
    if jam is None or jam.federated_playlist_id is None:
        raise HTTPException(status_code=404, detail="Federated jam not found")
    participant = db.scalar(
        select(JamRemoteParticipant).where(
            JamRemoteParticipant.jam_id == jam.id,
            JamRemoteParticipant.instance_id == remote.instance_id,
            JamRemoteParticipant.remote_key == listener_key,
        )
    )
    if participant is None or not accepted_friend(
        db, jam.host_user_id, remote.instance_id, listener_key
    ):
        raise HTTPException(status_code=403, detail="You are not invited to this jam")
    share = db.scalar(
        select(RemotePlaylistShare).where(
            RemotePlaylistShare.playlist_id == jam.federated_playlist_id,
            RemotePlaylistShare.instance_id == remote.instance_id,
            RemotePlaylistShare.remote_key == listener_key,
        )
    )
    if share is None or not share.allow_audio:
        raise HTTPException(status_code=403, detail="The playlist is no longer shared")
    return jam


def _safe_state(
    db: Session, jam: Jam, listener_key: str, listener_instance_id: str
) -> dict:
    playlist = db.get(Playlist, jam.federated_playlist_id)
    if playlist is None:
        raise HTTPException(status_code=404, detail="The jam playlist no longer exists")
    participant_rows = db.execute(
        select(User).join(JamParticipant, JamParticipant.user_id == User.id)
        .where(JamParticipant.jam_id == jam.id)
        .order_by(JamParticipant.joined_at)
    ).scalars().all()
    remote_rows = db.scalars(
        select(JamRemoteParticipant)
        .where(JamRemoteParticipant.jam_id == jam.id)
        .order_by(JamRemoteParticipant.created_at)
    ).all()
    queue_rows = db.scalars(
        select(JamQueueItem)
        .where(JamQueueItem.jam_id == jam.id)
        .order_by(JamQueueItem.position, JamQueueItem.id)
    ).all()
    needed_track_ids = {item.track_id for item in queue_rows}
    if jam.current_track_id is not None:
        needed_track_ids.add(jam.current_track_id)
    rows = db.scalars(
        select(Track)
        .join(PlaylistTrack, PlaylistTrack.track_id == Track.id)
        .where(
            PlaylistTrack.playlist_id == playlist.id,
            Track.id.in_(needed_track_ids),
        )
    ).all() if needed_track_ids else []
    tracks = {
        track.id: {
            "id": track.id,
            "title": str(track.title) if track.title is not None else "Canción sin título",
            "artist": str(track.artist) if track.artist is not None else None,
            "album": str(track.album) if track.album is not None else None,
            "duration": track.duration,
            "genre": track.genre,
            "isrc": track.isrc,
        }
        for track in rows
    }
    changed = False
    if jam.current_track_id is not None and jam.current_track_id not in tracks:
        jam.current_track_id = None
        jam.is_playing = False
        jam.position = 0.0
        jam.position_updated_at = datetime.now(timezone.utc)
        changed = True
    invalid_queue = [item for item in queue_rows if item.track_id not in tracks]
    for item in invalid_queue:
        db.delete(item)
    if invalid_queue:
        queue_rows = [item for item in queue_rows if item.track_id in tracks]
        local_jams._renumber(queue_rows)
        changed = True
    if changed:
        db.commit()
        db.refresh(jam)

    position = jam.position
    if jam.is_playing and jam.position_updated_at:
        elapsed = (
            datetime.now(timezone.utc) - normalize_utc(jam.position_updated_at)
        ).total_seconds()
        position = max(0.0, position + elapsed)
    return {
        "code": jam.code,
        "host_user_id": None,
        "playlist_id": playlist.id,
        "playlist_name": playlist.name,
        "current_track": tracks.get(jam.current_track_id),
        "is_playing": jam.is_playing,
        "position": position,
        "participants": [
            {
                "display_name": user.display_name or user.username,
                "is_host": user.id == jam.host_user_id,
            }
            for user in participant_rows
        ]
        + [
            {
                "display_name": row.display_name or row.username,
                "is_host": False,
            }
            for row in remote_rows
        ],
        "queue": [
            {
                "id": item.id,
                "track": tracks[item.track_id],
                "added_by": None,
                "can_remove": (
                    item.added_by_remote_key == listener_key
                    and item.added_by_instance_id == listener_instance_id
                ),
            }
            for item in queue_rows
        ],
    }


@router.post("/api/federation/jams/invite")
def receive_jam_invite(
    payload: JamInvite,
    remote: Annotated[RemoteInstance, Depends(signed_instance)],
    db: Annotated[Session, Depends(db_session)],
):
    user = db.scalar(select(User).where(User.federation_key == payload.to_key))
    if user is None:
        raise HTTPException(status_code=404, detail="Invited account not found")
    if not accepted_friend(db, user.id, remote.instance_id, payload.owner_key):
        raise HTTPException(status_code=403, detail="Jam host is not an accepted friend")
    playlist = db.scalar(
        select(SharedRemotePlaylist).where(
            SharedRemotePlaylist.user_id == user.id,
            SharedRemotePlaylist.instance_id == remote.instance_id,
            SharedRemotePlaylist.remote_playlist_id == payload.playlist_id,
            SharedRemotePlaylist.owner_key == payload.owner_key,
        )
    )
    if playlist is None:
        raise HTTPException(
            status_code=404, detail="The shared jam playlist is not available"
        )
    row = db.scalar(
        select(RemoteJam).where(
            RemoteJam.user_id == user.id,
            RemoteJam.instance_id == remote.instance_id,
            RemoteJam.remote_code == payload.code.upper(),
        )
    )
    if row is None:
        row = RemoteJam(
            user_id=user.id,
            instance_id=remote.instance_id,
            owner_key=payload.owner_key,
            remote_code=payload.code.upper(),
            remote_playlist_id=payload.playlist_id,
            playlist_row_id=playlist.id,
            host_username=payload.host_username,
            host_display_name=payload.host_display_name,
        )
        db.add(row)
    else:
        row.playlist_row_id = playlist.id
        row.host_username = payload.host_username
        row.host_display_name = payload.host_display_name
        if row.status != "active":
            row.status = "invited"
            row.joined = False
    db.commit()
    return {"ok": True}


@router.post("/api/federation/jams/state")
def remote_jam_state(
    payload: JamPeerRequest,
    remote: Annotated[RemoteInstance, Depends(signed_instance)],
    db: Annotated[Session, Depends(db_session)],
):
    jam = _authorized_jam(db, remote, payload.code, payload.listener_key)
    return {
        "state": _safe_state(db, jam, payload.listener_key, remote.instance_id)
    }


@router.post("/api/federation/jams/control")
def remote_jam_control(
    payload: JamControl,
    remote: Annotated[RemoteInstance, Depends(signed_instance)],
    db: Annotated[Session, Depends(db_session)],
):
    jam = _authorized_jam(db, remote, payload.code, payload.listener_key)
    if payload.action not in {
        "play", "pause", "seek", "next", "stop_track", "queue", "move", "remove"
    }:
        raise HTTPException(status_code=400, detail="Unsupported remote jam control")
    if payload.track_id is not None:
        playlist = db.get(Playlist, jam.federated_playlist_id)
        if playlist is None:
            raise HTTPException(status_code=404, detail="Jam playlist no longer exists")
        allowed = db.scalar(
            select(PlaylistTrack.track_id).where(
                PlaylistTrack.playlist_id == playlist.id,
                PlaylistTrack.track_id == payload.track_id,
            )
        )
        if not allowed:
            raise HTTPException(status_code=404, detail="Track is not in the jam playlist")
    if payload.action == "queue":
        if payload.track_id is None:
            raise HTTPException(status_code=400, detail="Track id is required")
        if len(local_jams._queue_items(db, jam)) >= MAX_REMOTE_JAM_QUEUE:
            raise HTTPException(status_code=409, detail="The jam queue is full")
        local_jams._ensure_track_in_jam(db, jam, payload.track_id)
        item = JamQueueItem(
            jam_id=jam.id,
            track_id=payload.track_id,
            position=0,
            added_by_remote_key=payload.listener_key,
            added_by_instance_id=remote.instance_id,
        )
        db.add(item)
        db.flush()
        items = [row for row in local_jams._queue_items(db, jam) if row.id != item.id]
        items.insert(0 if payload.front else len(items), item)
        local_jams._renumber(items)
    elif payload.action == "move":
        step = {"up": -1, "down": 1}.get(payload.direction)
        if step is None or payload.item_id is None:
            raise HTTPException(status_code=400, detail="Queue item and direction are required")
        items = local_jams._queue_items(db, jam)
        index = next((i for i, item in enumerate(items) if item.id == payload.item_id), None)
        if index is None:
            raise HTTPException(status_code=404, detail="Queue item not found")
        target = index + step
        if 0 <= target < len(items):
            items[index], items[target] = items[target], items[index]
            local_jams._renumber(items)
    elif payload.action == "remove":
        if payload.item_id is None:
            raise HTTPException(status_code=400, detail="Queue item is required")
        item = db.get(JamQueueItem, payload.item_id)
        if item is None or item.jam_id != jam.id:
            raise HTTPException(status_code=404, detail="Queue item not found")
        if (
            item.added_by_remote_key != payload.listener_key
            or item.added_by_instance_id != remote.instance_id
        ):
            raise HTTPException(status_code=403, detail="Cannot remove another participant's item")
        db.delete(item)
        local_jams._renumber(local_jams._queue_items(db, jam))
    else:
        local_jams.apply_control_action(db, jam, payload.model_dump())
    db.commit()
    db.refresh(jam)
    local_jams._broadcast_state(db, jam)
    return {"ok": True}


@router.post("/api/federation/jams/leave")
def remote_jam_leave(
    payload: JamPeerRequest,
    remote: Annotated[RemoteInstance, Depends(signed_instance)],
    db: Annotated[Session, Depends(db_session)],
):
    jam = db.scalar(
        select(Jam).where(Jam.code == payload.code.upper(), Jam.status == "active")
    )
    if jam is None:
        return {"ok": True}
    participant = db.scalar(
        select(JamRemoteParticipant).where(
            JamRemoteParticipant.jam_id == jam.id,
            JamRemoteParticipant.instance_id == remote.instance_id,
            JamRemoteParticipant.remote_key == payload.listener_key,
        )
    )
    if participant is not None:
        db.delete(participant)
        db.commit()
        local_jams._broadcast_state(db, jam)
    return {"ok": True}
