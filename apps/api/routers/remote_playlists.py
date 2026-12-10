"""Playlists other instances shared with this account, read-only.

They are references: the metadata lives here, the playlist and its audio stay on
the source instance. Refresh asks the source, and a source that no longer shares
the playlist makes this copy disappear instead of leaving stale access.
"""

import json
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from time import perf_counter
from typing import Annotated, Literal
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.deps import current_user, db_session
from apps.api.infrastructure.federation import audio as audio_wire
from apps.api.infrastructure.federation import client as federation_client
from apps.api.infrastructure.federation import identity
from apps.api.infrastructure.federation import playlists as wire
from apps.api.infrastructure.federation import jams as jam_wire
from apps.api.infrastructure.federation.friendship import (
    RemoteDeliveryError,
    deliver,
)
from apps.api.infrastructure.offline_copies import purge_playlist
from apps.api.models import RemoteInstance, SharedRemotePlaylist, User, normalize_utc

router = APIRouter()
logger = logging.getLogger(__name__)
KEY_PATTERN = r"^[A-Za-z0-9_-]+$"
INSTANCE_PATTERN = r"^[A-Za-z0-9_-]{8,64}$"
MAX_TRACKS_BYTES = 2_000_000
MAX_SEARCH_INSTANCES = 12
MAX_SEARCH_WORKERS = 6
REMOTE_SEARCH_TIMEOUT_SECONDS = 3


class PublicPlaylistTrack(BaseModel):
    id: int = Field(ge=1)
    position: int = Field(default=0, ge=0)
    title: str = Field(min_length=1, max_length=500)
    artist: str | None = Field(default=None, max_length=500)
    album: str | None = Field(default=None, max_length=500)
    duration: int | None = Field(default=None, ge=0)
    genre: str | None = Field(default=None, max_length=200)
    isrc: str | None = Field(default=None, max_length=12, pattern=r"^[A-Z0-9]{12}$")


class PublicPlaylistSnapshot(BaseModel):
    playlist_id: int = Field(ge=1)
    owner_key: str = Field(min_length=8, max_length=64, pattern=KEY_PATTERN)
    owner_username: str = Field(min_length=1, max_length=64)
    owner_display_name: str | None = Field(default=None, max_length=120)
    name: str = Field(min_length=1, max_length=wire.NAME_LIMIT)
    visibility: Literal["private", "public"] = "private"
    allow_downloads: bool = False
    role: Literal["viewer"] = "viewer"
    tracks: list[PublicPlaylistTrack] = Field(default_factory=list, max_length=wire.MAX_TRACKS)


class PublicPlaylistOwner(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    display_name: str | None = Field(default=None, max_length=120)


class PublicCatalogEntry(BaseModel):
    playlist_id: int = Field(ge=1)
    name: str = Field(min_length=1, max_length=wire.NAME_LIMIT)
    visibility: Literal["public"]
    track_count: int = Field(ge=0)
    owner: PublicPlaylistOwner


class PublicCatalog(BaseModel):
    total: int = Field(ge=0)
    playlists: list[PublicCatalogEntry] = Field(max_length=50)


class PublicTrackSearchEntry(BaseModel):
    playlist_id: int = Field(ge=1)
    playlist_name: str = Field(min_length=1, max_length=wire.NAME_LIMIT)
    track: PublicPlaylistTrack


class PublicTrackSearchResponse(BaseModel):
    matches: list[PublicTrackSearchEntry] = Field(max_length=50)


class PublicSubscribePayload(BaseModel):
    instance_id: str = Field(min_length=8, max_length=64, pattern=INSTANCE_PATTERN)
    playlist_id: int = Field(ge=1)


def _public_instance(db: Session, instance_id: str) -> RemoteInstance:
    remote = db.scalar(
        select(RemoteInstance).where(
            RemoteInstance.instance_id == instance_id,
            RemoteInstance.status == "paired",
        )
    )
    if remote is None or not remote.secret:
        raise HTTPException(status_code=404, detail="Paired instance not found")
    if not identity.supports(remote, "public-playlists"):
        raise HTTPException(
            status_code=409,
            detail="That instance does not support public playlists",
        )
    return remote


@router.post(
    "/api/remote-playlists/public/{instance_id}/{playlist_id}/tracks/{track_id}/stream-url"
)
def public_remote_track_stream_url(
    instance_id: str,
    playlist_id: int,
    track_id: int,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    """Request a short-lived source grant without saving a playlist reference."""
    remote = _public_instance(db, instance_id)
    if not identity.supports(remote, "remote-audio"):
        raise HTTPException(
            status_code=409,
            detail="That instance does not support remote audio",
        )
    try:
        status, body = deliver(
            db,
            remote,
            audio_wire.GRANT_PATH,
            {
                "listener_key": identity.user_federation_key(db, user),
                "playlist_id": playlist_id,
                "track_id": track_id,
            },
        )
    except RemoteDeliveryError as error:
        raise HTTPException(
            status_code=502, detail=f"Could not reach that instance: {error}"
        ) from error
    if status == 404:
        raise HTTPException(status_code=404, detail="That public track is no longer available")
    if status != 200:
        raise HTTPException(status_code=502, detail="That instance refused audio playback")
    return {
        "stream_url": trusted_stream_url(remote, body),
        "expires_at": body.get("expires_at"),
        "expires_in": body.get("expires_in"),
    }


def _search_public_peer(remote: dict, local_instance_id: str, query: str) -> dict:
    started = perf_counter()
    try:
        status, body = federation_client.post_signed(
            remote["base_url"],
            wire.PUBLIC_SEARCH_PATH,
            {"query": query, "limit": 50},
            remote["secret"],
            local_instance_id,
            timeout=REMOTE_SEARCH_TIMEOUT_SECONDS,
            max_bytes=256 * 1024,
        )
    except federation_client.FederationClientError:
        return {
            "instance_id": remote["instance_id"],
            "name": remote["name"],
            "can_stream": remote["can_stream"],
            "status": "unavailable",
            "latency_ms": round((perf_counter() - started) * 1000),
            "matches": [],
        }

    latency_ms = round((perf_counter() - started) * 1000)
    if status != 200:
        return {
            "instance_id": remote["instance_id"],
            "name": remote["name"],
            "can_stream": remote["can_stream"],
            "status": "unavailable",
            "latency_ms": latency_ms,
            "matches": [],
        }
    try:
        response = PublicTrackSearchResponse.model_validate(body)
    except ValidationError:
        logger.warning(
            "Instance %s returned an invalid public track search response",
            remote["instance_id"],
        )
        return {
            "instance_id": remote["instance_id"],
            "name": remote["name"],
            "can_stream": remote["can_stream"],
            "status": "invalid_response",
            "latency_ms": latency_ms,
            "matches": [],
        }
    return {
        "instance_id": remote["instance_id"],
        "name": remote["name"],
        "can_stream": remote["can_stream"],
        "status": "ok",
        "latency_ms": latency_ms,
        "matches": [
            {
                **entry.model_dump(),
                "instance_id": remote["instance_id"],
                "instance_name": remote["name"],
                "latency_ms": latency_ms,
                "can_stream": remote["can_stream"],
            }
            for entry in response.matches
        ],
    }


@router.get(
    "/api/remote-search",
    dependencies=[Depends(current_user)],
)
def search_public_tracks(
    db: Annotated[Session, Depends(db_session)],
    query: str = Query(min_length=2, max_length=200),
):
    """Search public-playlist tracks at paired peers without exposing private libraries."""
    normalized_query = query.strip()
    if len(normalized_query) < 2:
        return {"instances": [], "matches": [], "skipped_instances": 0}
    peers = db.scalars(
        select(RemoteInstance)
        .where(
            RemoteInstance.status == "paired",
            RemoteInstance.secret.is_not(None),
        )
        .order_by(RemoteInstance.name, RemoteInstance.instance_id)
    ).all()
    supported = [peer for peer in peers if identity.supports(peer, "public-track-search")]
    unsupported_count = len(peers) - len(supported)
    targets = supported[:MAX_SEARCH_INSTANCES]
    skipped_instances = unsupported_count + max(0, len(supported) - len(targets))
    if not targets:
        return {
            "instances": [],
            "matches": [],
            "skipped_instances": skipped_instances,
        }

    local_instance_id = identity.instance_id(db)
    remote_data = [
        {
            "instance_id": peer.instance_id,
            "name": peer.name or peer.instance_id,
            "base_url": peer.base_url,
            "secret": peer.secret,
            "can_stream": identity.supports(peer, "remote-audio"),
        }
        for peer in targets
    ]
    results = []
    with ThreadPoolExecutor(
        max_workers=min(MAX_SEARCH_WORKERS, len(remote_data))
    ) as executor:
        futures = [
            executor.submit(
                _search_public_peer,
                remote,
                local_instance_id,
                normalized_query,
            )
            for remote in remote_data
        ]
        for future in as_completed(futures):
            results.append(future.result())

    results.sort(key=lambda result: result["name"].casefold())
    return {
        "instances": [
            {key: value for key, value in result.items() if key != "matches"}
            for result in results
        ],
        "matches": [
            match
            for result in results
            for match in result["matches"]
        ],
        "skipped_instances": skipped_instances,
    }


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
        "visibility": row.visibility or "private",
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
        # Whether the source announced signed audio playback. The grant endpoint
        # is still the one that decides; this only keeps the UI honest.
        "can_stream": bool(remote and identity.supports(remote, "remote-audio")),
        "can_download": bool(
            row.allow_downloads
            and remote
            and identity.supports(remote, "remote-playlist-downloads")
        ),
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
    visibility = body.get("visibility")
    if visibility in {"private", "public"}:
        row.visibility = visibility
    row.allow_downloads = bool(body.get("allow_downloads", False))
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


@router.get(
    "/api/remote-playlists/public/instances",
    dependencies=[Depends(current_user)],
)
def list_public_playlist_instances(
    db: Annotated[Session, Depends(db_session)],
):
    instances = db.scalars(
        select(RemoteInstance)
        .where(
            RemoteInstance.status == "paired",
            RemoteInstance.secret.is_not(None),
        )
        .order_by(RemoteInstance.name, RemoteInstance.instance_id)
    ).all()
    return [
        {"instance_id": remote.instance_id, "name": remote.name or remote.instance_id}
        for remote in instances
        if identity.supports(remote, "public-playlists")
    ]


@router.get("/api/remote-playlists/public")
def list_public_remote_playlists(
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
    instance_id: str = Query(
        min_length=8,
        max_length=64,
        pattern=INSTANCE_PATTERN,
    ),
    offset: int = Query(default=0, ge=0, le=1_000_000),
):
    remote = _public_instance(db, instance_id)
    try:
        status, body = deliver(
            db,
            remote,
            wire.PUBLIC_PATH,
            {"limit": 50, "offset": offset},
        )
    except RemoteDeliveryError as error:
        raise HTTPException(
            status_code=502, detail=f"Could not reach that instance: {error}"
        ) from error
    if status != 200:
        raise HTTPException(status_code=502, detail="That instance refused its public catalogue")
    try:
        catalog = PublicCatalog.model_validate(body)
    except ValidationError as error:
        raise HTTPException(
            status_code=502, detail="That instance returned an invalid public catalogue"
        ) from error
    subscribed_ids = set(
        db.scalars(
            select(SharedRemotePlaylist.remote_playlist_id).where(
                SharedRemotePlaylist.user_id == user.id,
                SharedRemotePlaylist.instance_id == remote.instance_id,
            )
        )
    )
    return {
        "instance": {
            "id": remote.instance_id,
            "name": remote.name or remote.instance_id,
        },
        "total": catalog.total,
        "playlists": [
            {
                **entry.model_dump(),
                "subscribed": entry.playlist_id in subscribed_ids,
            }
            for entry in catalog.playlists
        ],
    }


@router.post("/api/remote-playlists/public")
def subscribe_to_public_playlist(
    payload: PublicSubscribePayload,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    remote = _public_instance(db, payload.instance_id)
    try:
        status, body = deliver(
            db,
            remote,
            wire.PUBLIC_FETCH_PATH,
            {"playlist_id": payload.playlist_id},
        )
    except RemoteDeliveryError as error:
        raise HTTPException(
            status_code=502, detail=f"Could not reach that instance: {error}"
        ) from error
    if status == 404:
        raise HTTPException(status_code=404, detail="That playlist is no longer public")
    if status != 200:
        raise HTTPException(status_code=502, detail="That instance refused the playlist")
    if not isinstance(body, dict):
        raise HTTPException(status_code=502, detail="That instance returned an invalid playlist")
    try:
        snapshot = PublicPlaylistSnapshot.model_validate(body.get("playlist") or {})
    except ValidationError as error:
        raise HTTPException(
            status_code=502, detail="That instance returned an invalid playlist"
        ) from error
    if snapshot.playlist_id != payload.playlist_id or snapshot.visibility != "public":
        raise HTTPException(status_code=502, detail="That instance returned the wrong playlist")
    encoded_tracks = json.dumps(
        [track.model_dump() for track in snapshot.tracks],
        ensure_ascii=False,
    )
    if len(encoded_tracks.encode("utf-8")) > MAX_TRACKS_BYTES:
        raise HTTPException(status_code=413, detail="That playlist is too large to add")
    row = db.scalar(
        select(SharedRemotePlaylist).where(
            SharedRemotePlaylist.user_id == user.id,
            SharedRemotePlaylist.instance_id == remote.instance_id,
            SharedRemotePlaylist.remote_playlist_id == snapshot.playlist_id,
        )
    )
    if row is None:
        row = SharedRemotePlaylist(
            user_id=user.id,
            instance_id=remote.instance_id,
            remote_playlist_id=snapshot.playlist_id,
            owner_key=snapshot.owner_key,
            owner_username=snapshot.owner_username,
            name=snapshot.name,
        )
        db.add(row)
    row.owner_key = snapshot.owner_key
    row.owner_username = snapshot.owner_username
    row.owner_display_name = snapshot.owner_display_name
    row.name = snapshot.name
    row.visibility = snapshot.visibility
    row.allow_downloads = snapshot.allow_downloads
    row.role = snapshot.role
    row.tracks = encoded_tracks
    row.track_count = len(snapshot.tracks)
    if not snapshot.allow_downloads:
        purge_playlist(
            db,
            user_id=user.id,
            instance_id=row.instance_id,
            playlist_id=row.remote_playlist_id,
        )
    row.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
    db.commit()
    db.refresh(row)
    return _serialize(db, row, with_tracks=False)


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
    """Ask the source for current metadata; revoked public/private access disappears."""
    row = _row(db, row_id, user)
    remote = db.scalar(
        select(RemoteInstance).where(
            RemoteInstance.instance_id == row.instance_id
        )
    )
    if remote is None or not remote.secret:
        raise HTTPException(status_code=409, detail="That instance is no longer paired")
    fetch_path = (
        wire.PUBLIC_FETCH_PATH if row.visibility == "public" else wire.FETCH_PATH
    )
    fetch_payload = (
        {"playlist_id": row.remote_playlist_id}
        if row.visibility == "public"
        else {
            "from_key": identity.user_federation_key(db, user),
            "playlist_id": row.remote_playlist_id,
        }
    )
    try:
        status, body = deliver(
            db,
            remote,
            fetch_path,
            fetch_payload,
        )
    except RemoteDeliveryError as error:
        raise HTTPException(
            status_code=502, detail=f"Could not reach that instance: {error}"
        ) from error
    if status == 404:
        purge_playlist(
            db,
            user_id=user.id,
            instance_id=row.instance_id,
            playlist_id=row.remote_playlist_id,
        )
        jam_wire.purge_playlist_reference(db, row.id)
        db.delete(row)
        db.commit()
        raise HTTPException(
            status_code=404, detail="That playlist is no longer shared with you"
        )
    if status != 200:
        raise HTTPException(status_code=502, detail="That instance refused the refresh")
    if not isinstance(body, dict) or not isinstance(body.get("playlist"), dict):
        raise HTTPException(status_code=502, detail="That instance returned an invalid playlist")
    try:
        snapshot = PublicPlaylistSnapshot.model_validate(body["playlist"])
    except ValidationError as error:
        raise HTTPException(
            status_code=502, detail="That instance returned an invalid playlist"
        ) from error
    if snapshot.playlist_id != row.remote_playlist_id:
        raise HTTPException(status_code=502, detail="That instance returned the wrong playlist")
    if row.visibility == "public" and snapshot.visibility != "public":
        raise HTTPException(status_code=502, detail="That instance returned a private playlist")
    if not snapshot.allow_downloads:
        purge_playlist(
            db,
            user_id=user.id,
            instance_id=row.instance_id,
            playlist_id=row.remote_playlist_id,
        )
    _apply(row, snapshot.model_dump())
    db.commit()
    return _serialize(db, row, with_tracks=True)


def trusted_stream_url(remote: RemoteInstance, body: dict) -> str:
    """Accept only a URL this same peer could have minted for an audio grant.

    The grant answer comes from the network: a compromised or buggy peer must not
    be able to point the listener's browser at another host. The host and port
    must be the paired instance's own, and the path must be the audio prefix.
    """
    url = str(body.get("url") or "")
    parsed = urlparse(url)
    base = urlparse(remote.base_url)
    try:
        same_target = (parsed.scheme, parsed.hostname, parsed.port) == (
            base.scheme,
            base.hostname,
            base.port,
        )
    except ValueError:
        # A malformed port in the peer's answer is a refusal, not a 500.
        same_target = False
    if (
        parsed.scheme not in {"http", "https"}
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or not same_target
        or audio_wire.STREAM_PREFIX not in parsed.path
    ):
        raise HTTPException(
            status_code=502, detail="That instance answered with an unusable audio URL"
        )
    return url


def _shared_track(row: SharedRemotePlaylist, track_id: int) -> None:
    """Only ask the source for a track this account was actually given."""
    try:
        tracks = json.loads(row.tracks or "[]")
    except ValueError:
        tracks = []
    if not isinstance(tracks, list):
        tracks = []
    if not any(
        isinstance(track, dict) and track.get("id") == track_id for track in tracks
    ):
        raise HTTPException(
            status_code=404, detail="That track is not part of this playlist"
        )


@router.post("/api/remote-playlists/{row_id}/tracks/{track_id}/stream-url")
def remote_track_stream_url(
    row_id: int,
    track_id: int,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    """Ask the source for a short-lived URL to stream one shared track.

    Nothing is stored here: the answer is handed to the browser, which fetches
    the audio directly from the instance that owns it. The next request after the
    grant expires simply asks again.
    """
    row = _row(db, row_id, user)
    _shared_track(row, track_id)
    remote = db.scalar(
        select(RemoteInstance).where(
            RemoteInstance.instance_id == row.instance_id
        )
    )
    if remote is None or not remote.secret:
        raise HTTPException(status_code=409, detail="That instance is no longer paired")
    if not identity.supports(remote, "remote-audio"):
        raise HTTPException(
            status_code=409,
            detail="That instance does not allow remote audio playback",
        )
    try:
        status, body = deliver(
            db,
            remote,
            audio_wire.GRANT_PATH,
            {
                "listener_key": identity.user_federation_key(db, user),
                "playlist_id": row.remote_playlist_id,
                "track_id": track_id,
            },
        )
    except RemoteDeliveryError as error:
        raise HTTPException(
            status_code=502, detail=f"Could not reach that instance: {error}"
        ) from error
    if status == 404:
        raise HTTPException(
            status_code=404, detail="That track is no longer shared with you"
        )
    if status == 403:
        raise HTTPException(
            status_code=403,
            detail="The owner does not allow audio for that playlist",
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


@router.delete("/api/remote-playlists/{row_id}")
def forget_remote_playlist(
    row_id: int,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    """Remove a reference from this account's list; the source keeps its share."""
    row = _row(db, row_id, user)
    jam_wire.purge_playlist_reference(db, row.id)
    db.delete(row)
    db.commit()
    return {"removed": row_id}
