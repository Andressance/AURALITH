"""Playlist metadata that travels between paired instances.

Only titles, artists, albums, durations and the source's own track ids cross the
wire; no audio and no file path does. The receiving instance stores a read-only
reference, which is refreshed by the owner's instance whenever the playlist
changes.
"""

from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from apps.api.infrastructure.federation import identity
from apps.api.infrastructure.federation import jams as jam_wire
from apps.api.infrastructure.federation.friendship import (
    RemoteDeliveryError,
    deliver,
)
from apps.api.infrastructure.offline_copies import purge_peer
from apps.api.models import (
    Playlist,
    PlaylistTrack,
    RemoteAudioGrant,
    RemoteInstance,
    RemotePlaylistShare,
    SharedRemotePlaylist,
    Track,
    User,
)

RECEIVE_PATH = "/api/federation/playlists/receive"
REVOKE_PATH = "/api/federation/playlists/revoke"
FETCH_PATH = "/api/federation/playlists/fetch"
PUBLIC_PATH = "/api/federation/playlists/public"
PUBLIC_FETCH_PATH = "/api/federation/playlists/public/fetch"
PUBLIC_SEARCH_PATH = "/api/federation/playlists/public/search"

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
            "isrc": track.isrc,
        }
        for link, track in rows
    ][:MAX_TRACKS]
    return {
        "playlist_id": playlist.id,
        "name": playlist.name[:NAME_LIMIT],
        "visibility": playlist.visibility or "private",
        "allow_downloads": bool(playlist.allow_downloads),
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
        "playlist_id": playlist.id,
        "owner_key": identity.user_federation_key(db, owner),
        "owner_username": owner.username,
        "owner_display_name": owner.display_name or owner.username,
        "name": body["name"],
        "visibility": body["visibility"],
        "allow_downloads": bool(share.allow_downloads),
        "role": share.role,
        "tracks": body["tracks"],
    }


def public_catalog(db: Session, limit: int, offset: int) -> dict:
    """Return bounded metadata for public playlists only."""
    total = db.scalar(
        select(func.count(Playlist.id)).where(Playlist.visibility == "public")
    ) or 0
    rows = db.execute(
        select(Playlist, User, func.count(PlaylistTrack.id))
        .join(User, User.id == Playlist.user_id)
        .outerjoin(PlaylistTrack, PlaylistTrack.playlist_id == Playlist.id)
        .where(Playlist.visibility == "public")
        .group_by(Playlist.id, User.id)
        .order_by(Playlist.id)
        .offset(offset)
        .limit(limit)
    ).all()
    return {
        "total": total,
        "playlists": [
            {
                "playlist_id": playlist.id,
                "name": playlist.name[:NAME_LIMIT],
                "visibility": "public",
                "track_count": track_count,
                "owner": {
                    "username": owner.username,
                    "display_name": owner.display_name or owner.username,
                },
            }
            for playlist, owner, track_count in rows
        ],
    }


def public_payload(db: Session, playlist: Playlist) -> dict:
    """Return full metadata only while the owner has made the playlist public."""
    owner = db.get(User, playlist.user_id)
    if owner is None:
        raise RemoteDeliveryError("Playlist owner no longer exists")
    body = snapshot(db, playlist)
    return {
        "playlist_id": playlist.id,
        "owner_key": identity.user_federation_key(db, owner),
        "owner_username": owner.username,
        "owner_display_name": owner.display_name or owner.username,
        "name": body["name"],
        "visibility": "public",
        "allow_downloads": body["allow_downloads"],
        "role": "viewer",
        "tracks": body["tracks"],
    }


def public_search(db: Session, query: str, limit: int = 50) -> dict:
    """Search only tracks explicitly included in public playlists."""
    normalized = query.strip()[:200]
    if len(normalized) < 2:
        return {"matches": []}
    escaped = normalized.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    pattern = f"%{escaped}%"
    rows = db.execute(
        select(Playlist, Track)
        .join(PlaylistTrack, PlaylistTrack.playlist_id == Playlist.id)
        .join(Track, Track.id == PlaylistTrack.track_id)
        .where(
            Playlist.visibility == "public",
            or_(
                Track.title.ilike(pattern, escape="\\"),
                Track.artist.ilike(pattern, escape="\\"),
                Track.album.ilike(pattern, escape="\\"),
                Track.genre.ilike(pattern, escape="\\"),
            ),
        )
        .order_by(Track.title, Track.artist, Playlist.id, PlaylistTrack.position)
        .limit(min(50, max(1, limit)))
    ).all()
    return {
        "matches": [
            {
                "playlist_id": playlist.id,
                "playlist_name": playlist.name[:NAME_LIMIT],
                "track": {
                    "id": track.id,
                    "title": track.title,
                    "artist": track.artist,
                    "album": track.album,
                    "duration": track.duration,
                    "genre": track.genre,
                    "isrc": track.isrc,
                },
            }
            for playlist, track in rows
        ]
    }


def push(db: Session, remote: RemoteInstance, share) -> tuple[int, dict]:
    """Send the current snapshot to the instance the playlist was shared with."""
    return deliver(db, remote, RECEIVE_PATH, payload(db, share))


def purge_pair(db: Session, user_id: int, instance_id: str, remote_key: str) -> int:
    """Forget every remote playlist between this account and that remote account.

    Deletes both directions that live on this side: playlists of this account
    shared with the remote account, and references to the remote account's
    playlists. The caller commits, because it is either the side that ended the
    friendship or the side answering the other end's signed remove or block, so
    each instance cleans its own half.
    """
    copies = purge_peer(
        db,
        user_id=user_id,
        instance_id=instance_id,
        owner_key=remote_key,
    )
    shares = db.scalars(
        select(RemotePlaylistShare)
        .join(Playlist, Playlist.id == RemotePlaylistShare.playlist_id)
        .where(
            Playlist.user_id == user_id,
            RemotePlaylistShare.instance_id == instance_id,
            RemotePlaylistShare.remote_key == remote_key,
        )
    ).all()
    for share in shares:
        db.delete(share)
    received = db.scalars(
        select(SharedRemotePlaylist).where(
            SharedRemotePlaylist.user_id == user_id,
            SharedRemotePlaylist.instance_id == instance_id,
            SharedRemotePlaylist.owner_key == remote_key,
        )
    ).all()
    jam_wire.purge_friend_references(db, user_id, instance_id, remote_key)
    jam_wire.purge_friend_participants(db, user_id, instance_id, remote_key)
    for row in received:
        jam_wire.purge_playlist_reference(db, row.id)
        db.delete(row)
    grants = db.execute(
        delete(RemoteAudioGrant).where(
            RemoteAudioGrant.user_id == user_id,
            RemoteAudioGrant.instance_id == instance_id,
            RemoteAudioGrant.listener_key == remote_key,
            RemoteAudioGrant.playlist_id.is_not(None),
        )
    ).rowcount or 0
    return copies + len(shares) + len(received) + grants
