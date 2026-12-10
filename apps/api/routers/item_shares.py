"""Share one track or one album with a remote friend.

This is the owner's half: pick an accepted remote friend and a track or an
album, and the source pushes a metadata reference to their instance. Nothing is
copied and the friend can only play the item through a short-lived grant. The
share is revocable at any time, and removing or blocking the friend, or
unpairing the instance, removes it too.
"""

import logging
from datetime import datetime, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.deps import current_user, db_session, is_track_hidden
from apps.api.infrastructure.federation import identity
from apps.api.infrastructure.federation import items as wire
from apps.api.infrastructure.federation.friendship import RemoteDeliveryError
from apps.api.models import (
    RemoteFriendship,
    RemoteInstance,
    RemoteItemShare,
    Track,
    User,
    normalize_utc,
)
from apps.api.routers.friends import lookup_remote, paired_instance, split_remote_handle
from apps.api.routers.playlists import _remote_friend_choices

logger = logging.getLogger(__name__)

router = APIRouter()


class ItemSharePayload(BaseModel):
    # ``usuario@instancia`` of an accepted remote friend.
    handle: str = Field(min_length=3, max_length=255)
    kind: Literal["track", "album"]
    track_id: int | None = Field(default=None, ge=1)
    album: str | None = Field(default=None, max_length=wire.ALBUM_LIMIT)
    artist: str | None = Field(default=None, max_length=wire.ALBUM_LIMIT)


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _remote_of(db: Session, instance_id: str) -> RemoteInstance | None:
    return db.scalar(
        select(RemoteInstance).where(RemoteInstance.instance_id == instance_id)
    )


def _resolve_item(db: Session, user: User, payload: ItemSharePayload) -> dict:
    """Validate the chosen track or album and return its stable identity."""
    if payload.kind == "track":
        if payload.track_id is None:
            raise HTTPException(status_code=422, detail="Choose a track to share")
        track = db.get(Track, payload.track_id)
        if (
            track is None
            or track.user_id != user.id
            or is_track_hidden(db, user, track.id)
        ):
            raise HTTPException(status_code=404, detail="Track not found")
        return {
            "kind": wire.KIND_TRACK,
            "item_key": wire.track_key(track.id),
            "track_id": track.id,
            "album_name": None,
            "album_artist": None,
        }
    album_name, album_artist = wire.album_identity(payload.album, payload.artist)
    if not album_name:
        raise HTTPException(status_code=422, detail="Choose an album to share")
    if not wire.album_tracks(db, user.id, album_name, album_artist):
        raise HTTPException(status_code=404, detail="Album not found")
    return {
        "kind": wire.KIND_ALBUM,
        "item_key": wire.album_key(album_name, album_artist),
        "track_id": None,
        "album_name": album_name,
        "album_artist": album_artist,
    }


def _share_entries(db: Session, user: User) -> list[dict]:
    rows = db.scalars(
        select(RemoteItemShare)
        .where(RemoteItemShare.user_id == user.id)
        .order_by(RemoteItemShare.updated_at.desc(), RemoteItemShare.id.desc())
    ).all()
    entries = []
    for row in rows:
        remote = _remote_of(db, row.instance_id)
        try:
            item = wire.snapshot(db, row)
        except RemoteDeliveryError:
            # The track or album is gone; the share is dead weight.
            continue
        entries.append(
            {
                "share_id": row.id,
                "kind": row.kind,
                "item_key": row.item_key,
                "name": item["name"],
                "artist": item["artist"],
                "album": item["album"],
                "track_count": item["track_count"],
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
                "updated_at": (
                    normalize_utc(row.updated_at).isoformat()
                    if row.updated_at
                    else None
                ),
            }
        )
    return entries


def _response(db: Session, user: User) -> dict:
    return {
        "shares": _share_entries(db, user),
        "remote_friends": _remote_friend_choices(db, user),
    }


@router.get("/api/remote-item-shares")
def list_item_shares(
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    """Tracks and albums this account shared, plus who could receive one."""
    return _response(db, user)


@router.post("/api/remote-item-shares")
def share_item(
    payload: ItemSharePayload,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    """Send one track or album, read-only, to an accepted remote friend."""
    identity_fields = _resolve_item(db, user, payload)
    username, host = split_remote_handle(payload.handle)
    if not username or not host:
        raise HTTPException(status_code=422, detail="Use usuario@instancia")
    remote = paired_instance(db, host)
    if not identity.supports(remote, "remote-items"):
        raise HTTPException(
            status_code=409,
            detail="That instance cannot receive shared tracks yet",
        )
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
            status_code=403, detail="Only remote friends can receive a track"
        )
    share = db.scalar(
        select(RemoteItemShare).where(
            RemoteItemShare.user_id == user.id,
            RemoteItemShare.instance_id == remote.instance_id,
            RemoteItemShare.remote_key == found["key"],
            RemoteItemShare.item_key == identity_fields["item_key"],
        )
    )
    created = share is None
    if share is None:
        share = RemoteItemShare(
            user_id=user.id,
            instance_id=remote.instance_id,
            remote_key=found["key"],
            remote_username=found["username"],
            remote_display_name=found["display_name"],
            updated_at=_now(),
            **identity_fields,
        )
        db.add(share)
    else:
        share.remote_username = found["username"]
        share.remote_display_name = found["display_name"]
        share.updated_at = _now()
    db.commit()
    db.refresh(share)

    try:
        status, _ = wire.push_grant(db, remote, share)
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
        raise HTTPException(status_code=502, detail="That instance refused the item")
    # A fresh grant replaces any revocation still waiting for this share.
    wire.forget_pending(db, share)
    db.commit()
    logger.info(
        "Shared %s %s with %s on %s",
        share.kind,
        share.item_key,
        found["username"],
        remote.instance_id,
    )
    return {**_response(db, user), "result": "shared"}


@router.delete("/api/remote-item-shares/{share_id}")
def revoke_item_share(
    share_id: int,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    """Stop sharing one track or album; the friend's reference disappears."""
    share = db.get(RemoteItemShare, share_id)
    if share is None or share.user_id != user.id:
        raise HTTPException(status_code=404, detail="Item share not found")
    wire.revoke_share(db, share)
    db.commit()
    return _response(db, user)
