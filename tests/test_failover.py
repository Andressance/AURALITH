"""Starting on the standby database when the primary cannot answer."""

import json

import pytest

from apps.api.infrastructure.database.failover import (
    DatabaseUnavailableError,
    clear_failover,
    mark_failover,
    probe_database,
    read_failover_marker,
    resolve_database,
)
from apps.api.infrastructure.database.sqlalchemy_provider import SQLAlchemyDatabaseProvider
from apps.api.models import Base

# Port 1 refuses connections at once, so the probe fails without touching a network.
UNREACHABLE = "postgresql://user:secret@127.0.0.1:1/missing"


@pytest.fixture()
def databases(tmp_path):
    primary_url = f"sqlite:///{tmp_path / 'primary.db'}"
    standby_url = f"sqlite:///{tmp_path / 'standby.db'}"
    for url in (primary_url, standby_url):
        Base.metadata.create_all(SQLAlchemyDatabaseProvider(url).engine)
    return primary_url, standby_url


def test_healthy_primary_keeps_the_standby_for_the_mirror(databases):
    primary_url, standby_url = databases

    choice = resolve_database(primary_url, standby_url)

    assert choice.url == primary_url
    assert choice.standby_url == standby_url
    assert choice.failover is False


def test_unreachable_primary_starts_on_the_standby(databases):
    _, standby_url = databases

    choice = resolve_database(UNREACHABLE, standby_url, timeout_seconds=2)

    assert choice.url == standby_url
    assert choice.standby_url == ""
    assert choice.failover is True
    assert "127.0.0.1" in choice.reason


def test_a_recorded_failover_keeps_the_standby_without_probing(databases):
    primary_url, standby_url = databases
    mark_failover(standby_url, "quota exceeded")

    def explode(*_args, **_kwargs):
        raise AssertionError("the primary must not be probed again")

    choice = resolve_database(primary_url, standby_url, probe=explode)

    assert choice.url == standby_url
    assert choice.sticky is True
    assert "quota exceeded" in choice.reason


def test_neither_database_answering_is_an_error(databases):
    with pytest.raises(DatabaseUnavailableError):
        resolve_database(
            UNREACHABLE,
            "postgresql://user:secret@127.0.0.1:2/missing",
            timeout_seconds=2,
        )


def test_without_a_standby_the_primary_is_used_as_always(databases):
    primary_url, standby_url = databases

    choice = resolve_database(primary_url, "")

    assert choice.url == primary_url
    assert choice.standby_url == ""
    assert choice.failover is False
    # A standby equal to the primary is not a standby at all.
    assert resolve_database(primary_url, standby_url).standby_url == standby_url
    assert resolve_database(primary_url, primary_url).standby_url == ""


def test_the_failover_record_lives_in_the_standby(databases):
    _, standby_url = databases

    assert read_failover_marker(standby_url) is None
    stored = mark_failover(standby_url, "quota exceeded")

    assert json.loads(stored)["reason"] == "quota exceeded"
    assert read_failover_marker(standby_url) == stored
    assert clear_failover(standby_url) is True
    assert read_failover_marker(standby_url) is None
    assert clear_failover(standby_url) is False


def test_the_direct_supabase_host_is_reported_instead_of_connecting():
    # db.<ref>.supabase.co is IPv6-only, so the prober must explain the pooler
    # instead of hanging until its timeout.
    error = probe_database(
        "postgresql://postgres:secret@db.utwpsyykratueqquzlch.supabase.co:5432/postgres"
    )

    assert error is not None
    assert "pooler" in error
