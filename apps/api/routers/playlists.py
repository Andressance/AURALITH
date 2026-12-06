"""Playlist CRUD, CSV import, covers and read-only remote sharing."""

import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from apps.api import friendships
from apps.api.core.playlist_import import (
    MAX_CSV_BYTES,
    match_playlist_rows,
    parse_playlist_csv,
)
from apps.api.deps import current_user, db_session, is_track_hidden, media_user
from apps.api.infrastructure.federation import jams as jam_wire
from apps.api.infrastructure.federation import outbox
from apps.api.infrastructure.federation import playlists as playlist_wire
from apps.api.infrastructure.federation.friendship import (
    RemoteDeliveryError,
    deliver,
)
from apps.api.routers.friends import lookup_remote, paired_instance, split_remote_handle
from apps.api.media import (
    delete_replaced_image,
    image_response,
    upload_profile_image,
    versioned_image_url,
)
from apps.api.models import (
    HiddenTrack,
    Playlist,
    PlaylistShare,
    PlaylistTrack,
    RemoteAudioGrant,
    RemoteFriendship,
    RemoteInstance,
    RemotePlaylistShare,
    Track,
    User,
    normalize_utc,
)
from apps.api.serializers import track_to_dict

logger = logging.getLogger(__name__)

router = APIRouter()


def playlist_summary(playlist: Playlist, user: User, owner: str, role: str, saved: bool) -> dict:
    return {
        "id": playlist.id,
        "name": playlist.name,
        "cover_url": versioned_image_url(
            f"/api/playlists/{playlist.id}/cover",
            Path(playlist.cover_path).stem if getattr(playlist, "cover_path", None) else None,
            user,
        ),
        "owner": owner,
        "role": role,
        "shared": role != "owner",
        "saved": saved,
        "visibility": playlist.visibility or "private",
        "allow_downloads": bool(playlist.allow_downloads),
    }


def playable_playlist(db: Session, user: User, playlist_id: int):
    """Return (playlist, role, share) when the user may read it, else None.

    ``role`` is ``owner``, ``editor`` (can add and remove tracks) or ``viewer``.
    """
    playlist = db.scalar(select(Playlist).where(Playlist.id == playlist_id))
    if not playlist:
        return None
    if playlist.user_id == user.id:
        return playlist, "owner", None
    share = db.scalar(
        select(PlaylistShare).where(
            PlaylistShare.playlist_id == playlist_id,
            PlaylistShare.user_id == user.id,
        )
    )
    if not share:
        return None
    return playlist, ("editor" if share.can_edit else "viewer"), share


def editable_playlist(db: Session, user: User, playlist_id: int) -> Playlist:
    access = playable_playlist(db, user, playlist_id)
    if not access or access[1] == "viewer":
        raise HTTPException(status_code=404, detail="Playlist not found")
    return access[0]


def owned_playlist(db: Session, user: User, playlist_id: int) -> Playlist:
    playlist = db.scalar(
        select(Playlist).where(Playlist.id == playlist_id, Playlist.user_id == user.id)
    )
    if not playlist:
        raise HTTPException(status_code=404, detail="Playlist not found")
    return playlist


@router.get("/api/playlists")
def list_playlists(db: Annotated[Session, Depends(db_session)], user: Annotated[User, Depends(current_user)]):
    own = db.scalars(select(Playlist).where(Playlist.user_id == user.id).order_by(Playlist.id))
    owner_name = user.display_name or user.username
    items = [playlist_summary(p, user, owner_name, "owner", True) for p in own]
    shared = db.execute(
        select(Playlist, User, PlaylistShare)
        .join(PlaylistShare, PlaylistShare.playlist_id == Playlist.id)
        .join(User, User.id == Playlist.user_id)
        .where(PlaylistShare.user_id == user.id)
        .order_by(Playlist.id)
    ).all()
    items.extend(
        playlist_summary(
            playlist,
            user,
            account.display_name or account.username,
            "editor" if share.can_edit else "viewer",
            bool(share.saved),
        )
        for playlist, account, share in shared
    )
    return items

@router.post("/api/playlists/import/csv")
async def import_playlist_csv(
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
    file: UploadFile = File(...),
    name: str = Form(""),
):
    content = await file.read(MAX_CSV_BYTES + 1)
    await file.close()
    if len(content) > MAX_CSV_BYTES:
        raise HTTPException(status_code=413, detail="CSV file exceeds the 2 MB limit")
    try:
        rows = parse_playlist_csv(content)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    if not rows:
        raise HTTPException(status_code=400, detail="CSV contains no tracks")

    hidden_ids = select(HiddenTrack.track_id).where(HiddenTrack.user_id == user.id)
    tracks = db.scalars(select(Track).where(Track.id.not_in(hidden_ids))).all()
    results = match_playlist_rows(rows, tracks)

    clean_name = re.sub(r"[\x00-\x1f\x7f]", "", name).strip()[:200]
    if not clean_name:
        clean_name = Path(file.filename or "").stem.strip()[:200] or "Imported playlist"
    playlist = Playlist(user_id=user.id, name=clean_name)
    db.add(playlist)
    db.flush()
    exact_track_ids = list(dict.fromkeys(
        result["track_id"]
        for result in results
        if result["status"] == "EXACT" and result["track_id"] is not None
    ))
    for position, track_id in enumerate(exact_track_ids):
        db.add(PlaylistTrack(
            playlist_id=playlist.id,
            track_id=track_id,
            position=position,
        ))
    db.commit()
    db.refresh(playlist)

    counts = {}
    for result in results:
        counts[result["status"]] = counts.get(result["status"], 0) + 1
    return {
        "playlist_id": playlist.id,
        "playlist_name": playlist.name,
        "added": len(exact_track_ids),
        "counts": counts,
        "results": results,
    }

@router.post("/api/playlists")
def create_playlist(payload: dict, db: Annotated[Session, Depends(db_session)], user: Annotated[User, Depends(current_user)]):
    name = re.sub(r"[\x00-\x1f\x7f]", "", str(payload.get("name", ""))).strip()[:200]
    if not name:
        raise HTTPException(status_code=400, detail="Name is required")
    visibility = str(payload.get("visibility", "private")).strip().lower()
    if visibility not in {"private", "public"}:
        raise HTTPException(status_code=422, detail="Visibility must be 'private' or 'public'")
    tracks = []
    track_ids = payload.get("track_ids")
    if isinstance(track_ids, list):
        normalized_ids = list(dict.fromkeys(
            track_id for track_id in track_ids
            if isinstance(track_id, int) and not isinstance(track_id, bool)
        ))
        if normalized_ids:
            tracks = db.scalars(
                select(Track).where(Track.id.in_(normalized_ids))
            ).all()
            if len(tracks) != len(normalized_ids) or any(
                is_track_hidden(db, user, track.id) for track in tracks
            ):
                raise HTTPException(status_code=404, detail="One or more tracks are unavailable")
    playlist = Playlist(user_id=user.id, name=name, visibility=visibility)
    db.add(playlist)
    db.flush()
    for position, track in enumerate(tracks):
        db.add(PlaylistTrack(
            playlist_id=playlist.id,
            track_id=track.id,
            position=position,
        ))
    db.commit()
    db.refresh(playlist)
    return {
        "id": playlist.id,
        "name": playlist.name,
        "cover_url": None,
        "visibility": playlist.visibility,
        "allow_downloads": bool(playlist.allow_downloads),
    }


class PlaylistVisibilityPayload(BaseModel):
    visibility: Literal["private", "public"] | None = None
    allow_downloads: bool | None = None


@router.patch("/api/playlists/{playlist_id}/visibility")
def update_playlist_visibility(
    playlist_id: int,
    payload: PlaylistVisibilityPayload,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    if payload.visibility is None and payload.allow_downloads is None:
        raise HTTPException(
            status_code=422,
            detail="Set visibility or allow_downloads",
        )
    playlist = owned_playlist(db, user, playlist_id)
    if payload.visibility is not None:
        playlist.visibility = payload.visibility
    if payload.allow_downloads is not None:
        playlist.allow_downloads = payload.allow_downloads
    db.commit()
    _refresh_remote_shares(db, playlist.id)
    return {
        "visibility": playlist.visibility,
        "allow_downloads": bool(playlist.allow_downloads),
    }


@router.get("/api/playlists/{playlist_id}")
def get_playlist(
    playlist_id: int,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    access = playable_playlist(db, user, playlist_id)
    if not access:
        raise HTTPException(status_code=404, detail="Playlist not found")
    playlist, role, share = access
    owner = user if role == "owner" else db.scalar(select(User).where(User.id == playlist.user_id))
    owner_name = (owner.display_name or owner.username) if owner else "Auralith"
    saved = True if share is None else bool(share.saved)
    entries = db.scalars(
        select(PlaylistTrack)
        .where(PlaylistTrack.playlist_id == playlist_id)
        .order_by(PlaylistTrack.position)
    )
    track_ids = [entry.track_id for entry in entries]
    cover_url = versioned_image_url(
        f"/api/playlists/{playlist.id}/cover",
        Path(playlist.cover_path).stem if getattr(playlist, "cover_path", None) else None,
        user,
    )
    if not track_ids:
        return {
            "id": playlist.id,
            "name": playlist.name,
            "cover_url": cover_url,
            "owner": owner_name,
            "role": role,
            "shared": role != "owner",
            "saved": saved,
            "visibility": playlist.visibility or "private",
            "allow_downloads": bool(playlist.allow_downloads),
            "tracks": [],
        }
    hidden_ids = select(HiddenTrack.track_id).where(HiddenTrack.user_id == user.id)
    tracks = db.scalars(
        select(Track).where(
            Track.id.in_(track_ids),
            Track.id.not_in(hidden_ids),
        )
    )
    tracks_by_id = {track.id: track for track in tracks}
    return {
        "id": playlist.id,
        "name": playlist.name,
        "cover_url": cover_url,
        "owner": owner_name,
        "role": role,
        "shared": role != "owner",
        "saved": saved,
        "visibility": playlist.visibility or "private",
        "allow_downloads": bool(playlist.allow_downloads),
        "tracks": [track_to_dict(tracks_by_id[track_id], user) for track_id in track_ids if track_id in tracks_by_id],
    }

@router.post("/api/playlists/{playlist_id}/cover")
async def update_playlist_cover(
    playlist_id: int,
    file: UploadFile,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    playlist = owned_playlist(db, user, playlist_id)
    previous_path = playlist.cover_path
    path, content_type = await upload_profile_image(file, f"playlist-covers/{playlist.id}")
    playlist.cover_path = path
    db.commit()
    delete_replaced_image(previous_path, path)
    return {
        "cover_url": versioned_image_url(
            f"/api/playlists/{playlist.id}/cover",
            Path(path).stem,
            user,
        ),
        "content_type": content_type,
    }

@router.get("/api/playlists/{playlist_id}/cover")
async def playlist_cover(
    playlist_id: int,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(media_user)],
):
    access = playable_playlist(db, user, playlist_id)
    if not access:
        raise HTTPException(status_code=404, detail="Playlist not found")
    playlist = access[0]

    def save_path(path: str) -> None:
        playlist.cover_path = path
        db.commit()

    response = await image_response(
        getattr(playlist, "cover_path", None),
        "Playlist cover not found",
        save_path,
    )
    # Streamed image bodies must not hold a pooled database connection.
    db.close()
    return response

@router.delete("/api/playlists/{playlist_id}")
def delete_playlist(
    playlist_id: int,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    playlist = owned_playlist(db, user, playlist_id)
    jam_wire.purge_playlist_participants(
        db, host_user_id=user.id, playlist_id=playlist_id
    )
    for share in db.scalars(
        select(RemotePlaylistShare).where(
            RemotePlaylistShare.playlist_id == playlist_id
        )
    ).all():
        remote = db.scalar(
            select(RemoteInstance).where(
                RemoteInstance.instance_id == share.instance_id
            )
        )
        if remote is not None and remote.secret:
            _revoke_remote_playlist(db, remote, playlist_id, share)
        db.delete(share)
    db.execute(
        delete(RemoteAudioGrant).where(RemoteAudioGrant.playlist_id == playlist_id)
    )
    db.query(PlaylistTrack).filter(PlaylistTrack.playlist_id == playlist_id).delete()
    db.query(PlaylistShare).filter(PlaylistShare.playlist_id == playlist_id).delete()
    db.delete(playlist)
    db.commit()
    return {"ok": True}

@router.post("/api/playlists/{playlist_id}/tracks/{track_id}")
def add_playlist_track(
    playlist_id: int,
    track_id: int,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    editable_playlist(db, user, playlist_id)
    track = db.scalar(select(Track).where(Track.id == track_id))
    if not track or is_track_hidden(db, user, track_id):
        raise HTTPException(status_code=404, detail="Playlist or track not found")
    position = db.query(PlaylistTrack).filter(PlaylistTrack.playlist_id == playlist_id).count()
    db.add(PlaylistTrack(playlist_id=playlist_id, track_id=track_id, position=position))
    db.commit()
    _refresh_remote_shares(db, playlist_id)
    return {"ok": True}

@router.post("/api/playlists/{playlist_id}/tracks")
def add_playlist_tracks(
    playlist_id: int,
    payload: dict,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    editable_playlist(db, user, playlist_id)
    track_ids = payload.get("track_ids")
    if not isinstance(track_ids, list):
        raise HTTPException(status_code=400, detail="track_ids must be a list")
    normalized_ids = list(dict.fromkeys(
        track_id for track_id in track_ids
        if isinstance(track_id, int) and not isinstance(track_id, bool)
    ))
    if not normalized_ids:
        return {"added": 0}
    tracks = db.scalars(
        select(Track).where(Track.id.in_(normalized_ids))
    ).all()
    if len(tracks) != len(normalized_ids) or any(
        is_track_hidden(db, user, track.id) for track in tracks
    ):
        raise HTTPException(status_code=404, detail="One or more tracks are unavailable")
    existing = set(db.scalars(
        select(PlaylistTrack.track_id).where(
            PlaylistTrack.playlist_id == playlist_id,
            PlaylistTrack.track_id.in_(normalized_ids),
        )
    ))
    position = db.query(PlaylistTrack).filter(
        PlaylistTrack.playlist_id == playlist_id
    ).count()
    added = 0
    for track in tracks:
        if track.id not in existing:
            db.add(PlaylistTrack(
                playlist_id=playlist_id,
                track_id=track.id,
                position=position,
            ))
            position += 1
            added += 1
    db.commit()
    _refresh_remote_shares(db, playlist_id)
    return {"added": added}

@router.delete("/api/playlists/{playlist_id}/tracks/{track_id}")
def remove_playlist_track(
    playlist_id: int,
    track_id: int,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    editable_playlist(db, user, playlist_id)
    entry = db.scalar(
        select(PlaylistTrack).where(
            PlaylistTrack.playlist_id == playlist_id,
            PlaylistTrack.track_id == track_id,
        )
    )
    if entry:
        db.delete(entry)
        db.commit()
        _refresh_remote_shares(db, playlist_id)
    return {"ok": True}


@router.get("/api/playlists/{playlist_id}/shares")
def list_playlist_shares(
    playlist_id: int,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    owned_playlist(db, user, playlist_id)
    rows = db.execute(
        select(PlaylistShare, User)
        .join(User, User.id == PlaylistShare.user_id)
        .where(PlaylistShare.playlist_id == playlist_id)
        .order_by(PlaylistShare.id)
    ).all()
    return [
        {
            "user_id": share.user_id,
            "username": account.username,
            "display_name": account.display_name,
            "role": "editor" if share.can_edit else "viewer",
            "saved": bool(share.saved),
        }
        for share, account in rows
    ]


@router.get("/api/playlists/{playlist_id}/friends")
def list_playlist_friends(
    playlist_id: int,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    """Accepted friends and whether they already have access to this playlist."""
    owned_playlist(db, user, playlist_id)
    items = []
    for row in friendships.rows_for(db, user.id):
        if row.status != "accepted":
            continue
        account = db.get(User, friendships.other_id(row, user.id))
        if account is None:
            continue
        share = db.scalar(
            select(PlaylistShare).where(
                PlaylistShare.playlist_id == playlist_id,
                PlaylistShare.user_id == account.id,
            )
        )
        items.append(
            {
                "user_id": account.id,
                "username": account.username,
                "display_name": account.display_name,
                "role": ("editor" if share.can_edit else "viewer") if share else None,
            }
        )
    return items


@router.post("/api/playlists/{playlist_id}/shares/friends/{account_id}")
def share_playlist_with_friend(
    playlist_id: int,
    account_id: int,
    payload: dict,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    """Give an accepted friend access, reusing the normal playlist share.

    The friend guard lives here rather than in the generic share endpoint: an
    owner can still share by username with anyone on the instance, but the
    friends panel can never widen access to a non-friend by mistake.
    """
    owned_playlist(db, user, playlist_id)
    account = db.get(User, account_id)
    if account is None:
        raise HTTPException(status_code=404, detail="User not found")
    if account.id == user.id:
        raise HTTPException(status_code=400, detail="You already own this playlist")
    if not friendships.are_friends(db, user.id, account.id):
        raise HTTPException(status_code=403, detail="Only friends can be added here")
    can_edit = parse_share_role(payload)
    existing = db.scalar(
        select(PlaylistShare).where(
            PlaylistShare.playlist_id == playlist_id,
            PlaylistShare.user_id == account.id,
        )
    )
    if existing:
        existing.can_edit = can_edit
    else:
        db.add(
            PlaylistShare(
                playlist_id=playlist_id,
                user_id=account.id,
                can_edit=can_edit,
                saved=True,
            )
        )
    db.commit()
    return {
        "user_id": account.id,
        "username": account.username,
        "display_name": account.display_name,
        "role": "editor" if can_edit else "viewer",
        "saved": True,
    }


def parse_share_role(payload: dict) -> bool:
    role = str(payload.get("role", "viewer")).strip().lower()
    if role not in {"viewer", "editor"}:
        raise HTTPException(status_code=400, detail="Role must be 'viewer' or 'editor'")
    return role == "editor"


@router.post("/api/playlists/{playlist_id}/shares")
def share_playlist(
    playlist_id: int,
    payload: dict,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    owned_playlist(db, user, playlist_id)
    username = re.sub(r"[\x00-\x1f\x7f]", "", str(payload.get("username", ""))).strip()[:63]
    if not username:
        raise HTTPException(status_code=400, detail="Username is required")
    account = db.scalar(
        select(User).where(func.lower(User.username) == username.lower())
    )
    if not account:
        raise HTTPException(status_code=404, detail="User not found")
    if account.id == user.id:
        raise HTTPException(status_code=400, detail="You already own this playlist")
    # A block has to hold in both directions, including sharing by username.
    if friendships.is_blocked(db, user.id, account.id):
        raise HTTPException(status_code=403, detail="Friendship unavailable")
    existing = db.scalar(
        select(PlaylistShare).where(
            PlaylistShare.playlist_id == playlist_id,
            PlaylistShare.user_id == account.id,
        )
    )
    can_edit = parse_share_role(payload)
    if existing:
        existing.can_edit = can_edit
    else:
        db.add(
            PlaylistShare(
                playlist_id=playlist_id,
                user_id=account.id,
                can_edit=can_edit,
                saved=True,
            )
        )
    db.commit()
    return {
        "user_id": account.id,
        "username": account.username,
        "display_name": account.display_name,
        "role": "editor" if can_edit else "viewer",
        "saved": True,
    }


@router.patch("/api/playlists/{playlist_id}/shares/{account_id}")
def update_playlist_share(
    playlist_id: int,
    account_id: int,
    payload: dict,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    owned_playlist(db, user, playlist_id)
    share = db.scalar(
        select(PlaylistShare).where(
            PlaylistShare.playlist_id == playlist_id,
            PlaylistShare.user_id == account_id,
        )
    )
    if not share:
        raise HTTPException(status_code=404, detail="Share not found")
    share.can_edit = parse_share_role(payload)
    db.commit()
    return {"user_id": account_id, "role": "editor" if share.can_edit else "viewer"}


@router.post("/api/playlists/{playlist_id}/library")
def save_playlist_to_library(
    playlist_id: int,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    access = playable_playlist(db, user, playlist_id)
    if not access or access[1] == "owner":
        raise HTTPException(status_code=404, detail="Playlist not found")
    access[2].saved = True
    db.commit()
    return {"saved": True}


@router.delete("/api/playlists/{playlist_id}/library")
def remove_playlist_from_library(
    playlist_id: int,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    access = playable_playlist(db, user, playlist_id)
    if not access or access[1] == "owner":
        raise HTTPException(status_code=404, detail="Playlist not found")
    access[2].saved = False
    db.commit()
    return {"saved": False}


@router.delete("/api/playlists/{playlist_id}/shares/{account_id}")
def revoke_playlist_share(
    playlist_id: int,
    account_id: int,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    owned_playlist(db, user, playlist_id)
    db.query(PlaylistShare).filter(
        PlaylistShare.playlist_id == playlist_id,
        PlaylistShare.user_id == account_id,
    ).delete()
    db.commit()
    return {"ok": True}


class RemotePlaylistSharePayload(BaseModel):
    # ``usuario@instancia`` of an accepted remote friend.
    handle: str = Field(min_length=3, max_length=255)
    # ``None`` keeps the current choice when an existing share is re-sent.
    allow_audio: bool | None = None
    allow_downloads: bool | None = None


class RemotePlaylistAudioPayload(BaseModel):
    allow_audio: bool | None = None
    allow_downloads: bool | None = None


def _remote_friend_choices(db: Session, user: User) -> list[dict]:
    rows = db.scalars(
        select(RemoteFriendship)
        .where(
            RemoteFriendship.user_id == user.id,
            RemoteFriendship.status == "accepted",
        )
        .order_by(RemoteFriendship.remote_username)
    ).all()
    choices = []
    for row in rows:
        remote = db.scalar(
            select(RemoteInstance).where(
                RemoteInstance.instance_id == row.instance_id
            )
        )
        choices.append(
            {
                "key": row.remote_key,
                "username": row.remote_username,
                "display_name": row.remote_display_name or row.remote_username,
                "instance_id": row.instance_id,
                "instance_name": (
                    remote.name if remote and remote.name else row.instance_id
                ),
                "instance_url": remote.base_url if remote else None,
            }
        )
    return choices


def _remote_share_entries(db: Session, playlist_id: int) -> list[dict]:
    rows = db.scalars(
        select(RemotePlaylistShare)
        .where(RemotePlaylistShare.playlist_id == playlist_id)
        .order_by(RemotePlaylistShare.id)
    ).all()
    entries = []
    for row in rows:
        remote = db.scalar(
            select(RemoteInstance).where(
                RemoteInstance.instance_id == row.instance_id
            )
        )
        entries.append(
            {
                "share_id": row.id,
                "user": {
                    "key": row.remote_key,
                    "username": row.remote_username,
                    "display_name": row.remote_display_name or row.remote_username,
                    "instance_id": row.instance_id,
                    "instance_name": (
                        remote.name if remote and remote.name else row.instance_id
                    ),
                    "instance_url": remote.base_url if remote else None,
                },
                "role": row.role,
                "allow_audio": bool(row.allow_audio),
                "allow_downloads": bool(row.allow_downloads),
                "updated_at": (
                    normalize_utc(row.updated_at).isoformat()
                    if row.updated_at
                    else None
                ),
            }
        )
    return entries


def _playlist_resource(playlist_id: int, remote_key: str) -> str:
    """One recipient's view of a playlist: two friends never share a queue slot."""
    return f"playlist:{playlist_id}:{remote_key}"


def _queue_playlist_delivery(db: Session, remote, playlist_id: int, share) -> None:
    """Keep a failed snapshot for a later retry instead of losing the change."""
    try:
        body = playlist_wire.payload(db, share)
    except RemoteDeliveryError:
        return
    outbox.enqueue(
        db,
        remote.instance_id,
        playlist_wire.RECEIVE_PATH,
        body,
        _playlist_resource(playlist_id, share.remote_key),
    )


def _queue_playlist_revocation(db: Session, remote, playlist_id: int, share) -> None:
    """A revocation that could not be delivered must still reach the peer."""
    outbox.enqueue(
        db,
        remote.instance_id,
        playlist_wire.REVOKE_PATH,
        {"to_key": share.remote_key, "playlist_id": playlist_id},
        _playlist_resource(playlist_id, share.remote_key),
    )


def _revoke_remote_playlist(db: Session, remote, playlist_id: int, share) -> None:
    """Revoke now, or queue it when the peer cannot take the request yet."""
    started_at = datetime.now(timezone.utc).replace(tzinfo=None)
    try:
        status, _ = deliver(
            db,
            remote,
            playlist_wire.REVOKE_PATH,
            {"to_key": share.remote_key, "playlist_id": playlist_id},
        )
    except RemoteDeliveryError as error:
        logger.warning(
            "Could not revoke remote playlist %s on %s: %s",
            playlist_id,
            share.instance_id,
            error,
        )
        _queue_playlist_revocation(db, remote, playlist_id, share)
        return
    if outbox.is_retryable(status):
        _queue_playlist_revocation(db, remote, playlist_id, share)
    else:
        outbox.settle(
            db,
            share.instance_id,
            _playlist_resource(playlist_id, share.remote_key),
            started_at,
        )


def _refresh_remote_shares(db: Session, playlist_id: int) -> None:
    """Push the new snapshot to every instance this playlist is shared with."""
    shares = db.scalars(
        select(RemotePlaylistShare).where(
            RemotePlaylistShare.playlist_id == playlist_id
        )
    ).all()
    if not shares:
        return
    for share in shares:
        remote = db.scalar(
            select(RemoteInstance).where(
                RemoteInstance.instance_id == share.instance_id
            )
        )
        if remote is None or not remote.secret:
            continue
        started_at = datetime.now(timezone.utc).replace(tzinfo=None)
        try:
            status, _ = playlist_wire.push(db, remote, share)
        except RemoteDeliveryError as error:
            logger.warning(
                "Could not refresh remote playlist %s on %s: %s",
                playlist_id,
                share.instance_id,
                error,
            )
            _queue_playlist_delivery(db, remote, playlist_id, share)
            continue
        if outbox.is_retryable(status):
            _queue_playlist_delivery(db, remote, playlist_id, share)
            continue
        # The peer has the current snapshot now; a queued older copy must not
        # replay over it on the next retry tick.
        outbox.settle(
            db,
            share.instance_id,
            _playlist_resource(playlist_id, share.remote_key),
            started_at,
        )
        if status == 200:
            share.updated_at = started_at
    db.commit()


@router.get("/api/playlists/{playlist_id}/remote-shares")
def list_remote_playlist_shares(
    playlist_id: int,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    owned_playlist(db, user, playlist_id)
    return {
        "shares": _remote_share_entries(db, playlist_id),
        "remote_friends": _remote_friend_choices(db, user),
    }


@router.post("/api/playlists/{playlist_id}/remote-shares")
def share_playlist_with_remote_friend(
    playlist_id: int,
    payload: RemotePlaylistSharePayload,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    """Share a playlist read-only with a friend on another instance."""
    playlist = owned_playlist(db, user, playlist_id)
    username, host = split_remote_handle(payload.handle)
    if not username or not host:
        raise HTTPException(status_code=422, detail="Use usuario@instancia")
    remote = paired_instance(db, host)
    found = lookup_remote(db, remote, username)
    friend = db.scalar(
        select(RemoteFriendship).where(
            RemoteFriendship.user_id == user.id,
            RemoteFriendship.instance_id == remote.instance_id,
            RemoteFriendship.remote_key == found["key"],
            RemoteFriendship.status == "accepted",
        )
    )
    if friend is None:
        raise HTTPException(
            status_code=403, detail="Only remote friends can receive a playlist"
        )
    share = db.scalar(
        select(RemotePlaylistShare).where(
            RemotePlaylistShare.playlist_id == playlist.id,
            RemotePlaylistShare.instance_id == remote.instance_id,
            RemotePlaylistShare.remote_key == found["key"],
        )
    )
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    created = share is None
    if share is None:
        share = RemotePlaylistShare(
            playlist_id=playlist.id,
            instance_id=remote.instance_id,
            remote_key=found["key"],
            remote_username=found["username"],
            remote_display_name=found["display_name"],
            role="viewer",
            # Audio is allowed by default: sharing a playlist is already the
            # explicit, per-resource permission. The owner can turn it off.
            allow_audio=True if payload.allow_audio is None else payload.allow_audio,
            allow_downloads=bool(payload.allow_downloads),
            updated_at=now,
        )
        db.add(share)
    else:
        share.remote_username = found["username"]
        share.remote_display_name = found["display_name"]
        if payload.allow_audio is not None:
            share.allow_audio = payload.allow_audio
        if payload.allow_downloads is not None:
            share.allow_downloads = payload.allow_downloads
        share.updated_at = now
    if not share.allow_audio:
        jam_wire.purge_playlist_participants(
            db,
            host_user_id=user.id,
            playlist_id=playlist.id,
            instance_id=share.instance_id,
            remote_key=share.remote_key,
        )
    db.commit()
    db.refresh(share)

    started_at = datetime.now(timezone.utc).replace(tzinfo=None)
    try:
        status, _ = playlist_wire.push(db, remote, share)
    except RemoteDeliveryError as error:
        if created:
            db.delete(share)
            db.commit()
        raise HTTPException(
            status_code=502, detail=f"Could not reach that instance: {error}"
        ) from error
    if status != 200:
        if created:
            db.delete(share)
            db.commit()
        raise HTTPException(status_code=502, detail="That instance refused the playlist")
    # A fresh grant replaces any revocation or snapshot still waiting for this
    # resource, which would otherwise undo the share once the peer is reached.
    outbox.settle(
        db,
        remote.instance_id,
        _playlist_resource(playlist.id, share.remote_key),
        started_at,
    )
    logger.info(
        "Playlist %s shared with %s on %s",
        playlist.id,
        found["username"],
        remote.instance_id,
    )
    return {
        "shares": _remote_share_entries(db, playlist.id),
        "remote_friends": _remote_friend_choices(db, user),
        "result": "shared",
    }


@router.delete("/api/playlists/{playlist_id}/remote-shares/{share_id}")
def revoke_remote_playlist_share(
    playlist_id: int,
    share_id: int,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    """Stop sharing with that account; the remote reference disappears."""
    playlist = owned_playlist(db, user, playlist_id)
    share = db.get(RemotePlaylistShare, share_id)
    if share is None or share.playlist_id != playlist.id:
        raise HTTPException(status_code=404, detail="Remote share not found")
    remote = db.scalar(
        select(RemoteInstance).where(
            RemoteInstance.instance_id == share.instance_id
        )
    )
    if remote is not None and remote.secret:
        _revoke_remote_playlist(db, remote, playlist.id, share)
    jam_wire.purge_playlist_participants(
        db,
        host_user_id=user.id,
        playlist_id=playlist.id,
        instance_id=share.instance_id,
        remote_key=share.remote_key,
    )
    # A grant is only a permission: dropping it here makes an already-issued
    # token stop working now, without waiting for its expiry.
    db.execute(
        delete(RemoteAudioGrant).where(
            RemoteAudioGrant.playlist_id == playlist.id,
            RemoteAudioGrant.instance_id == share.instance_id,
            RemoteAudioGrant.listener_key == share.remote_key,
        )
    )
    db.delete(share)
    db.commit()
    return {"shares": _remote_share_entries(db, playlist.id)}


@router.patch("/api/playlists/{playlist_id}/remote-shares/{share_id}")
def update_remote_playlist_share(
    playlist_id: int,
    share_id: int,
    payload: RemotePlaylistAudioPayload,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    """Set audio and offline-copy permissions for one remote share."""
    if payload.allow_audio is None and payload.allow_downloads is None:
        raise HTTPException(
            status_code=422,
            detail="Set allow_audio or allow_downloads",
        )
    playlist = owned_playlist(db, user, playlist_id)
    share = db.get(RemotePlaylistShare, share_id)
    if share is None or share.playlist_id != playlist.id:
        raise HTTPException(status_code=404, detail="Remote share not found")
    if payload.allow_audio is not None:
        share.allow_audio = payload.allow_audio
    if payload.allow_downloads is not None:
        share.allow_downloads = payload.allow_downloads
    share.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
    if payload.allow_audio is False:
        jam_wire.purge_playlist_participants(
            db,
            host_user_id=user.id,
            playlist_id=playlist.id,
            instance_id=share.instance_id,
            remote_key=share.remote_key,
        )
        db.execute(
            delete(RemoteAudioGrant).where(
                RemoteAudioGrant.playlist_id == playlist.id,
                RemoteAudioGrant.instance_id == share.instance_id,
                RemoteAudioGrant.listener_key == share.remote_key,
            )
        )
    if payload.allow_downloads is False:
        db.execute(
            delete(RemoteAudioGrant).where(
                RemoteAudioGrant.playlist_id == playlist.id,
                RemoteAudioGrant.instance_id == share.instance_id,
                RemoteAudioGrant.listener_key == share.remote_key,
                RemoteAudioGrant.download.is_(True),
            )
        )
    db.commit()
    _refresh_remote_shares(db, playlist.id)
    return {
        "shares": _remote_share_entries(db, playlist.id),
        "remote_friends": _remote_friend_choices(db, user),
    }
