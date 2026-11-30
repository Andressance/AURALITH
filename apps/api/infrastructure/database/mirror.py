"""Keep a standby database in sync with the primary one.

The standby gets the whole schema and every row, so a failover keeps accounts,
sessions, playlists and the library metadata intact. Before enabling it, run the
migrations against the standby once::

    AURALITH_DB_URL=<standby url> alembic upgrade head

Then set ``AURALITH_DB_STANDBY_URL`` on the API. The primary is the only one that
receives writes; this class copies rows with an update/insert per primary key and
removes rows that the primary no longer has.

Failover is deliberate: point ``AURALITH_DB_URL`` at the standby and restart. The
old primary becomes the standby for the way back.

Audio files are not copied here; that is the storage layer's job.
"""

import logging
import threading

from sqlalchemy import Integer, delete, insert, select, text, update

from apps.api.infrastructure.database.sqlalchemy_provider import SQLAlchemyDatabaseProvider
from apps.api.models import Base

logger = logging.getLogger(__name__)

BATCH_SIZE = 500


def sequence_reset_sql(table) -> str | None:
    """SQL that moves a PostgreSQL serial sequence past the copied rows.

    Rows are inserted with their explicit ids, which does not advance the
    sequence of the standby. Without this, the first new account or song after a
    failover would collide with an id that is already taken.
    """
    primary_key = next(iter(table.primary_key.columns))
    if not isinstance(primary_key.type, Integer):
        return None
    return (
        f"SELECT setval(pg_get_serial_sequence('\"{table.name}\"', '{primary_key.name}'), "
        f"COALESCE((SELECT MAX({primary_key.name}) FROM \"{table.name}\"), 1), "
        f"(SELECT COUNT(*) FROM \"{table.name}\") > 0)"
    )


class DatabaseMirror:
    def __init__(self, primary: SQLAlchemyDatabaseProvider, standby_url: str, interval_seconds: int = 900):
        standby_url = (standby_url or "").strip()
        if not standby_url:
            raise RuntimeError("AURALITH_DB_STANDBY_URL is empty")
        standby = SQLAlchemyDatabaseProvider(standby_url)
        if standby.url == primary.url:
            raise RuntimeError(
                "AURALITH_DB_STANDBY_URL must point to a different database than AURALITH_DB_URL"
            )
        self.primary = primary
        self.standby = standby
        self.interval_seconds = max(0, int(interval_seconds))
        self.tables = list(Base.metadata.sorted_tables)
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.last_result: dict | None = None
        self.last_error: str | None = None

    @staticmethod
    def _primary_key(table):
        return next(iter(table.primary_key.columns))

    def _prune(self, target, table, keep: set) -> int:
        pk = self._primary_key(table)
        stale = [value for value in target.execute(select(pk)).scalars().all() if value not in keep]
        for start in range(0, len(stale), BATCH_SIZE):
            chunk = stale[start : start + BATCH_SIZE]
            target.execute(delete(table).where(pk.in_(chunk)))
        return len(stale)

    def _merge(self, source, target, table) -> int:
        pk = self._primary_key(table)
        rows = source.execute(select(table)).mappings().all()
        existing = {row[pk.name]: row for row in target.execute(select(table)).mappings().all()}
        pending = []
        for row in rows:
            values = dict(row)
            identifier = values[pk.name]
            current = existing.get(identifier)
            if current is None:
                pending.append(values)
                continue
            # Only write the row when something changed, so an idle sync is cheap.
            if dict(current) != values:
                target.execute(update(table).where(pk == identifier).values(**values))
        for start in range(0, len(pending), BATCH_SIZE):
            target.execute(insert(table), pending[start : start + BATCH_SIZE])
        return len(rows)

    def sync(self) -> dict:
        """Copy every table from the primary into the standby. Safe to call by hand."""
        with self._lock:
            with self.primary.sessions() as source, self.standby.sessions() as target:
                try:
                    # Children first on delete, parents first on insert.
                    tables = {}
                    for table in reversed(self.tables):
                        keep = set(
                            source.execute(select(self._primary_key(table))).scalars().all()
                        )
                        tables[table.name] = {"rows": 0, "removed": self._prune(target, table, keep)}
                    for table in self.tables:
                        tables[table.name]["rows"] = self._merge(source, target, table)
                    if target.get_bind().dialect.name == "postgresql":
                        for table in self.tables:
                            statement = sequence_reset_sql(table)
                            if statement:
                                target.execute(text(statement))
                    target.commit()
                except Exception as error:
                    target.rollback()
                    self.last_error = str(error)
                    raise
        self.last_error = None
        self.last_result = {
            "ok": True,
            "tables": tables,
            "interval_seconds": self.interval_seconds,
        }
        return self.last_result

    def _loop(self) -> None:
        while True:
            try:
                self.sync()
                logger.info("Standby database synchronized")
            except Exception:  # noqa: BLE001 - a failed sync must not kill the API
                logger.exception("Standby database sync failed")
            if self._stop.wait(self.interval_seconds or 3600):
                return

    def start(self) -> None:
        if self.interval_seconds <= 0 or self._thread is not None:
            return
        self._thread = threading.Thread(target=self._loop, name="db-standby-mirror", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
