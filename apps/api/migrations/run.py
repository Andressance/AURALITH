"""Run Alembic migrations at container start.

``alembic upgrade head`` finds alembic.ini by looking in the current directory,
which is fragile inside an image: if the file is missing or relocated the deploy
dies with "No 'script_location' key found in configuration", a message that says
nothing about the real cause. This entry point builds the same configuration in
code from its own location, so the only thing it depends on is this package's
path inside the image.

The database is chosen before migrating: when the primary rejects connections
(for example because it exhausted its plan quota) the standby from
``AURALITH_DB_STANDBY_URL`` is migrated and the API starts on it instead of
failing the deploy.
"""

import os
import sys
from pathlib import Path

from alembic import command
from alembic.config import Config

MIGRATIONS_DIR = Path(__file__).resolve().parent


def _import_roots(start: Path, depth: int = 4) -> list[Path]:
    """Candidate import roots for both supported layouts.

    The repository root (apps/api/migrations) and the API directory built on its own
    (/app/migrations, where app.py is the module and there is no apps/ package).
    Walking up avoids IndexError from a short parents sequence.
    """
    roots, current = [start], start
    for _ in range(depth):
        if current.parent == current:
            break
        current = current.parent
        roots.append(current)
    return roots


def _upgrade() -> None:
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    command.upgrade(config, "head")


def _primary_url() -> str:
    url = os.getenv("AURALITH_DB_URL", "").strip()
    if url:
        return url
    data_dir = Path(os.getenv("AURALITH_DATA_DIR", "./data")).resolve()
    data_dir.mkdir(parents=True, exist_ok=True)
    return f"sqlite:///{data_dir / 'auralith.db'}"


def _migrate(url: str, label: str) -> None:
    """Migrate one database; the Alembic environment reads AURALITH_DB_URL."""
    previous = os.environ.get("AURALITH_DB_URL")
    os.environ["AURALITH_DB_URL"] = url
    try:
        print(f"Applying migrations to the {label} database", flush=True)
        _upgrade()
    finally:
        if previous is None:
            os.environ.pop("AURALITH_DB_URL", None)
        else:
            os.environ["AURALITH_DB_URL"] = previous


def main() -> int:
    for root in _import_roots(MIGRATIONS_DIR):
        if str(root) not in sys.path:
            sys.path.insert(0, str(root))

    from apps.api.infrastructure.database.failover import resolve_database

    standby = os.getenv("AURALITH_DB_STANDBY_URL", "").strip()
    timeout = float(os.getenv("AURALITH_DB_PROBE_TIMEOUT_SECONDS", "10"))
    choice = resolve_database(_primary_url(), standby, timeout)
    if choice.failover:
        print(
            "WARNING: the primary database is not answering; using the standby "
            f"database instead: {choice.reason}",
            flush=True,
        )
    print(f"Applying database migrations from {MIGRATIONS_DIR}", flush=True)
    _migrate(choice.url, "active")
    if choice.standby_url:
        # A standby that is unreachable or paused must never stop the API from
        # starting, so failures are reported and ignored; the rows are copied
        # later by the mirror.
        try:
            _migrate(choice.standby_url, "standby")
        except Exception as error:  # noqa: BLE001 - never block startup on the standby
            print(f"WARNING: standby database migrations failed: {error}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
