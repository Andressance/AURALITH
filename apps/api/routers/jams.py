"""Jams: synchronous listening sessions shared by several accounts."""

import asyncio
import hashlib
import json
import random
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from apps.api.deps import current_user, db_session
from apps.api.infrastructure.federation import jams as jam_wire
from apps.api.infrastructure.federation import identity
from apps.api.infrastructure.federation.friendship import (
    RemoteDeliveryError,
    accepted_friend,
    deliver,
)
from apps.api.models import (
    Jam,
    JamParticipant,
    JamQueueItem,
    JamRemoteParticipant,
    Playlist,
    PlaylistTrack,
    RemoteInstance,
    RemotePlaylistShare,
    RemoteFriendship,
    Session as UserSession,
    Track,
    User,
    normalize_utc,
)
from apps.api.runtime import SessionLocal
from apps.api.serializers import track_to_dict, user_profile

router = APIRouter()

CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
MAX_FEDERATED_JAM_PARTICIPANTS = 50


class JamConnectionManager:
    def __init__(self):
        self.rooms: dict[str, set[WebSocket]] = {}
        self.users: dict[WebSocket, int] = {}

    async def connect(self, code: str, ws: WebSocket, user_id: int):
        # The endpoint accepts the socket first so it can read the auth message.
        self.rooms.setdefault(code, set()).add(ws)
        self.users[ws] = user_id

    def disconnect(self, code: str, ws: WebSocket):
        self.rooms.get(code, set()).discard(ws)
        self.users.pop(ws, None)

    async def broadcast(self, code: str, message: dict, exclude: WebSocket | None = None):
        for ws in list(self.rooms.get(code, ())):
            if ws is exclude:
                continue
            try:
                await ws.send_json(message)
            except Exception:
                self.rooms.get(code, set()).discard(ws)


manager = JamConnectionManager()


class FederatedJamInvite(BaseModel):
    instance_id: str = Field(min_length=8, max_length=64)
    remote_key: str = Field(min_length=8, max_length=32)
    playlist_id: int = Field(ge=1)

# The WebSocket handlers own the event loop; HTTP handlers are sync functions that run
# in a worker thread, so they cannot schedule broadcasts themselves. Capturing the loop
# once lets them hand a message to it safely.
_loop: asyncio.AbstractEventLoop | None = None


def bind_loop(loop: asyncio.AbstractEventLoop) -> None:
    global _loop
    _loop = loop


def notify(coro) -> None:
    loop = _loop
    if loop is None or not loop.is_running():
        coro.close()
        return
    asyncio.run_coroutine_threadsafe(coro, loop)



def _new_code(db: Session) -> str:
    for _ in range(20):
        code = "".join(random.choice(CODE_ALPHABET) for _ in range(6))
        if not db.scalar(select(Jam).where(Jam.code == code)):
            return code
    raise HTTPException(status_code=500, detail="Could not generate a jam code")


def _get_jam(db: Session, code: str) -> Jam:
    jam = db.scalar(select(Jam).where(Jam.code == code.upper()))
    if not jam or jam.status != "active":
        raise HTTPException(status_code=404, detail="Jam not found or ended")
    return jam


def _participant(db: Session, jam: Jam, user: User) -> JamParticipant:
    row = db.scalar(
        select(JamParticipant).where(
            JamParticipant.jam_id == jam.id, JamParticipant.user_id == user.id
        )
    )
    if not row:
        raise HTTPException(status_code=403, detail="You are not in this jam")
    return row


def _state_payload(db: Session, jam: Jam) -> dict:
    participants = db.execute(
        select(JamParticipant, User)
        .join(User, User.id == JamParticipant.user_id)
        .where(JamParticipant.jam_id == jam.id)
        .order_by(JamParticipant.joined_at)
    ).all()
    remote_participant_rows = db.scalars(
        select(JamRemoteParticipant)
        .where(JamRemoteParticipant.jam_id == jam.id)
        .order_by(JamRemoteParticipant.created_at)
    ).all()
    remote_participants = []
    for row in remote_participant_rows:
        if jam.federated_playlist_id is not None:
            share = db.scalar(
                select(RemotePlaylistShare.id).where(
                    RemotePlaylistShare.playlist_id == jam.federated_playlist_id,
                    RemotePlaylistShare.instance_id == row.instance_id,
                    RemotePlaylistShare.remote_key == row.remote_key,
                    RemotePlaylistShare.allow_audio.is_(True),
                )
            )
            if not share or not accepted_friend(
                db, jam.host_user_id, row.instance_id, row.remote_key
            ):
                continue
        remote_participants.append(row)
    queue = db.execute(
        select(JamQueueItem, Track)
        .join(Track, Track.id == JamQueueItem.track_id)
        .where(JamQueueItem.jam_id == jam.id)
        .order_by(JamQueueItem.position, JamQueueItem.id)
    ).all()
    track = db.get(Track, jam.current_track_id) if jam.current_track_id else None
    # Compute a live position so late joiners land on the right second.
    position = jam.position
    if jam.is_playing and jam.position_updated_at:
        elapsed = (datetime.now(timezone.utc) - normalize_utc(jam.position_updated_at)).total_seconds()
        position = max(0.0, position + elapsed)
    return {
        "code": jam.code,
        "host_user_id": jam.host_user_id,
        "current_track": track_to_dict(track, db.get(User, jam.host_user_id)) if track else None,
        "is_playing": jam.is_playing,
        "position": position,
        "participants": [user_profile(u) for _, u in participants]
        + [
            {
                "id": None,
                "username": row.username,
                "display_name": row.display_name or row.username,
            }
            for row in remote_participants
        ],
        "queue": [
            {
                "id": item.id,
                "track": track_to_dict(t, db.get(User, jam.host_user_id)),
                "added_by": item.added_by,
            }
            for item, t in queue
        ],
    }


def _queue_items(db: Session, jam: Jam) -> list[JamQueueItem]:
    return list(
        db.scalars(
            select(JamQueueItem)
            .where(JamQueueItem.jam_id == jam.id)
            .order_by(JamQueueItem.position, JamQueueItem.id)
        )
    )


def _renumber(items: list[JamQueueItem]) -> None:
    for index, item in enumerate(items):
        item.position = index


def _broadcast_state(db: Session, jam: Jam) -> None:
    # Every change sends the full snapshot so clients never keep a stale queue.
    notify(manager.broadcast(jam.code, {"type": "state", "state": _state_payload(db, jam)}))


def _ensure_track_in_jam(db: Session, jam: Jam, track_id: int) -> Track:
    track = db.get(Track, track_id)
    if track is None:
        raise HTTPException(status_code=404, detail="Track not found")
    if jam.federated_playlist_id is not None:
        member = db.scalar(
            select(PlaylistTrack.track_id).where(
                PlaylistTrack.playlist_id == jam.federated_playlist_id,
                PlaylistTrack.track_id == track_id,
            )
        )
        if member is None:
            raise HTTPException(
                status_code=403,
                detail="Federated jams can only play tracks from their shared playlist",
            )
    return track


def apply_control_action(db: Session, jam: Jam, payload: dict) -> None:
    action = str(payload.get("action", "")).strip().lower()
    now = datetime.now(timezone.utc)
    if action == "play":
        track_id = payload.get("track_id")
        if track_id is not None:
            _ensure_track_in_jam(db, jam, int(track_id))
            jam.current_track_id = int(track_id)
        jam.is_playing = True
        jam.position = float(payload.get("position") or 0.0)
        jam.position_updated_at = now
    elif action == "pause":
        if jam.is_playing and jam.position_updated_at:
            elapsed = (now - normalize_utc(jam.position_updated_at)).total_seconds()
            jam.position = max(0.0, jam.position + elapsed)
        jam.is_playing = False
        jam.position_updated_at = now
    elif action == "seek":
        jam.position = float(payload.get("position") or 0.0)
        jam.position_updated_at = now
    elif action == "next":
        expected = payload.get("expected_track_id")
        if expected is not None and int(expected) != jam.current_track_id:
            return
        items = _queue_items(db, jam)
        if items:
            _ensure_track_in_jam(db, jam, items[0].track_id)
            jam.current_track_id = items[0].track_id
            db.delete(items[0])
            _renumber(items[1:])
            jam.is_playing = True
        else:
            jam.is_playing = False
        jam.position = 0.0
        jam.position_updated_at = now
    elif action == "stop_track":
        jam.current_track_id = None
        jam.is_playing = False
        jam.position = 0.0
        jam.position_updated_at = now
    else:
        raise HTTPException(status_code=400, detail="Unknown action")


@router.post("/api/jams")
def create_jam(
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    code = _new_code(db)
    jam = Jam(code=code, host_user_id=user.id, position_updated_at=datetime.now(timezone.utc))
    db.add(jam)
    db.flush()
    db.add(JamParticipant(jam_id=jam.id, user_id=user.id))
    db.commit()
    db.refresh(jam)
    return {"code": jam.code, "state": _state_payload(db, jam)}


@router.post("/api/jams/{code}/federate")
def invite_remote_friend_to_jam(
    code: str,
    payload: FederatedJamInvite,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    jam = _get_jam(db, code)
    if jam.host_user_id != user.id:
        raise HTTPException(status_code=403, detail="Only the host can invite remote friends")
    remote = db.scalar(
        select(RemoteInstance).where(
            RemoteInstance.instance_id == payload.instance_id,
            RemoteInstance.status == "paired",
        )
    )
    if remote is None or not remote.secret:
        raise HTTPException(status_code=404, detail="Paired instance not found")
    if not identity.supports(remote, "federated-jams"):
        raise HTTPException(status_code=409, detail="That instance does not support federated jams")
    friendship_row = db.scalar(
        select(RemoteFriendship).where(
            RemoteFriendship.user_id == user.id,
            RemoteFriendship.instance_id == remote.instance_id,
            RemoteFriendship.remote_key == payload.remote_key,
            RemoteFriendship.status == "accepted",
        )
    )
    if friendship_row is None:
        raise HTTPException(status_code=403, detail="The recipient is not an accepted friend")
    playlist = db.get(Playlist, payload.playlist_id)
    if playlist is None or playlist.user_id != user.id:
        raise HTTPException(status_code=404, detail="Playlist not found")
    share = db.scalar(
        select(RemotePlaylistShare).where(
            RemotePlaylistShare.playlist_id == playlist.id,
            RemotePlaylistShare.instance_id == remote.instance_id,
            RemotePlaylistShare.remote_key == payload.remote_key,
        )
    )
    if share is None or not share.allow_audio:
        raise HTTPException(
            status_code=403,
            detail="Share this playlist with audio enabled before inviting a friend",
        )
    if jam.federated_playlist_id not in {None, playlist.id}:
        raise HTTPException(status_code=409, detail="This jam is linked to another playlist")
    participant = db.scalar(
        select(JamRemoteParticipant).where(
            JamRemoteParticipant.jam_id == jam.id,
            JamRemoteParticipant.instance_id == remote.instance_id,
            JamRemoteParticipant.remote_key == payload.remote_key,
        )
    )
    if participant is None:
        remote_count = db.scalar(
            select(func.count(JamRemoteParticipant.id)).where(
                JamRemoteParticipant.jam_id == jam.id
            )
        ) or 0
        if remote_count >= MAX_FEDERATED_JAM_PARTICIPANTS:
            raise HTTPException(status_code=409, detail="This jam has reached its remote guest limit")
    if jam.current_track_id is not None:
        _ensure_track_in_jam(db, jam, jam.current_track_id)
    for item in _queue_items(db, jam):
        _ensure_track_in_jam(db, jam, item.track_id)

    jam.federated_playlist_id = playlist.id
    status, body = 0, {}
    try:
        status, body = deliver(
            db,
            remote,
            jam_wire.INVITE_PATH,
            {
                "to_key": payload.remote_key,
                "owner_key": identity.user_federation_key(db, user),
                "code": jam.code,
                "playlist_id": playlist.id,
                "host_username": user.username,
                "host_display_name": user.display_name or user.username,
                "playlist_name": playlist.name,
            },
        )
    except RemoteDeliveryError as error:
        db.rollback()
        raise HTTPException(status_code=502, detail=f"Could not invite friend: {error}") from error
    if status != 200:
        db.rollback()
        raise HTTPException(
            status_code=502,
            detail=str(body.get("detail") or "The remote instance refused the invitation"),
        )
    if participant is None:
        participant = JamRemoteParticipant(
            jam_id=jam.id,
            instance_id=remote.instance_id,
            remote_key=payload.remote_key,
            username=friendship_row.remote_username,
            display_name=friendship_row.remote_display_name,
        )
        db.add(participant)
    db.commit()
    _broadcast_state(db, jam)
    return {"ok": True, "code": jam.code, "playlist_name": playlist.name}


@router.post("/api/jams/join")
def join_jam(
    payload: dict,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    code = str(payload.get("code", "")).strip().upper()
    jam = _get_jam(db, code)
    existing = db.scalar(
        select(JamParticipant).where(
            JamParticipant.jam_id == jam.id, JamParticipant.user_id == user.id
        )
    )
    if not existing:
        db.add(JamParticipant(jam_id=jam.id, user_id=user.id))
        db.commit()
    # Broadcast the new participant list to everyone already in the room.
    notify(
        manager.broadcast(jam.code, {"type": "participants", "participants": _state_payload(db, jam)["participants"]})
    )
    return {"code": jam.code, "state": _state_payload(db, jam)}


@router.get("/api/jams/{code}")
def get_jam(
    code: str,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    jam = _get_jam(db, code)
    _participant(db, jam, user)
    return _state_payload(db, jam)


@router.post("/api/jams/{code}/queue")
def add_to_queue(
    code: str,
    payload: dict,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    jam = _get_jam(db, code)
    _participant(db, jam, user)
    track = _ensure_track_in_jam(db, jam, payload.get("track_id"))
    item = JamQueueItem(jam_id=jam.id, track_id=track.id, position=0, added_by=user.id)
    db.add(item)
    db.flush()
    items = [existing for existing in _queue_items(db, jam) if existing.id != item.id]
    # "front" makes it the next track instead of the last one.
    items.insert(0 if payload.get("front") else len(items), item)
    _renumber(items)
    db.commit()
    _broadcast_state(db, jam)
    return {"ok": True, "item_id": item.id}


@router.post("/api/jams/{code}/queue/{item_id}/move")
def move_queue_item(
    code: str,
    item_id: int,
    payload: dict,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    jam = _get_jam(db, code)
    _participant(db, jam, user)
    step = {"up": -1, "down": 1}.get(payload.get("direction"))
    if step is None:
        raise HTTPException(status_code=400, detail="Direction must be up or down")
    items = _queue_items(db, jam)
    index = next((i for i, item in enumerate(items) if item.id == item_id), None)
    if index is None:
        raise HTTPException(status_code=404, detail="Queue item not found")
    target = index + step
    if 0 <= target < len(items):
        items[index], items[target] = items[target], items[index]
        _renumber(items)
        db.commit()
        _broadcast_state(db, jam)
    return {"ok": True}


@router.delete("/api/jams/{code}/queue/{item_id}")
def remove_from_queue(
    code: str,
    item_id: int,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    jam = _get_jam(db, code)
    _participant(db, jam, user)
    item = db.get(JamQueueItem, item_id)
    if not item or item.jam_id != jam.id:
        raise HTTPException(status_code=404, detail="Queue item not found")
    if item.added_by != user.id and jam.host_user_id != user.id:
        raise HTTPException(status_code=403, detail="Cannot remove this item")
    db.delete(item)
    db.commit()
    _broadcast_state(db, jam)
    return {"ok": True}


@router.post("/api/jams/{code}/control")
def control_jam(
    code: str,
    payload: dict,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    jam = _get_jam(db, code)
    _participant(db, jam, user)
    apply_control_action(db, jam, payload)
    db.commit()
    db.refresh(jam)
    _broadcast_state(db, jam)
    return {"ok": True}


@router.post("/api/jams/{code}/end")
def end_jam(
    code: str,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    jam = _get_jam(db, code)
    if jam.host_user_id != user.id:
        raise HTTPException(status_code=403, detail="Only the host can end the jam")
    jam.status = "ended"
    db.query(JamRemoteParticipant).filter(
        JamRemoteParticipant.jam_id == jam.id
    ).delete(synchronize_session=False)
    db.commit()
    notify(
        manager.broadcast(jam.code, {"type": "ended"})
    )
    return {"ok": True}


@router.websocket("/ws/jam/{code}")
async def jam_websocket(websocket: WebSocket, code: str):
    # Sockets are the only place where the loop is guaranteed, so capture it here for
    # the sync HTTP handlers that broadcast.
    bind_loop(asyncio.get_running_loop())
    code = code.upper()
    # First message must authenticate.
    await websocket.accept()
    try:
        raw = await asyncio.wait_for(websocket.receive_text(), timeout=10.0)
        auth = json.loads(raw)
    except Exception:
        await websocket.close(code=4401)
        return
    token = auth.get("token") if isinstance(auth, dict) else None
    if not token:
        await websocket.close(code=4401)
        return
    digest = hashlib.sha256(token.encode()).hexdigest()
    with SessionLocal() as db:
        session = db.scalar(select(UserSession).where(UserSession.token_hash == digest))
        now = datetime.now(timezone.utc)
        expires_at = normalize_utc(session.expires_at) if session else now
        if not session or expires_at <= now:
            await websocket.close(code=4401)
            return
        user = db.get(User, session.user_id)
        if not user:
            await websocket.close(code=4401)
            return
        jam = db.scalar(select(Jam).where(Jam.code == code, Jam.status == "active"))
        if not jam:
            await websocket.close(code=4404)
            return
        participant = db.scalar(
            select(JamParticipant).where(
                JamParticipant.jam_id == jam.id, JamParticipant.user_id == user.id
            )
        )
        if not participant:
            await websocket.close(code=4403)
            return
        user_id = user.id
    await manager.connect(code, websocket, user_id)
    # Send the current snapshot.
    with SessionLocal() as db:
        jam = db.scalar(select(Jam).where(Jam.code == code))
        if jam:
            await websocket.send_json({"type": "state", "state": _state_payload(db, jam)})
    try:
        while True:
            raw = await websocket.receive_text()
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                continue
            # Clients may send pings; ignore unknown messages.
            if msg.get("type") == "ping":
                await websocket.send_json({"type": "pong"})
    except WebSocketDisconnect:
        pass
    finally:
        manager.disconnect(code, websocket)
        with SessionLocal() as db:
            jam = db.scalar(select(Jam).where(Jam.code == code))
            if jam:
                await manager.broadcast(
                    code,
                    {
                        "type": "participants",
                        "participants": _state_payload(db, jam)["participants"],
                    },
                )
