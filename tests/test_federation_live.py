"""Federation across two real Auralith instances on loopback.

These tests start two uvicorn processes with separate databases (see
``tests/federation_harness.py``), so pairing, signatures and unpairing are proven
over real sockets instead of inside one process. Set ``AURALITH_FEDERATION_LIVE=0``
to skip them.
"""

import hashlib
import json
import os
import secrets
import sqlite3
import time
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from apps.api.infrastructure.federation import library as library_wire
from apps.api.infrastructure.federation import playlists as playlist_wire
from apps.api.infrastructure.federation import signing
from tests.federation_harness import (
    AUDIO_GRANT_TTL_SECONDS,
    Cluster,
    signed_post,
)

pytestmark = [
    pytest.mark.federation_live,
    pytest.mark.skipif(
        os.getenv("AURALITH_FEDERATION_LIVE", "1").strip().lower() in {"0", "false", "no"},
        reason="AURALITH_FEDERATION_LIVE=0 skips the two-instance federation suite",
    ),
]


@pytest.fixture(scope="module")
def cluster(tmp_path_factory):
    with Cluster(tmp_path_factory.mktemp("federation-live")) as running:
        yield running


@pytest.fixture(autouse=True)
def clean_federation(cluster):
    """Every test starts and ends with no peers, in federated mode."""
    cluster.reset()
    yield
    cluster.reset()


def _pair(alpha, bravo):
    """Ask to pair, then accept on the other side, as both owners would."""
    response = alpha.post("/api/federation/instances", json={"url": bravo.base_url})
    assert response.status_code == 201, response.text
    pending = bravo.get("/api/federation/requests").json()["requests"]
    assert [row["instance_id"] for row in pending] == [alpha.instance_id]
    accepted = bravo.post(f"/api/federation/requests/{alpha.instance_id}/accept")
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["verified"] is True
    return accepted.json()


def test_an_unknown_instance_waits_for_the_owner_to_accept(cluster):
    alpha, bravo = cluster.instances
    assert alpha.instance_id != bravo.instance_id

    requested = alpha.post("/api/federation/instances", json={"url": bravo.base_url})
    assert requested.status_code == 201, requested.text
    created = requested.json()
    assert created["pairing"]["mode"] == "symmetric"
    assert created["pairing"]["paired"] is False
    assert created["status"] == "discovered"
    assert "secret" not in created

    # Until the owner accepts, the requester is not a peer and cannot sign.
    assert bravo.get("/api/federation").json()["instances"] == []
    pending = bravo.get("/api/federation/requests").json()["requests"]
    assert [row["instance_id"] for row in pending] == [alpha.instance_id]
    assert pending[0]["name"] == "Auralith alpha"

    accepted = bravo.post(f"/api/federation/requests/{alpha.instance_id}/accept")
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["verified"] is True
    assert accepted.json()["status"] == "paired"

    on_alpha = alpha.get("/api/federation").json()
    assert [row["instance_id"] for row in on_alpha["instances"]] == [bravo.instance_id]
    assert on_alpha["instances"][0]["status"] == "paired"
    on_bravo = bravo.get("/api/federation").json()
    assert [row["instance_id"] for row in on_bravo["instances"]] == [alpha.instance_id]
    assert on_bravo["instances"][0]["status"] == "paired"
    assert on_bravo["instances"][0]["has_secret"] is True
    assert on_bravo["requests"] == []


def test_both_sides_hold_the_same_secret_after_pairing(cluster):
    alpha, bravo = cluster.instances
    _pair(alpha, bravo)

    assert alpha.remote_secret(bravo.instance_id) == bravo.remote_secret(alpha.instance_id)


def test_both_sides_can_sign_requests_and_replays_are_refused(cluster):
    alpha, bravo = cluster.instances
    _pair(alpha, bravo)
    secret = alpha.remote_secret(bravo.instance_id)

    body = b"{}"
    headers = signing.signature_headers(
        secret, bravo.instance_id, "POST", "/api/federation/verify", body
    )
    # Bravo signs and calls alpha, which is where bravo is a known peer.
    first = alpha.client.post(
        "/api/federation/verify",
        content=body,
        headers={**headers, "Content-Type": "application/json"},
    )
    assert first.status_code == 200, first.text

    replay = alpha.client.post(
        "/api/federation/verify",
        content=body,
        headers={**headers, "Content-Type": "application/json"},
    )
    assert replay.status_code == 409

    # The other direction uses the same secret and its own nonce.
    assert signed_post(bravo, "/api/federation/verify", secret, alpha.instance_id).status_code == 200


def test_a_pairing_request_with_a_bad_proof_is_refused(cluster):
    alpha, bravo = cluster.instances
    timestamp = int(time.time())
    payload = {
        "instance_id": alpha.instance_id,
        "base_url": alpha.base_url,
        "name": "Impostor",
        "secret": "s" * 40,
        "timestamp": timestamp,
        "nonce": secrets.token_urlsafe(18),
        "proof": "0" * 64,
    }

    response = bravo.post("/api/federation/pair", json=payload)

    assert response.status_code == 401
    assert bravo.get("/api/federation").json()["instances"] == []
    assert bravo.get("/api/federation/requests").json()["requests"] == []


def test_a_pairing_request_cannot_claim_another_instance_id(cluster):
    alpha, bravo = cluster.instances
    secret = "c" * 40
    timestamp = int(time.time())
    nonce = secrets.token_urlsafe(18)
    fake_id = "f" * 32
    payload = {
        "instance_id": fake_id,
        "base_url": alpha.base_url,
        "name": "Impostor",
        "secret": secret,
        "timestamp": timestamp,
        "nonce": nonce,
        "proof": signing.pairing_proof(secret, fake_id, alpha.base_url, timestamp, nonce),
    }

    response = bravo.post("/api/federation/pair", json=payload)

    assert response.status_code == 400
    assert "not the one" in response.json()["detail"]
    assert bravo.get("/api/federation").json()["instances"] == []
    assert bravo.get("/api/federation/requests").json()["requests"] == []


def test_a_private_instance_cannot_be_paired_with(cluster):
    alpha, bravo = cluster.instances
    assert bravo.post("/api/federation/settings", json={"mode": "private"}).status_code == 200

    response = alpha.post("/api/federation/instances", json={"url": bravo.base_url})

    assert response.status_code == 400
    assert alpha.get("/api/federation").json()["instances"] == []


def test_a_fake_instance_cannot_evict_a_legitimate_peer(cluster):
    alpha, bravo = cluster.instances
    _pair(alpha, bravo)
    before = [
        row["instance_id"] for row in bravo.get("/api/federation").json()["instances"]
    ]
    assert before == [alpha.instance_id]

    stranger = cluster.stranger
    assert stranger is not None

    # Eight fake identities, each one "verified" by its own server. Churn can only
    # add queue entries: none of them becomes a peer, so none can displace alpha.
    for index in range(8):
        instance_id = f"stranger{index:04d}"
        response = bravo.post(
            "/api/federation/pair", json=stranger.pair_payload(instance_id)
        )
        assert response.status_code == 201, response.text
        assert response.json()["status"] == "pending"
        assert response.json()["verified"] is False

    after = [
        row["instance_id"] for row in bravo.get("/api/federation").json()["instances"]
    ]
    assert after == before
    assert alpha.instance_id not in [
        row["instance_id"]
        for row in bravo.get("/api/federation/requests").json()["requests"]
    ]

    # The legitimate pair is still alive, not just present in a list.
    secret = alpha.remote_secret(bravo.instance_id)
    assert (
        signed_post(bravo, "/api/federation/verify", secret, alpha.instance_id).status_code
        == 200
    )


def _request_friendship(alpha, bravo):
    """Ask for a remote friendship and accept it, when the pair already exists."""
    sent = alpha.post("/api/friends/remote", json={"handle": f"owner@{bravo.base_url}"})
    assert sent.status_code == 200, sent.text
    incoming = bravo.get("/api/friends").json()["remote"]["incoming"][0]
    accepted = bravo.post(f"/api/friends/remote/{incoming['request_id']}/accept")
    assert accepted.status_code == 200, accepted.text


def _befriend(alpha, bravo):
    """Pair and accept a remote friendship, as both owners would."""
    _pair(alpha, bravo)
    _request_friendship(alpha, bravo)


def _insert_track(instance, playlist_id=None, title="Night drive", artist="Auralith", album=None):
    """Add a track the way an upload would, straight into the test instance."""
    with sqlite3.connect(instance.data_dir / "instance.db", timeout=10) as db:
        cursor = db.execute(
            "INSERT INTO tracks (user_id, title, artist, album, sha256, file_name, "
            "stored_path, mime_type) VALUES (1, ?, ?, ?, ?, ?, ?, ?)",
            (
                title,
                artist,
                album,
                secrets.token_hex(32),
                "track.mp3",
                "music/track.mp3",
                "audio/mpeg",
            ),
        )
        track_id = int(cursor.lastrowid)
        if playlist_id is not None:
            db.execute(
                "INSERT INTO playlist_tracks (playlist_id, track_id, position) "
                "VALUES (?, ?, 0)",
                (playlist_id, track_id),
            )
        db.commit()
    return track_id


def _insert_audio(
    instance, playlist_id, payload=None, title="Night drive", artist="Auralith", album=None
):
    """Insert a track with real bytes, so its stream can be compared."""
    payload = payload or (b"ID3" + bytes(range(256)) * 8)
    stored = f"audio/{secrets.token_hex(8)}.mp3"
    path = instance.data_dir / "music" / stored
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    with sqlite3.connect(instance.data_dir / "instance.db", timeout=10) as db:
        cursor = db.execute(
            "INSERT INTO tracks (user_id, title, artist, album, sha256, file_name, "
            "stored_path, mime_type) VALUES (1, ?, ?, ?, ?, ?, ?, ?)",
            (
                title,
                artist,
                album,
                secrets.token_hex(32),
                "track.mp3",
                stored,
                "audio/mpeg",
            ),
        )
        track_id = int(cursor.lastrowid)
        if playlist_id is not None:
            db.execute(
                "INSERT INTO playlist_tracks (playlist_id, track_id, position) "
                "VALUES (?, ?, 0)",
                (playlist_id, track_id),
            )
        db.commit()
    return track_id, payload


def _share_audio_playlist(source, target, name):
    playlist = source.post("/api/playlists", json={"name": name}).json()
    track_id, payload = _insert_audio(source, playlist["id"], title=f"{name} track")
    shared = source.post(
        f"/api/playlists/{playlist['id']}/remote-shares",
        json={"handle": f"owner@{target.base_url}"},
    )
    assert shared.status_code == 200, shared.text
    return playlist, track_id, payload, shared.json()["shares"][0]


def _track_count(instance) -> int:
    with sqlite3.connect(instance.data_dir / "instance.db") as db:
        return int(db.execute("select count(*) from tracks").fetchone()[0])


def _stored_files(instance) -> set[str]:
    root = instance.data_dir / "music"
    return {str(path) for path in root.rglob("*") if path.is_file()}


def _federation_key(instance, username="owner") -> str:
    """The opaque key another instance addresses one of this instance's users by."""
    with sqlite3.connect(instance.data_dir / "instance.db") as db:
        row = db.execute(
            "SELECT federation_key FROM users WHERE username = ?", (username,)
        ).fetchone()
    assert row and row[0], f"{instance.name} has no key for {username}"
    return str(row[0])


def _set_remote_friendship_status(instance, remote_key, status) -> None:
    with sqlite3.connect(instance.data_dir / "instance.db") as db:
        db.execute(
            "UPDATE remote_friendships SET status = ? WHERE remote_key = ?",
            (status, remote_key),
        )
        db.commit()


def _guest_client(instance, username="guest-profile") -> httpx.Client:
    """A second local account, with a session like the login route would make."""
    token = secrets.token_hex(24)
    expires = (
        datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=1)
    ).isoformat(sep=" ")
    with sqlite3.connect(instance.data_dir / "instance.db") as db:
        cursor = db.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (?, 'x', 'guest')",
            (username,),
        )
        db.execute(
            "INSERT INTO sessions (user_id, token_hash, expires_at) VALUES (?, ?, ?)",
            (cursor.lastrowid, hashlib.sha256(token.encode()).hexdigest(), expires),
        )
        db.commit()
    return httpx.Client(
        base_url=instance.base_url,
        timeout=10,
        headers={"Authorization": f"Bearer {token}"},
    )


def _remote_features(instance) -> list[str]:
    with sqlite3.connect(instance.data_dir / "instance.db") as db:
        row = db.execute("SELECT features FROM remote_instances").fetchone()
    return json.loads(row[0] or "[]")


def _set_remote_features(instance, features) -> None:
    with sqlite3.connect(instance.data_dir / "instance.db") as db:
        db.execute(
            "UPDATE remote_instances SET features = ?", (json.dumps(features),)
        )
        db.commit()


def _share_key(instance, playlist_id) -> str:
    """The remote account's federation key recorded on the source's share row."""
    with sqlite3.connect(instance.data_dir / "instance.db") as db:
        row = db.execute(
            "SELECT remote_key FROM remote_playlist_shares WHERE playlist_id = ?",
            (playlist_id,),
        ).fetchone()
    assert row, "the playlist is not shared"
    return str(row[0])


def _stream_url(listener, entry_id, track_id):
    granted = listener.post(
        f"/api/remote-playlists/{entry_id}/tracks/{track_id}/stream-url"
    )
    assert granted.status_code == 200, granted.text
    return granted.json()["stream_url"]


def _wait_for(predicate, message, timeout=30.0):
    """Poll a condition that a background retry changes a second or two later."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if predicate():
                return
        except (httpx.HTTPError, IndexError, KeyError):
            pass
        time.sleep(0.5)
    raise AssertionError(message)


def _share_playlist(source, target, name):
    playlist = source.post("/api/playlists", json={"name": name}).json()
    _insert_track(source, playlist["id"], title=f"{name} track")
    shared = source.post(
        f"/api/playlists/{playlist['id']}/remote-shares",
        json={"handle": f"owner@{target.base_url}"},
    )
    assert shared.status_code == 200, shared.text
    return playlist, shared.json()["shares"][0]


def _share_library(source, target, allow_audio=False):
    """Grant one remote friend read-only access to the whole library.

    Audio is a separate switch and defaults off, exactly as an owner who only
    shared metadata would expect.
    """
    shared = source.post(
        "/api/remote-library/shares",
        json={
            "handle": f"owner@{target.base_url}",
            "allow_audio": allow_audio,
        },
    )
    assert shared.status_code == 200, shared.text
    assert shared.json()["result"] == "shared"
    return shared.json()["shares"][0]


def _only_library(listener) -> dict:
    entries = listener.get("/api/remote-library").json()
    assert len(entries) == 1, entries
    return entries[0]


def _library_stream_url(listener, entry_id, track_id):
    granted = listener.post(
        f"/api/remote-library/{entry_id}/tracks/{track_id}/stream-url"
    )
    assert granted.status_code == 200, granted.text
    return granted.json()["stream_url"]


def _share_item(source, target, **choice):
    """Share one track or one album with the target instance's owner."""
    shared = source.post(
        "/api/remote-item-shares",
        json={"handle": f"owner@{target.base_url}", **choice},
    )
    assert shared.status_code == 200, shared.text
    assert shared.json()["result"] == "shared"
    return shared.json()["shares"][0]


def _only_item(listener) -> dict:
    entries = listener.get("/api/remote-items").json()
    assert len(entries) == 1, entries
    return entries[0]


def _item_stream_url(listener, entry_id, track_id):
    granted = listener.post(
        f"/api/remote-items/{entry_id}/tracks/{track_id}/stream-url"
    )
    assert granted.status_code == 200, granted.text
    return granted.json()["stream_url"]


def _own_key(instance) -> str:
    """This instance's federation key for its own owner account."""
    with sqlite3.connect(instance.data_dir / "instance.db", timeout=10) as db:
        row = db.execute(
            "SELECT federation_key FROM users WHERE id = 1"
        ).fetchone()
    assert row and row[0], "the owner has no federation key yet"
    return str(row[0])


def _hide_track(instance, track_id: int) -> None:
    with sqlite3.connect(instance.data_dir / "instance.db", timeout=10) as db:
        db.execute(
            "INSERT INTO hidden_tracks (user_id, track_id) VALUES (1, ?)",
            (track_id,),
        )
        db.commit()


def _assert_remote_playlists_gone(alpha, bravo, alpha_playlist, bravo_playlist):
    assert alpha.get("/api/remote-playlists").json() == []
    assert bravo.get("/api/remote-playlists").json() == []
    assert alpha.get(
        f"/api/playlists/{alpha_playlist['id']}/remote-shares"
    ).json()["shares"] == []
    assert bravo.get(
        f"/api/playlists/{bravo_playlist['id']}/remote-shares"
    ).json()["shares"] == []


def test_blocking_a_remote_friend_revokes_playlists_in_both_directions(cluster):
    alpha, bravo = cluster.instances
    _befriend(alpha, bravo)
    alpha_playlist, _ = _share_playlist(alpha, bravo, "Alpha mix")
    bravo_playlist, _ = _share_playlist(bravo, alpha, "Bravo mix")
    assert [row["name"] for row in bravo.get("/api/remote-playlists").json()] == [
        "Alpha mix"
    ]
    assert [row["name"] for row in alpha.get("/api/remote-playlists").json()] == [
        "Bravo mix"
    ]

    friend = alpha.get("/api/friends").json()["remote"]["friends"][0]
    blocked = alpha.post(f"/api/friends/remote/{friend['request_id']}/block")

    assert blocked.status_code == 200
    _assert_remote_playlists_gone(alpha, bravo, alpha_playlist, bravo_playlist)


def test_removing_a_remote_friend_revokes_playlists_in_both_directions(cluster):
    alpha, bravo = cluster.instances
    _befriend(alpha, bravo)
    alpha_playlist, _ = _share_playlist(alpha, bravo, "Alpha mix")
    bravo_playlist, _ = _share_playlist(bravo, alpha, "Bravo mix")

    friend = alpha.get("/api/friends").json()["remote"]["friends"][0]
    removed = alpha.delete(f"/api/friends/remote/{friend['request_id']}")

    assert removed.status_code == 200
    _assert_remote_playlists_gone(alpha, bravo, alpha_playlist, bravo_playlist)


def test_remote_playlist_is_shared_read_only_and_revoked(cluster):
    alpha, bravo = cluster.instances
    _befriend(alpha, bravo)

    playlist = alpha.post("/api/playlists", json={"name": "Road trip"}).json()
    _insert_track(alpha, playlist["id"])

    shared = alpha.post(
        f"/api/playlists/{playlist['id']}/remote-shares",
        json={"handle": f"owner@{bravo.base_url}"},
    )
    assert shared.status_code == 200, shared.text
    assert shared.json()["result"] == "shared"
    assert [row["user"]["username"] for row in shared.json()["shares"]] == ["owner"]

    listing = bravo.get("/api/remote-playlists").json()
    assert [row["name"] for row in listing] == ["Road trip"]
    entry = listing[0]
    assert entry["track_count"] == 1
    assert entry["role"] == "viewer"
    assert entry["instance"]["name"] == "Auralith alpha"
    assert entry["owner"]["username"] == "owner"

    detail = bravo.get(f"/api/remote-playlists/{entry['id']}").json()
    assert [track["title"] for track in detail["tracks"]] == ["Night drive"]
    assert bravo.post(f"/api/remote-playlists/{entry['id']}/refresh").status_code == 200

    # A change on the source is pushed to the reference, without asking.
    second = _insert_track(alpha, title="Second wind")
    assert alpha.post(
        f"/api/playlists/{playlist['id']}/tracks/{second}"
    ).status_code == 200
    assert bravo.get("/api/remote-playlists").json()[0]["track_count"] == 2

    assert alpha.delete(
        f"/api/playlists/{playlist['id']}/remote-shares/"
        f"{shared.json()['shares'][0]['share_id']}"
    ).status_code == 200
    assert bravo.get("/api/remote-playlists").json() == []

    # Deleting the source playlist also withdraws the remote reference.
    again = alpha.post(
        f"/api/playlists/{playlist['id']}/remote-shares",
        json={"handle": f"owner@{bravo.base_url}"},
    )
    assert again.status_code == 200
    assert bravo.get("/api/remote-playlists").json()
    assert alpha.delete(f"/api/playlists/{playlist['id']}").status_code == 200
    assert bravo.get("/api/remote-playlists").json() == []


def test_public_playlist_is_discoverable_addable_and_restricted_when_private(cluster):
    alpha, bravo = cluster.instances
    _pair(alpha, bravo)

    private = alpha.post("/api/playlists", json={"name": "Private set"})
    public = alpha.post(
        "/api/playlists",
        json={"name": "Open set", "visibility": "public"},
    )
    assert private.status_code == public.status_code == 200
    assert private.json()["visibility"] == "private"
    assert public.json()["visibility"] == "public"
    private_add = bravo.post(
        "/api/remote-playlists/public",
        json={
            "instance_id": alpha.instance_id,
            "playlist_id": private.json()["id"],
        },
    )
    assert private_add.status_code == 404
    track_id, audio = _insert_audio(alpha, public.json()["id"], title="Open track")

    catalog = bravo.get(
        "/api/remote-playlists/public",
        params={"instance_id": alpha.instance_id},
    )
    assert catalog.status_code == 200, catalog.text
    assert [entry["name"] for entry in catalog.json()["playlists"]] == ["Open set"]
    assert catalog.json()["playlists"][0]["subscribed"] is False

    added = bravo.post(
        "/api/remote-playlists/public",
        json={
            "instance_id": alpha.instance_id,
            "playlist_id": public.json()["id"],
        },
    )
    assert added.status_code == 200, added.text
    assert added.json()["visibility"] == "public"
    assert added.json()["track_count"] == 1
    assert [track["title"] for track in bravo.get(
        f"/api/remote-playlists/{added.json()['id']}"
    ).json()["tracks"]] == ["Open track"]

    repeated = bravo.post(
        "/api/remote-playlists/public",
        json={
            "instance_id": alpha.instance_id,
            "playlist_id": public.json()["id"],
        },
    )
    assert repeated.status_code == 200
    assert repeated.json()["id"] == added.json()["id"]
    assert bravo.get(
        "/api/remote-playlists/public",
        params={"instance_id": alpha.instance_id},
    ).json()["playlists"][0]["subscribed"] is True

    stream_url = _stream_url(bravo, added.json()["id"], track_id)
    streamed = httpx.get(stream_url, timeout=10)
    assert streamed.status_code == 200
    assert streamed.content == audio

    made_private = alpha.client.patch(
        f"/api/playlists/{public.json()['id']}/visibility",
        json={"visibility": "private"},
    )
    assert made_private.status_code == 200
    assert made_private.json()["visibility"] == "private"
    assert bravo.get(
        "/api/remote-playlists/public",
        params={"instance_id": alpha.instance_id},
    ).json()["playlists"] == []
    refused = bravo.post(
        f"/api/remote-playlists/{added.json()['id']}/tracks/{track_id}/stream-url"
    )
    assert refused.status_code == 404
    refresh = bravo.post(f"/api/remote-playlists/{added.json()['id']}/refresh")
    assert refresh.status_code == 404
    assert bravo.get("/api/remote-playlists").json() == []


def test_federated_search_finds_public_tracks_and_streams_without_subscribing(cluster):
    alpha, bravo = cluster.instances
    _pair(alpha, bravo)

    public = alpha.post(
        "/api/playlists",
        json={"name": "Searchable set", "visibility": "public"},
    ).json()
    private = alpha.post(
        "/api/playlists",
        json={"name": "Private set"},
    ).json()
    track_id, audio = _insert_audio(
        alpha,
        public["id"],
        title="Federated search song",
        artist="Search Artist",
    )
    _insert_track(alpha, private["id"], title="Private search song", artist="Search Artist")

    response = bravo.get(
        "/api/remote-search",
        params={"query": "Federated search"},
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert len(result["matches"]) == 1
    assert result["matches"][0]["track"]["title"] == "Federated search song"
    assert result["matches"][0]["instance_id"] == alpha.instance_id
    assert result["matches"][0]["can_stream"] is True
    assert result["instances"][0]["status"] == "ok"
    assert isinstance(result["instances"][0]["latency_ms"], int)

    private_search = bravo.get(
        "/api/remote-search",
        params={"query": "Private search"},
    )
    assert private_search.status_code == 200
    assert private_search.json()["matches"] == []

    grant = bravo.post(
        f"/api/remote-playlists/public/{alpha.instance_id}/{public['id']}"
        f"/tracks/{track_id}/stream-url"
    )
    assert grant.status_code == 200, grant.text
    assert bravo.get("/api/remote-playlists").json() == []
    streamed = httpx.get(grant.json()["stream_url"], timeout=10)
    assert streamed.status_code == 200
    assert streamed.content == audio

    alpha.client.patch(
        f"/api/playlists/{public['id']}/visibility",
        json={"visibility": "private"},
    )
    refused = bravo.post(
        f"/api/remote-playlists/public/{alpha.instance_id}/{public['id']}"
        f"/tracks/{track_id}/stream-url"
    )
    assert refused.status_code == 404


def _queue_stale_snapshot(instance, playlist_id, remote_key):
    """Leave an old snapshot waiting, far from its retry time, as a crash would."""
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    stamp = "%Y-%m-%d %H:%M:%S.%f"
    with sqlite3.connect(instance.data_dir / "instance.db", timeout=10) as db:
        instance_id = db.execute("SELECT instance_id FROM remote_instances").fetchone()[0]
        db.execute(
            "INSERT INTO federation_outbox (instance_id, resource, path, payload, "
            "attempts, next_attempt_at, created_at) VALUES (?, ?, ?, '{}', 0, ?, ?)",
            (
                instance_id,
                f"playlist:{playlist_id}:{remote_key}",
                playlist_wire.RECEIVE_PATH,
                (now + timedelta(hours=1)).strftime(stamp),
                now.strftime(stamp),
            ),
        )
        db.commit()


def test_a_delivered_change_clears_its_older_queued_copy(cluster):
    alpha, bravo = cluster.instances
    _befriend(alpha, bravo)
    playlist, share = _share_playlist(alpha, bravo, "Fresh wins")
    _queue_stale_snapshot(alpha, playlist["id"], share["user"]["key"])
    assert alpha.get("/api/federation").json()["outbox"]["pending"] == 1

    # This change goes out directly, so the queued older snapshot would only
    # roll the peer back when its retry came due.
    newer = _insert_track(alpha, title="Newer track")
    added = alpha.post(f"/api/playlists/{playlist['id']}/tracks/{newer}")
    assert added.status_code == 200, added.text

    assert alpha.get("/api/federation").json()["outbox"]["pending"] == 0
    assert [
        row["track_count"] for row in bravo.get("/api/remote-playlists").json()
    ] == [2]


def test_a_delivery_lost_while_the_peer_is_down_is_retried(cluster):
    alpha, bravo = cluster.instances
    _befriend(alpha, bravo)
    playlist, share = _share_playlist(alpha, bravo, "Offline queue")
    assert [
        row["track_count"] for row in bravo.get("/api/remote-playlists").json()
    ] == [1]

    # A change made while the other instance is down is kept, not dropped.
    cluster.stop_instance("bravo")
    second = _insert_track(alpha, title="Queued track")
    assert alpha.post(
        f"/api/playlists/{playlist['id']}/tracks/{second}"
    ).status_code == 200
    assert alpha.get("/api/federation").json()["outbox"]["pending"] == 1

    cluster.restart("bravo")
    _wait_for(
        lambda: bravo.get("/api/remote-playlists").json()[0]["track_count"] == 2,
        "the queued snapshot never reached the restarted peer",
    )
    _wait_for(
        lambda: alpha.get("/api/federation").json()["outbox"]["pending"] == 0,
        "the outbox did not drain after the peer returned",
    )

    # A revocation while the peer is down is the dangerous one: it must arrive too.
    cluster.stop_instance("bravo")
    revoked = alpha.delete(
        f"/api/playlists/{playlist['id']}/remote-shares/{share['share_id']}"
    )
    assert revoked.status_code == 200
    assert alpha.get("/api/federation").json()["outbox"]["pending"] == 1

    cluster.restart("bravo")
    _wait_for(
        lambda: bravo.get("/api/remote-playlists").json() == [],
        "the queued revocation never reached the restarted peer",
    )


def test_unpairing_forgets_remote_playlists(cluster):
    alpha, bravo = cluster.instances
    _befriend(alpha, bravo)
    _share_playlist(alpha, bravo, "Alpha mix")
    assert bravo.get("/api/remote-playlists").json()

    instance_id = alpha.get("/api/federation").json()["instances"][0]["instance_id"]
    assert alpha.delete(f"/api/federation/instances/{instance_id}").status_code == 200

    assert alpha.get("/api/remote-playlists").json() == []
    assert bravo.get("/api/remote-playlists").json() == []


def test_only_remote_friends_receive_a_playlist(cluster):
    alpha, bravo = cluster.instances
    # Paired, but not friends: pairing alone grants no access to a playlist.
    _pair(alpha, bravo)
    playlist = alpha.post("/api/playlists", json={"name": "Private"}).json()

    refused = alpha.post(
        f"/api/playlists/{playlist['id']}/remote-shares",
        json={"handle": f"owner@{bravo.base_url}"},
    )

    assert refused.status_code == 403
    assert bravo.get("/api/remote-playlists").json() == []


def test_an_instance_cannot_inject_a_playlist_without_a_friendship(cluster):
    alpha, bravo = cluster.instances
    _pair(alpha, bravo)
    secret = alpha.remote_secret(bravo.instance_id)

    lookup = signed_post(
        alpha,
        "/api/federation/friends/lookup",
        secret,
        bravo.instance_id,
        {"username": "owner"},
    )
    assert lookup.status_code == 200
    payload = {
        "to_key": lookup.json()["key"],
        "playlist_id": 1,
        "owner_key": "b" * 32,
        "owner_username": "owner",
        "owner_display_name": "Owner",
        "name": "Injected",
        "role": "viewer",
        "tracks": [],
    }

    injected = signed_post(
        alpha, "/api/federation/playlists/receive", secret, bravo.instance_id, payload
    )

    assert injected.status_code == 403
    assert alpha.get("/api/remote-playlists").json() == []


def test_remote_friends_request_accept_and_remove(cluster):
    alpha, bravo = cluster.instances
    _pair(alpha, bravo)
    handle = f"owner@{bravo.base_url}"

    sent = alpha.post("/api/friends/remote", json={"handle": handle})
    assert sent.status_code == 200, sent.text
    assert sent.json()["result"] == "remote_requested"
    outgoing = sent.json()["remote"]["outgoing"]
    assert [row["user"]["username"] for row in outgoing] == ["owner"]
    assert outgoing[0]["user"]["instance_name"] == "Auralith bravo"

    incoming = bravo.get("/api/friends").json()["remote"]["incoming"]
    assert len(incoming) == 1
    assert incoming[0]["user"]["instance_name"] == "Auralith alpha"

    accepted = bravo.post(
        f"/api/friends/remote/{incoming[0]['request_id']}/accept"
    )
    assert accepted.status_code == 200, accepted.text
    assert [row["user"]["username"] for row in accepted.json()["remote"]["friends"]] == [
        "owner"
    ]

    # The requester learns the answer without asking again, and the pending row
    # is gone on both sides.
    after = alpha.get("/api/friends").json()["remote"]
    assert [row["user"]["username"] for row in after["friends"]] == ["owner"]
    assert after["outgoing"] == []

    removed = alpha.delete(f"/api/friends/remote/{after['friends'][0]['request_id']}")
    assert removed.status_code == 200, removed.text
    assert alpha.get("/api/friends").json()["remote"]["friends"] == []
    assert bravo.get("/api/friends").json()["remote"]["friends"] == []


def test_remote_friends_decline_block_and_unblock(cluster):
    alpha, bravo = cluster.instances
    _pair(alpha, bravo)
    handle = f"owner@{bravo.base_url}"

    assert alpha.post("/api/friends/remote", json={"handle": handle}).status_code == 200
    incoming = bravo.get("/api/friends").json()["remote"]["incoming"][0]
    declined = bravo.post(f"/api/friends/remote/{incoming['request_id']}/decline")
    assert declined.status_code == 200, declined.text
    assert bravo.get("/api/friends").json()["remote"]["incoming"] == []
    assert alpha.get("/api/friends").json()["remote"]["outgoing"] == []

    # A second request, accepted, is then blocked by the requester.
    assert alpha.post("/api/friends/remote", json={"handle": handle}).status_code == 200
    incoming = bravo.get("/api/friends").json()["remote"]["incoming"][0]
    assert bravo.post(f"/api/friends/remote/{incoming['request_id']}/accept").status_code == 200
    row_id = alpha.get("/api/friends").json()["remote"]["friends"][0]["request_id"]

    blocked = alpha.post(f"/api/friends/remote/{row_id}/block")
    assert blocked.status_code == 200, blocked.text
    assert [row["status"] for row in blocked.json()["remote"]["blocked"]] == ["blocked"]
    assert [
        row["status"] for row in bravo.get("/api/friends").json()["remote"]["blocked"]
    ] == ["remote_blocked"]

    # Neither side can ask again while the block lasts.
    assert alpha.post("/api/friends/remote", json={"handle": handle}).status_code == 403
    assert bravo.post(
        "/api/friends/remote", json={"handle": f"owner@{alpha.base_url}"}
    ).status_code == 403

    unblocked = alpha.delete(f"/api/friends/remote/{row_id}/block")
    assert unblocked.status_code == 200
    assert bravo.get("/api/friends").json()["remote"]["blocked"] == []
    assert alpha.post("/api/friends/remote", json={"handle": handle}).status_code == 200


def test_remote_friends_require_a_paired_instance(cluster):
    alpha, bravo = cluster.instances

    # Unknown instance: the handle cannot resolve, even with the right URL.
    unknown = alpha.post(
        "/api/friends/remote", json={"handle": f"owner@{bravo.base_url}"}
    )
    assert unknown.status_code == 404

    # A signed call from an instance this one never paired with is refused.
    forged = signed_post(
        alpha,
        "/api/federation/friends/lookup",
        "q" * 40,
        "unknown0001",
        {"username": "owner"},
    )
    assert forged.status_code == 401

    _pair(alpha, bravo)
    missing = alpha.post(
        "/api/friends/remote", json={"handle": f"nobody@{bravo.base_url}"}
    )
    assert missing.status_code == 404


def test_unpairing_forgets_the_peer_on_both_sides(cluster):
    alpha, bravo = cluster.instances
    _pair(alpha, bravo)

    removed = alpha.delete(f"/api/federation/instances/{bravo.instance_id}")

    assert removed.status_code == 200
    assert removed.json()["peer_notified"] is True
    assert alpha.get("/api/federation").json()["instances"] == []
    assert bravo.get("/api/federation").json()["instances"] == []


def test_a_remote_friend_streams_audio_without_copying_it(cluster):
    alpha, bravo = cluster.instances
    _befriend(alpha, bravo)
    _, track_id, payload, _ = _share_audio_playlist(alpha, bravo, "Alpha mix")

    entry = bravo.get("/api/remote-playlists").json()[0]
    assert entry["can_stream"] is True
    # The cluster is module-scoped, so compare against what was there before
    # instead of assuming an empty listener library.
    before_tracks = _track_count(bravo)
    before_files = _stored_files(bravo)
    url = _stream_url(bravo, entry["id"], track_id)
    # The URL points at the source, never at the listener's instance.
    assert url.startswith(alpha.base_url + "/api/federation/audio/")

    full = httpx.get(url, timeout=10)
    assert full.status_code == 200, full.text
    assert full.content == payload
    assert full.headers["accept-ranges"] == "bytes"
    # A shared cache must never keep a granted track.
    assert full.headers["cache-control"] == "private, no-store"

    partial = httpx.get(url, headers={"Range": "bytes=10-20"}, timeout=10)
    assert partial.status_code == 206
    assert partial.content == payload[10:21]
    assert partial.headers["content-range"] == f"bytes 10-20/{len(payload)}"

    # Nothing was copied: no audio file and no track row on the listener.
    assert _stored_files(bravo) == before_files
    assert _track_count(bravo) == before_tracks

    # The local record is still only the shared metadata.
    details = bravo.get(f"/api/remote-playlists/{entry['id']}").json()
    assert [track["id"] for track in details["tracks"]] == [track_id]


def test_blocking_revokes_audio_before_the_grant_expires(cluster):
    alpha, bravo = cluster.instances
    _befriend(alpha, bravo)
    _, track_id, _, _ = _share_audio_playlist(alpha, bravo, "Alpha mix")
    entry = bravo.get("/api/remote-playlists").json()[0]
    url = _stream_url(bravo, entry["id"], track_id)
    assert httpx.get(url, timeout=10).status_code == 200

    friend = alpha.get("/api/friends").json()["remote"]["friends"][0]
    blocked = alpha.post(f"/api/friends/remote/{friend['request_id']}/block")
    assert blocked.status_code == 200

    # The token has not expired, but the permission behind it is gone.
    assert httpx.get(url, timeout=10).status_code == 404
    refused = bravo.post(
        f"/api/remote-playlists/{entry['id']}/tracks/{track_id}/stream-url"
    )
    assert refused.status_code == 404


def test_revoking_a_share_revokes_an_issued_grant(cluster):
    alpha, bravo = cluster.instances
    _befriend(alpha, bravo)
    playlist, track_id, _, share = _share_audio_playlist(alpha, bravo, "Alpha mix")
    entry = bravo.get("/api/remote-playlists").json()[0]
    url = _stream_url(bravo, entry["id"], track_id)
    assert httpx.get(url, timeout=10).status_code == 200

    revoked = alpha.delete(
        f"/api/playlists/{playlist['id']}/remote-shares/{share['share_id']}"
    )
    assert revoked.status_code == 200
    assert httpx.get(url, timeout=10).status_code == 404


def test_offline_download_requires_permission_and_is_purged_when_revoked(cluster):
    alpha, bravo = cluster.instances
    _befriend(alpha, bravo)
    playlist = alpha.post("/api/playlists", json={"name": "Offline mix"}).json()
    track_id, audio = _insert_audio(
        alpha,
        playlist["id"],
        payload=b"\xff\xfb\x90\x64" + b"\x00" * 4096,
        title="Offline track",
    )
    shared = alpha.post(
        f"/api/playlists/{playlist['id']}/remote-shares",
        json={"handle": f"owner@{bravo.base_url}"},
    )
    assert shared.status_code == 200, shared.text
    entry = bravo.get("/api/remote-playlists").json()[0]

    denied = bravo.post(
        f"/api/remote-playlists/{entry['id']}/tracks/{track_id}/download"
    )
    assert denied.status_code == 403
    assert bravo.get("/api/offline-downloads").json()["downloads"] == []

    enabled = alpha.client.patch(
        f"/api/playlists/{playlist['id']}/remote-shares/"
        f"{shared.json()['shares'][0]['share_id']}",
        json={"allow_downloads": True},
    )
    assert enabled.status_code == 200, enabled.text
    entry = bravo.get("/api/remote-playlists").json()[0]
    assert entry["can_download"] is True

    downloaded = bravo.post(
        f"/api/remote-playlists/{entry['id']}/tracks/{track_id}/download"
    )
    assert downloaded.status_code == 200, downloaded.text
    assert downloaded.json()["offline"] is True
    assert downloaded.json()["title"] == "Offline track"
    local_url = bravo.base_url + downloaded.json()["stream_url"]
    stored_audio = httpx.get(local_url, timeout=10)
    assert stored_audio.status_code == 200
    assert stored_audio.content == audio

    revoked = alpha.client.patch(
        f"/api/playlists/{playlist['id']}/remote-shares/"
        f"{shared.json()['shares'][0]['share_id']}",
        json={"allow_downloads": False},
    )
    assert revoked.status_code == 200, revoked.text
    assert bravo.get("/api/offline-downloads").json()["downloads"] == []
    assert httpx.get(local_url, timeout=10).status_code == 404


def test_federated_jam_invite_syncs_controls_and_scopes_tracks_to_shared_playlist(cluster):
    alpha, bravo = cluster.instances
    _befriend(alpha, bravo)
    playlist, track_id, _, share = _share_audio_playlist(alpha, bravo, "Jam playlist")
    outsider_track = _insert_track(alpha, title="Not shared to the jam")
    code = alpha.post("/api/jams").json()["code"]

    refused_invite = alpha.post(
        f"/api/jams/{code}/federate",
        json={
            "instance_id": bravo.instance_id,
            "remote_key": secrets.token_hex(16),
            "playlist_id": playlist["id"],
        },
    )
    assert refused_invite.status_code == 403

    invited = alpha.post(
        f"/api/jams/{code}/federate",
        json={
            "instance_id": bravo.instance_id,
            "remote_key": _federation_key(bravo),
            "playlist_id": playlist["id"],
        },
    )
    assert invited.status_code == 200, invited.text
    invite = bravo.get("/api/remote-jams").json()[0]
    assert invite["code"] == code
    assert invite["playlist_name"] == "Jam playlist"
    assert bravo.get(f"/api/remote-jams/{invite['id']}/state").status_code == 403

    joined = bravo.post(f"/api/remote-jams/{invite['id']}/join")
    assert joined.status_code == 200, joined.text
    assert joined.json()["state"]["participants"][0]["is_host"] is True
    assert joined.json()["state"]["current_track"] is None

    played = bravo.post(
        f"/api/remote-jams/{invite['id']}/control",
        json={"action": "play", "track_id": track_id},
    )
    assert played.status_code == 200, played.text
    host_state = alpha.get(f"/api/jams/{code}").json()
    assert host_state["current_track"]["id"] == track_id
    assert any(person["username"] == "owner" for person in host_state["participants"])
    remote_state = bravo.get(f"/api/remote-jams/{invite['id']}/state").json()["state"]
    assert remote_state["current_track"]["id"] == track_id
    assert not {"file_name", "stream_url", "stored_path"} & set(
        remote_state["current_track"]
    )

    queued = bravo.post(
        f"/api/remote-jams/{invite['id']}/control",
        json={"action": "queue", "track_id": track_id, "front": True},
    )
    assert queued.status_code == 200, queued.text
    queue_item = alpha.get(f"/api/jams/{code}").json()["queue"][0]
    assert queue_item["track"]["id"] == track_id

    playlist_ref = invite["playlist_id"]
    stream_grant = bravo.post(
        f"/api/remote-playlists/{playlist_ref}/tracks/{track_id}/stream-url"
    )
    assert stream_grant.status_code == 200, stream_grant.text
    streamed = httpx.get(stream_grant.json()["stream_url"], timeout=10)
    assert streamed.status_code == 200
    assert streamed.content.startswith(b"ID3")

    refused = bravo.post(
        f"/api/remote-jams/{invite['id']}/control",
        json={"action": "play", "track_id": outsider_track},
    )
    assert refused.status_code == 404
    removed = bravo.post(
        f"/api/remote-jams/{invite['id']}/control",
        json={"action": "remove", "item_id": queue_item["id"]},
    )
    assert removed.status_code == 200, removed.text
    assert alpha.get(f"/api/jams/{code}").json()["queue"] == []

    disabled = alpha.client.patch(
        f"/api/playlists/{playlist['id']}/remote-shares/{share['share_id']}",
        json={"allow_audio": False},
    )
    assert disabled.status_code == 200, disabled.text
    with sqlite3.connect(alpha.data_dir / "instance.db") as db:
        assert db.execute("SELECT COUNT(*) FROM jam_remote_participants").fetchone()[0] == 0
    revoked = bravo.get(f"/api/remote-jams/{invite['id']}/state")
    assert revoked.status_code == 403
    assert bravo.get("/api/remote-jams").json() == []
    removed_share = alpha.delete(
        f"/api/playlists/{playlist['id']}/remote-shares/{share['share_id']}"
    )
    assert removed_share.status_code == 200, removed_share.text
    assert bravo.get("/api/remote-playlists").json() == []
    with sqlite3.connect(bravo.data_dir / "instance.db") as db:
        assert db.execute("SELECT COUNT(*) FROM remote_jams").fetchone()[0] == 0


def test_turning_audio_off_refuses_and_revokes(cluster):
    alpha, bravo = cluster.instances
    _befriend(alpha, bravo)
    playlist, track_id, _, share = _share_audio_playlist(alpha, bravo, "Alpha mix")
    entry = bravo.get("/api/remote-playlists").json()[0]
    url = _stream_url(bravo, entry["id"], track_id)
    assert httpx.get(url, timeout=10).status_code == 200

    patched = alpha.client.patch(
        f"/api/playlists/{playlist['id']}/remote-shares/{share['share_id']}",
        json={"allow_audio": False},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["shares"][0]["allow_audio"] is False

    assert httpx.get(url, timeout=10).status_code == 404
    refused = bravo.post(
        f"/api/remote-playlists/{entry['id']}/tracks/{track_id}/stream-url"
    )
    assert refused.status_code == 403


def test_audio_grants_cover_only_tracks_in_the_shared_playlist(cluster):
    alpha, bravo = cluster.instances
    _befriend(alpha, bravo)
    playlist, track_id, _, _ = _share_audio_playlist(alpha, bravo, "Alpha mix")
    other = alpha.post("/api/playlists", json={"name": "Private"}).json()
    other_track, _ = _insert_audio(alpha, other["id"], title="Private track")

    secret = alpha.remote_secret(bravo.instance_id)
    listener_key = _share_key(alpha, playlist["id"])
    refused = signed_post(
        alpha,
        "/api/federation/audio/grant",
        secret,
        bravo.instance_id,
        {
            "listener_key": listener_key,
            "playlist_id": playlist["id"],
            "track_id": other_track,
        },
    )
    assert refused.status_code == 404

    allowed = signed_post(
        alpha,
        "/api/federation/audio/grant",
        secret,
        bravo.instance_id,
        {
            "listener_key": listener_key,
            "playlist_id": playlist["id"],
            "track_id": track_id,
        },
    )
    assert allowed.status_code == 200, allowed.text
    assert allowed.json()["url"].startswith(
        alpha.base_url + "/api/federation/audio/"
    )
    assert allowed.json()["expires_in"] >= 1

    # A browser without a session cannot ask the receiver for a URL either.
    entry = bravo.get("/api/remote-playlists").json()[0]
    anonymous = httpx.post(
        f"{bravo.base_url}/api/remote-playlists/{entry['id']}"
        f"/tracks/{track_id}/stream-url"
    )
    assert anonymous.status_code == 401


def test_unpairing_revokes_audio_grants(cluster):
    alpha, bravo = cluster.instances
    _befriend(alpha, bravo)
    _, track_id, _, _ = _share_audio_playlist(alpha, bravo, "Alpha mix")
    entry = bravo.get("/api/remote-playlists").json()[0]
    url = _stream_url(bravo, entry["id"], track_id)
    assert httpx.get(url, timeout=10).status_code == 200

    removed = alpha.delete(f"/api/federation/instances/{bravo.instance_id}")

    assert removed.status_code == 200
    assert httpx.get(url, timeout=10).status_code == 404
    assert bravo.get("/api/remote-playlists").json() == []


def test_an_expired_audio_grant_is_refused(cluster):
    alpha, bravo = cluster.instances
    _befriend(alpha, bravo)
    _, track_id, _, _ = _share_audio_playlist(alpha, bravo, "Alpha mix")
    entry = bravo.get("/api/remote-playlists").json()[0]
    url = _stream_url(bravo, entry["id"], track_id)
    assert httpx.get(url, timeout=10).status_code == 200

    time.sleep(AUDIO_GRANT_TTL_SECONDS + 2)

    assert httpx.get(url, timeout=10).status_code == 404
    # Expiry only ends that permission; a fresh grant still works.
    fresh = _stream_url(bravo, entry["id"], track_id)
    assert httpx.get(fresh, timeout=10).status_code == 200


def _visible_titles(instance) -> list[str]:
    """The titles the source would list, excluding the ones its owner hid."""
    with sqlite3.connect(instance.data_dir / "instance.db", timeout=10) as db:
        rows = db.execute(
            "SELECT title FROM tracks WHERE user_id = 1 AND id NOT IN "
            "(SELECT track_id FROM hidden_tracks WHERE user_id = 1) "
            "ORDER BY artist, album, title, id"
        ).fetchall()
    return [str(row[0]) for row in rows]


def test_a_library_is_invisible_until_its_owner_shares_it(cluster):
    alpha, bravo = cluster.instances
    _befriend(alpha, bravo)
    _insert_track(alpha, title="Hidden until shared")

    # Friendship is not a library grant: nothing appears and no fetch answers.
    assert bravo.get("/api/remote-library").json() == []
    assert alpha.get("/api/remote-library/shares").json()["shares"] == []

    secret = alpha.remote_secret(bravo.instance_id)
    refused = signed_post(
        alpha,
        library_wire.FETCH_PATH,
        secret,
        bravo.instance_id,
        {"from_key": _own_key(bravo), "owner_key": _own_key(alpha)},
    )
    assert refused.status_code == 404

    unknown = signed_post(
        alpha,
        library_wire.FETCH_PATH,
        secret,
        bravo.instance_id,
        {"from_key": "a" * 32, "owner_key": _own_key(alpha)},
    )
    assert unknown.status_code == 404


def test_the_owner_grants_a_read_only_library_without_copying_it(cluster):
    alpha, bravo = cluster.instances
    _befriend(alpha, bravo)
    _insert_track(alpha, title="Blue hour", artist="Ana")
    _insert_track(alpha, title="Night drive", artist="Beto")
    hidden = _insert_track(alpha, title="Unlisted", artist="Ana")
    _hide_track(alpha, hidden)

    _share_library(alpha, bravo)
    listed = alpha.get("/api/remote-library/shares").json()
    assert [row["user"]["username"] for row in listed["shares"]] == ["owner"]
    assert [row["username"] for row in listed["remote_friends"]] == ["owner"]

    entry = _only_library(bravo)
    expected = _visible_titles(alpha)
    assert entry["track_count"] == len(expected)
    assert entry["owner"]["username"] == "owner"
    assert entry["instance"]["name"] == "Auralith alpha"

    before_tracks = _track_count(bravo)
    before_files = _stored_files(bravo)
    source_before = len(alpha.get("/api/tracks").json())
    detail = bravo.get(f"/api/remote-library/{entry['id']}").json()
    titles = [track["title"] for track in detail["tracks"]]
    assert titles == expected
    assert "Unlisted" not in titles
    # Metadata only: no file name, storage path, digest or stream URL travels.
    for track in detail["tracks"]:
        assert set(track) == {
            "id",
            "title",
            "artist",
            "album",
            "year",
            "genre",
            "duration",
        }

    # Opening the library copies nothing to the listener and changes nothing
    # on the source.
    assert _track_count(bravo) == before_tracks
    assert _stored_files(bravo) == before_files
    assert len(alpha.get("/api/tracks").json()) == source_before

    # It is read-only, and audio is a separate opt-in that stays off by default.
    assert detail["can_stream"] is False
    assert bravo.post(f"/api/remote-library/{entry['id']}").status_code == 405
    assert (
        bravo.client.patch(
            f"/api/remote-library/{entry['id']}", json={"name": "Renamed"}
        ).status_code
        == 405
    )
    assert (
        bravo.post(
            f"/api/remote-library/{entry['id']}/tracks/"
            f"{detail['tracks'][0]['id']}/stream-url"
        ).status_code
        == 403
    )

    # The source is the authority: a later upload appears on the next open,
    # without re-granting or pushing anything.
    _insert_track(alpha, title="Late arrival", artist="Carla")
    refreshed = bravo.get(f"/api/remote-library/{entry['id']}").json()
    assert [track["title"] for track in refreshed["tracks"]] == _visible_titles(alpha)
    assert "Late arrival" in [track["title"] for track in refreshed["tracks"]]
    assert refreshed["track_count"] == len(_visible_titles(alpha))


def test_library_audio_is_off_until_its_owner_allows_it(cluster):
    alpha, bravo = cluster.instances
    _befriend(alpha, bravo)
    track_id, payload = _insert_audio(alpha, None, title="Library stream")
    share = _share_library(alpha, bravo)
    entry = _only_library(bravo)

    detail = bravo.get(f"/api/remote-library/{entry['id']}").json()
    assert detail["can_stream"] is False
    assert any(track["id"] == track_id for track in detail["tracks"])
    refused = bravo.post(
        f"/api/remote-library/{entry['id']}/tracks/{track_id}/stream-url"
    )
    assert refused.status_code == 403

    enabled = alpha.client.patch(
        f"/api/remote-library/shares/{share['share_id']}",
        json={"allow_audio": True},
    )
    assert enabled.status_code == 200, enabled.text
    assert enabled.json()["shares"][0]["allow_audio"] is True

    detail = bravo.get(f"/api/remote-library/{entry['id']}").json()
    assert detail["can_stream"] is True
    before_tracks = _track_count(bravo)
    before_files = _stored_files(bravo)
    url = _library_stream_url(bravo, entry["id"], track_id)
    assert url.startswith(alpha.base_url + "/api/federation/audio/")

    full = httpx.get(url, timeout=10)
    assert full.status_code == 200, full.text
    assert full.content == payload
    partial = httpx.get(url, headers={"Range": "bytes=4-9"}, timeout=10)
    assert partial.status_code == 206
    assert partial.content == payload[4:10]
    # Nothing is copied: no audio file and no track row on the listener.
    assert _stored_files(bravo) == before_files
    assert _track_count(bravo) == before_tracks

    # The switch is checked on every request, so a live token dies with it.
    disabled = alpha.client.patch(
        f"/api/remote-library/shares/{share['share_id']}",
        json={"allow_audio": False},
    )
    assert disabled.status_code == 200
    assert httpx.get(url, timeout=10).status_code == 404


def test_library_audio_skips_hidden_tracks_and_dies_with_the_grant(cluster):
    alpha, bravo = cluster.instances
    _befriend(alpha, bravo)
    visible_id, _ = _insert_audio(alpha, None, title="Visible")
    hidden_id = _insert_track(alpha, title="Unlisted")
    _hide_track(alpha, hidden_id)
    share = _share_library(alpha, bravo, allow_audio=True)
    entry = _only_library(bravo)

    url = _library_stream_url(bravo, entry["id"], visible_id)
    assert httpx.get(url, timeout=10).status_code == 200

    # The source is the authority: a hidden track is not in the shared library,
    # even when the listener knows its id.
    hidden = bravo.post(
        f"/api/remote-library/{entry['id']}/tracks/{hidden_id}/stream-url"
    )
    assert hidden.status_code == 404

    revoked = alpha.delete(f"/api/remote-library/shares/{share['share_id']}")
    assert revoked.status_code == 200, revoked.text
    assert httpx.get(url, timeout=10).status_code == 404


def test_a_track_shared_alone_streams_without_copying_it(cluster):
    alpha, bravo = cluster.instances
    _befriend(alpha, bravo)
    track_id, payload = _insert_audio(alpha, None, title="Solo track")
    share = _share_item(alpha, bravo, kind="track", track_id=track_id)

    entry = _only_item(bravo)
    assert entry["kind"] == "track"
    assert entry["name"] == "Solo track"
    assert entry["can_stream"] is True
    before_tracks = _track_count(bravo)
    before_files = _stored_files(bravo)

    detail = bravo.get(f"/api/remote-items/{entry['id']}").json()
    assert [track["id"] for track in detail["tracks"]] == [track_id]
    url = _item_stream_url(bravo, entry["id"], track_id)
    assert url.startswith(alpha.base_url + "/api/federation/audio/")
    full = httpx.get(url, timeout=10)
    assert full.status_code == 200, full.text
    assert full.content == payload
    assert full.headers["cache-control"] == "private, no-store"

    # Nothing is copied: no audio file and no track row on the listener.
    assert _track_count(bravo) == before_tracks
    assert _stored_files(bravo) == before_files

    revoked = alpha.delete(f"/api/remote-item-shares/{share['share_id']}")
    assert revoked.status_code == 200, revoked.text
    assert bravo.get("/api/remote-items").json() == []
    assert httpx.get(url, timeout=10).status_code == 404


def test_an_album_share_leaves_hidden_tracks_out(cluster):
    alpha, bravo = cluster.instances
    _befriend(alpha, bravo)
    first_id, payload = _insert_audio(
        alpha, None, title="First", artist="Ana", album="Blue"
    )
    _insert_audio(alpha, None, title="Second", artist="Ana", album="Blue")
    hidden_id = _insert_track(alpha, title="B side", artist="Ana", album="Blue")
    _hide_track(alpha, hidden_id)
    _share_item(alpha, bravo, kind="album", album="Blue", artist="Ana")

    entry = _only_item(bravo)
    assert entry["kind"] == "album"
    assert entry["track_count"] == 2
    detail = bravo.get(f"/api/remote-items/{entry['id']}").json()
    assert [track["title"] for track in detail["tracks"]] == ["First", "Second"]
    assert hidden_id not in [track["id"] for track in detail["tracks"]]

    url = _item_stream_url(bravo, entry["id"], first_id)
    streamed = httpx.get(url, timeout=10)
    assert streamed.status_code == 200
    assert streamed.content == payload
    # A hidden track is not part of the shared album, even by id.
    hidden = bravo.post(
        f"/api/remote-items/{entry['id']}/tracks/{hidden_id}/stream-url"
    )
    assert hidden.status_code == 404

    # Ending the friendship removes the album and any live token.
    friend = alpha.get("/api/friends").json()["remote"]["friends"][0]
    removed = alpha.delete(f"/api/friends/remote/{friend['request_id']}")
    assert removed.status_code == 200, removed.text
    assert bravo.get("/api/remote-items").json() == []
    assert httpx.get(url, timeout=10).status_code == 404


def test_deleting_a_track_revokes_its_own_share_but_keeps_the_album(cluster):
    alpha, bravo = cluster.instances
    _befriend(alpha, bravo)
    # Its own album and artist: other tests leave tracks in this instance.
    first_id, _ = _insert_audio(
        alpha, None, title="Delete first", artist="Ana Deleting", album="Deletion blue"
    )
    second_id, second_payload = _insert_audio(
        alpha, None, title="Delete second", artist="Ana Deleting", album="Deletion blue"
    )
    _share_item(alpha, bravo, kind="track", track_id=first_id)
    _share_item(
        alpha, bravo, kind="album", album="Deletion blue", artist="Ana Deleting"
    )
    assert len(bravo.get("/api/remote-items").json()) == 2

    deleted = alpha.delete(f"/api/tracks/{first_id}")
    assert deleted.status_code in {200, 204}, deleted.text

    # The single-track share is gone, on both sides.
    shares = alpha.get("/api/remote-item-shares").json()["shares"]
    assert [share["kind"] for share in shares] == ["album"]
    items = bravo.get("/api/remote-items").json()
    assert [item["kind"] for item in items] == ["album"]

    # The album survived, minus the deleted track, and still streams.
    detail = bravo.get(f"/api/remote-items/{items[0]['id']}").json()
    assert [track["title"] for track in detail["tracks"]] == ["Delete second"]
    assert [track["id"] for track in detail["tracks"]] == [second_id]
    url = _item_stream_url(bravo, items[0]["id"], second_id)
    streamed = httpx.get(url, timeout=10)
    assert streamed.status_code == 200
    assert streamed.content == second_payload
    gone = bravo.post(
        f"/api/remote-items/{items[0]['id']}/tracks/{first_id}/stream-url"
    )
    assert gone.status_code == 404


def test_a_remote_profile_respects_privacy_and_statistics(cluster):
    alpha, bravo = cluster.instances
    _befriend(alpha, bravo)
    friend = bravo.get("/api/friends").json()["remote"]["friends"][0]
    endpoint = f"/api/friends/remote/{friend['request_id']}/profile"

    # Visible to an accepted friend by default, but without statistics.
    first = bravo.get(endpoint)
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["available"] is True
    assert body["profile"]["username"] == "owner"
    assert body["profile"]["display_name"] == "owner"
    assert body["profile"]["stats"] is None

    # The owner opts in; counts follow the visible library, not hidden tracks.
    saved = alpha.post(
        "/api/profile/remote",
        json={"visibility": "friends", "show_stats": True},
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["remote_profile_stats"] is True
    stats = bravo.get(endpoint).json()["profile"]["stats"]
    assert set(stats) == {"tracks", "playlists", "shared_playlists", "shared_items"}
    baseline = stats["tracks"]
    new_track = _insert_track(alpha, title="Profile count")
    stats = bravo.get(endpoint).json()["profile"]["stats"]
    assert stats["tracks"] == baseline + 1
    _hide_track(alpha, new_track)
    stats = bravo.get(endpoint).json()["profile"]["stats"]
    assert stats["tracks"] == baseline

    # Private hides the profile even from a friend and carries no statistics.
    saved = alpha.post(
        "/api/profile/remote",
        json={"visibility": "private", "show_stats": True},
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["remote_profile_visibility"] == "private"
    assert saved.json()["remote_profile_stats"] is False
    hidden = bravo.get(endpoint).json()
    assert hidden == {"available": False, "reason": "private"}

    # The choice is persisted, not just echoed.
    me = alpha.get("/api/me").json()
    assert me["remote_profile_visibility"] == "private"
    assert me["remote_profile_stats"] is False


def test_the_signed_profile_endpoint_refuses_non_friends(cluster):
    alpha, bravo = cluster.instances
    alpha.post(
        "/api/profile/remote",
        json={"visibility": "friends", "show_stats": False},
    ).raise_for_status()
    _pair(alpha, bravo)
    _request_friendship(alpha, bravo)
    alpha_key = _federation_key(alpha)
    bravo_key = _federation_key(bravo)
    path = "/api/federation/profiles"
    secret = bravo.remote_secret(alpha.instance_id)
    payload = {"from_key": bravo_key, "to_key": alpha_key}

    allowed = signed_post(alpha, path, secret, bravo.instance_id, payload)
    assert allowed.status_code == 200, allowed.text
    assert allowed.json()["username"] == "owner"

    unsigned = alpha.client.post(path, json=payload)
    assert unsigned.status_code in {401, 403, 422}

    for status in ("pending_in", "blocked", "remote_blocked"):
        _set_remote_friendship_status(alpha, bravo_key, status)
        refused = signed_post(alpha, path, secret, bravo.instance_id, payload)
        assert refused.status_code == 403, refused.text
        assert "stats" not in refused.json()

    _set_remote_friendship_status(alpha, bravo_key, "accepted")
    unknown_target = signed_post(
        alpha,
        path,
        secret,
        bravo.instance_id,
        {"from_key": bravo_key, "to_key": "z" * 32},
    )
    assert unknown_target.status_code == 404
    unknown_sender = signed_post(
        alpha,
        path,
        secret,
        bravo.instance_id,
        {"from_key": "y" * 32, "to_key": alpha_key},
    )
    assert unknown_sender.status_code == 403


def test_the_receiver_refuses_profiles_without_an_accepted_friendship(cluster):
    alpha, bravo = cluster.instances
    alpha.post(
        "/api/profile/remote",
        json={"visibility": "friends", "show_stats": False},
    ).raise_for_status()
    _befriend(alpha, bravo)
    friend = bravo.get("/api/friends").json()["remote"]["friends"][0]
    endpoint = f"/api/friends/remote/{friend['request_id']}/profile"
    alpha_key = _federation_key(alpha)
    bravo_key = _federation_key(bravo)

    for status in ("pending_out", "blocked"):
        _set_remote_friendship_status(bravo, alpha_key, status)
        refused = bravo.get(endpoint)
        assert refused.status_code == 403, refused.text
    _set_remote_friendship_status(bravo, alpha_key, "accepted")

    # A source that no longer accepts the friendship must not be called private.
    _set_remote_friendship_status(alpha, bravo_key, "pending_in")
    stale = bravo.get(endpoint).json()
    assert stale == {"available": False, "reason": "unavailable"}
    _set_remote_friendship_status(alpha, bravo_key, "accepted")

    features = _remote_features(bravo)
    _set_remote_features(
        bravo, [name for name in features if name != "remote-profiles"]
    )
    assert bravo.get(endpoint).json() == {
        "available": False,
        "reason": "unsupported",
    }
    _set_remote_features(bravo, features)
    assert bravo.get(endpoint).json()["available"] is True

    # Another local account cannot borrow this row, even knowing its id.
    guest = _guest_client(bravo)
    assert guest.get(endpoint).status_code == 404

    removed = bravo.delete(f"/api/friends/remote/{friend['request_id']}")
    assert removed.status_code == 200, removed.text
    assert bravo.get(endpoint).status_code == 404


def test_remote_profile_settings_require_auth_and_reject_unknown_visibility(cluster):
    alpha, _ = cluster.instances
    anonymous = httpx.post(
        alpha.base_url + "/api/profile/remote",
        json={"visibility": "friends", "show_stats": False},
        timeout=10,
    )
    assert anonymous.status_code in {401, 403}

    invalid = alpha.post(
        "/api/profile/remote",
        json={"visibility": "public", "show_stats": True},
    )
    assert invalid.status_code == 400

    private = alpha.post(
        "/api/profile/remote",
        json={"visibility": "private", "show_stats": True},
    )
    assert private.status_code == 200, private.text
    assert private.json()["remote_profile_visibility"] == "private"
    assert private.json()["remote_profile_stats"] is False
    alpha.post(
        "/api/profile/remote",
        json={"visibility": "friends", "show_stats": False},
    ).raise_for_status()


def test_library_access_requires_an_accepted_remote_friendship(cluster):
    alpha, bravo = cluster.instances
    _pair(alpha, bravo)

    refused = alpha.post(
        "/api/remote-library/shares",
        json={"handle": f"owner@{bravo.base_url}"},
    )
    assert refused.status_code == 403
    assert bravo.get("/api/remote-library").json() == []

    # Nor can a paired instance inject a grant for an account that never agreed.
    secret = alpha.remote_secret(bravo.instance_id)
    lookup = signed_post(
        alpha,
        "/api/federation/friends/lookup",
        secret,
        bravo.instance_id,
        {"username": "owner"},
    )
    assert lookup.status_code == 200
    injected = signed_post(
        alpha,
        library_wire.GRANT_PATH,
        secret,
        bravo.instance_id,
        {
            "to_key": lookup.json()["key"],
            "owner_key": "b" * 32,
            "owner_username": "owner",
            "owner_display_name": "Owner",
            "track_count": 1,
        },
    )
    assert injected.status_code == 403
    assert alpha.get("/api/remote-library").json() == []


def test_revoking_a_library_grant_stops_access_immediately(cluster):
    alpha, bravo = cluster.instances
    _befriend(alpha, bravo)
    _insert_track(alpha, title="Shared once")
    share = _share_library(alpha, bravo)
    entry = _only_library(bravo)
    assert bravo.get(f"/api/remote-library/{entry['id']}").status_code == 200

    revoked = alpha.delete(f"/api/remote-library/shares/{share['share_id']}")
    assert revoked.status_code == 200, revoked.text
    assert revoked.json()["shares"] == []
    assert bravo.get("/api/remote-library").json() == []

    secret = alpha.remote_secret(bravo.instance_id)
    assert (
        signed_post(
            alpha,
            library_wire.FETCH_PATH,
            secret,
            bravo.instance_id,
            {"from_key": _own_key(bravo), "owner_key": _own_key(alpha)},
        ).status_code
        == 404
    )

    # The same owner can grant it again later.
    _share_library(alpha, bravo)
    assert _only_library(bravo)["track_count"] >= 1


def test_blocking_or_removing_a_friend_revokes_library_access(cluster):
    alpha, bravo = cluster.instances
    _befriend(alpha, bravo)
    _insert_track(alpha, title="Alpha library")
    _share_library(alpha, bravo)
    assert _only_library(bravo)

    friend = alpha.get("/api/friends").json()["remote"]["friends"][0]
    assert alpha.post(f"/api/friends/remote/{friend['request_id']}/block").status_code == 200
    assert alpha.get("/api/remote-library/shares").json()["shares"] == []
    assert bravo.get("/api/remote-library").json() == []

    # After unblocking and befriending again, removing the friend also revokes.
    assert alpha.delete(f"/api/friends/remote/{friend['request_id']}/block").status_code == 200
    _request_friendship(alpha, bravo)
    _share_library(alpha, bravo)
    assert _only_library(bravo)

    friend = alpha.get("/api/friends").json()["remote"]["friends"][0]
    assert alpha.delete(f"/api/friends/remote/{friend['request_id']}").status_code == 200
    assert alpha.get("/api/remote-library/shares").json()["shares"] == []
    assert bravo.get("/api/remote-library").json() == []


def test_unpairing_forgets_remote_libraries(cluster):
    alpha, bravo = cluster.instances
    _befriend(alpha, bravo)
    _insert_track(alpha, title="Alpha library")
    _share_library(alpha, bravo)
    assert _only_library(bravo)

    instance_id = alpha.get("/api/federation").json()["instances"][0]["instance_id"]
    assert alpha.delete(f"/api/federation/instances/{instance_id}").status_code == 200

    assert alpha.get("/api/remote-library/shares").json()["shares"] == []
    assert bravo.get("/api/remote-library").json() == []


def test_revoking_while_the_friend_is_down_leaves_no_browsable_copy(cluster):
    alpha, bravo = cluster.instances
    _befriend(alpha, bravo)
    _insert_track(alpha, title="Shared before the outage")
    before_tracks = _track_count(bravo)
    before_files = _stored_files(bravo)
    share = _share_library(alpha, bravo)
    assert bravo.get(f"/api/remote-library/{_only_library(bravo)['id']}").status_code == 200

    # The grant is withdrawn while the friend cannot receive the notice. The local
    # permission must still go away; only a reference may remain on the friend.
    cluster.stop_instance("bravo")
    revoked = alpha.delete(f"/api/remote-library/shares/{share['share_id']}")
    assert revoked.status_code == 200, revoked.text
    assert alpha.get("/api/remote-library/shares").json()["shares"] == []

    cluster.restart("bravo")
    # The queued revocation may have arrived by now. Whether it did or not, the
    # listener must end up with nothing browsable: the reference either vanished
    # with the notice or dies when opening it asks a source that answers 404.
    entries = bravo.get("/api/remote-library").json()
    if entries:
        stale = entries[0]
        assert stale["track_count"] >= 1
        refused = bravo.get(f"/api/remote-library/{stale['id']}")
        assert refused.status_code == 404, refused.text
    assert bravo.get("/api/remote-library").json() == []
    # The listener's own library is untouched: no track or file was copied.
    assert _track_count(bravo) == before_tracks
    assert _stored_files(bravo) == before_files
    with sqlite3.connect(bravo.data_dir / "instance.db") as db:
        assert (
            db.execute("SELECT count(*) FROM shared_remote_libraries").fetchone()[0]
            == 0
        )


def test_opening_after_the_pairing_was_lost_forgets_the_reference(cluster):
    alpha, bravo = cluster.instances
    _befriend(alpha, bravo)
    _insert_track(alpha, title="Shared before unpairing")
    before_tracks = _track_count(bravo)
    before_files = _stored_files(bravo)
    _share_library(alpha, bravo)
    assert _only_library(bravo)

    # Alpha forgets the pair while Bravo is down, so Bravo never hears about it.
    cluster.stop_instance("bravo")
    peer = alpha.get("/api/federation").json()["instances"][0]["instance_id"]
    removed = alpha.delete(f"/api/federation/instances/{peer}")
    assert removed.status_code == 200, removed.text
    assert removed.json()["peer_notified"] is False

    cluster.restart("bravo")
    stale = _only_library(bravo)
    # The signed fetch is refused as an unknown instance. That is final, not a
    # temporary outage: the dead reference must not survive it.
    refused = bravo.get(f"/api/remote-library/{stale['id']}")
    assert refused.status_code == 404, refused.text
    assert bravo.get("/api/remote-library").json() == []
    # The listener's own library is untouched: no track or file was copied.
    assert _track_count(bravo) == before_tracks
    assert _stored_files(bravo) == before_files


def test_opening_a_library_from_a_forgotten_pair_drops_the_reference(cluster):
    alpha, bravo = cluster.instances
    _befriend(alpha, bravo)
    _insert_track(alpha, title="Shared before the pair was forgotten")
    _share_library(alpha, bravo)
    stale = _only_library(bravo)

    # Every API path that unpairs also deletes the reference, so an orphan row
    # means the pairing record was lost here without that cleanup. Drop it the
    # way a damaged or partially restored database would.
    with sqlite3.connect(bravo.data_dir / "instance.db", timeout=10) as db:
        db.execute("DELETE FROM remote_instances")
        db.commit()

    refused = bravo.get(f"/api/remote-library/{stale['id']}")
    assert refused.status_code == 409, refused.text
    assert refused.json()["detail"] == "That instance is no longer paired"
    # A pair that no longer exists on this side can never fetch again, so the
    # dead card goes instead of staying forever.
    assert bravo.get("/api/remote-library").json() == []
    with sqlite3.connect(bravo.data_dir / "instance.db") as db:
        assert (
            db.execute("SELECT count(*) FROM shared_remote_libraries").fetchone()[0]
            == 0
        )
