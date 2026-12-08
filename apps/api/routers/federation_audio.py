"""Remote audio: the signed grant and the tokenized stream that follows it.

The listener's instance never receives audio. It asks here, signed with its
pair's secret, for one grant per track; the answer is a short-lived URL the
listener's browser fetches from this instance directly. A grant comes from a
shared playlist or a granted library, and every stream request re-checks that
resource, the owner's audio switch, the friendship and the track's membership,
so revoking any of them cuts playback immediately instead of at the end of the
token's life.
"""

import logging
import os
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.core.security import SlidingWindowRateLimiter
from apps.api.deps import db_session
from apps.api.infrastructure.federation import audio as wire
from apps.api.infrastructure.federation import identity
from apps.api.infrastructure.federation import items as item_wire
from apps.api.infrastructure.federation.friendship import accepted_friend
from apps.api.media import audio_stream_response
from apps.api.models import (
    HiddenTrack,
    Playlist,
    PlaylistTrack,
    RemoteFriendship,
    RemoteInstance,
    RemoteItemShare,
    RemoteLibraryShare,
    RemotePlaylistShare,
    Track,
    User,
    normalize_utc,
)
from apps.api.routers.federation import signed_instance
from apps.api.runtime import storage

logger = logging.getLogger(__name__)

router = APIRouter()

KEY_PATTERN = r"^[A-Za-z0-9_-]+$"
DEFAULT_GRANT_LIMIT = 30
GRANT_LIMIT_ENV = "AURALITH_FEDERATION_AUDIO_GRANT_LIMIT_PER_MINUTE"
GRANT_WINDOW_SECONDS = 60
NOT_AVAILABLE = "Audio not available"

grant_rate_limiter = SlidingWindowRateLimiter()


class GrantPayload(BaseModel):
    # The listener's opaque federation key on the calling instance. It is not a
    # local account id: this side only knows it as ``remote_key`` of the share.
    listener_key: str = Field(min_length=8, max_length=64, pattern=KEY_PATTERN)
    track_id: int = Field(ge=1)
    # Exactly one resource: a shared playlist, a library owned by ``owner_key``,
    # or one shared track/album named by ``item_key``.
    playlist_id: int | None = Field(default=None, ge=1)
    owner_key: str | None = Field(
        default=None, min_length=8, max_length=64, pattern=KEY_PATTERN
    )
    item_key: str | None = Field(default=None, min_length=3, max_length=255)
    kind: Literal["track", "album"] | None = None
    download: bool = False


def _grant_limit() -> int:
    try:
        value = int(os.getenv(GRANT_LIMIT_ENV, str(DEFAULT_GRANT_LIMIT)))
    except ValueError:
        return DEFAULT_GRANT_LIMIT
    return max(1, value)


def _check_grant_rate(remote: RemoteInstance, listener_key: str) -> None:
    retry_after = grant_rate_limiter.check(
        f"audio-grant:{remote.instance_id}:{listener_key}",
        limit=_grant_limit(),
        window_seconds=GRANT_WINDOW_SECONDS,
    )
    if retry_after:
        raise HTTPException(
            status_code=429,
            detail="Too many audio grants",
            headers={"Retry-After": str(retry_after)},
        )


def _authorized_share(
    db: Session,
    remote: RemoteInstance,
    playlist_id: int,
    listener_key: str,
    *,
    silent: bool,
    download: bool = False,
) -> tuple[RemotePlaylistShare | None, Playlist]:
    """The share and playlist behind a request, or the right refusal.

    ``silent`` makes every refusal a plain 404 for the public stream endpoint,
    which must not tell a token holder whether the playlist exists, stopped
    being shared or the friendship ended.
    """
    deny_status = 404 if silent else 403
    playlist = db.get(Playlist, playlist_id)
    if playlist is None:
        raise HTTPException(status_code=404, detail="Playlist no longer exists")
    if playlist.visibility == "public":
        if download and not playlist.allow_downloads:
            raise HTTPException(
                status_code=deny_status,
                detail="The owner does not allow downloads for this playlist",
            )
        return None, playlist
    share = db.scalar(
        select(RemotePlaylistShare).where(
            RemotePlaylistShare.playlist_id == playlist_id,
            RemotePlaylistShare.instance_id == remote.instance_id,
            RemotePlaylistShare.remote_key == listener_key,
        )
    )
    if share is None:
        raise HTTPException(status_code=404, detail="Playlist not shared with you")
    if not share.allow_audio:
        raise HTTPException(
            status_code=deny_status,
            detail="The owner does not allow audio for this playlist",
        )
    if download and not share.allow_downloads:
        raise HTTPException(
            status_code=deny_status,
            detail="The owner does not allow downloads for this playlist",
        )
    friend = db.scalar(
        select(RemoteFriendship).where(
            RemoteFriendship.user_id == playlist.user_id,
            RemoteFriendship.instance_id == remote.instance_id,
            RemoteFriendship.remote_key == listener_key,
            RemoteFriendship.status == "accepted",
        )
    )
    if friend is None:
        raise HTTPException(
            status_code=deny_status,
            detail="That account is not a friend of yours",
        )
    return share, playlist


def _track_in_playlist(db: Session, playlist_id: int, track_id: int) -> Track:
    """Only a track that is actually in the shared playlist may be granted."""
    link = db.scalar(
        select(PlaylistTrack.id).where(
            PlaylistTrack.playlist_id == playlist_id,
            PlaylistTrack.track_id == track_id,
        )
    )
    track = db.get(Track, track_id)
    if link is None or track is None:
        raise HTTPException(
            status_code=404, detail="That track is not part of this playlist"
        )
    return track


def _authorized_library(
    db: Session,
    remote: RemoteInstance,
    owner_key: str,
    listener_key: str,
    *,
    silent: bool,
    download: bool = False,
) -> User:
    """The library owner behind a request, or the right refusal.

    The source is the authority for library audio: the listener never stores the
    catalogue, so every grant and every stream re-checks the grant, the owner's
    audio switch and the friendship here. ``silent`` turns refusals into a plain
    404 for the public stream endpoint, which must not reveal why a token died.
    """
    deny_status = 404 if silent else 403
    owner = db.scalar(select(User).where(User.federation_key == owner_key))
    if owner is None:
        raise HTTPException(status_code=404, detail="Library not shared with you")
    share = db.scalar(
        select(RemoteLibraryShare).where(
            RemoteLibraryShare.user_id == owner.id,
            RemoteLibraryShare.instance_id == remote.instance_id,
            RemoteLibraryShare.remote_key == listener_key,
        )
    )
    if share is None:
        raise HTTPException(status_code=404, detail="Library not shared with you")
    if not share.allow_audio:
        raise HTTPException(
            status_code=deny_status,
            detail="The owner does not allow audio for this library",
        )
    if download and not share.allow_downloads:
        raise HTTPException(
            status_code=deny_status,
            detail="The owner does not allow downloads for this library",
        )
    if not accepted_friend(db, owner.id, remote.instance_id, listener_key):
        raise HTTPException(
            status_code=deny_status,
            detail="That account is not a friend of yours",
        )
    return owner


def _library_track(db: Session, owner: User, track_id: int) -> Track:
    """Only one of the owner's visible tracks may be granted."""
    track = db.get(Track, track_id)
    hidden = db.scalar(
        select(HiddenTrack.id).where(
            HiddenTrack.user_id == owner.id,
            HiddenTrack.track_id == track_id,
        )
    )
    if track is None or track.user_id != owner.id or hidden is not None:
        raise HTTPException(
            status_code=404, detail="That track is not part of this library"
        )
    return track


def _authorized_item(
    db: Session,
    remote: RemoteInstance,
    item_key: str,
    listener_key: str,
    kind: str | None,
    *,
    silent: bool,
    download: bool = False,
) -> RemoteItemShare:
    """The share behind a track/album request, or the right refusal."""
    share = db.scalar(
        select(RemoteItemShare).where(
            RemoteItemShare.instance_id == remote.instance_id,
            RemoteItemShare.remote_key == listener_key,
            RemoteItemShare.item_key == item_key,
        )
    )
    if share is None or (kind is not None and share.kind != kind):
        raise HTTPException(status_code=404, detail="That item is not shared with you")
    if download and not share.allow_downloads:
        raise HTTPException(
            status_code=404 if silent else 403,
            detail="The owner does not allow downloads for this item",
        )
    if not accepted_friend(db, share.user_id, remote.instance_id, listener_key):
        raise HTTPException(
            status_code=404 if silent else 403,
            detail="That account is not a friend of yours",
        )
    return share


def _item_track(db: Session, share: RemoteItemShare, track_id: int) -> Track:
    """A track may be granted only while it is still part of the shared item."""
    track = db.get(Track, track_id)
    hidden = db.scalar(
        select(HiddenTrack.id).where(
            HiddenTrack.user_id == share.user_id,
            HiddenTrack.track_id == track_id,
        )
    )
    if track is None or track.user_id != share.user_id or hidden is not None:
        raise HTTPException(
            status_code=404, detail="That track is not part of this item"
        )
    if share.kind == item_wire.KIND_TRACK:
        available = share.track_id == track_id
    else:
        album_name, album_artist = item_wire.album_identity(
            track.album, track.artist
        )
        available = (
            album_name.casefold()
            == (share.album_name or "").strip().casefold()
            and album_artist.casefold()
            == (share.album_artist or "").strip().casefold()
        )
    if not available:
        raise HTTPException(
            status_code=404, detail="That track is not part of this item"
        )
    return track


@router.post(wire.GRANT_PATH)
def grant_audio(
    payload: GrantPayload,
    request: Request,
    remote: Annotated[RemoteInstance, Depends(signed_instance)],
    db: Annotated[Session, Depends(db_session)],
):
    """Mint one short-lived playback permission for a remote listener."""
    _check_grant_rate(remote, payload.listener_key)
    resources = [payload.playlist_id, payload.owner_key, payload.item_key]
    if sum(value is not None for value in resources) != 1:
        raise HTTPException(
            status_code=422,
            detail="Give exactly one of playlist_id, owner_key or item_key",
        )
    if payload.item_key is not None and payload.kind is None:
        raise HTTPException(status_code=422, detail="Say whether the item is a track or an album")
    if payload.playlist_id is not None:
        _, playlist = _authorized_share(
            db,
            remote,
            payload.playlist_id,
            payload.listener_key,
            silent=False,
            download=payload.download,
        )
        track = _track_in_playlist(db, playlist.id, payload.track_id)
        grant, token = wire.issue(
            db,
            user_id=playlist.user_id,
            instance_id=remote.instance_id,
            listener_key=payload.listener_key,
            playlist_id=playlist.id,
            track_id=track.id,
            download=payload.download,
        )
        resource = f"playlist {playlist.id}"
    elif payload.owner_key is not None:
        owner = _authorized_library(
            db,
            remote,
            payload.owner_key,
            payload.listener_key,
            silent=False,
            download=payload.download,
        )
        track = _library_track(db, owner, payload.track_id)
        grant, token = wire.issue(
            db,
            user_id=owner.id,
            instance_id=remote.instance_id,
            listener_key=payload.listener_key,
            library_owner_key=payload.owner_key,
            track_id=track.id,
            download=payload.download,
        )
        resource = f"the library of account {owner.id}"
    else:
        share = _authorized_item(
            db,
            remote,
            payload.item_key,
            payload.listener_key,
            payload.kind,
            silent=False,
            download=payload.download,
        )
        track = _item_track(db, share, payload.track_id)
        grant, token = wire.issue(
            db,
            user_id=share.user_id,
            instance_id=remote.instance_id,
            listener_key=payload.listener_key,
            item_share_id=share.id,
            track_id=track.id,
            download=payload.download,
        )
        resource = f"shared {share.kind} {share.item_key}"
    base = identity.public_base_url(request).rstrip("/")
    logger.info(
        "Audio grant for %s track %s to %s on %s",
        resource,
        track.id,
        payload.listener_key,
        remote.instance_id,
    )
    result = {
        "url": f"{base}{wire.STREAM_PREFIX}{token}",
        "expires_at": normalize_utc(grant.expires_at).isoformat(),
        # Measured from the grant that was just written, not from the env, so a
        # TTL change between the two reads cannot misreport the permission.
        "expires_in": max(
            1,
            int(
                (
                    normalize_utc(grant.expires_at)
                    - normalize_utc(grant.created_at)
                ).total_seconds()
            ),
        ),
        "mime_type": track.mime_type,
    }
    if payload.download:
        try:
            result.update(
                {
                    "size_bytes": storage.size(track.stored_path),
                    "track": {
                        "id": track.id,
                        "title": track.title,
                        "artist": track.artist,
                        "album": track.album,
                        "year": track.year,
                        "genre": track.genre,
                        "duration": track.duration,
                        "isrc": track.isrc,
                    },
                }
            )
        except Exception as error:
            logger.warning("Unable to inspect audio for download: %s", error)
            raise HTTPException(
                status_code=503, detail="Audio temporarily unavailable"
            ) from error
    return result


@router.get(wire.STREAM_PREFIX + "{token}")
def stream_audio(
    token: str,
    db: Annotated[Session, Depends(db_session)],
    range_header: Annotated[str | None, Header(alias="Range")] = None,
):
    """Serve one granted track's bytes; the token is the only credential.

    A media element cannot send the session cookie or a signature header, so the
    token travels in the path. It is opaque, bound to one listener and one track,
    and every request revalidates the permission before any byte is read.
    """
    grant = wire.find(db, token)
    if grant is None:
        raise HTTPException(status_code=404, detail=NOT_AVAILABLE)
    remote = db.scalar(
        select(RemoteInstance).where(
            RemoteInstance.instance_id == grant.instance_id
        )
    )
    if remote is None:
        raise HTTPException(status_code=404, detail=NOT_AVAILABLE)
    try:
        if grant.item_share_id:
            share = db.get(RemoteItemShare, grant.item_share_id)
            if (
                share is None
                or share.instance_id != remote.instance_id
                or share.remote_key != grant.listener_key
            ):
                raise HTTPException(
                    status_code=404, detail="That item is not shared with you"
                )
            if grant.download and not share.allow_downloads:
                raise HTTPException(
                    status_code=404, detail="That item is not shared with you"
                )
            track = _item_track(db, share, grant.track_id)
        elif grant.library_owner_key:
            owner = _authorized_library(
                db,
                remote,
                grant.library_owner_key,
                grant.listener_key,
                silent=True,
                download=grant.download,
            )
            track = _library_track(db, owner, grant.track_id)
        else:
            _authorized_share(
                db,
                remote,
                grant.playlist_id,
                grant.listener_key,
                silent=True,
                download=grant.download,
            )
            track = _track_in_playlist(db, grant.playlist_id, grant.track_id)
    except HTTPException:
        raise HTTPException(status_code=404, detail=NOT_AVAILABLE) from None
    if not wire.claim_request(db, grant):
        raise HTTPException(status_code=404, detail=NOT_AVAILABLE)
    # Return the pooled connection before streaming: the body can last minutes.
    db.close()
    return audio_stream_response(
        track,
        range_header,
        # A signed storage URL would outlive the grant and let the listener
        # download the object directly, so this endpoint always carries the bytes.
        allow_redirect=False,
        cache_control="private, no-store",
    )
