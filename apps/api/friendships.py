"""Friendship lookups shared by the friends and playlist routers.

A friendship is one row per pair: ``pending`` waits for the addressee,
``accepted`` is mutual and ``blocked`` means the requester blocked the other
account. Being friends never grants access to a library: it only unlocks
sharing a playlist through the existing ``playlist_shares`` table.
"""

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from apps.api.models import Friendship, Playlist, PlaylistShare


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


def is_blocked(db: Session, first_id: int, second_id: int) -> bool:
    """True when either account blocked the other, whichever way the row points."""
    row = find_pair(db, first_id, second_id)
    return bool(row and row.status == "blocked")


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


def revoke_shares(db: Session, first_id: int, second_id: int) -> int:
    """Drop every playlist share between two accounts, in both directions.

    Blocking ends access rather than just the friendship: playlists ``first_id``
    shared with ``second_id`` and playlists ``second_id`` shared with the first
    are all revoked. Only the rows are removed; the playlists stay with their
    owners.
    """
    removed = (
        db.query(PlaylistShare)
        .filter(
            or_(
                (PlaylistShare.user_id == first_id)
                & PlaylistShare.playlist_id.in_(
                    select(Playlist.id).where(Playlist.user_id == second_id)
                ),
                (PlaylistShare.user_id == second_id)
                & PlaylistShare.playlist_id.in_(
                    select(Playlist.id).where(Playlist.user_id == first_id)
                ),
            )
        )
        .delete(synchronize_session=False)
    )
    return int(removed or 0)
