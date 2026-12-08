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
    assert "secret" not in choice.reason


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


POOLER_STANDBY = (
    "postgresql://postgres.ref:secret@aws-0-eu-west-1.pooler.supabase.com:5432/postgres"
)
TENANT_MISSING = "FATAL: (ENOTFOUND) tenant/user postgres.ref not found"


def test_the_pooler_cluster_index_is_followed_when_the_tenant_is_elsewhere(databases):
    # aws-<n> is a cluster index, not part of the region: the tenant answers on
    # exactly one of them and the others report "tenant/user not found".
    probed = []

    def probe(url, _timeout=0):
        probed.append(url)
        return None if "aws-1-eu-west-1.pooler.supabase.com" in url else TENANT_MISSING

    choice = resolve_database(UNREACHABLE, POOLER_STANDBY, probe=probe)

    assert choice.url == POOLER_STANDBY.replace("aws-0", "aws-1")
    assert choice.failover is True
    assert UNREACHABLE in probed


def test_the_mirror_target_uses_the_cluster_that_hosts_the_tenant(databases):
    primary_url, _ = databases

    def probe(url, _timeout=0):
        if url.startswith("sqlite"):
            return None
        return None if "aws-1-eu-west-1.pooler.supabase.com" in url else TENANT_MISSING

    choice = resolve_database(primary_url, POOLER_STANDBY, probe=probe)

    assert choice.url == primary_url
    assert choice.standby_url == POOLER_STANDBY.replace("aws-0", "aws-1")


def test_a_pooler_that_knows_no_index_keeps_the_original_error(databases):
    probed = []

    def probe(url, _timeout=0):
        probed.append(url)
        return TENANT_MISSING

    with pytest.raises(DatabaseUnavailableError) as raised:
        resolve_database(UNREACHABLE, POOLER_STANDBY, probe=probe)

    assert "tenant/user" in str(raised.value)
    # Every cluster index of the region is tried before giving up.
    assert len([url for url in probed if "pooler.supabase.com" in url]) == 4


def test_a_host_that_is_not_a_pooler_is_never_rewritten(databases):
    probed = []

    def probe(url, _timeout=0):
        probed.append(url)
        return "connection refused"

    with pytest.raises(DatabaseUnavailableError):
        resolve_database(UNREACHABLE, "postgresql://u:p@db.example.com:5432/x", probe=probe)

    assert probed == [UNREACHABLE, "postgresql://u:p@db.example.com:5432/x"]


def test_the_direct_supabase_host_is_reported_instead_of_connecting():
    # db.<ref>.supabase.co is IPv6-only, so the prober must explain the pooler
    # instead of hanging until its timeout.
    error = probe_database(
        "postgresql://postgres:secret@db.utwpsyykratueqquzlch.supabase.co:5432/postgres"
    )

    assert error is not None
    assert "pooler" in error


def test_the_stored_failover_fits_the_settings_column(databases):
    # instance_settings.value holds 255 characters, so the whole connection
    # error cannot be stored: the insert used to fail and the failover was lost.
    _, standby_url = databases
    reason = "connection to server failed: Network is unreachable " * 20

    mark_failover(standby_url, reason)

    stored = read_failover_marker(standby_url)
    assert json.loads(stored)["reason"].startswith("connection to server failed")
    assert len(stored) <= 255
