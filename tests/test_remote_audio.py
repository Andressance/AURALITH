"""Playback grants for remote audio: tokens, expiry, caps and scope.

The token is the only thing a browser presents to the instance that owns the
audio, so these unit tests pin its contract before any endpoint uses it: opaque,
single-resource, short-lived, prunable and bounded.
"""

import logging
import os
import sys
import tempfile
import uuid
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import delete, func, select

if "apps.api.runtime" not in sys.modules:
    # Running this file on its own: build the schema with the real migrations.
    _data_dir = Path(tempfile.mkdtemp(prefix="auralith-audio-test-"))
    os.environ.setdefault("AURALITH_DATA_DIR", str(_data_dir))
    os.environ.setdefault("AURALITH_STORAGE_DIR", str(_data_dir / "music"))
    os.environ.setdefault("AURALITH_DB_URL", f"sqlite:///{_data_dir / 'test.db'}")
    # Other federation test modules sign in as this owner; keep the same account
    # when this file is the one that builds the database.
    os.environ.setdefault("AURALITH_OWNER_USERNAME", "owner")
    os.environ.setdefault("AURALITH_OWNER_PASSWORD", "TestPassword123!")
    os.environ.setdefault("AURALITH_ALLOW_INSECURE_COOKIES", "true")
    os.environ.setdefault("AURALITH_COOKIE_SECURE", "false")

    from alembic import command
    from alembic.config import Config

    _project_root = Path(__file__).resolve().parents[1]
    _config = Config(str(_project_root / "alembic.ini"))
    _config.set_main_option(
        "script_location", str(_project_root / "apps" / "api" / "migrations")
    )
    command.upgrade(_config, "head")

from apps.api.infrastructure.federation import audio
from apps.api.infrastructure.federation import items
from apps.api.models import Playlist, RemoteAudioGrant, Track, User
from apps.api.runtime import SessionLocal

BASE = datetime(2026, 1, 1, 12, 0, 0)
LISTENER = "b" * 32
INSTANCE = "instance-alpha"


@pytest.fixture()
def rows():
    """A real owner, playlist and track, so the grants point at real rows."""
    suffix = uuid.uuid4().hex[:10]
    with SessionLocal() as db:
        user = User(username=f"audio-{suffix}", password_hash="x", role="owner")
        db.add(user)
        db.flush()
        playlist = Playlist(user_id=user.id, name="Remote mix")
        db.add(playlist)
        db.flush()
        track = Track(
            user_id=user.id,
            title="Night drive",
            sha256=uuid.uuid4().hex,
            file_name="track.mp3",
            stored_path=f"{suffix}.mp3",
            mime_type="audio/mpeg",
        )
        db.add(track)
        db.flush()
        db.commit()
        ids = (user.id, playlist.id, track.id)
    yield ids
    with SessionLocal() as db:
        db.execute(delete(RemoteAudioGrant).where(RemoteAudioGrant.user_id == ids[0]))
        db.execute(delete(Track).where(Track.id == ids[2]))
        db.execute(delete(Playlist).where(Playlist.id == ids[1]))
        db.execute(delete(User).where(User.id == ids[0]))
        db.commit()


def _issue(ids, **overrides):
    user_id, playlist_id, track_id = ids
    options = {
        "user_id": user_id,
        "instance_id": INSTANCE,
        "listener_key": LISTENER,
        "playlist_id": playlist_id,
        "track_id": track_id,
        "now": BASE,
    }
    options.update(overrides)
    with SessionLocal() as db:
        return audio.issue(db, **options)


def _count_grants(ids) -> int:
    with SessionLocal() as db:
        return (
            db.scalar(
                select(func.count())
                .select_from(RemoteAudioGrant)
                .where(RemoteAudioGrant.user_id == ids[0])
            )
            or 0
        )


def test_a_token_is_opaque_and_only_its_digest_is_stored(rows):
    grant, token = _issue(rows)

    assert len(token) >= 40
    assert token != grant.token_hash
    assert grant.token_hash == audio.token_digest(token)
    assert len(grant.token_hash) == 64
    assert token not in grant.token_hash

    # Two grants never share a token, even for the same resource and instant.
    _, other = _issue(rows)
    assert other != token


def test_a_grant_resolves_only_for_its_own_token(rows):
    _, token = _issue(rows)

    with SessionLocal() as db:
        found = audio.find(db, token, now=BASE + timedelta(seconds=1))
        assert found is not None
        assert found.listener_key == LISTENER
        assert found.instance_id == INSTANCE
        assert found.requests == 0

        tampered = token[:-1] + ("A" if token[-1] != "A" else "B")
        assert audio.find(db, tampered, now=BASE) is None


@pytest.mark.parametrize("token", ["", "short", "x" * 10_000, " " * 40])
def test_malformed_tokens_are_refused_without_touching_the_table(rows, token):
    _issue(rows)

    with SessionLocal() as db:
        assert audio.find(db, token) is None


def test_a_grant_expires_at_its_deadline(rows):
    grant, token = _issue(rows, ttl_seconds=120)
    expires_at = grant.expires_at

    with SessionLocal() as db:
        assert audio.find(db, token, now=expires_at - timedelta(seconds=1)) is not None
        assert audio.find(db, token, now=expires_at) is None
        assert audio.claim_request(db, grant, now=expires_at) is False
        # An expired grant was not counted as a use.
        assert grant.requests == 0


def test_a_grant_stops_at_the_request_ceiling(rows):
    grant, _ = _issue(rows)

    with SessionLocal() as db:
        stored = db.get(RemoteAudioGrant, grant.id)
        stored.requests = audio.MAX_GRANT_REQUESTS - 1
        db.commit()

        assert audio.claim_request(db, stored, now=BASE) is True
        assert stored.requests == audio.MAX_GRANT_REQUESTS
        assert audio.claim_request(db, stored, now=BASE) is False
        assert stored.requests == audio.MAX_GRANT_REQUESTS


def test_stale_sessions_cannot_overrun_the_request_ceiling(rows):
    grant, _ = _issue(rows)
    with SessionLocal() as db:
        stored = db.get(RemoteAudioGrant, grant.id)
        stored.requests = audio.MAX_GRANT_REQUESTS - 1
        db.commit()

    # Both sessions observe the last available use before either claims it.
    with SessionLocal() as first_db, SessionLocal() as stale_db:
        first = first_db.get(RemoteAudioGrant, grant.id)
        stale = stale_db.get(RemoteAudioGrant, grant.id)
        assert first.requests == stale.requests == audio.MAX_GRANT_REQUESTS - 1

        assert audio.claim_request(first_db, first, now=BASE) is True
        assert audio.claim_request(stale_db, stale, now=BASE) is False

    with SessionLocal() as db:
        saved = db.get(RemoteAudioGrant, grant.id)
        assert saved.requests == audio.MAX_GRANT_REQUESTS


def test_reissuing_replaces_old_grants_for_the_same_resource(rows):
    issued = [_issue(rows)[1] for _ in range(audio.MAX_GRANTS_PER_RESOURCE + 2)]

    assert _count_grants(rows) == audio.MAX_GRANTS_PER_RESOURCE
    with SessionLocal() as db:
        assert audio.find(db, issued[0], now=BASE) is None
        assert audio.find(db, issued[-1], now=BASE) is not None


def test_grants_for_different_listeners_do_not_displace_each_other(rows):
    first, _ = _issue(rows, listener_key="a" * 32)
    second, _ = _issue(rows, listener_key="c" * 32)

    with SessionLocal() as db:
        assert db.get(RemoteAudioGrant, first.id) is not None
        assert db.get(RemoteAudioGrant, second.id) is not None


def test_a_grant_needs_exactly_one_resource(rows):
    user_id, playlist_id, track_id = rows
    with SessionLocal() as db:
        with pytest.raises(ValueError):
            audio.issue(
                db,
                user_id=user_id,
                instance_id=INSTANCE,
                listener_key=LISTENER,
                track_id=track_id,
            )
        with pytest.raises(ValueError):
            audio.issue(
                db,
                user_id=user_id,
                instance_id=INSTANCE,
                listener_key=LISTENER,
                track_id=track_id,
                playlist_id=playlist_id,
                library_owner_key="a" * 32,
            )
        with pytest.raises(ValueError):
            audio.issue(
                db,
                user_id=user_id,
                instance_id=INSTANCE,
                listener_key=LISTENER,
                track_id=track_id,
                playlist_id=playlist_id,
                item_share_id=1,
            )


def test_item_keys_identify_one_track_or_album():
    assert items.track_key(7) == "track:7"
    assert items.album_key("Blue", "Ana") == items.album_key(" blue ", " ANA ")
    assert items.album_key("Blue", "Ana") != items.album_key("Blue", "Beto")


def test_a_library_grant_keeps_its_playlist_grant(rows):
    _, playlist_token = _issue(rows)
    with SessionLocal() as db:
        _, library_token = audio.issue(
            db,
            user_id=rows[0],
            instance_id=INSTANCE,
            listener_key=LISTENER,
            track_id=rows[2],
            library_owner_key="a" * 32,
            now=BASE,
        )

    with SessionLocal() as db:
        playlist = audio.find(db, playlist_token, now=BASE)
        library = audio.find(db, library_token, now=BASE)
        assert playlist is not None and playlist.playlist_id is not None
        assert playlist.library_owner_key is None
        assert library is not None and library.playlist_id is None
        assert library.library_owner_key == "a" * 32


def test_pruning_drops_grants_expired_beyond_retention(rows):
    _, stale_token = _issue(
        rows,
        now=BASE - timedelta(seconds=audio.EXPIRED_RETENTION_SECONDS + 180),
    )
    _, fresh_token = _issue(rows)

    with SessionLocal() as db:
        # Look the stale grant up by digest: SQLite may reuse the deleted row id.
        assert (
            db.scalar(
                select(RemoteAudioGrant).where(
                    RemoteAudioGrant.token_hash == audio.token_digest(stale_token)
                )
            )
            is None
        )
        assert audio.find(db, stale_token, now=BASE) is None
        assert audio.find(db, fresh_token, now=BASE) is not None
    assert fresh_token != stale_token


def test_the_ttl_is_clamped_to_the_configured_window(monkeypatch):
    monkeypatch.setenv("AURALITH_ENV", "development")
    monkeypatch.setenv(audio.GRANT_TTL_ENV, "1")
    assert audio.grant_ttl_seconds() == 1

    monkeypatch.setenv("AURALITH_ENV", "production")
    monkeypatch.setenv(audio.GRANT_TTL_ENV, "1")
    assert audio.grant_ttl_seconds() == audio.MIN_GRANT_TTL_SECONDS

    monkeypatch.setenv(audio.GRANT_TTL_ENV, "100000")
    assert audio.grant_ttl_seconds() == audio.MAX_GRANT_TTL_SECONDS

    monkeypatch.setenv(audio.GRANT_TTL_ENV, "not-a-number")
    assert audio.grant_ttl_seconds() == audio.DEFAULT_GRANT_TTL_SECONDS

    monkeypatch.delenv(audio.GRANT_TTL_ENV)
    assert audio.grant_ttl_seconds() == audio.DEFAULT_GRANT_TTL_SECONDS


def test_the_wire_paths_stay_under_one_prefix():
    assert audio.GRANT_PATH.startswith(audio.STREAM_PREFIX)
    assert audio.GRANT_PATH != audio.STREAM_PREFIX


def test_audio_tokens_are_redacted_from_access_logs():
    assert (
        audio.redact_stream_path("/api/federation/audio/secret-token")
        == "/api/federation/audio/<redacted>"
    )
    # The grant endpoint is a name, not a bearer token.
    assert (
        audio.redact_stream_path("/api/federation/audio/grant")
        == "/api/federation/audio/grant"
    )
    assert audio.redact_stream_path("/api/tracks/1/stream") == "/api/tracks/1/stream"

    record = logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        "",
        0,
        '%s - "%s %s HTTP/%s" %s',
        ("127.0.0.1:1", "GET", "/api/federation/audio/secret-token", "1.1", 206),
        None,
    )
    assert audio.AccessLogFilter().filter(record) is True
    assert "secret-token" not in str(record.args)
    assert "<redacted>" in str(record.args)
