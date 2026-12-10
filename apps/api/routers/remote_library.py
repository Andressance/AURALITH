"""Read-only libraries other instances shared with this account.

The owner of a library grants access per remote friend, one account at a time,
and nothing is visible before that. There is no copy here: opening a library asks
the source for its metadata, so a revoked grant stops working immediately and no
catalogue is stored on this instance. Only titles and credits travel. Audio is a
separate opt-in on the owner's grant: when it is on, each track gets its own
short-lived permission and the browser streams it from the source.
"""

import logging
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from apps.api.deps import current_user, db_session
from apps.api.infrastructure.federation import audio as audio_wire
from apps.api.infrastructure.federation import identity
from apps.api.infrastructure.federation import library as wire
from apps.api.infrastructure.federation import outbox
from apps.api.infrastructure.federation.friendship import (
    RemoteDeliveryError,
    deliver,
)
from apps.api.models import (
    RemoteAudioGrant,
    RemoteFriendship,
    RemoteInstance,
    RemoteLibraryShare,
    SharedRemoteLibrary,
    User,
    normalize_utc,
)
from apps.api.routers.friends import lookup_remote, paired_instance, split_remote_handle
from apps.api.routers.playlists import _remote_friend_choices
from apps.api.routers.remote_playlists import trusted_stream_url

logger = logging.getLogger(__name__)

router = APIRouter()


class LibrarySharePayload(BaseModel):
    # ``usuario@instancia`` of an accepted remote friend.
    handle: str = Field(min_length=3, max_length=255)
    # Metadata and audio are separate permissions; this defaults to metadata
    # only, so an existing grant never turns playable by accident.
    allow_audio: bool = False


class LibraryAudioPayload(BaseModel):
    allow_audio: bool


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _remote_of(db: Session, instance_id: str) -> RemoteInstance | None:
    return db.scalar(
        select(RemoteInstance).where(RemoteInstance.instance_id == instance_id)
    )


def _share_entries(db: Session, user: User) -> list[dict]:
    rows = db.scalars(
        select(RemoteLibraryShare)
        .where(RemoteLibraryShare.user_id == user.id)
        .order_by(RemoteLibraryShare.remote_username)
    ).all()
    entries = []
    for row in rows:
        remote = _remote_of(db, row.instance_id)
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
                "allow_audio": bool(row.allow_audio),
                "updated_at": (
                    normalize_utc(row.updated_at).isoformat()
                    if row.updated_at
                    else None
                ),
            }
        )
    return entries


def _received_entry(db: Session, row: SharedRemoteLibrary) -> dict:
    remote = _remote_of(db, row.instance_id)
    return {
        "id": row.id,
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
        "track_count": row.track_count,
        "artist_count": row.artist_count,
        "album_count": row.album_count,
        "updated_at": (
            normalize_utc(row.updated_at).isoformat() if row.updated_at else None
        ),
    }


def _received_row(db: Session, row_id: int, user: User) -> SharedRemoteLibrary:
    row = db.get(SharedRemoteLibrary, row_id)
    if row is None or row.user_id != user.id:
        raise HTTPException(status_code=404, detail="Remote library not found")
    return row


def _library_resource(user_id: int, instance_id: str, remote_key: str) -> str:
    return f"library:{user_id}:{instance_id}:{remote_key}"


def _drop_library_grants(db: Session, share: RemoteLibraryShare) -> None:
    """Invalidate every playback permission this grant handed out."""
    db.execute(
        delete(RemoteAudioGrant).where(
            RemoteAudioGrant.user_id == share.user_id,
            RemoteAudioGrant.instance_id == share.instance_id,
            RemoteAudioGrant.listener_key == share.remote_key,
            RemoteAudioGrant.library_owner_key.is_not(None),
        )
    )


def _queue_library_revocation(db: Session, remote, share) -> None:
    """Keep a revocation for a later retry; the peer must stop seeing the library."""
    owner = db.get(User, share.user_id)
    if owner is None:
        return
    outbox.enqueue(
        db,
        remote.instance_id,
        wire.REVOKE_PATH,
        {
            "to_key": share.remote_key,
            "owner_key": identity.user_federation_key(db, owner),
        },
        _library_resource(share.user_id, share.instance_id, share.remote_key),
    )


@router.get("/api/remote-library/shares")
def list_library_shares(
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    """Libraries this account made readable, and who could receive one."""
    return {
        "shares": _share_entries(db, user),
        "remote_friends": _remote_friend_choices(db, user),
    }


@router.post("/api/remote-library/shares")
def share_library(
    payload: LibrarySharePayload,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    """Grant one accepted remote friend read-only access to this library."""
    username, host = split_remote_handle(payload.handle)
    if not username or not host:
        raise HTTPException(status_code=422, detail="Use usuario@instancia")
    remote = paired_instance(db, host)
    if not identity.supports(remote, "remote-library"):
        raise HTTPException(
            status_code=409,
            detail="That instance cannot browse remote libraries yet",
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
            status_code=403, detail="Only remote friends can browse your library"
        )
    share = db.scalar(
        select(RemoteLibraryShare).where(
            RemoteLibraryShare.user_id == user.id,
            RemoteLibraryShare.instance_id == remote.instance_id,
            RemoteLibraryShare.remote_key == found["key"],
        )
    )
    created = share is None
    if share is None:
        share = RemoteLibraryShare(
            user_id=user.id,
            instance_id=remote.instance_id,
            remote_key=found["key"],
            remote_username=found["username"],
            remote_display_name=found["display_name"],
            allow_audio=payload.allow_audio,
            updated_at=_now(),
        )
        db.add(share)
    else:
        share.remote_username = found["username"]
        share.remote_display_name = found["display_name"]
        share.updated_at = _now()
    db.commit()
    db.refresh(share)

    started_at = _now()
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
        raise HTTPException(status_code=502, detail="That instance refused the library")
    # A fresh grant replaces any revocation still waiting for this resource.
    outbox.settle(
        db,
        remote.instance_id,
        _library_resource(user.id, remote.instance_id, share.remote_key),
        started_at,
    )
    logger.info(
        "Library of account %s shared with %s on %s",
        user.id,
        found["username"],
        remote.instance_id,
    )
    return {
        "shares": _share_entries(db, user),
        "remote_friends": _remote_friend_choices(db, user),
        "result": "shared",
    }


@router.delete("/api/remote-library/shares/{share_id}")
def revoke_library_share(
    share_id: int,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    """Stop sharing the library with that account; its reference disappears.

    The local grant is always deleted. If the friend is unreachable, its instance
    keeps only a stale reference, which it drops the next time it opens the
    library (the source then answers 404); no catalogue lives on that side.
    """
    share = db.get(RemoteLibraryShare, share_id)
    if share is None or share.user_id != user.id:
        raise HTTPException(status_code=404, detail="Library share not found")
    # Stop playback now, even if the other side cannot be reached.
    _drop_library_grants(db, share)
    remote = _remote_of(db, share.instance_id)
    if remote is not None and remote.secret:
        started_at = _now()
        try:
            status, _ = wire.push_revoke(db, remote, share)
        except RemoteDeliveryError as error:
            logger.warning(
                "Could not revoke library access on %s: %s",
                share.instance_id,
                error,
            )
            _queue_library_revocation(db, remote, share)
        else:
            if outbox.is_retryable(status):
                _queue_library_revocation(db, remote, share)
            else:
                outbox.settle(
                    db,
                    share.instance_id,
                    _library_resource(
                        share.user_id, share.instance_id, share.remote_key
                    ),
                    started_at,
                )
    db.delete(share)
    db.commit()
    return {"shares": _share_entries(db, user)}


@router.patch("/api/remote-library/shares/{share_id}")
def set_library_audio(
    share_id: int,
    payload: LibraryAudioPayload,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    """Allow or refuse streaming for one library grant.

    The catalogue stays shared either way; only the per-track permission changes.
    Turning audio off also deletes the grants already issued, so a token that is
    still alive cannot finish the track.
    """
    share = db.get(RemoteLibraryShare, share_id)
    if share is None or share.user_id != user.id:
        raise HTTPException(status_code=404, detail="Library share not found")
    share.allow_audio = payload.allow_audio
    share.updated_at = _now()
    if not payload.allow_audio:
        _drop_library_grants(db, share)
    db.commit()
    logger.info(
        "Library audio for %s on %s set to %s",
        share.remote_username,
        share.instance_id,
        payload.allow_audio,
    )
    return {"shares": _share_entries(db, user), "result": "updated"}


@router.get("/api/remote-library")
def list_received_libraries(
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    """Libraries remote friends granted this account, without their tracks."""
    rows = db.scalars(
        select(SharedRemoteLibrary)
        .where(SharedRemoteLibrary.user_id == user.id)
        .order_by(SharedRemoteLibrary.owner_username)
    ).all()
    return [_received_entry(db, row) for row in rows]


@router.get("/api/remote-library/{row_id}")
def read_remote_library(
    row_id: int,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    """Fetch the library from its owner; nothing was stored here to serve."""
    row = _received_row(db, row_id, user)
    remote = _remote_of(db, row.instance_id)
    if remote is None or not remote.secret:
        # The pair is gone on this side, so no fetch can ever succeed: drop the
        # reference instead of leaving a card that can never open.
        db.delete(row)
        db.commit()
        raise HTTPException(status_code=409, detail="That instance is no longer paired")
    if not identity.supports(remote, "remote-library"):
        raise HTTPException(
            status_code=409,
            detail="That instance cannot browse remote libraries yet",
        )
    try:
        status, body = wire.fetch(
            db, remote, identity.user_federation_key(db, user), row.owner_key
        )
    except RemoteDeliveryError as error:
        raise HTTPException(
            status_code=502, detail=f"Could not reach that instance: {error}"
        ) from error
    if status in {401, 403, 404}:
        # A signed refusal is final: the grant is gone, or the pair no longer
        # exists. Drop the reference instead of leaving a card that can never
        # open; a transient outage answers 502 and keeps it for a retry.
        db.delete(row)
        db.commit()
        raise HTTPException(
            status_code=404, detail="That library is no longer shared with you"
        )
    if status != 200:
        raise HTTPException(status_code=502, detail="That instance refused the library")
    library = body.get("library") or {}
    if not isinstance(library, dict):
        raise HTTPException(status_code=502, detail="That instance answered unusably")
    owner = library.get("owner") or {}
    if owner.get("username"):
        row.owner_username = str(owner["username"])[:64]
    if owner.get("display_name"):
        row.owner_display_name = str(owner["display_name"])[:120]
    for field in ("track_count", "artist_count", "album_count"):
        value = library.get(field)
        if isinstance(value, int) and value >= 0:
            setattr(row, field, value)
    row.updated_at = _now()
    db.commit()
    return {
        **_received_entry(db, row),
        "tracks": library.get("tracks") or [],
        "truncated": bool(library.get("truncated")),
        # The source is the authority: it says whether this grant includes audio
        # and this instance only plays what its peer announced it can serve.
        "can_stream": bool(
            body.get("audio") and identity.supports(remote, "remote-library-audio")
        ),
    }


@router.post("/api/remote-library/{row_id}/tracks/{track_id}/stream-url")
def remote_library_track_stream_url(
    row_id: int,
    track_id: int,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    """Ask the source for a short-lived URL to stream one library track.

    Nothing is stored here and the catalogue is not cached, so the source decides
    on every request whether the grant, the owner's audio switch, the friendship
    and the track still allow playback.
    """
    row = _received_row(db, row_id, user)
    remote = _remote_of(db, row.instance_id)
    if remote is None or not remote.secret:
        raise HTTPException(status_code=409, detail="That instance is no longer paired")
    if not identity.supports(remote, "remote-library-audio"):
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
                "owner_key": row.owner_key,
                "track_id": track_id,
            },
        )
    except RemoteDeliveryError as error:
        raise HTTPException(
            status_code=502, detail=f"Could not reach that instance: {error}"
        ) from error
    if status == 404:
        raise HTTPException(
            status_code=404, detail="That track is no longer in that library"
        )
    if status == 403:
        raise HTTPException(
            status_code=403,
            detail="The owner does not allow audio for that library",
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


@router.delete("/api/remote-library/{row_id}")
def forget_remote_library(
    row_id: int,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    """Remove a reference from this account's list; the source keeps its grant."""
    row = _received_row(db, row_id, user)
    db.delete(row)
    db.commit()
    return {"removed": row_id}
