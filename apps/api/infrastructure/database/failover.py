"""Choose the database the process runs on when one of them cannot answer.

A database that has exhausted its plan quota rejects every connection, so the
migrations at container start took the whole deploy down even though the standby
database was healthy. The standby exists to prevent exactly that: the primary is
probed first and, when it does not answer, the standby takes over for this
process with the same schema and every row.

Staying on the standby is sticky. The failover is recorded in the standby's own
``instance_settings`` so a restart after the primary's quota resets does not
switch to a primary that is missing everything written during the outage (the
mirror prunes rows the primary does not have). The owner clears the record with
``DELETE /api/maintenance/db/failover`` once the new rows have been copied back.
"""

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy import text

from apps.api.infrastructure.database.sqlalchemy_provider import SQLAlchemyDatabaseProvider
from apps.api.instance_settings import get_setting, set_setting
from apps.api.models import InstanceSetting

FAILOVER_KEY = "database_failover"


class DatabaseUnavailableError(RuntimeError):
    """Neither the primary nor the standby answered."""


@dataclass(frozen=True)
class DatabaseChoice:
    """Where this process should run and what the mirror should copy where."""

    url: str
    standby_url: str
    failover: bool = False
    reason: str = ""
    sticky: bool = False


def _with_connect_timeout(url: str, timeout_seconds: float) -> str:
    """Cap how long a probe waits; a pooler can otherwise hang for minutes."""
    if not url.startswith("postgresql") or timeout_seconds <= 0:
        return url
    parts = urlsplit(url)
    query = dict(parse_qsl(parts.query, keep_blank_values=True))
    if "connect_timeout" not in query:
        query["connect_timeout"] = str(max(1, int(timeout_seconds)))
    return urlunsplit(parts._replace(query=urlencode(query)))


def probe_database(url: str, timeout_seconds: float = 10) -> str | None:
    """Return None when the database answers, or the error that stopped it."""
    try:
        provider = SQLAlchemyDatabaseProvider(_with_connect_timeout(url, timeout_seconds))
    except RuntimeError as error:
        # A rejected URL (for example Supabase's IPv6-only direct host) is a
        # configuration error, not a reason to give up on the standby.
        return str(error)
    try:
        with provider.sessions() as session:
            session.execute(text("SELECT 1"))
    except Exception as error:  # noqa: BLE001 - any failure means "not usable"
        return str(error)
    finally:
        provider.dispose()
    return None


def read_failover_marker(url: str) -> str | None:
    """The recorded failover of a database, if it has one.

    A fresh standby has no ``instance_settings`` table yet and an unreachable one
    raises, so both read as "no failover recorded".
    """
    try:
        provider = SQLAlchemyDatabaseProvider(url)
    except RuntimeError:
        return None
    try:
        with provider.sessions() as session:
            return get_setting(session, FAILOVER_KEY)
    except Exception:  # noqa: BLE001 - missing table or unreachable database
        return None
    finally:
        provider.dispose()


def mark_failover(url: str, reason: str) -> str:
    """Remember on the standby that the primary was not answering."""
    value = json.dumps(
        {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "reason": reason[:400]}
    )
    provider = SQLAlchemyDatabaseProvider(url)
    try:
        with provider.sessions() as session:
            set_setting(session, FAILOVER_KEY, value)
            session.commit()
    finally:
        provider.dispose()
    return value


def clear_failover(url: str) -> bool:
    """Forget the recorded failover so the next start probes the primary again."""
    provider = SQLAlchemyDatabaseProvider(url)
    try:
        with provider.sessions() as session:
            row = session.get(InstanceSetting, FAILOVER_KEY)
            if row is None:
                return False
            session.delete(row)
            session.commit()
            return True
    finally:
        provider.dispose()


def resolve_database(
    primary_url: str,
    standby_url: str,
    timeout_seconds: float = 10,
    probe=probe_database,
    read_marker=read_failover_marker,
) -> DatabaseChoice:
    """Pick the database for this process.

    Returns the URL to use and, while the primary is healthy, the standby the
    mirror keeps in sync. A recorded failover keeps the process on the standby
    without probing the primary again.
    """
    standby_url = (standby_url or "").strip()
    if not standby_url or standby_url == primary_url:
        return DatabaseChoice(url=primary_url, standby_url="")

    recorded = read_marker(standby_url)
    if recorded:
        return DatabaseChoice(
            url=standby_url, standby_url="", failover=True, reason=recorded, sticky=True
        )

    error = probe(primary_url, timeout_seconds)
    if error is None:
        return DatabaseChoice(url=primary_url, standby_url=standby_url)

    standby_error = probe(standby_url, timeout_seconds)
    if standby_error is not None:
        raise DatabaseUnavailableError(
            "Neither database answered. Primary: "
            f"{error[:300]} Standby: {standby_error[:300]}"
        )
    return DatabaseChoice(url=standby_url, standby_url="", failover=True, reason=error[:300])
