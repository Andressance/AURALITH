"""One track or one album shared with a remote friend.

A share is a permission, not a copy: the source keeps the audio and the receiver
stores only metadata. An album is identified by the display name and artist the
library groups tracks by, and both kinds get an opaque ``item_key`` so a refresh
or a revocation names exactly one share. Playback reuses the per-track grants:
the listener asks for one permission per track, and the browser streams it from
the source.

Opening the reference always asks the source for a fresh snapshot, so a track
the owner hid or deleted disappears without an extra push. A revocation is
pushed immediately and queued through the outbox if the peer is down.
"""

import hashlib
import logging
from datetime import datetime, timezone

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from apps.api.infrastructure.federation import identity, outbox
from apps.api.infrastructure.federation.friendship import (
    RemoteDeliveryError,
    deliver,
)
from apps.api.models import (
    FederationOutbox,
    HiddenTrack,
    RemoteAudioGrant,
    RemoteInstance,
    RemoteItemShare,
    SharedRemoteItem,
    Track,
    User,
)

logger = logging.getLogger(__name__)

GRANT_PATH = "/api/federation/items/grant"
REVOKE_PATH = "/api/federation/items/revoke"
FETCH_PATH = "/api/federation/items/fetch"

KIND_TRACK = "track"
KIND_ALBUM = "album"
KINDS = (KIND_TRACK, KIND_ALBUM)
MAX_TRACKS = 5000
NAME_LIMIT = 255
ALBUM_LIMIT = 500
TRACKS_BYTES = 2_000_000


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _visible(owner_id: int):
    hidden = select(HiddenTrack.track_id).where(HiddenTrack.user_id == owner_id)
    return Track.user_id == owner_id, Track.id.not_in(hidden)


def _is_hidden(db: Session, owner_id: int, track_id: int) -> bool:
    return (
        db.scalar(
            select(HiddenTrack.id).where(
                HiddenTrack.user_id == owner_id,
                HiddenTrack.track_id == track_id,
            )
        )
        is not None
    )


def track_key(track_id: int) -> str:
    return f"track:{int(track_id)}"


def album_identity(name: str | None, artist: str | None) -> tuple[str, str]:
    return (str(name or "").strip(), str(artist or "").strip())


def album_key(name: str | None, artist: str | None) -> str:
    """A short, stable id for an album, independent of its display casing."""
    album_name, album_artist = album_identity(name, artist)
    value = f"{album_name.casefold()}\x1f{album_artist.casefold()}"
    digest = hashlib.sha256(value.encode("utf-8")).hexdigest()[:32]
    return f"album:{digest}"


def album_tracks(
    db: Session, owner_id: int, name: str | None, artist: str | None
) -> list[Track]:
    """The owner's visible tracks of one album, grouped like the library does.

    Comparing in Python keeps accented names matching regardless of the database
    collation; an album share is an occasional operation, so the full visible
    catalogue is a bounded read.
    """
    album_name, album_artist = album_identity(name, artist)
    rows = db.scalars(
        select(Track)
        .where(*_visible(owner_id))
        .order_by(Track.title, Track.id)
    ).all()
    return [
        track
        for track in rows
        if (track.album or "").strip().casefold() == album_name.casefold()
        and (track.artist or "").strip().casefold() == album_artist.casefold()
    ][:MAX_TRACKS]


def _track_entry(track: Track, position: int) -> dict:
    return {
        "id": track.id,
        "position": position,
        "title": track.title,
        "artist": track.artist,
        "album": track.album,
        "year": track.year,
        "genre": track.genre,
        "duration": track.duration,
    }


def snapshot(db: Session, share: RemoteItemShare) -> dict:
    """The reference the receiver stores, and the one a refresh answers with."""
    owner = db.get(User, share.user_id)
    if owner is None:
        raise RemoteDeliveryError("The owner of that item no longer exists")
    if share.kind == KIND_TRACK:
        track = db.get(Track, share.track_id)
        if (
            track is None
            or track.user_id != share.user_id
            or _is_hidden(db, share.user_id, track.id)
        ):
            raise RemoteDeliveryError("That track is no longer available")
        tracks = [_track_entry(track, 0)]
        name = track.title
        artist = track.artist
        album = track.album
    else:
        rows = album_tracks(db, share.user_id, share.album_name, share.album_artist)
        if not rows:
            raise RemoteDeliveryError("That album is no longer available")
        tracks = [_track_entry(track, index) for index, track in enumerate(rows)]
        name = share.album_name or tracks[0]["album"] or "Álbum"
        artist = share.album_artist or tracks[0]["artist"]
        album = share.album_name
    return {
        "to_key": share.remote_key,
        "owner_key": identity.user_federation_key(db, owner),
        "owner_username": owner.username,
        "owner_display_name": owner.display_name or owner.username,
        "item_key": share.item_key,
        "kind": share.kind,
        "name": str(name or "Sin título")[:NAME_LIMIT],
        "artist": str(artist)[:ALBUM_LIMIT] if artist else None,
        "album": str(album)[:ALBUM_LIMIT] if album else None,
        "track_count": len(tracks),
        "tracks": tracks,
    }


def push_grant(
    db: Session, remote: RemoteInstance, share: RemoteItemShare
) -> tuple[int, dict]:
    return deliver(db, remote, GRANT_PATH, snapshot(db, share))


def push_revoke(
    db: Session, remote: RemoteInstance, share: RemoteItemShare
) -> tuple[int, dict]:
    return deliver(
        db,
        remote,
        REVOKE_PATH,
        {"to_key": share.remote_key, "item_key": share.item_key},
    )


def fetch(
    db: Session, remote: RemoteInstance, from_key: str, owner_key: str, item_key: str
) -> tuple[int, dict]:
    return deliver(
        db,
        remote,
        FETCH_PATH,
        {"from_key": from_key, "owner_key": owner_key, "item_key": item_key},
    )


def resource(share: RemoteItemShare) -> str:
    return f"item:{share.id}"


def forget_pending(db: Session, share: RemoteItemShare) -> None:
    db.execute(
        delete(FederationOutbox).where(
            FederationOutbox.instance_id == share.instance_id,
            FederationOutbox.resource == resource(share),
        )
    )


def _queue_revocation(db: Session, share: RemoteItemShare) -> None:
    outbox.enqueue(
        db,
        share.instance_id,
        REVOKE_PATH,
        {"to_key": share.remote_key, "item_key": share.item_key},
        resource(share),
    )


def revoke_share(db: Session, share: RemoteItemShare) -> None:
    """Tell the friend, queue it if the instance is down, and drop the grants.

    The caller commits. A queued revocation replaces any older delivery for the
    same share, and a direct success clears it so it cannot replay later.
    """
    remote = db.scalar(
        select(RemoteInstance).where(RemoteInstance.instance_id == share.instance_id)
    )
    if remote is not None and remote.secret:
        try:
            status, _ = push_revoke(db, remote, share)
        except RemoteDeliveryError as error:
            logger.warning(
                "Could not revoke item %s on %s: %s",
                share.item_key,
                share.instance_id,
                error,
            )
            _queue_revocation(db, share)
        else:
            if outbox.is_retryable(status):
                _queue_revocation(db, share)
            else:
                forget_pending(db, share)
    db.execute(
        delete(RemoteAudioGrant).where(
            RemoteAudioGrant.item_share_id == share.id
        )
    )
    db.delete(share)


def revoke_track_shares(db: Session, track: Track) -> None:
    """Drop every share whose single item is this track, before it is deleted.

    Album shares survive: their snapshot simply loses the track, and a stream of
    it is refused from now on. The caller commits.
    """
    shares = db.scalars(
        select(RemoteItemShare).where(
            RemoteItemShare.user_id == track.user_id,
            RemoteItemShare.kind == KIND_TRACK,
            RemoteItemShare.track_id == track.id,
        )
    ).all()
    for share in shares:
        revoke_share(db, share)


def purge_pair(db: Session, user_id: int, instance_id: str, remote_key: str) -> int:
    """Forget every track/album share between this account and a remote one."""
    shares = db.scalars(
        select(RemoteItemShare).where(
            RemoteItemShare.user_id == user_id,
            RemoteItemShare.instance_id == instance_id,
            RemoteItemShare.remote_key == remote_key,
        )
    ).all()
    for share in shares:
        db.execute(
            delete(RemoteAudioGrant).where(
                RemoteAudioGrant.item_share_id == share.id
            )
        )
        forget_pending(db, share)
        db.delete(share)
    received = db.scalars(
        select(SharedRemoteItem).where(
            SharedRemoteItem.user_id == user_id,
            SharedRemoteItem.instance_id == instance_id,
            SharedRemoteItem.owner_key == remote_key,
        )
    ).all()
    for row in received:
        db.delete(row)
    return len(shares) + len(received)
