"""Friendship lookups shared by the friends and playlist routers.

A friendship is one row per pair: ``pending`` waits for the addressee,
``accepted`` is mutual and ``blocked`` means the requester blocked the other
account. Being friends never grants access to a library: it only unlocks
sharing a playlist through the existing ``playlist_shares`` table.
"""

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from apps.api.models import Friendship


def find_pair(db: Session, first_id: int, second_id: int) -> Friendship | None:
    """Return the single row for two accounts, whichever direction it points."""
    return db.scalar(
        select(Friendship).where(
            or_(
                (Friendship.requester_id == first_id)
                & (Friendship.addressee_id == second_id),
                (Friendship.requester_id == second_id)
                & (Friendship.addressee_id == first_id),
            )
        )
    )


def are_friends(db: Session, first_id: int, second_id: int) -> bool:
    row = find_pair(db, first_id, second_id)
    return bool(row and row.status == "accepted")


def rows_for(db: Session, user_id: int) -> list[Friendship]:
    """Every friendship row that involves one account, oldest first."""
    return list(
        db.scalars(
            select(Friendship)
            .where(
                or_(
                    Friendship.requester_id == user_id,
                    Friendship.addressee_id == user_id,
                )
            )
            .order_by(Friendship.id)
        ).all()
    )


def other_id(row: Friendship, user_id: int) -> int:
    return row.addressee_id if row.requester_id == user_id else row.requester_id
