"""Balanced storage across quotas and standby database mirroring."""

import json

import pytest
from sqlalchemy import select

from apps.api.infrastructure.database.mirror import DatabaseMirror
from apps.api.infrastructure.database.sqlalchemy_provider import SQLAlchemyDatabaseProvider
from apps.api.infrastructure.storage.composite import MultiStorageProvider
from apps.api.infrastructure.storage.factory import build_storage_provider
from apps.api.infrastructure.storage.local import LocalStorageProvider
from apps.api.models import Base, Track, User


class CountingProvider:
    """Local provider that can simulate a full quota and records uploads."""

    def __init__(self, root, full=False):
        self.inner = LocalStorageProvider(root)
        self.full = full
        self.uploaded: list[str] = []

    def upload(self, key, content, content_type):
        if self.full:
            raise OSError("quota exceeded")
        self.uploaded.append(key)
        return self.inner.upload(key, content, content_type)

    def open(self, key, start=None, end=None):
        return self.inner.open(key, start=start, end=end)

    def size(self, key):
        return self.inner.size(key)

    def exists(self, key):
        return self.inner.exists(key)

    def delete(self, key):
        self.inner.delete(key)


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


def test_mirror_refuses_the_primary_as_standby(mirrored_databases):
    primary, _, primary_url, _ = mirrored_databases

    with pytest.raises(RuntimeError, match="different database"):
        DatabaseMirror(primary, primary_url)
