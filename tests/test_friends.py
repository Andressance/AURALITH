"""Local friends: requests, acceptance, blocks and friend-only playlist shares."""

import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("AURALITH_OWNER_USERNAME", "owner")
os.environ.setdefault("AURALITH_OWNER_PASSWORD", "TestPassword123!")
os.environ.setdefault("AURALITH_ALLOW_INSECURE_COOKIES", "true")
os.environ.setdefault("AURALITH_COOKIE_SECURE", "false")
os.environ.setdefault("AURALITH_ALLOW_VERCEL_ORIGINS", "false")
os.environ.setdefault("AURALITH_CORS_ORIGINS", "https://auralith-smoky.vercel.app")

if "apps.api.runtime" not in sys.modules:
    # Running this file on its own: build the test schema with the real migrations.
    _data_dir = Path(tempfile.mkdtemp(prefix="auralith-friends-test-"))
    os.environ.setdefault("AURALITH_DATA_DIR", str(_data_dir))
    os.environ.setdefault("AURALITH_STORAGE_DIR", str(_data_dir / "music"))
    os.environ.setdefault("AURALITH_DB_URL", f"sqlite:///{_data_dir / 'test.db'}")

    from alembic import command
    from alembic.config import Config

    _project_root = Path(__file__).resolve().parents[1]
    _config = Config(str(_project_root / "alembic.ini"))
    _config.set_main_option(
        "script_location", str(_project_root / "apps" / "api" / "migrations")
    )
    command.upgrade(_config, "head")

from fastapi.testclient import TestClient

from apps.api.app import app

client = TestClient(app)
PASSWORD = "GuestPassword123!"


def login():
    response = client.post(
        "/api/auth/login",
        json={"username": "owner", "password": "TestPassword123!"},
    )
    assert response.status_code == 200
    return client


def make_guest(username, display_name):
    """Invite, activate and sign in a second account on this instance."""
    login()
    invitation = client.post("/api/owner/invitations", json={"display_name": display_name})
    assert invitation.status_code == 200
    code = invitation.json()["code"]
    activated = client.post(
        f"/api/invitations/{code}/activate",
        json={"username": username, "display_name": display_name, "password": PASSWORD},
    )
    assert activated.status_code == 200
    guest_client = TestClient(app)
    signed_in = guest_client.post(
        "/api/auth/login", json={"username": username, "password": PASSWORD}
    )
    assert signed_in.status_code == 200
    return guest_client, guest_client.get("/api/me").json()


def test_request_accept_and_share_a_playlist():
    login()
    friend, friend_account = make_guest("friendone", "Friend One")

    assert client.post("/api/friends/requests", json={"username": "friendone"}).status_code == 200
    sent = client.get("/api/friends").json()
    assert [row["user"]["username"] for row in sent["outgoing"]] == ["friendone"]
    assert sent["friends"] == []

    # The same request cannot be queued twice, and you cannot add yourself.
    assert client.post("/api/friends/requests", json={"username": "friendone"}).status_code == 409
    assert client.post("/api/friends/requests", json={"username": "owner"}).status_code == 400
    assert client.post("/api/friends/requests", json={"username": "nobody"}).status_code == 404

    incoming = friend.get("/api/friends").json()
    assert [row["user"]["username"] for row in incoming["incoming"]] == ["owner"]
    request_id = incoming["incoming"][0]["request_id"]
    accepted = friend.post(f"/api/friends/requests/{request_id}/accept")
    assert accepted.status_code == 200
    assert [row["user"]["username"] for row in accepted.json()["friends"]] == ["owner"]

    owner_view = client.get("/api/friends").json()
    assert [row["user"]["username"] for row in owner_view["friends"]] == ["friendone"]
    assert owner_view["outgoing"] == []

    # A non-friend cannot be added through the friends helper.
    login()
    _, stranger = make_guest("friendstranger", "Stranger")
    playlist = client.post("/api/playlists", json={"name": "Friends mix"}).json()
    blocked_share = client.post(
        f"/api/playlists/{playlist['id']}/shares/friends/{stranger['id']}",
        json={"role": "viewer"},
    )
    assert blocked_share.status_code == 403

    shared = client.post(
        f"/api/playlists/{playlist['id']}/shares/friends/{friend_account['id']}",
        json={"role": "editor"},
    )
    assert shared.status_code == 200
    assert shared.json()["role"] == "editor"

    friends_list = client.get(f"/api/playlists/{playlist['id']}/friends").json()
    assert [(row["username"], row["role"]) for row in friends_list] == [("friendone", "editor")]

    listing = friend.get("/api/playlists").json()
    mine = next(item for item in listing if item["id"] == playlist["id"])
    assert mine["role"] == "editor"
    assert mine["shared"] is True

    # Revoking uses the existing share endpoint, so nothing new stores access.
    assert client.delete(
        f"/api/playlists/{playlist['id']}/shares/{friend_account['id']}"
    ).status_code == 200
    assert all(
        item["id"] != playlist["id"] for item in friend.get("/api/playlists").json()
    )
    assert client.get(f"/api/playlists/{playlist['id']}/friends").json()[0]["role"] is None


def test_block_cancel_decline_and_remove():
    login()
    blocker, blocker_account = make_guest("friendblock", "Friend Block")
    assert client.post("/api/friends/requests", json={"username": "friendblock"}).status_code == 200
    request_id = blocker.get("/api/friends").json()["incoming"][0]["request_id"]
    blocker.post(f"/api/friends/requests/{request_id}/accept")

    blocked = blocker.post(f"/api/friends/{client.get('/api/me').json()['id']}/block")
    assert blocked.status_code == 200
    assert blocked.json()["friends"] == []
    assert [row["user"]["username"] for row in blocked.json()["blocked"]] == ["owner"]

    # A blocked account cannot send a new request, and cannot unblock themselves.
    assert client.post("/api/friends/requests", json={"username": "friendblock"}).status_code == 403
    assert client.delete(
        f"/api/friends/{blocker_account['id']}/block"
    ).status_code == 404

    blocker.delete(f"/api/friends/{client.get('/api/me').json()['id']}/block")

    # Requests can be withdrawn, and incoming ones declined.
    login()
    assert client.post("/api/friends/requests", json={"username": "friendblock"}).status_code == 200
    outgoing_id = client.get("/api/friends").json()["outgoing"][0]["request_id"]
    assert client.delete(f"/api/friends/requests/{outgoing_id}").status_code == 200
    assert client.get("/api/friends").json()["outgoing"] == []

    login()
    decliner, _ = make_guest("frienddecline", "Friend Decline")
    assert decliner.post("/api/friends/requests", json={"username": "owner"}).status_code == 200
    incoming_id = client.get("/api/friends").json()["incoming"][0]["request_id"]
    assert client.post(f"/api/friends/requests/{incoming_id}/decline").status_code == 200
    assert client.get("/api/friends").json()["incoming"] == []

    # Removing an accepted friend leaves no row behind.
    login()
    assert client.post("/api/friends/requests", json={"username": "friendblock"}).status_code == 200
    reverse = blocker.get("/api/friends").json()["incoming"][0]["request_id"]
    blocker.post(f"/api/friends/requests/{reverse}/accept")
    assert client.delete(f"/api/friends/{blocker_account['id']}").status_code == 200
    # Earlier tests may leave their own friends behind; only this pair must be gone.
    remaining = [row["user"]["username"] for row in client.get("/api/friends").json()["friends"]]
    assert "friendblock" not in remaining
    assert blocker.get("/api/friends").json()["friends"] == []


def test_block_revokes_playlist_shares_both_ways():
    login()
    blocked_client, blocked_account = make_guest("friendrevoke", "Friend Revoke")

    assert client.post("/api/friends/requests", json={"username": "friendrevoke"}).status_code == 200
    request_id = blocked_client.get("/api/friends").json()["incoming"][0]["request_id"]
    assert blocked_client.post(f"/api/friends/requests/{request_id}/accept").status_code == 200

    mine = client.post("/api/playlists", json={"name": "Shared by owner"}).json()
    theirs = blocked_client.post("/api/playlists", json={"name": "Shared by friend"}).json()
    assert client.post(
        f"/api/playlists/{mine['id']}/shares/friends/{blocked_account['id']}",
        json={"role": "viewer"},
    ).status_code == 200
    assert blocked_client.post(
        f"/api/playlists/{theirs['id']}/shares",
        json={"username": "owner", "role": "editor"},
    ).status_code == 200

    # Both directions are open before the block.
    assert mine["id"] in [item["id"] for item in blocked_client.get("/api/playlists").json()]
    assert theirs["id"] in [item["id"] for item in client.get("/api/playlists").json()]

    blocked = client.post(f"/api/friends/{blocked_account['id']}/block")
    assert blocked.status_code == 200
    assert [row["user"]["username"] for row in blocked.json()["blocked"]] == ["friendrevoke"]

    # Blocking revoked the shares in both directions: neither side keeps access.
    assert all(item["id"] != mine["id"] for item in blocked_client.get("/api/playlists").json())
    assert blocked_client.get(f"/api/playlists/{mine['id']}").status_code == 404
    assert all(item["id"] != theirs["id"] for item in client.get("/api/playlists").json())
    assert client.get(f"/api/playlists/{theirs['id']}").status_code == 404
    assert client.get(f"/api/playlists/{mine['id']}/shares").json() == []
    assert blocked_client.get(f"/api/playlists/{theirs['id']}/shares").json() == []

    # The playlists themselves still belong to their owners.
    assert client.get(f"/api/playlists/{mine['id']}").status_code == 200
    assert blocked_client.get(f"/api/playlists/{theirs['id']}").status_code == 200


def test_blocked_accounts_cannot_share_playlists_again():
    login()
    blocked_client, blocked_account = make_guest("friendshareblock", "Friend Share Block")

    mine = client.post("/api/playlists", json={"name": "Owner after block"}).json()
    theirs = blocked_client.post("/api/playlists", json={"name": "Friend after block"}).json()

    assert client.post(f"/api/friends/{blocked_account['id']}/block").status_code == 200

    # The blocker cannot hand access back to the blocked account by username...
    refused = client.post(
        f"/api/playlists/{mine['id']}/shares",
        json={"username": "friendshareblock", "role": "viewer"},
    )
    assert refused.status_code == 403
    # ...and the blocked account cannot share their playlists with the blocker.
    refused = blocked_client.post(
        f"/api/playlists/{theirs['id']}/shares",
        json={"username": "owner", "role": "editor"},
    )
    assert refused.status_code == 403

    assert client.get(f"/api/playlists/{mine['id']}/shares").json() == []
    assert blocked_client.get(f"/api/playlists/{theirs['id']}/shares").json() == []
    assert all(item["id"] != theirs["id"] for item in client.get("/api/playlists").json())
    assert all(item["id"] != mine["id"] for item in blocked_client.get("/api/playlists").json())

    # Unblocking lifts the refusal; sharing is only closed while the block lasts.
    assert client.delete(f"/api/friends/{blocked_account['id']}/block").status_code == 200
    assert client.post(
        f"/api/playlists/{mine['id']}/shares",
        json={"username": "friendshareblock", "role": "viewer"},
    ).status_code == 200
