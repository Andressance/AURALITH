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

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from apps.api import friendships
from apps.api.deps import current_user, db_session
from apps.api.models import Friendship, User

logger = logging.getLogger(__name__)

router = APIRouter()

MAX_USERNAME_LENGTH = 63


class FriendRequestPayload(BaseModel):
    username: str = Field(min_length=1, max_length=MAX_USERNAME_LENGTH)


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
    }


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
