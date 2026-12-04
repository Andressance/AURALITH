"""Federation across two real Auralith instances on loopback.

These tests start two uvicorn processes with separate databases (see
``tests/federation_harness.py``), so pairing, signatures and unpairing are proven
over real sockets instead of inside one process. Set ``AURALITH_FEDERATION_LIVE=0``
to skip them.
"""

import os
import secrets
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
    response = alpha.post("/api/federation/instances", json={"url": bravo.base_url})
    assert response.status_code == 201, response.text
    return response.json()


def test_pairing_in_one_step_links_both_instances(cluster):
    alpha, bravo = cluster.instances
    assert alpha.instance_id != bravo.instance_id

    created = _pair(alpha, bravo)

    assert created["pairing"]["mode"] == "symmetric"
    assert created["pairing"]["paired"] is True
    assert created["status"] == "paired"
    assert created["instance_id"] == bravo.instance_id
    # Both sides already stored the secret, so there is nothing to copy by hand.
    assert "secret" not in created
    assert created["secret_created"] is False

    on_bravo = bravo.get("/api/federation").json()["instances"]
    assert [item["instance_id"] for item in on_bravo] == [alpha.instance_id]
    assert on_bravo[0]["status"] == "paired"
    assert on_bravo[0]["has_secret"] is True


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


def test_a_private_instance_cannot_be_paired_with(cluster):
    alpha, bravo = cluster.instances
    assert bravo.post("/api/federation/settings", json={"mode": "private"}).status_code == 200

    response = alpha.post("/api/federation/instances", json={"url": bravo.base_url})

    assert response.status_code == 400
    assert alpha.get("/api/federation").json()["instances"] == []


def test_unpairing_forgets_the_peer_on_both_sides(cluster):
    alpha, bravo = cluster.instances
    _pair(alpha, bravo)

    removed = alpha.delete(f"/api/federation/instances/{bravo.instance_id}")

    assert removed.status_code == 200
    assert removed.json()["peer_notified"] is True
    assert alpha.get("/api/federation").json()["instances"] == []
    assert bravo.get("/api/federation").json()["instances"] == []
