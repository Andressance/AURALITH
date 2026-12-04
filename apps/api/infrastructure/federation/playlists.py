"""Playlist metadata that travels between paired instances.

Only titles, artists, albums, durations and the source's own track ids cross the
wire; no audio and no file path does. The receiving instance stores a read-only
reference, which is refreshed by the owner's instance whenever the playlist
changes.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.infrastructure.federation import identity
from apps.api.infrastructure.federation.friendship import (
    RemoteDeliveryError,
    deliver,
)
from apps.api.models import Playlist, PlaylistTrack, RemoteInstance, Track, User

RECEIVE_PATH = "/api/federation/playlists/receive"
REVOKE_PATH = "/api/federation/playlists/revoke"
FETCH_PATH = "/api/federation/playlists/fetch"

MAX_TRACKS = 5000
NAME_LIMIT = 255


def snapshot(db: Session, playlist: Playlist) -> dict:
    """The playlist's ordered metadata, without audio or storage details."""
    rows = db.execute(
        select(PlaylistTrack, Track)
        .join(Track, Track.id == PlaylistTrack.track_id)
        .where(PlaylistTrack.playlist_id == playlist.id)
        .order_by(PlaylistTrack.position, PlaylistTrack.id)
    ).all()
    tracks = [
        {
            "id": track.id,
            "position": link.position,
            "title": track.title,
            "artist": track.artist,
            "album": track.album,
            "duration": track.duration,
            "genre": track.genre,
        }
        for link, track in rows
    ][:MAX_TRACKS]
    return {
        "playlist_id": playlist.id,
        "name": playlist.name[:NAME_LIMIT],
        "tracks": tracks,
        "track_count": len(tracks),
    }


def payload(db: Session, share) -> dict:
    """Everything the receiving instance needs to store the reference."""
    playlist = db.get(Playlist, share.playlist_id)
    if playlist is None:
        raise RemoteDeliveryError("Playlist no longer exists")
    owner = db.get(User, playlist.user_id)
    if owner is None:
        raise RemoteDeliveryError("Playlist owner no longer exists")
    body = snapshot(db, playlist)
    return {
        "to_key": share.remote_key,
        "share_id": share.id,
        "playlist_id": playlist.id,
        "owner_key": identity.user_federation_key(db, owner),
        "owner_username": owner.username,
        "owner_display_name": owner.display_name or owner.username,
        "name": body["name"],
        "role": share.role,
        "tracks": body["tracks"],
    }


def push(db: Session, remote: RemoteInstance, share) -> tuple[int, dict]:
    """Send the current snapshot to the instance the playlist was shared with."""
    return deliver(db, remote, RECEIVE_PATH, payload(db, share))
