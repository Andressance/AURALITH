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
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy import text

from apps.api.infrastructure.database.sqlalchemy_provider import SQLAlchemyDatabaseProvider
from apps.api.instance_settings import get_setting, set_setting
from apps.api.models import InstanceSetting

FAILOVER_KEY = "database_failover"
# instance_settings.value is a 255-character column. A whole psycopg connection
# error does not fit, and the failed insert used to leave the failover
# unrecorded with only a traceback in the log.
FAILOVER_REASON_LIMIT = 180

# A shared Supabase pooler host is aws-<cluster index>-<region>.pooler.supabase.com.
# The index is a cluster, not part of the region name, and it cannot be derived
# from the region: a project lives on exactly one of them and the others answer
# "tenant/user not found". Changing it is a one-line fix nobody remembers, so a
# pooler URL is followed across the indexes when the tenant is not on the first.
POOLER_HOST = re.compile(r"^aws-(?P<index>\d+)-(?P<region>[a-z0-9-]+)\.pooler\.supabase\.com$")
POOLER_INDEXES = (0, 1, 2, 3)
TENANT_LOOKUP_ERRORS = ("tenant/user", "tenant or user")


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


def _alternate_pooler_urls(url: str) -> list[str]:
    """The same Supabase pooler URL tried on the other cluster indexes."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    match = POOLER_HOST.match(host)
    if match is None:
        return []
    netloc = parts.netloc
    return [
        urlunsplit(
            parts._replace(
                netloc=netloc.replace(
                    host, f"aws-{index}-{match.group('region')}.pooler.supabase.com", 1
                )
            )
        )
        for index in POOLER_INDEXES
        if str(index) != match.group("index")
    ]


def _is_pooler_url(url: str) -> bool:
    return POOLER_HOST.match(urlsplit(url).hostname or "") is not None


def _is_tenant_lookup_error(error: str) -> bool:
    lowered = error.lower()
    return any(marker in lowered for marker in TENANT_LOOKUP_ERRORS)


def _usable(url: str, timeout_seconds: float, probe) -> tuple[str | None, str]:
    """Probe a database and return (error, url to actually use).

    A pooler that answers "tenant/user not found" has the wrong cluster index,
    not wrong credentials, so the other indexes are probed before giving up.
    """
    error = probe(url, timeout_seconds)
    if error is None or not _is_tenant_lookup_error(error):
        return error, url
    for candidate in _alternate_pooler_urls(url):
        if probe(candidate, timeout_seconds) is None:
            return None, candidate
    return error, url


def _failure_reason(url: str, error: str) -> str:
    """Include the failed endpoint without retaining URL credentials."""
    parts = urlsplit(url)
    hostname = parts.hostname
    if not hostname:
        return error
    try:
        port = parts.port
    except ValueError:
        return error
    host = f"[{hostname}]" if ":" in hostname else hostname
    endpoint = f"{host}:{port}" if port is not None else host
    return f"{endpoint}: {error}"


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
        {
            "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "reason": reason[:FAILOVER_REASON_LIMIT],
        }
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

    seen: dict[str, str | None] = {}

    def cached_probe(url: str, seconds: float = timeout_seconds) -> str | None:
        # The standby is probed here and, when the primary is down, again below;
        # each host is only really connected once.
        if url not in seen:
            seen[url] = probe(url, seconds)
        return seen[url]

    if _is_pooler_url(standby_url):
        # The primary carries the writes while it is healthy, but the mirror
        # copies into this URL, so it must point at the cluster that hosts the
        # tenant just as much as during a failover.
        standby_error, resolved = _usable(standby_url, timeout_seconds, cached_probe)
        if standby_error is None:
            standby_url = resolved

    recorded = read_marker(standby_url)
    if recorded:
        return DatabaseChoice(
            url=standby_url, standby_url="", failover=True, reason=recorded, sticky=True
        )

    error, primary = _usable(primary_url, timeout_seconds, cached_probe)
    if error is None:
        return DatabaseChoice(url=primary, standby_url=standby_url)

    standby_error, standby = _usable(standby_url, timeout_seconds, cached_probe)
    if standby_error is not None:
        raise DatabaseUnavailableError(
            "Neither database answered. Primary: "
            f"{_failure_reason(primary_url, error)[:300]} Standby: "
            f"{_failure_reason(standby_url, standby_error)[:300]}"
        )
    return DatabaseChoice(
        url=standby,
        standby_url="",
        failover=True,
        reason=_failure_reason(primary_url, error)[:300],
    )
