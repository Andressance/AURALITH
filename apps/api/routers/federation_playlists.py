"""Read-only remote playlists: the receiving half.

A source instance pushes the metadata of a shared playlist here after the owner
shares it, and again whenever the playlist changes. Only an accepted remote
friend of the target account can create that reference, and no audio or storage
path is ever sent. The reference is a snapshot: the receiver can ask the source
to refresh it, and the source only answers while the share still exists.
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
from apps.api.infrastructure.federation import playlists as wire
from apps.api.infrastructure.federation import jams as jam_wire
from apps.api.infrastructure.federation.friendship import accepted_friend
from apps.api.infrastructure.offline_copies import purge_playlist
from apps.api.models import (
    Playlist,
    RemoteInstance,
    RemotePlaylistShare,
    SharedRemotePlaylist,
    User,
)
from apps.api.routers.federation import signed_instance

logger = logging.getLogger(__name__)

router = APIRouter()

KEY_PATTERN = r"^[A-Za-z0-9_-]+$"
MAX_TRACKS_BYTES = 2_000_000


class RemoteTrack(BaseModel):
    id: int
    position: int = 0
    title: str = Field(min_length=1, max_length=500)
    artist: str | None = Field(default=None, max_length=500)
    album: str | None = Field(default=None, max_length=500)
    duration: int | None = None
    genre: str | None = Field(default=None, max_length=200)
    isrc: str | None = Field(default=None, max_length=12, pattern=r"^[A-Z0-9]{12}$")


class SharedPlaylistPayload(BaseModel):
    to_key: str = Field(min_length=8, max_length=64, pattern=KEY_PATTERN)
    playlist_id: int
    owner_key: str = Field(min_length=8, max_length=64, pattern=KEY_PATTERN)
    owner_username: str = Field(min_length=1, max_length=64)
    owner_display_name: str | None = Field(default=None, max_length=120)
    name: str = Field(min_length=1, max_length=wire.NAME_LIMIT)
    visibility: Literal["private", "public"] = "private"
    allow_downloads: bool = False
    role: Literal["viewer"] = "viewer"
    tracks: list[RemoteTrack] = Field(default_factory=list, max_length=wire.MAX_TRACKS)


class PlaylistRef(BaseModel):
    to_key: str = Field(min_length=8, max_length=64, pattern=KEY_PATTERN)
    playlist_id: int


class FetchPayload(BaseModel):
    from_key: str = Field(min_length=8, max_length=64, pattern=KEY_PATTERN)
    playlist_id: int


class PublicCatalogRequest(BaseModel):
    limit: int = Field(default=50, ge=1, le=50)
    offset: int = Field(default=0, ge=0, le=1_000_000)


class PublicTrackSearchRequest(BaseModel):
    query: str = Field(min_length=2, max_length=200)
    limit: int = Field(default=50, ge=1, le=50)


class PublicFetchPayload(BaseModel):
    playlist_id: int = Field(ge=1)


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _user_by_key(db: Session, key: str) -> User:
    user = db.scalar(select(User).where(User.federation_key == key))
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    return user


@router.post(wire.RECEIVE_PATH)
def receive_playlist(
    payload: SharedPlaylistPayload,
    remote: Annotated[RemoteInstance, Depends(signed_instance)],
    db: Annotated[Session, Depends(db_session)],
):
    """Store or refresh a read-only reference to a remote playlist."""
    user = _user_by_key(db, payload.to_key)
    if not accepted_friend(db, user.id, remote.instance_id, payload.owner_key):
        raise HTTPException(
            status_code=403, detail="That account is not a friend of yours"
        )
    row = db.scalar(
        select(SharedRemotePlaylist).where(
            SharedRemotePlaylist.user_id == user.id,
            SharedRemotePlaylist.instance_id == remote.instance_id,
            SharedRemotePlaylist.remote_playlist_id == payload.playlist_id,
        )
    )
    if row is None:
        row = SharedRemotePlaylist(
            user_id=user.id,
            instance_id=remote.instance_id,
            remote_playlist_id=payload.playlist_id,
            owner_key=payload.owner_key,
            owner_username=payload.owner_username,
            name=payload.name,
        )
        db.add(row)
    row.owner_username = payload.owner_username
    row.owner_display_name = payload.owner_display_name
    row.name = payload.name
    row.visibility = payload.visibility
    row.allow_downloads = payload.allow_downloads
    row.role = payload.role
    encoded = json.dumps([track.model_dump() for track in payload.tracks])
    if len(encoded.encode("utf-8")) > MAX_TRACKS_BYTES:
        raise HTTPException(
            status_code=413, detail="That playlist is too large to share"
        )
    row.tracks = encoded
    row.track_count = len(payload.tracks)
    if not payload.allow_downloads:
        purge_playlist(
            db,
            user_id=user.id,
            instance_id=remote.instance_id,
            playlist_id=payload.playlist_id,
        )
    row.updated_at = _now()
    db.commit()
    logger.info(
        "Received playlist %s from %s for account %s",
        payload.playlist_id,
        remote.instance_id,
        user.id,
    )
    return {"ok": True, "track_count": row.track_count}


@router.post(wire.REVOKE_PATH)
def revoke_playlist(
    payload: PlaylistRef,
    remote: Annotated[RemoteInstance, Depends(signed_instance)],
    db: Annotated[Session, Depends(db_session)],
):
    """Drop a reference the source no longer shares with this account."""
    user = _user_by_key(db, payload.to_key)
    row = db.scalar(
        select(SharedRemotePlaylist).where(
            SharedRemotePlaylist.user_id == user.id,
            SharedRemotePlaylist.instance_id == remote.instance_id,
            SharedRemotePlaylist.remote_playlist_id == payload.playlist_id,
        )
    )
    purge_playlist(
        db,
        user_id=user.id,
        instance_id=remote.instance_id,
        playlist_id=payload.playlist_id,
    )
    if row is not None:
        jam_wire.purge_playlist_reference(db, row.id)
        db.delete(row)
    db.commit()
    return {"ok": True}


@router.post(wire.FETCH_PATH)
def fetch_playlist(
    payload: FetchPayload,
    remote: Annotated[RemoteInstance, Depends(signed_instance)],
    db: Annotated[Session, Depends(db_session)],
):
    """Answer a refresh only while this playlist is still shared with the caller."""
    share = db.scalar(
        select(RemotePlaylistShare).where(
            RemotePlaylistShare.playlist_id == payload.playlist_id,
            RemotePlaylistShare.instance_id == remote.instance_id,
            RemotePlaylistShare.remote_key == payload.from_key,
        )
    )
    if share is None:
        raise HTTPException(status_code=404, detail="Playlist not shared with you")
    body = wire.payload(db, share)
    body.pop("to_key", None)
    return {"playlist": body}


@router.post(
    wire.PUBLIC_PATH,
    dependencies=[Depends(signed_instance)],
)
def list_public_playlists(
    payload: PublicCatalogRequest,
    db: Annotated[Session, Depends(db_session)],
):
    """Expose a bounded catalogue containing public playlists only."""
    return wire.public_catalog(db, payload.limit, payload.offset)


@router.post(
    wire.PUBLIC_FETCH_PATH,
    dependencies=[Depends(signed_instance)],
)
def fetch_public_playlist(
    payload: PublicFetchPayload,
    db: Annotated[Session, Depends(db_session)],
):
    playlist = db.scalar(
        select(Playlist).where(
            Playlist.id == payload.playlist_id,
            Playlist.visibility == "public",
        )
    )
    if playlist is None:
        raise HTTPException(status_code=404, detail="Public playlist not found")
    return {"playlist": wire.public_payload(db, playlist)}


@router.post(
    wire.PUBLIC_SEARCH_PATH,
    dependencies=[Depends(signed_instance)],
)
def search_public_playlist_tracks(
    payload: PublicTrackSearchRequest,
    db: Annotated[Session, Depends(db_session)],
):
    """Search metadata only for tracks already exposed in public playlists."""
    return wire.public_search(db, payload.query, payload.limit)
