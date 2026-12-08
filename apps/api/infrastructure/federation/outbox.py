"""Retry deliveries that a peer could not take yet.

Federation talks over signed HTTP: when the other instance is down, a playlist
snapshot, a revocation or a library revocation would otherwise be lost, leaving
stale state on the other side. Every failed delivery is written to a small
outbox instead and retried with exponential backoff. Rows are flushed in id
order per instance, so a revocation can never be overtaken by the snapshot it
replaced, and only the newest payload of one resource is kept. A payload that
reaches the peer directly makes the older queued copies of it pointless, so
they are settled then instead of replaying stale state later.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from apps.api.infrastructure.federation.friendship import deliver
from apps.api.models import FederationOutbox, RemoteInstance, normalize_utc

logger = logging.getLogger(__name__)

INTERVAL_ENV = "AURALITH_FEDERATION_OUTBOX_INTERVAL_SECONDS"
DEFAULT_INTERVAL_SECONDS = 60
BASE_DELAY_SECONDS = 2
MAX_DELAY_SECONDS = 30 * 60
MAX_ATTEMPTS = 20
# One tick handles a bounded batch, so a long queue never holds the worker.
BATCH = 25
# A 4xx is a decision, not an outage: retrying cannot change it. A timeout or a
# rate limit is still worth another try.
RETRYABLE_CLIENT_STATUSES = {408, 429}
_flush_lock = threading.Lock()


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def is_retryable(status: int) -> bool:
    """An outage or a rate limit is worth another try; a 4xx decision is not."""
    return status >= 500 or status in RETRYABLE_CLIENT_STATUSES


def enqueue(
    db: Session,
    instance_id: str,
    path: str,
    payload: dict,
    resource: str,
) -> FederationOutbox:
    """Store a delivery, replacing whatever was pending for the same resource.

    The newest state wins: a fresh snapshot makes the older one pointless, and a
    revocation must replace a queued snapshot instead of racing it. The caller
    commits.
    """
    resource = resource[:160]
    db.execute(
        delete(FederationOutbox).where(
            FederationOutbox.instance_id == instance_id,
            FederationOutbox.resource == resource,
        )
    )
    row = FederationOutbox(
        instance_id=instance_id,
        resource=resource,
        path=path[:120],
        payload=json.dumps(payload, separators=(",", ":"), default=str),
        attempts=0,
        next_attempt_at=_now(),
    )
    db.add(row)
    return row


def settle(
    db: Session, instance_id: str, resource: str, before: datetime | None = None
) -> None:
    """Forget queued copies of a resource that was just delivered directly.

    The direct send carried the current state, so an older row for the same
    resource could only replay stale state over it. ``before`` is when that send
    started: a row queued after it may hold a newer change and stays. Both
    timestamps are normalized first, since ``created_at`` is stored as aware UTC
    while the callers work in naive UTC. The caller's changes are committed.
    """
    rows = db.scalars(
        select(FederationOutbox).where(
            FederationOutbox.instance_id == instance_id,
            FederationOutbox.resource == resource[:160],
        )
    ).all()
    limit = normalize_utc(before) if before is not None else None
    settled = [
        row for row in rows if limit is None or normalize_utc(row.created_at) <= limit
    ]
    for row in settled:
        db.delete(row)
    db.commit()


def _reschedule(db: Session, row: FederationOutbox, error: str) -> None:
    row.attempts += 1
    row.last_error = error[:255]
    if row.attempts >= MAX_ATTEMPTS:
        # Keep the latest state, especially revocations, until the peer returns.
        # After the fast retry window, retry at the maximum backoff indefinitely.
        if row.attempts == MAX_ATTEMPTS:
            logger.warning(
                "Federation delivery for %s to %s is still failing after %s attempts; "
                "keeping it queued: %s",
                row.path,
                row.instance_id,
                row.attempts,
                error,
            )
        row.attempts = MAX_ATTEMPTS
        row.next_attempt_at = _now() + timedelta(seconds=MAX_DELAY_SECONDS)
        return
    delay = min(BASE_DELAY_SECONDS * (2 ** (row.attempts - 1)), MAX_DELAY_SECONDS)
    row.next_attempt_at = _now() + timedelta(seconds=delay)


def flush_due(
    db: Session,
    now: datetime | None = None,
    limit: int = BATCH,
    instance_id: str | None = None,
) -> None:
    """Retry due deliveries, oldest first and in order per instance.

    A failure stops that instance's queue until its next attempt, so an older
    delivery is never skipped in favour of a newer one.
    """
    now = now or _now()
    if not _flush_lock.acquire(blocking=False):
        return
    handled = 0
    try:
        due_query = select(FederationOutbox.instance_id).where(
            FederationOutbox.next_attempt_at <= now
        )
        if instance_id is not None:
            due_query = due_query.where(FederationOutbox.instance_id == instance_id)
        instance_ids = db.scalars(
            due_query.group_by(FederationOutbox.instance_id).order_by(
                FederationOutbox.instance_id
            )
        ).all()
        for instance_id in instance_ids:
            if handled >= limit:
                break
            rows = db.scalars(
                select(FederationOutbox)
                .where(FederationOutbox.instance_id == instance_id)
                .order_by(FederationOutbox.id)
            ).all()
            remote = db.scalar(
                select(RemoteInstance).where(RemoteInstance.instance_id == instance_id)
            )
            if remote is None or not remote.secret:
                # The pair is gone: no pending delivery can be signed any more.
                for row in rows:
                    db.delete(row)
                db.commit()
                continue
            for row in rows:
                if handled >= limit or row.next_attempt_at > now:
                    break
                try:
                    payload = json.loads(row.payload)
                    if not isinstance(payload, dict):
                        raise ValueError("payload is not an object")
                    status, _ = deliver(db, remote, row.path, payload)
                except Exception as error:  # noqa: BLE001 - one bad row never stops the loop
                    _reschedule(db, row, str(error))
                    db.commit()
                    break
                if is_retryable(status):
                    _reschedule(db, row, f"HTTP {status}")
                    db.commit()
                    break
                # Delivered, or refused for good: a revocation whose grant is
                # already gone answers 404, and retrying cannot change that.
                db.delete(row)
                db.commit()
                handled += 1
    finally:
        _flush_lock.release()


def flush_instance(instance_id: str) -> None:
    """Immediately flush one peer's due queue after an owner requests a retry."""
    try:
        from apps.api.runtime import SessionLocal

        with SessionLocal() as db:
            flush_due(db, instance_id=instance_id)
    except Exception as error:  # noqa: BLE001 - next scheduled tick will retry
        logger.warning("Manual federation retry skipped for %s: %s", instance_id, error)


def _interval_seconds() -> int:
    try:
        return int(os.getenv(INTERVAL_ENV, str(DEFAULT_INTERVAL_SECONDS)))
    except ValueError:
        return DEFAULT_INTERVAL_SECONDS


def _run(interval: int) -> None:
    while True:
        time.sleep(interval)
        try:
            # Imported lazily so importing the models never builds the engine.
            from apps.api.runtime import SessionLocal

            with SessionLocal() as db:
                flush_due(db)
        except Exception as error:  # noqa: BLE001 - the worker must survive a tick
            logger.warning("Federation retry skipped: %s", error)


def start_worker(interval_seconds: int | None = None) -> None:
    """Start the retry loop once per process; an interval of 0 disables it."""
    interval = _interval_seconds() if interval_seconds is None else interval_seconds
    if interval <= 0:
        return
    threading.Thread(
        target=_run, args=(interval,), name="federation-outbox", daemon=True
    ).start()
