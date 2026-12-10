"""Read-only remote libraries between paired instances.

Access is opt-in per friend: the owner creates one grant for one remote account,
and nothing is visible without it. The grant is a permission, not a copy: the
friend's instance asks for the metadata when the account opens the library, and
this side answers only while the grant and the friendship still exist. No audio,
file name or storage path ever crosses the wire; streaming stays per playlist.

The snapshot leaves out tracks the owner hid, so hiding a track also removes it
from a library that was already shared.
"""

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from apps.api.infrastructure.federation import identity
from apps.api.infrastructure.federation.friendship import (
    RemoteDeliveryError,
    deliver,
)
from apps.api.models import (
    HiddenTrack,
    RemoteAudioGrant,
    RemoteInstance,
    RemoteLibraryShare,
    SharedRemoteLibrary,
    Track,
    User,
)

GRANT_PATH = "/api/federation/library/grant"
REVOKE_PATH = "/api/federation/library/revoke"
FETCH_PATH = "/api/federation/library/fetch"

MAX_TRACKS = 5000
# A library listing is far larger than any other signed answer, so this one path
# raises the read ceiling; anything beyond it is still refused.
MAX_RESPONSE_BYTES = 6 * 1024 * 1024
FETCH_TIMEOUT_SECONDS = 15


def _visible(owner_id: int):
    """Conditions for the tracks of an account that may leave the instance."""
    hidden = select(HiddenTrack.track_id).where(HiddenTrack.user_id == owner_id)
    return Track.user_id == owner_id, Track.id.not_in(hidden)


def counts(db: Session, owner: User) -> dict:
    """How much there is to browse, without loading the tracks themselves."""
    where = _visible(owner.id)
    total = db.scalar(select(func.count()).select_from(Track).where(*where)) or 0
    artists = (
        db.scalar(
            select(func.count(func.distinct(Track.artist))).where(
                *where, Track.artist.is_not(None)
            )
        )
        or 0
    )
    albums = (
        db.scalar(
            select(func.count(func.distinct(Track.album))).where(
                *where, Track.album.is_not(None)
            )
        )
        or 0
    )
    return {
        "track_count": int(total),
        "artist_count": int(artists),
        "album_count": int(albums),
    }


def snapshot(db: Session, owner: User) -> dict:
    """The owner's library metadata, ordered for browsing, capped per response."""
    rows = db.scalars(
        select(Track)
        .where(*_visible(owner.id))
        .order_by(Track.artist, Track.album, Track.title, Track.id)
        .limit(MAX_TRACKS)
    ).all()
    metadata = counts(db, owner)
    tracks = [
        {
            "id": track.id,
            "title": track.title,
            "artist": track.artist,
            "album": track.album,
            "year": track.year,
            "genre": track.genre,
            "duration": track.duration,
        }
        for track in rows
    ]
    return {
        "owner": {
            "key": identity.user_federation_key(db, owner),
            "username": owner.username,
            "display_name": owner.display_name or owner.username,
        },
        **metadata,
        "truncated": metadata["track_count"] > len(tracks),
        "tracks": tracks,
    }


def grant_payload(db: Session, share: RemoteLibraryShare) -> dict:
    """What the granted instance stores so the friend can see the library."""
    owner = db.get(User, share.user_id)
    if owner is None:
        raise RemoteDeliveryError("Library owner no longer exists")
    return {
        "to_key": share.remote_key,
        "owner_key": identity.user_federation_key(db, owner),
        "owner_username": owner.username,
        "owner_display_name": owner.display_name or owner.username,
        **counts(db, owner),
    }


def push_grant(
    db: Session, remote: RemoteInstance, share: RemoteLibraryShare
) -> tuple[int, dict]:
    return deliver(db, remote, GRANT_PATH, grant_payload(db, share))


def push_revoke(
    db: Session, remote: RemoteInstance, share: RemoteLibraryShare
) -> tuple[int, dict]:
    """Revoking needs identity, not the catalogue counts."""
    owner = db.get(User, share.user_id)
    if owner is None:
        raise RemoteDeliveryError("Library owner no longer exists")
    return deliver(
        db,
        remote,
        REVOKE_PATH,
        {
            "to_key": share.remote_key,
            "owner_key": identity.user_federation_key(db, owner),
        },
    )


def fetch(
    db: Session, remote: RemoteInstance, from_key: str, owner_key: str
) -> tuple[int, dict]:
    """Ask the source for one library, naming the account asking and its owner."""
    return deliver(
        db,
        remote,
        FETCH_PATH,
        {"from_key": from_key, "owner_key": owner_key},
        timeout=FETCH_TIMEOUT_SECONDS,
        max_bytes=MAX_RESPONSE_BYTES,
    )


def purge_pair(db: Session, user_id: int, instance_id: str, remote_key: str) -> int:
    """Forget every library permission between this account and that account.

    Both directions that live on this side are deleted: libraries this account
    shared with the remote account, and references to the remote account's
    library. The caller commits, because it is either the side ending the
    friendship or the side answering the other end's signed remove or block.
    """
    shared = db.scalars(
        select(RemoteLibraryShare).where(
            RemoteLibraryShare.user_id == user_id,
            RemoteLibraryShare.instance_id == instance_id,
            RemoteLibraryShare.remote_key == remote_key,
        )
    ).all()
    for row in shared:
        db.delete(row)
    received = db.scalars(
        select(SharedRemoteLibrary).where(
            SharedRemoteLibrary.user_id == user_id,
            SharedRemoteLibrary.instance_id == instance_id,
            SharedRemoteLibrary.owner_key == remote_key,
        )
    ).all()
    for row in received:
        db.delete(row)
    # Library playback permissions die with the friendship too, not only when
    # the share is revoked explicitly.
    grants = db.execute(
        delete(RemoteAudioGrant).where(
            RemoteAudioGrant.user_id == user_id,
            RemoteAudioGrant.instance_id == instance_id,
            RemoteAudioGrant.listener_key == remote_key,
            RemoteAudioGrant.library_owner_key.is_not(None),
        )
    ).rowcount or 0
    return len(shared) + len(received) + grants
