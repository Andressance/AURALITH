"""Authenticated local controls for invitations to jams on paired instances."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.deps import current_user, db_session
from apps.api.infrastructure.federation import jams as wire
from apps.api.infrastructure.federation import identity
from apps.api.infrastructure.federation.friendship import (
    RemoteDeliveryError,
    deliver,
)
from apps.api.models import RemoteInstance, RemoteJam, SharedRemotePlaylist, User

router = APIRouter()


class RemoteJamControl(BaseModel):
    action: str = Field(min_length=1, max_length=16)
    track_id: int | None = Field(default=None, ge=1)
    position: float | None = Field(default=None, ge=0, le=86400)
    expected_track_id: int | None = Field(default=None, ge=1)
    item_id: int | None = Field(default=None, ge=1)
    direction: str | None = Field(default=None, max_length=8)
    front: bool = False


def _row(db: Session, row_id: int, user: User) -> RemoteJam:
    row = db.get(RemoteJam, row_id)
    if row is None or row.user_id != user.id:
        raise HTTPException(status_code=404, detail="Remote jam not found")
    if row.status not in {"invited", "active"}:
        raise HTTPException(status_code=404, detail="Remote jam is no longer active")
    return row


def _remote(db: Session, row: RemoteJam) -> RemoteInstance:
    remote = db.scalar(
        select(RemoteInstance).where(
            RemoteInstance.instance_id == row.instance_id,
            RemoteInstance.status == "paired",
        )
    )
    if remote is None or not remote.secret:
        raise HTTPException(status_code=409, detail="The host instance is no longer paired")
    if not identity.supports(remote, "federated-jams"):
        raise HTTPException(status_code=409, detail="The host no longer supports federated jams")
    return remote


def _request(db: Session, user: User, row: RemoteJam, remote: RemoteInstance, path: str, data: dict):
    payload = {
        **data,
        "code": row.remote_code,
        "listener_key": identity.user_federation_key(db, user),
    }
    try:
        status, body = deliver(db, remote, path, payload)
    except RemoteDeliveryError as error:
        raise HTTPException(status_code=502, detail=f"Could not reach the jam host: {error}") from error
    if status == 404:
        if path == wire.STATE_PATH:
            row.status = "ended"
            db.commit()
        raise HTTPException(status_code=404, detail="The host ended or revoked this jam")
    if status == 403:
        if path == wire.STATE_PATH:
            row.status = "ended"
            db.commit()
        raise HTTPException(status_code=403, detail="Access to this jam was revoked")
    if status != 200:
        raise HTTPException(status_code=502, detail="The host refused the jam request")
    return body


@router.get("/api/remote-jams")
def list_remote_jams(
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    rows = db.scalars(
        select(RemoteJam)
        .where(
            RemoteJam.user_id == user.id,
            RemoteJam.status.in_(("invited", "active")),
        )
        .order_by(RemoteJam.created_at.desc(), RemoteJam.id.desc())
    ).all()
    result = []
    for row in rows:
        playlist = db.get(SharedRemotePlaylist, row.playlist_row_id)
        result.append({
            "id": row.id,
            "code": row.remote_code,
            "host": row.host_display_name or row.host_username,
            "host_username": row.host_username,
            "playlist_id": row.playlist_row_id,
            "playlist_name": playlist.name if playlist else "",
            "status": row.status,
            "joined": row.joined,
        })
    return result


@router.post("/api/remote-jams/{row_id}/join")
def join_remote_jam(
    row_id: int,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    row = _row(db, row_id, user)
    remote = _remote(db, row)
    body = _request(db, user, row, remote, wire.STATE_PATH, {})
    row.status = "active"
    row.joined = True
    db.commit()
    return {"id": row.id, "playlist_id": row.playlist_row_id, "state": body["state"]}


@router.get("/api/remote-jams/{row_id}/state")
def remote_jam_state(
    row_id: int,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    row = _row(db, row_id, user)
    if not row.joined:
        raise HTTPException(status_code=403, detail="Join this jam before listening")
    return _request(db, user, row, _remote(db, row), wire.STATE_PATH, {})


@router.post("/api/remote-jams/{row_id}/control")
def control_remote_jam(
    row_id: int,
    payload: RemoteJamControl,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    row = _row(db, row_id, user)
    if not row.joined:
        raise HTTPException(status_code=403, detail="Join this jam before controlling it")
    return _request(
        db,
        user,
        row,
        _remote(db, row),
        wire.CONTROL_PATH,
        payload.model_dump(exclude_none=True),
    )


@router.post("/api/remote-jams/{row_id}/leave")
def leave_remote_jam(
    row_id: int,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    row = _row(db, row_id, user)
    if row.joined:
        try:
            _request(db, user, row, _remote(db, row), wire.LEAVE_PATH, {})
        except HTTPException as error:
            row.status = "left"
            row.joined = False
            db.commit()
            if error.status_code != 502:
                return {"ok": True}
            raise
    row.status = "left"
    row.joined = False
    db.commit()
    return {"ok": True}
