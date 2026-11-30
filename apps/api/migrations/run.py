"""Run Alembic migrations at container start.

``alembic upgrade head`` finds alembic.ini by looking in the current directory,
which is fragile inside an image: if the file is missing or relocated the deploy
dies with "No 'script_location' key found in configuration", a message that says
nothing about the real cause. This entry point builds the same configuration in
code from its own location, so the only thing it depends on is this package's
path inside the image.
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


def migrate_standby() -> None:
    """Keep the standby schema at head so a failover needs no manual step.

    A standby that is unreachable or paused must never stop the API from starting,
    so failures are reported and ignored; the rows are copied later by the mirror.
    """
    standby = os.getenv("AURALITH_DB_STANDBY_URL", "").strip()
    primary = os.getenv("AURALITH_DB_URL", "").strip()
    if not standby or standby == primary:
        return
    previous = os.environ.get("AURALITH_DB_URL")
    os.environ["AURALITH_DB_URL"] = standby
    try:
        print("Applying migrations to the standby database", flush=True)
        _upgrade()
    except Exception as error:  # noqa: BLE001 - never block startup on the standby
        print(f"WARNING: standby database migrations failed: {error}", flush=True)
    finally:
        if previous is None:
            os.environ.pop("AURALITH_DB_URL", None)
        else:
            os.environ["AURALITH_DB_URL"] = previous


def main() -> int:
    for root in _import_roots(MIGRATIONS_DIR):
        if str(root) not in sys.path:
            sys.path.insert(0, str(root))
    print(f"Applying database migrations from {MIGRATIONS_DIR}", flush=True)
    _upgrade()
    migrate_standby()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
