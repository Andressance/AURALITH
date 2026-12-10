"""Authorized copies of remote playlist tracks stored by this instance."""

import hashlib
import json
import logging
import uuid
from typing import Annotated
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from apps.api.core.audio_validation import validate_audio
from apps.api.deps import current_user, db_session, media_user
from apps.api.infrastructure.federation import audio as audio_wire
from apps.api.infrastructure.federation import client as federation_client
from apps.api.infrastructure.federation import identity
from apps.api.infrastructure.federation.friendship import (
    RemoteDeliveryError,
    deliver,
)
from apps.api.infrastructure.offline_copies import (
    max_file_bytes,
    quota_bytes,
    usage_bytes,
)
from apps.api.media import ALLOWED_SUFFIXES, audio_stream_response, signed_media_query
from apps.api.models import (
    OfflineDownload,
    RemoteInstance,
    SharedRemotePlaylist,
    User,
)
from apps.api.routers.remote_playlists import trusted_stream_url
from apps.api.runtime import storage

logger = logging.getLogger(__name__)
router = APIRouter()


class DownloadTrack(BaseModel):
    id: int = Field(ge=1)
    title: str = Field(min_length=1, max_length=500)
    artist: str | None = Field(default=None, max_length=500)
    album: str | None = Field(default=None, max_length=500)
    year: int | None = None
    genre: str | None = Field(default=None, max_length=200)
    duration: int | None = Field(default=None, ge=0)
    isrc: str | None = Field(default=None, max_length=12, pattern=r"^[A-Z0-9]{12}$")


class DownloadGrant(BaseModel):
    url: str
    mime_type: str
    size_bytes: int = Field(gt=0)
    track: DownloadTrack


def _serialize(row: OfflineDownload, user: User) -> dict:
    return {
        "id": f"offline:{row.id}",
        "download_id": row.id,
        "title": row.title,
        "artist": row.artist,
        "album": row.album,
        "year": row.year,
        "genre": row.genre,
        "duration": row.duration,
        "isrc": row.isrc,
        "offline": True,
        "stream_url": (
            f"/api/offline-downloads/{row.id}/stream?{signed_media_query(user)}"
        ),
        "size_bytes": row.size_bytes,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "instance_id": row.instance_id,
        "owner_key": row.owner_key,
    }


def _remote_playlist(
    db: Session,
    row_id: int,
    user: User,
    track_id: int,
) -> tuple[SharedRemotePlaylist, RemoteInstance]:
    row = db.get(SharedRemotePlaylist, row_id)
    if row is None or row.user_id != user.id:
        raise HTTPException(status_code=404, detail="Remote playlist not found")
    try:
        tracks = json.loads(row.tracks or "[]")
    except ValueError:
        tracks = []
    if not isinstance(tracks, list) or not any(
        isinstance(track, dict) and track.get("id") == track_id
        for track in tracks
    ):
        raise HTTPException(
            status_code=404, detail="That track is not part of this playlist"
        )
    if not row.allow_downloads:
        raise HTTPException(
            status_code=403, detail="The owner does not allow downloads for this playlist"
        )
    remote = db.scalar(
        select(RemoteInstance).where(
            RemoteInstance.instance_id == row.instance_id,
            RemoteInstance.status == "paired",
        )
    )
    if remote is None or not remote.secret:
        raise HTTPException(status_code=409, detail="That instance is no longer paired")
    if not identity.supports(remote, "remote-playlist-downloads"):
        raise HTTPException(
            status_code=409, detail="That instance does not support offline downloads"
        )
    return row, remote


@router.get("/api/offline-downloads")
def list_offline_downloads(
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    rows = db.scalars(
        select(OfflineDownload)
        .where(OfflineDownload.user_id == user.id)
        .order_by(OfflineDownload.created_at.desc(), OfflineDownload.id.desc())
    ).all()
    used = usage_bytes(db, user.id)
    return {
        "downloads": [_serialize(row, user) for row in rows],
        "used_bytes": used,
        "quota_bytes": quota_bytes(),
        "max_file_bytes": max_file_bytes(),
    }


@router.post("/api/remote-playlists/{row_id}/tracks/{track_id}/download")
def create_offline_download(
    row_id: int,
    track_id: int,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    row, remote = _remote_playlist(db, row_id, user, track_id)
    db.scalar(select(User).where(User.id == user.id).with_for_update())
    existing = db.scalar(
        select(OfflineDownload).where(
            OfflineDownload.user_id == user.id,
            OfflineDownload.instance_id == row.instance_id,
            OfflineDownload.source_type == "playlist",
            OfflineDownload.source_id == str(row.remote_playlist_id),
            OfflineDownload.source_track_id == track_id,
        )
    )
    if existing is not None:
        return {**_serialize(existing, user), "already_downloaded": True}

    used = usage_bytes(db, user.id)
    remaining = quota_bytes() - used
    byte_limit = min(max_file_bytes(), remaining)
    if byte_limit <= 0:
        raise HTTPException(status_code=413, detail="Offline storage quota is full")

    try:
        status, body = deliver(
            db,
            remote,
            audio_wire.GRANT_PATH,
            {
                "listener_key": identity.user_federation_key(db, user),
                "playlist_id": row.remote_playlist_id,
                "track_id": track_id,
                "download": True,
            },
        )
    except RemoteDeliveryError as error:
        raise HTTPException(
            status_code=502, detail=f"Could not reach that instance: {error}"
        ) from error
    if status == 403:
        raise HTTPException(
            status_code=403, detail="The owner does not allow downloads for this playlist"
        )
    if status == 404:
        raise HTTPException(status_code=404, detail="That track is no longer shared")
    if status == 429:
        raise HTTPException(status_code=429, detail="Too many audio requests")
    if status != 200:
        raise HTTPException(status_code=502, detail="That instance refused the download")
    try:
        grant = DownloadGrant.model_validate(body)
    except ValidationError as error:
        raise HTTPException(
            status_code=502, detail="That instance returned invalid download metadata"
        ) from error
    if grant.track.id != track_id:
        raise HTTPException(status_code=502, detail="That instance returned the wrong track")
    if grant.size_bytes > byte_limit:
        raise HTTPException(
            status_code=413,
            detail="That track exceeds the remaining offline storage limit",
        )

    audio_url = trusted_stream_url(remote, {"url": grant.url})
    stream_path = urlparse(audio_url).path
    try:
        content, content_type = federation_client.get_audio_bytes(
            remote.base_url,
            stream_path,
            max_bytes=byte_limit,
        )
    except federation_client.AudioDownloadTooLarge as error:
        raise HTTPException(status_code=413, detail=str(error)) from error
    except federation_client.FederationClientError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error
    suffix = next(
        (extension for extension, mime in ALLOWED_SUFFIXES.items() if mime == content_type),
        None,
    )
    if suffix is None or content_type != grant.mime_type:
        raise HTTPException(status_code=502, detail="That instance returned an invalid audio type")
    try:
        validate_audio(suffix, content)
    except ValueError as error:
        raise HTTPException(status_code=502, detail="That instance returned invalid audio") from error
    if len(content) > remaining:
        raise HTTPException(
            status_code=413, detail="That track exceeds the remaining offline storage limit"
        )

    stored_path = f"offline/{user.id}/{uuid.uuid4().hex}{suffix}"
    digest = hashlib.sha256(content).hexdigest()
    try:
        storage.upload(stored_path, content, content_type)
    except Exception as error:
        logger.exception("Unable to store offline audio for account %s", user.id)
        raise HTTPException(status_code=502, detail="Unable to store offline audio") from error
    locate = getattr(storage, "locate", None)
    storage_provider = locate(stored_path) if callable(locate) else None
    download = OfflineDownload(
        user_id=user.id,
        instance_id=row.instance_id,
        owner_key=row.owner_key,
        source_type="playlist",
        source_id=str(row.remote_playlist_id),
        source_track_id=track_id,
        title=grant.track.title,
        artist=grant.track.artist,
        album=grant.track.album,
        year=grant.track.year,
        genre=grant.track.genre,
        duration=grant.track.duration,
        isrc=grant.track.isrc,
        stored_path=stored_path,
        storage_provider=storage_provider,
        mime_type=content_type,
        size_bytes=len(content),
        sha256=digest,
    )
    db.add(download)
    try:
        db.commit()
        db.refresh(download)
    except SQLAlchemyError as error:
        db.rollback()
        try:
            storage.delete(stored_path)
        except Exception:
            logger.exception("Unable to clean up failed offline copy %s", stored_path)
        raise HTTPException(
            status_code=500, detail="Unable to register offline audio"
        ) from error
    return _serialize(download, user)


@router.delete("/api/offline-downloads/{download_id}")
def delete_offline_download(
    download_id: int,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    row = db.get(OfflineDownload, download_id)
    if row is None or row.user_id != user.id:
        raise HTTPException(status_code=404, detail="Offline download not found")
    try:
        storage.delete(row.stored_path)
    except FileNotFoundError:
        pass
    except Exception as error:
        logger.exception("Unable to delete offline copy %s", row.id)
        raise HTTPException(status_code=503, detail="Unable to delete offline audio") from error
    db.delete(row)
    db.commit()
    return {"removed": download_id}


@router.get("/api/offline-downloads/{download_id}/stream")
def stream_offline_download(
    download_id: int,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(media_user)],
    range_header: Annotated[str | None, Header(alias="Range")] = None,
):
    row = db.get(OfflineDownload, download_id)
    if row is None or row.user_id != user.id:
        raise HTTPException(status_code=404, detail="Offline download not found")
    db.close()
    return audio_stream_response(
        row,
        range_header,
        cache_control="private, max-age=3600",
    )
