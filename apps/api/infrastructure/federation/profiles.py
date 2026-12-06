"""A remote friend's profile, limited to what its owner chose to show.

A profile is not a library. It carries the same public name a friendship already
exchanges, plus counts only when the owner enabled statistics; opening it always
asks the source, so a privacy change or a new hidden track takes effect without
a push. Nothing about the profile is stored on the receiver.
"""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from apps.api.infrastructure.federation import identity
from apps.api.infrastructure.federation.friendship import deliver
from apps.api.models import (
    HiddenTrack,
    Playlist,
    RemoteItemShare,
    RemotePlaylistShare,
    Track,
    User,
)

PROFILE_PATH = "/api/federation/profiles"

VISIBILITY_FRIENDS = "friends"
VISIBILITY_PRIVATE = "private"
VISIBILITIES = (VISIBILITY_FRIENDS, VISIBILITY_PRIVATE)


def visibility(user: User) -> str:
    """The account's choice, with the pre-migration default of friends-only."""
    value = str(getattr(user, "remote_profile_visibility", None) or "").strip()
    return value if value in VISIBILITIES else VISIBILITY_FRIENDS


def fetch(
    db: Session, remote, from_key: str, to_key: str
) -> tuple[int, dict]:
    return deliver(
        db,
        remote,
        PROFILE_PATH,
        {"from_key": from_key, "to_key": to_key},
    )


def _count(db: Session, statement) -> int:
    return int(db.scalar(statement) or 0)


def statistics(db: Session, user: User, instance_id: str, from_key: str) -> dict:
    """Counts only: nothing here names a track, a playlist or a listener."""
    hidden = select(HiddenTrack.track_id).where(HiddenTrack.user_id == user.id)
    tracks = _count(
        db,
        select(func.count(Track.id)).where(
            Track.user_id == user.id,
            Track.id.not_in(hidden),
        ),
    )
    playlists = _count(
        db,
        select(func.count(Playlist.id)).where(Playlist.user_id == user.id),
    )
    shared_playlists = _count(
        db,
        select(func.count(RemotePlaylistShare.id))
        .join(Playlist, Playlist.id == RemotePlaylistShare.playlist_id)
        .where(
            Playlist.user_id == user.id,
            RemotePlaylistShare.instance_id == instance_id,
            RemotePlaylistShare.remote_key == from_key,
        ),
    )
    shared_items = _count(
        db,
        select(func.count(RemoteItemShare.id)).where(
            RemoteItemShare.user_id == user.id,
            RemoteItemShare.instance_id == instance_id,
            RemoteItemShare.remote_key == from_key,
        ),
    )
    return {
        "tracks": tracks,
        "playlists": playlists,
        "shared_playlists": shared_playlists,
        "shared_items": shared_items,
    }


def payload(db: Session, user: User, instance_id: str, from_key: str) -> dict:
    result = {
        "key": identity.user_federation_key(db, user),
        "username": user.username,
        "display_name": user.display_name or user.username,
        "stats": None,
    }
    if bool(getattr(user, "remote_profile_stats", False)):
        result["stats"] = statistics(db, user, instance_id, from_key)
    return result
