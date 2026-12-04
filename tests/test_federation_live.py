"""Federation across two real Auralith instances on loopback.

These tests start two uvicorn processes with separate databases (see
``tests/federation_harness.py``), so pairing, signatures and unpairing are proven
over real sockets instead of inside one process. Set ``AURALITH_FEDERATION_LIVE=0``
to skip them.
"""

import os
import secrets
import sqlite3
import time

import pytest

from apps.api.infrastructure.federation import signing
from tests.federation_harness import Cluster, signed_post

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


def _befriend(alpha, bravo):
    """Pair and accept a remote friendship, as both owners would."""
    _pair(alpha, bravo)
    sent = alpha.post("/api/friends/remote", json={"handle": f"owner@{bravo.base_url}"})
    assert sent.status_code == 200, sent.text
    incoming = bravo.get("/api/friends").json()["remote"]["incoming"][0]
    accepted = bravo.post(f"/api/friends/remote/{incoming['request_id']}/accept")
    assert accepted.status_code == 200, accepted.text


def _insert_track(instance, playlist_id=None, title="Night drive", artist="Auralith"):
    """Add a track the way an upload would, straight into the test instance."""
    with sqlite3.connect(instance.data_dir / "instance.db", timeout=10) as db:
        cursor = db.execute(
            "INSERT INTO tracks (user_id, title, artist, sha256, file_name, "
            "stored_path, mime_type) VALUES (1, ?, ?, ?, ?, ?, ?)",
            (title, artist, secrets.token_hex(32), "track.mp3", "music/track.mp3", "audio/mpeg"),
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


def _share_playlist(source, target, name):
    playlist = source.post("/api/playlists", json={"name": name}).json()
    _insert_track(source, playlist["id"], title=f"{name} track")
    shared = source.post(
        f"/api/playlists/{playlist['id']}/remote-shares",
        json={"handle": f"owner@{target.base_url}"},
    )
    assert shared.status_code == 200, shared.text
    return playlist, shared.json()["shares"][0]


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
