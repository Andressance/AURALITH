"""Quota and revocation helpers for audio copies stored by this instance."""

import logging
import os

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from apps.api.models import OfflineDownload
from apps.api.runtime import storage

logger = logging.getLogger(__name__)

DEFAULT_QUOTA_BYTES = 1024 * 1024 * 1024
DEFAULT_FILE_LIMIT_BYTES = 100 * 1024 * 1024


def _bounded_env(name: str, default: int, maximum: int) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except ValueError:
        logger.warning("Invalid %s value; using the default", name)
        value = default
    return max(0, min(value, maximum))


def quota_bytes() -> int:
    return _bounded_env(
        "AURALITH_OFFLINE_QUOTA_BYTES",
        DEFAULT_QUOTA_BYTES,
        100 * 1024 * 1024 * 1024,
    )


def max_file_bytes() -> int:
    return _bounded_env(
        "AURALITH_OFFLINE_MAX_FILE_BYTES",
        DEFAULT_FILE_LIMIT_BYTES,
        DEFAULT_FILE_LIMIT_BYTES,
    )


def usage_bytes(db: Session, user_id: int) -> int:
    return int(
        db.scalar(
            select(func.coalesce(func.sum(OfflineDownload.size_bytes), 0)).where(
                OfflineDownload.user_id == user_id
            )
        )
        or 0
    )


def remove_rows(db: Session, rows: list[OfflineDownload]) -> int:
    """Delete bytes before rows so a storage failure cannot hide an orphan."""
    for row in rows:
        try:
            storage.delete(row.stored_path)
        except FileNotFoundError:
            pass
        db.delete(row)
    return len(rows)


def purge_playlist(
    db: Session,
    *,
    user_id: int,
    instance_id: str,
    playlist_id: int,
) -> int:
    rows = db.scalars(
        select(OfflineDownload).where(
            OfflineDownload.user_id == user_id,
            OfflineDownload.instance_id == instance_id,
            OfflineDownload.source_type == "playlist",
            OfflineDownload.source_id == str(playlist_id),
        )
    ).all()
    return remove_rows(db, rows)


def purge_peer(
    db: Session,
    *,
    user_id: int,
    instance_id: str,
    owner_key: str,
) -> int:
    rows = db.scalars(
        select(OfflineDownload).where(
            OfflineDownload.user_id == user_id,
            OfflineDownload.instance_id == instance_id,
            OfflineDownload.owner_key == owner_key,
        )
    ).all()
    return remove_rows(db, rows)


def purge_instance(db: Session, instance_id: str) -> int:
    rows = db.scalars(
        select(OfflineDownload).where(
            OfflineDownload.instance_id == instance_id
        )
    ).all()
    return remove_rows(db, rows)
