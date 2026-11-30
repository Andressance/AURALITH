"""Balanced storage across quotas and standby database mirroring."""

import json

import pytest
from sqlalchemy import select

from apps.api.infrastructure.database.mirror import DatabaseMirror, sequence_reset_sql
from apps.api.infrastructure.database.sqlalchemy_provider import SQLAlchemyDatabaseProvider
from apps.api.infrastructure.storage.composite import MultiStorageProvider
from apps.api.infrastructure.storage.factory import build_storage_provider
from apps.api.infrastructure.storage.local import LocalStorageProvider
from apps.api.models import Base, InstanceSetting, Track, User


class CountingProvider:
    """Local provider that can simulate a full quota and records uploads."""

    def __init__(self, root, full=False):
        self.inner = LocalStorageProvider(root)
        self.full = full
        self.unavailable = False
        self.uploaded: list[str] = []
        self.opened: list[str] = []

    def upload(self, key, content, content_type):
        if self.full:
            raise OSError("quota exceeded")
        self.uploaded.append(key)
        return self.inner.upload(key, content, content_type)

    def open(self, key, start=None, end=None):
        self.opened.append(key)
        return self.inner.open(key, start=start, end=end)

    def size(self, key):
        return self.inner.size(key)

    def exists(self, key):
        if self.unavailable:
            raise OSError("backend unavailable")
        return self.inner.exists(key)

    def delete(self, key):
        self.inner.delete(key)


class SigningProvider(CountingProvider):
    """Backend that can hand out a direct-download URL, like Neon or Supabase."""

    def __init__(self, root, base):
        super().__init__(root)
        self.base = base

    def signed_url(self, key, expires_in=3600):
        return f"{self.base}/{key}?expires={expires_in}"


def test_balance_splits_uploads_between_backends(tmp_path):
    first = CountingProvider(tmp_path / "a")
    second = CountingProvider(tmp_path / "b")
    storage = MultiStorageProvider(
        [first, second], mode="balance", labels=["neon", "supabase"]
    )

    for index in range(6):
        storage.upload(f"tracks/{index}.mp3", b"audio", "audio/mpeg")

    assert len(first.uploaded) == 3
    assert len(second.uploaded) == 3
    assert storage.usage() == {"neon": 3, "supabase": 3}


def test_balance_seeds_from_the_existing_library(tmp_path):
    first = CountingProvider(tmp_path / "a")
    second = CountingProvider(tmp_path / "b")
    storage = MultiStorageProvider(
        [first, second], mode="balance", labels=["neon", "supabase"]
    )
    storage.seed({"neon": 40, "supabase": 2})

    storage.upload("tracks/next.mp3", b"audio", "audio/mpeg")

    assert second.uploaded == ["tracks/next.mp3"]
    assert first.uploaded == []


def test_balance_moves_to_the_next_backend_when_one_is_full(tmp_path):
    full = CountingProvider(tmp_path / "a", full=True)
    healthy = CountingProvider(tmp_path / "b")
    storage = MultiStorageProvider(
        [full, healthy], mode="balance", labels=["neon", "supabase"]
    )

    key = storage.upload("tracks/full.mp3", b"audio", "audio/mpeg")

    assert key == "tracks/full.mp3"
    assert healthy.uploaded == ["tracks/full.mp3"]
    assert storage.usage()["neon"] == 0
    assert storage.usage()["supabase"] == 1


def test_balance_reads_the_copy_from_whichever_backend_has_it(tmp_path):
    first = CountingProvider(tmp_path / "a")
    second = CountingProvider(tmp_path / "b")
    storage = MultiStorageProvider(
        [first, second], mode="balance", labels=["neon", "supabase"]
    )
    storage.seed({"neon": 5, "supabase": 0})
    storage.upload("tracks/only-supabase.mp3", b"payload", "audio/mpeg")

    with storage.open("tracks/only-supabase.mp3", start=0, end=6) as stream:
        assert stream.read() == b"payload"
    assert storage.size("tracks/only-supabase.mp3") == 7


def test_prefer_starts_the_read_at_the_recorded_backend(tmp_path):
    first = CountingProvider(tmp_path / "a")
    second = CountingProvider(tmp_path / "b")
    storage = MultiStorageProvider(
        [first, second], mode="balance", labels=["neon", "supabase"]
    )
    storage.seed({"neon": 5, "supabase": 0})
    storage.upload("tracks/on-supabase.mp3", b"payload", "audio/mpeg")

    # A restarted API has no read hints of its own and gets them from the row.
    fresh = MultiStorageProvider(
        [first, second], mode="balance", labels=["neon", "supabase"]
    )
    fresh.prefer("tracks/on-supabase.mp3", "supabase")
    with fresh.open("tracks/on-supabase.mp3") as stream:
        assert stream.read() == b"payload"

    assert first.opened == []
    assert second.opened == ["tracks/on-supabase.mp3"]


def test_signed_url_comes_from_the_backend_that_holds_the_song(tmp_path):
    first = SigningProvider(tmp_path / "a", "https://neon.example")
    second = SigningProvider(tmp_path / "b", "https://supabase.example")
    storage = MultiStorageProvider(
        [first, second], mode="balance", labels=["neon", "supabase"]
    )
    storage.seed({"neon": 3, "supabase": 0})
    storage.upload("tracks/direct.mp3", b"audio", "audio/mpeg")

    url = storage.signed_url("tracks/direct.mp3", 600)

    assert url == "https://supabase.example/tracks/direct.mp3?expires=600"


def test_signed_url_skips_a_backend_that_cannot_serve(tmp_path):
    first = SigningProvider(tmp_path / "a", "https://neon.example")
    second = SigningProvider(tmp_path / "b", "https://supabase.example")
    storage = MultiStorageProvider(
        [first, second], mode="mirror", labels=["neon", "supabase"]
    )
    storage.upload("tracks/copied.mp3", b"audio", "audio/mpeg")
    # The track row says Neon, which has since hit its quota.
    storage.prefer("tracks/copied.mp3", "neon")
    first.unavailable = True

    url = storage.signed_url("tracks/copied.mp3", 600)

    assert url == "https://supabase.example/tracks/copied.mp3?expires=600"


def test_signed_url_is_none_when_no_backend_can_sign(tmp_path):
    storage = MultiStorageProvider(
        [CountingProvider(tmp_path / "a"), CountingProvider(tmp_path / "b")],
        mode="mirror",
    )
    storage.upload("tracks/local.mp3", b"audio", "audio/mpeg")

    assert storage.signed_url("tracks/local.mp3", 600) is None


def test_signed_url_is_none_when_every_backend_fails(tmp_path):
    first = SigningProvider(tmp_path / "a", "https://neon.example")
    second = SigningProvider(tmp_path / "b", "https://supabase.example")
    storage = MultiStorageProvider(
        [first, second], mode="mirror", labels=["neon", "supabase"]
    )
    storage.upload("tracks/down.mp3", b"audio", "audio/mpeg")
    first.unavailable = True
    second.unavailable = True

    assert storage.signed_url("tracks/down.mp3", 600) is None


def test_move_copies_to_the_target_and_removes_the_other_copies(tmp_path):
    first = CountingProvider(tmp_path / "a")
    second = CountingProvider(tmp_path / "b")
    storage = MultiStorageProvider(
        [first, second], mode="mirror", labels=["neon", "supabase"]
    )
    storage.upload("tracks/move.mp3", b"mirrored-audio", "audio/mpeg")
    assert first.inner.exists("tracks/move.mp3")
    assert second.inner.exists("tracks/move.mp3")
    storage.seed({"neon": 30, "supabase": 1})

    label = storage.move("tracks/move.mp3", 0)

    assert label == "neon"
    assert first.inner.exists("tracks/move.mp3")
    assert not second.inner.exists("tracks/move.mp3")
    assert storage.usage()["neon"] == 31
    assert storage.usage()["supabase"] == 0


def test_set_mode_switches_between_copies_and_a_split(tmp_path):
    first = CountingProvider(tmp_path / "a")
    second = CountingProvider(tmp_path / "b")
    storage = MultiStorageProvider(
        [first, second], mode="mirror", labels=["neon", "supabase"]
    )
    storage.upload("tracks/copy.mp3", b"audio", "audio/mpeg")
    assert first.uploaded == ["tracks/copy.mp3"]
    assert second.uploaded == ["tracks/copy.mp3"]

    storage.set_mode("balance")
    first.uploaded.clear()
    second.uploaded.clear()
    storage.upload("tracks/split.mp3", b"audio", "audio/mpeg")

    assert storage.mode == "balance"
    assert len(first.uploaded) + len(second.uploaded) == 1
    with pytest.raises(RuntimeError, match="Unknown storage mode"):
        storage.set_mode("copies")


def test_factory_reads_the_balance_mode(tmp_path, monkeypatch):
    monkeypatch.setenv(
        "AURALITH_STORAGE_PROVIDERS",
        json.dumps(
            [
                {"type": "local", "root": str(tmp_path / "one")},
                {"type": "local", "root": str(tmp_path / "two")},
            ]
        ),
    )
    monkeypatch.setenv("AURALITH_STORAGE_MODE", "balance")

    storage = build_storage_provider(tmp_path / "default")

    assert isinstance(storage, MultiStorageProvider)
    assert storage.mode == "balance"
    assert storage.labels == ["local", "local-2"]
    storage.upload("tracks/one.mp3", b"audio", "audio/mpeg")
    assert (tmp_path / "one" / "tracks" / "one.mp3").is_file()
    assert not (tmp_path / "two" / "tracks" / "one.mp3").exists()


@pytest.fixture()
def mirrored_databases(tmp_path):
    primary_url = f"sqlite:///{tmp_path / 'primary.db'}"
    standby_url = f"sqlite:///{tmp_path / 'standby.db'}"
    primary = SQLAlchemyDatabaseProvider(primary_url)
    standby = SQLAlchemyDatabaseProvider(standby_url)
    Base.metadata.create_all(primary.engine)
    Base.metadata.create_all(standby.engine)
    return primary, standby, primary_url, standby_url


def test_mirror_copies_rows_and_removals(mirrored_databases):
    primary, standby, _, standby_url = mirrored_databases
    with primary.sessions() as db:
        user = User(username="owner", password_hash="hash", role="owner")
        db.add(user)
        db.commit()
        db.add(
            Track(
                user_id=user.id,
                title="Canción",
                sha256="digest",
                file_name="song.mp3",
                stored_path="abc.mp3",
                storage_provider="neon",
                mime_type="audio/mpeg",
            )
        )
        db.commit()

    mirror = DatabaseMirror(primary, standby_url, interval_seconds=0)
    result = mirror.sync()

    assert result["ok"] is True
    with standby.sessions() as db:
        assert [user.username for user in db.scalars(select(User))] == ["owner"]
        track = db.scalar(select(Track))
        assert track.title == "Canción"
        assert track.storage_provider == "neon"

    with primary.sessions() as db:
        track = db.scalar(select(Track))
        db.delete(track)
        db.commit()

    mirror.sync()

    with standby.sessions() as db:
        assert db.scalars(select(Track)).all() == []
        assert db.scalars(select(User)).all() != []


def test_sequence_reset_only_covers_integer_keys():
    statement = sequence_reset_sql(Track.__table__)

    assert statement is not None
    assert "pg_get_serial_sequence('\"tracks\"', 'id')" in statement
    assert "MAX(id)" in statement
    # A text primary key (instance settings) has no sequence to advance.
    assert sequence_reset_sql(InstanceSetting.__table__) is None


def test_mirror_refuses_the_primary_as_standby(mirrored_databases):
    primary, _, primary_url, _ = mirrored_databases

    with pytest.raises(RuntimeError, match="different database"):
        DatabaseMirror(primary, primary_url)
