"""Owner backup, restore, storage rebalancing and standby database sync."""

import logging
import shutil
import sqlite3
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session
from starlette.background import BackgroundTask

from apps.api.deps import current_user, db_session, require_owner
from apps.api.instance_settings import STORAGE_MODE_KEY, set_setting
from apps.api.models import Track, User
from apps.api.infrastructure.database.failover import clear_failover
from apps.api.infrastructure.storage.composite import MODES, MultiStorageProvider
from apps.api.infrastructure.storage.factory import local_storage_root
from apps.api.runtime import (
    BASE_DIR,
    DATABASE_STANDBY_URL,
    DATABASE_STATE,
    database,
    db_mirror,
    engine,
    storage,
)

logger = logging.getLogger(__name__)

router = APIRouter()


def _multi_storage() -> MultiStorageProvider:
    if not isinstance(storage, MultiStorageProvider):
        raise HTTPException(
            status_code=400,
            detail="Splitting storage requires AURALITH_STORAGE_PROVIDERS with two or more backends",
        )
    return storage


def _storage_settings() -> dict:
    single = not isinstance(storage, MultiStorageProvider)
    return {
        "single": single,
        "mode": "single" if single else storage.mode,
        "modes": sorted(MODES),
        "providers": [] if single else storage.labels,
    }


@router.get("/api/maintenance/storage/settings")
def storage_settings(user: Annotated[User, Depends(current_user)]):
    require_owner(user)
    return _storage_settings()


@router.post("/api/maintenance/storage/settings")
def update_storage_settings(
    payload: dict,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    """Choose whether uploads are copies on every backend or split between them."""
    require_owner(user)
    mode = str(payload.get("mode") or "").strip().lower()
    if mode not in MODES:
        raise HTTPException(
            status_code=400,
            detail=f"Unknown storage mode '{mode}'; use one of: {', '.join(sorted(MODES))}",
        )
    combined = _multi_storage()
    # Persist first: if the commit fails, the running API keeps the old mode.
    set_setting(db, STORAGE_MODE_KEY, mode)
    db.commit()
    combined.set_mode(mode)
    return _storage_settings()


def _database_usage(db: Session) -> dict[str, int]:
    rows = db.execute(
        select(Track.storage_provider, func.count(Track.id)).group_by(Track.storage_provider)
    ).all()
    return {(label or "unknown"): count for label, count in rows}


@router.get("/api/maintenance/storage/usage")
def storage_usage(
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    """How the library is split between storage quotas."""
    require_owner(user)
    if not isinstance(storage, MultiStorageProvider):
        return {"mode": "single", "providers": [], "usage": _database_usage(db)}
    return {
        "mode": storage.mode,
        "providers": storage.labels,
        "usage": _database_usage(db),
        "session_usage": storage.usage(),
        "next_target": storage.labels[storage.least_loaded_index()],
    }


@router.post("/api/maintenance/storage/move")
def move_storage(
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
    count: Annotated[int, Query(ge=1, le=50)] = 10,
    target: Annotated[str | None, Query()] = None,
):
    """Move songs from the busiest backend to the emptiest one.

    Use it when one quota is nearly exhausted: the files are copied to the other
    backend, verified and removed from the old one. Songs stored before the split
    (no recorded backend) are candidates too. ``target`` forces a backend by name.
    """
    require_owner(user)
    combined = _multi_storage()
    forced = combined.index_for_label(target) if target else None
    if target and forced is None:
        raise HTTPException(
            status_code=400,
            detail=f"Unknown storage backend '{target}'; use one of: {', '.join(combined.labels)}",
        )
    target_index = forced if forced is not None else combined.least_loaded_index()
    target_label = combined.labels[target_index]
    counts = _database_usage(db)
    known = {label: value for label, value in counts.items() if label != "unknown"}
    busiest = max(known, key=known.get) if known else None
    if forced is None and busiest == target_label:
        # Every backend has the same number of songs; nothing to rebalance.
        return {
            "moved": [],
            "failed": [],
            "from": busiest,
            "to": target_label,
            "usage": counts,
            "note": "Storage is already balanced; pass ?target=<backend> to force a move",
        }
    statement = select(Track).where(Track.stored_path.isnot(None))
    if busiest:
        statement = statement.where(
            or_(Track.storage_provider == busiest, Track.storage_provider.is_(None))
        )
    else:
        statement = statement.where(Track.storage_provider.is_(None))
    candidates = [
        track
        for track in db.scalars(statement.limit(count)).all()
        if track.storage_provider != target_label
    ]
    moved = []
    failed = []
    for track in candidates:
        try:
            label = combined.move(track.stored_path, target_index)
        except Exception as error:  # noqa: BLE001 - report and keep the rest
            logger.warning("Could not move track %s: %s", track.id, error)
            failed.append({"id": track.id, "error": str(error)[:200]})
            continue
        track.storage_provider = label
        db.commit()
        moved.append(track.id)
    return {
        "moved": moved,
        "failed": failed,
        "from": busiest,
        "to": target_label,
        "usage": _database_usage(db),
    }


@router.post("/api/maintenance/db/sync")
def sync_standby_database(user: Annotated[User, Depends(current_user)]):
    """Copy the whole database to AURALITH_DB_STANDBY_URL now."""
    require_owner(user)
    if db_mirror is None:
        if DATABASE_STATE["active"] == "standby":
            raise HTTPException(
                status_code=400,
                detail=(
                    "The API is running on the standby database, so it is the one that "
                    "receives every write and there is nothing to mirror. Point "
                    "AURALITH_DB_URL at it and AURALITH_DB_STANDBY_URL at the old database "
                    "to copy the rows back."
                ),
            )
        raise HTTPException(
            status_code=400,
            detail="Set AURALITH_DB_STANDBY_URL to keep a standby database in sync",
        )
    try:
        return db_mirror.sync()
    except Exception as error:  # noqa: BLE001 - surface the real cause to the owner
        logger.exception("Standby database sync failed")
        raise HTTPException(status_code=502, detail=f"Standby sync failed: {error}") from error


@router.get("/api/maintenance/db/failover")
def database_failover(user: Annotated[User, Depends(current_user)]):
    """Whether the API had to start on the standby database."""
    require_owner(user)
    return {
        "active": DATABASE_STATE["active"],
        "reason": DATABASE_STATE["reason"],
        "standby_configured": bool(DATABASE_STANDBY_URL),
        "mirror_running": db_mirror is not None,
    }


@router.delete("/api/maintenance/db/failover")
def leave_database_failover(user: Annotated[User, Depends(current_user)]):
    """Forget the recorded failover so the next start probes AURALITH_DB_URL again.

    Clear it only after the rows written during the failover have been copied to
    the old primary: the mirror prunes rows the primary does not have.
    """
    require_owner(user)
    if DATABASE_STATE["active"] != "standby":
        return {"ok": True, "restart_required": False, "note": "The primary database is active"}
    try:
        removed = clear_failover(database.url)
    except Exception as error:  # noqa: BLE001 - surface the real cause to the owner
        logger.exception("Could not clear the database failover record")
        raise HTTPException(
            status_code=502, detail=f"Could not clear the failover record: {error}"
        ) from error
    return {
        "ok": True,
        "restart_required": True,
        "removed": removed,
        "note": "Restart the API to probe AURALITH_DB_URL again",
    }


@router.get("/api/backup")
def create_backup(user: Annotated[User, Depends(current_user)]):
    require_owner(user)
    sqlite_path = database.sqlite_path
    storage_root = local_storage_root(storage)
    # A ZIP without the database is not a backup, so refuse instead of returning a
    # partial archive that would look like one.
    if storage_root is None or sqlite_path is None:
        raise HTTPException(
            status_code=400,
            detail="Backup requires local storage and a SQLite database",
        )
    backup_path = BASE_DIR / f"auralith-backup-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.zip"
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as handle:
        snapshot_path = Path(handle.name)
    try:
        # Copy through SQLite's backup API instead of the raw file: a plain file copy
        # can catch a half-written page and produce an archive that will not open.
        source = sqlite3.connect(sqlite_path)
        snapshot = sqlite3.connect(snapshot_path)
        try:
            source.backup(snapshot)
        finally:
            snapshot.close()
            source.close()
        with zipfile.ZipFile(backup_path, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.write(snapshot_path, "auralith.db")
            for path in storage_root.rglob("*"):
                if path.is_file():
                    # POSIX member names keep Windows-made archives restorable.
                    relative = path.relative_to(storage_root).as_posix()
                    archive.write(path, f"music/{relative}")
    finally:
        snapshot_path.unlink(missing_ok=True)
    # Remove the archive once it has been sent: it is a full copy of the library.
    return FileResponse(
        backup_path,
        media_type="application/zip",
        filename=backup_path.name,
        background=BackgroundTask(backup_path.unlink, missing_ok=True),
    )

@router.post("/api/restore")
async def restore_backup(
    file: UploadFile,
    user: Annotated[User, Depends(current_user)],
    db: Annotated[Session, Depends(db_session)],
):
    require_owner(user)
    sqlite_path = database.sqlite_path
    storage_root = local_storage_root(storage)
    if storage_root is None or sqlite_path is None:
        raise HTTPException(
            status_code=400,
            detail="Restore requires local storage and a SQLite database",
        )
    if not (file.filename or "").lower().endswith(".zip"):
        raise HTTPException(status_code=400, detail="Backup must be a ZIP file")
    content = await file.read(1024 * 1024 * 1024)
    with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as temp:
        temp.write(content)
        temp_path = Path(temp.name)
    try:
        with zipfile.ZipFile(temp_path) as archive:
            names = set(archive.namelist())
            if "auralith.db" not in names:
                raise HTTPException(status_code=400, detail="Invalid backup: database is missing")
            total_size = sum(info.file_size for info in archive.infolist())
            if total_size > 1024 * 1024 * 1024:
                raise HTTPException(status_code=413, detail="Backup exceeds 1 GB")
            for member in archive.namelist():
                normalized = Path(member.replace("\\", "/"))
                if normalized.is_absolute() or ".." in normalized.parts:
                    raise HTTPException(status_code=400, detail="Invalid backup: unsafe path")
            sqlite_path.parent.mkdir(parents=True, exist_ok=True)
            # Release every pooled connection before replacing the file: SQLite keeps
            # using the old inode otherwise, and Windows cannot replace an open file.
            db.close()
            engine.dispose()
            with archive.open("auralith.db") as source, sqlite_path.open("wb") as target:
                shutil.copyfileobj(source, target)
            shutil.rmtree(storage_root)
            storage_root.mkdir(parents=True, exist_ok=True)
            for member in archive.namelist():
                if not member.startswith("music/") or member.endswith("/"):
                    continue
                relative = Path(member).relative_to("music")
                destination = storage_root / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(member) as source, destination.open("wb") as target:
                    shutil.copyfileobj(source, target)
    except zipfile.BadZipFile:
        raise HTTPException(status_code=400, detail="Invalid ZIP backup")
    finally:
        temp_path.unlink(missing_ok=True)
    engine.dispose()
    return {"ok": True, "message": "Backup restored. Restart the API if playback does not resume."}
