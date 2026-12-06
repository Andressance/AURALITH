"""Local friends: requests, acceptance, blocks and removals.

Friendships are strictly local to this instance and opt-in in both directions:
a request stays ``pending`` until the addressee accepts it. Blocking hides both
accounts from each other and refuses new requests. Nothing here exposes a
library, a track or a playlist; playlist access is still granted one playlist at
a time through the existing share endpoints, and blocking revokes those shares
in both directions.
"""

import logging
import re
from datetime import datetime, timezone
from typing import Annotated
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from apps.api import friendships
from apps.api.deps import current_user, db_session
from apps.api.infrastructure.federation import friendship, identity
from apps.api.infrastructure.federation import items as item_wire
from apps.api.infrastructure.federation import library as library_wire
from apps.api.infrastructure.federation import playlists as playlist_wire
from apps.api.infrastructure.federation import profiles as profile_wire
from apps.api.models import (
    Friendship,
    RemoteFriendship,
    RemoteInstance,
    User,
)

logger = logging.getLogger(__name__)

router = APIRouter()

MAX_USERNAME_LENGTH = 63
BLOCKED_STATUSES = {"blocked", "remote_blocked"}


class FriendRequestPayload(BaseModel):
    username: str = Field(min_length=1, max_length=MAX_USERNAME_LENGTH)


class RemoteFriendPayload(BaseModel):
    # ``usuario@instancia``; the host may be a bare name or the full base URL.
    handle: str = Field(min_length=3, max_length=255)


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _person(account: User) -> dict:
    return {
        "id": account.id,
        "username": account.username,
        "display_name": account.display_name or account.username,
    }


def _entry(row: Friendship, account: User, direction: str) -> dict:
    return {
        "request_id": row.id,
        "status": row.status,
        "direction": direction,
        "user": _person(account),
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def _overview(db: Session, user: User) -> dict:
    """Everything the profile needs: friends, requests both ways and blocks."""
    friends, incoming, outgoing, blocked = [], [], [], []
    for row in friendships.rows_for(db, user.id):
        account = db.get(User, friendships.other_id(row, user.id))
        if account is None:
            continue
        if row.status == "accepted":
            friends.append(_entry(row, account, "friend"))
        elif row.status == "pending":
            if row.addressee_id == user.id:
                incoming.append(_entry(row, account, "incoming"))
            else:
                outgoing.append(_entry(row, account, "outgoing"))
        elif row.status == "blocked" and row.requester_id == user.id:
            blocked.append(_entry(row, account, "blocked"))
    return {
        "friends": friends,
        "incoming": incoming,
        "outgoing": outgoing,
        "blocked": blocked,
        "remote": _remote_overview(db, user),
    }


def _remote_entry(row: RemoteFriendship, remote: RemoteInstance | None) -> dict:
    return {
        "request_id": row.id,
        "status": row.status,
        "direction": row.status,
        "user": {
            "id": None,
            "key": row.remote_key,
            "username": row.remote_username,
            "display_name": row.remote_display_name or row.remote_username,
            "instance_id": row.instance_id,
            "instance_name": remote.name if remote and remote.name else row.instance_id,
            "instance_url": remote.base_url if remote else None,
        },
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def _remote_overview(db: Session, user: User) -> dict:
    """Friendships and requests that live on another instance."""
    views: dict[str, list[dict]] = {
        "friends": [],
        "incoming": [],
        "outgoing": [],
        "blocked": [],
    }
    rows = db.scalars(
        select(RemoteFriendship)
        .where(RemoteFriendship.user_id == user.id)
        .order_by(RemoteFriendship.id)
    ).all()
    for row in rows:
        remote = db.scalar(
            select(RemoteInstance).where(
                RemoteInstance.instance_id == row.instance_id
            )
        )
        entry = _remote_entry(row, remote)
        if row.status == "accepted":
            views["friends"].append(entry)
        elif row.status == "pending_in":
            views["incoming"].append(entry)
        elif row.status == "pending_out":
            views["outgoing"].append(entry)
        else:
            views["blocked"].append(entry)
    return views


def _account_by_username(db: Session, username: str) -> User | None:
    clean = re.sub(r"[\x00-\x1f\x7f]", "", username).strip().lstrip("@")[:MAX_USERNAME_LENGTH]
    if not clean:
        return None
    return db.scalar(
        select(User).where(func.lower(User.username) == clean.lower())
    )


def _account_by_id(db: Session, account_id: int) -> User:
    account = db.get(User, account_id)
    if account is None:
        raise HTTPException(status_code=404, detail="User not found")
    return account


@router.get("/api/friends")
def list_friends(
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    """This account's friends and the requests or blocks around them."""
    return _overview(db, user)


@router.post("/api/friends/requests")
def send_friend_request(
    payload: FriendRequestPayload,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    """Ask an account to be friends; an unanswered request from them is accepted."""
    account = _account_by_username(db, payload.username)
    if account is None:
        raise HTTPException(status_code=404, detail="User not found")
    if account.id == user.id:
        raise HTTPException(status_code=400, detail="You cannot add yourself")

    existing = friendships.find_pair(db, user.id, account.id)
    result = "requested"
    if existing is not None:
        if existing.status == "accepted":
            raise HTTPException(status_code=409, detail="Already friends")
        if existing.status == "blocked":
            raise HTTPException(status_code=403, detail="Friendship unavailable")
        if existing.addressee_id == user.id:
            # They asked first: asking back is the same as accepting.
            existing.status = "accepted"
            existing.responded_at = _now()
            result = "accepted"
        else:
            raise HTTPException(status_code=409, detail="Request already sent")
    else:
        db.add(
            Friendship(
                requester_id=user.id,
                addressee_id=account.id,
                status="pending",
            )
        )
    db.commit()
    logger.info("Friend request from %s to %s: %s", user.id, account.id, result)
    return {**_overview(db, user), "result": result}


@router.post("/api/friends/requests/{request_id}/accept")
def accept_friend_request(
    request_id: int,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    row = db.get(Friendship, request_id)
    if row is None or row.addressee_id != user.id or row.status != "pending":
        raise HTTPException(status_code=404, detail="Request not found")
    row.status = "accepted"
    row.responded_at = _now()
    db.commit()
    return _overview(db, user)


@router.post("/api/friends/requests/{request_id}/decline")
def decline_friend_request(
    request_id: int,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    row = db.get(Friendship, request_id)
    if row is None or row.addressee_id != user.id or row.status != "pending":
        raise HTTPException(status_code=404, detail="Request not found")
    db.delete(row)
    db.commit()
    return _overview(db, user)


@router.delete("/api/friends/requests/{request_id}")
def cancel_friend_request(
    request_id: int,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    """Withdraw a request this account sent and still waits on."""
    row = db.get(Friendship, request_id)
    if row is None or row.requester_id != user.id or row.status != "pending":
        raise HTTPException(status_code=404, detail="Request not found")
    db.delete(row)
    db.commit()
    return _overview(db, user)


@router.delete("/api/friends/{account_id}")
def remove_friend(
    account_id: int,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    """Delete an accepted friendship; existing playlist shares stay untouched."""
    row = friendships.find_pair(db, user.id, account_id)
    if row is None or row.status != "accepted":
        raise HTTPException(status_code=404, detail="Friendship not found")
    db.delete(row)
    db.commit()
    return _overview(db, user)


@router.post("/api/friends/{account_id}/block")
def block_account(
    account_id: int,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    """Refuse contact with an account, revoking access in both directions.

    Any pending or accepted friendship is replaced with the block, and every
    playlist share between the pair is deleted so neither side keeps access to
    the other's playlists.
    """
    if account_id == user.id:
        raise HTTPException(status_code=400, detail="You cannot block yourself")
    _account_by_id(db, account_id)
    row = friendships.find_pair(db, user.id, account_id)
    if row is None:
        db.add(
            Friendship(
                requester_id=user.id,
                addressee_id=account_id,
                status="blocked",
            )
        )
    else:
        row.requester_id = user.id
        row.addressee_id = account_id
        row.status = "blocked"
        row.responded_at = _now()
    revoked = friendships.revoke_shares(db, user.id, account_id)
    db.commit()
    logger.info(
        "Account %s blocked account %s, revoking %s playlist share(s)",
        user.id,
        account_id,
        revoked,
    )
    return _overview(db, user)


@router.delete("/api/friends/{account_id}/block")
def unblock_account(
    account_id: int,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    row = friendships.find_pair(db, user.id, account_id)
    if row is None or row.status != "blocked" or row.requester_id != user.id:
        raise HTTPException(status_code=404, detail="Block not found")
    db.delete(row)
    db.commit()
    return _overview(db, user)


def split_remote_handle(raw: str) -> tuple[str, str | None]:
    text = re.sub(r"[\x00-\x1f\x7f]", "", raw).strip()
    if text.startswith("@"):
        text = text[1:]
    if "@" not in text:
        return text, None
    username, host = text.rsplit("@", 1)
    return username.strip(), host.strip() or None


def paired_instance(db: Session, host: str) -> RemoteInstance:
    """The paired instance a handle points at, refusing an ambiguous host."""
    target = host.strip().rstrip("/")
    normalized = target if "://" in target else f"https://{target}"
    remotes = list(db.scalars(select(RemoteInstance)))
    matches = [
        remote
        for remote in remotes
        if remote.base_url.rstrip("/").lower() == normalized.lower()
    ]
    if not matches:
        hostname = (urlparse(normalized).hostname or "").lower()
        matches = [
            remote
            for remote in remotes
            if hostname
            and (urlparse(remote.base_url).hostname or "").lower() == hostname
        ]
    if not matches:
        raise HTTPException(
            status_code=404, detail="That instance is not paired with this one"
        )
    if len(matches) > 1:
        raise HTTPException(
            status_code=409,
            detail="Several paired instances share that host; use the full URL",
        )
    remote = matches[0]
    if not remote.secret:
        raise HTTPException(status_code=409, detail="That pairing has no shared secret")
    return remote


def lookup_remote(db: Session, remote: RemoteInstance, username: str) -> dict:
    try:
        status, body = friendship.deliver(
            db, remote, friendship.LOOKUP_PATH, {"username": username}
        )
    except friendship.RemoteDeliveryError as error:
        raise HTTPException(
            status_code=502, detail=f"Could not reach that instance: {error}"
        ) from error
    if status == 404:
        raise HTTPException(status_code=404, detail="User not found on that instance")
    if status != 200 or not body.get("key"):
        raise HTTPException(
            status_code=502, detail="That instance answered an unusable response"
        )
    return body


def _push(
    db: Session, remote: RemoteInstance, path: str, payload: dict
) -> dict:
    try:
        status, body = friendship.deliver(db, remote, path, payload)
    except friendship.RemoteDeliveryError as error:
        raise HTTPException(
            status_code=502, detail=f"Could not reach that instance: {error}"
        ) from error
    if status == 404:
        raise HTTPException(
            status_code=404, detail="That request no longer exists there"
        )
    if status != 200:
        raise HTTPException(status_code=502, detail="That instance refused the request")
    return body


def _remote_row(
    db: Session, user_id: int, instance_id: str, remote_key: str
) -> RemoteFriendship | None:
    return db.scalar(
        select(RemoteFriendship).where(
            RemoteFriendship.user_id == user_id,
            RemoteFriendship.instance_id == instance_id,
            RemoteFriendship.remote_key == remote_key,
        )
    )


@router.get("/api/friends/remote/{row_id}/profile")
def remote_friend_profile(
    row_id: int,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    """Ask a remote friend's instance for their profile, if they share it."""
    row = _remote_row_or_404(db, row_id, user)
    if row.status != "accepted":
        raise HTTPException(
            status_code=403, detail="Only accepted remote friends have a profile"
        )
    remote = _remote_of(db, row)
    if remote is None or not remote.secret:
        raise HTTPException(status_code=409, detail="That instance is no longer paired")
    if not identity.supports(remote, "remote-profiles"):
        return {"available": False, "reason": "unsupported"}
    try:
        status, body = profile_wire.fetch(
            db,
            remote,
            identity.user_federation_key(db, user),
            row.remote_key,
        )
    except friendship.RemoteDeliveryError as error:
        raise HTTPException(
            status_code=502, detail=f"Could not reach that instance: {error}"
        ) from error
    if status == 403:
        # A private profile and a friendship the source no longer accepts are
        # both 403; only the first one is a privacy choice worth naming.
        detail = str(body.get("detail") or "") if isinstance(body, dict) else ""
        if "profile is private" in detail:
            return {"available": False, "reason": "private"}
        return {"available": False, "reason": "unavailable"}
    if status in {401, 404}:
        return {"available": False, "reason": "unavailable"}
    if status != 200 or not isinstance(body, dict):
        raise HTTPException(status_code=502, detail="That instance refused the profile")
    return {"available": True, "profile": body}


def _remote_row_or_404(db: Session, row_id: int, user: User) -> RemoteFriendship:
    row = db.get(RemoteFriendship, row_id)
    if row is None or row.user_id != user.id:
        raise HTTPException(status_code=404, detail="Remote friendship not found")
    return row


def _remote_of(db: Session, row: RemoteFriendship) -> RemoteInstance | None:
    return db.scalar(
        select(RemoteInstance).where(
            RemoteInstance.instance_id == row.instance_id
        )
    )


@router.post("/api/friends/remote")
def send_remote_friend_request(
    payload: RemoteFriendPayload,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    """Ask an account on a paired instance, by ``usuario@instancia``."""
    username, host = split_remote_handle(payload.handle)
    if not username or not host:
        raise HTTPException(status_code=422, detail="Use usuario@instancia")
    remote = paired_instance(db, host)
    found = lookup_remote(db, remote, username)
    row = _remote_row(db, user.id, remote.instance_id, found["key"])
    if row is not None:
        if row.status in BLOCKED_STATUSES:
            raise HTTPException(status_code=403, detail="Friendship unavailable")
        if row.status == "accepted":
            raise HTTPException(status_code=409, detail="Already friends")
        if row.status == "pending_out":
            raise HTTPException(status_code=409, detail="Request already sent")
        if row.status == "pending_in":
            # They asked first: asking back is the same as accepting.
            _push(
                db,
                remote,
                friendship.RESPOND_PATH,
                {
                    "to_key": row.remote_key,
                    "from_key": identity.user_federation_key(db, user),
                    "action": "accept",
                },
            )
            row.status = "accepted"
            row.responded_at = _now()
            db.commit()
            return {**_overview(db, user), "result": "accepted"}

    _push(
        db,
        remote,
        friendship.REQUEST_PATH,
        {
            "to_key": found["key"],
            "from_key": identity.user_federation_key(db, user),
            "from_username": user.username,
            "from_display_name": user.display_name or user.username,
        },
    )
    db.add(
        RemoteFriendship(
            user_id=user.id,
            instance_id=remote.instance_id,
            remote_key=found["key"],
            remote_username=found["username"],
            remote_display_name=found["display_name"],
            status="pending_out",
        )
    )
    db.commit()
    logger.info("Remote friend request from %s to %s", user.id, remote.instance_id)
    return {**_overview(db, user), "result": "remote_requested"}


@router.post("/api/friends/remote/{row_id}/accept")
def accept_remote_friend(
    row_id: int,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    row = _remote_row_or_404(db, row_id, user)
    if row.status != "pending_in":
        raise HTTPException(status_code=404, detail="Request not found")
    remote = _remote_of(db, row)
    if remote is None or not remote.secret:
        raise HTTPException(status_code=409, detail="That instance is no longer paired")
    _push(
        db,
        remote,
        friendship.RESPOND_PATH,
        {
            "to_key": row.remote_key,
            "from_key": identity.user_federation_key(db, user),
            "action": "accept",
        },
    )
    row.status = "accepted"
    row.responded_at = _now()
    db.commit()
    return _overview(db, user)


@router.post("/api/friends/remote/{row_id}/decline")
def decline_remote_friend(
    row_id: int,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    row = _remote_row_or_404(db, row_id, user)
    if row.status != "pending_in":
        raise HTTPException(status_code=404, detail="Request not found")
    remote = _remote_of(db, row)
    if remote is not None and remote.secret:
        _push(
            db,
            remote,
            friendship.RESPOND_PATH,
            {
                "to_key": row.remote_key,
                "from_key": identity.user_federation_key(db, user),
                "action": "decline",
            },
        )
    db.delete(row)
    db.commit()
    return _overview(db, user)


@router.delete("/api/friends/remote/{row_id}")
def remove_remote_friend(
    row_id: int,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    """Withdraw a request or end a friendship; the other side forgets it too."""
    row = _remote_row_or_404(db, row_id, user)
    if row.status not in {"pending_out", "accepted"}:
        raise HTTPException(status_code=404, detail="Remote friendship not found")
    remote = _remote_of(db, row)
    if remote is not None and remote.secret:
        _push(
            db,
            remote,
            friendship.REMOVE_PATH,
            {
                "to_key": row.remote_key,
                "from_key": identity.user_federation_key(db, user),
            },
        )
    playlist_wire.purge_pair(db, user.id, row.instance_id, row.remote_key)
    library_wire.purge_pair(db, user.id, row.instance_id, row.remote_key)
    item_wire.purge_pair(db, user.id, row.instance_id, row.remote_key)
    db.delete(row)
    db.commit()
    return _overview(db, user)


@router.post("/api/friends/remote/{row_id}/block")
def block_remote_friend(
    row_id: int,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    """Refuse contact with a remote account; the block holds even offline."""
    row = _remote_row_or_404(db, row_id, user)
    remote = _remote_of(db, row)
    if remote is not None and remote.secret:
        try:
            friendship.deliver(
                db,
                remote,
                friendship.BLOCK_PATH,
                {
                    "to_key": row.remote_key,
                    "from_key": identity.user_federation_key(db, user),
                    "from_username": user.username,
                },
            )
        except friendship.RemoteDeliveryError as error:
            # The local row still refuses everything; the peer learns later.
            logger.warning(
                "Could not tell %s about the block: %s", row.instance_id, error
            )
    playlist_wire.purge_pair(db, user.id, row.instance_id, row.remote_key)
    library_wire.purge_pair(db, user.id, row.instance_id, row.remote_key)
    item_wire.purge_pair(db, user.id, row.instance_id, row.remote_key)
    row.status = "blocked"
    row.responded_at = _now()
    db.commit()
    return _overview(db, user)


@router.delete("/api/friends/remote/{row_id}/block")
def unblock_remote_friend(
    row_id: int,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    row = _remote_row_or_404(db, row_id, user)
    if row.status != "blocked":
        raise HTTPException(status_code=404, detail="Block not found")
    remote = _remote_of(db, row)
    if remote is not None and remote.secret:
        try:
            friendship.deliver(
                db,
                remote,
                friendship.REMOVE_PATH,
                {
                    "to_key": row.remote_key,
                    "from_key": identity.user_federation_key(db, user),
                },
            )
        except friendship.RemoteDeliveryError as error:
            logger.warning(
                "Could not tell %s about the unblock: %s", row.instance_id, error
            )
    db.delete(row)
    db.commit()
    return _overview(db, user)
