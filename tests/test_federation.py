"""Federation foundation: identity, discovery, pairing, signatures and replay."""

import os
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import delete

os.environ.setdefault("AURALITH_OWNER_USERNAME", "owner")
os.environ.setdefault("AURALITH_OWNER_PASSWORD", "TestPassword123!")
os.environ.setdefault("AURALITH_ALLOW_INSECURE_COOKIES", "true")
os.environ.setdefault("AURALITH_COOKIE_SECURE", "false")
os.environ.setdefault("AURALITH_ALLOW_VERCEL_ORIGINS", "false")
os.environ.setdefault("AURALITH_CORS_ORIGINS", "https://auralith-smoky.vercel.app")

if "apps.api.runtime" not in sys.modules:
    # Running this file on its own: build the test schema with the real migrations,
    # exactly as test_api does when the whole suite runs.
    _data_dir = Path(tempfile.mkdtemp(prefix="auralith-federation-test-"))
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
from apps.api.infrastructure.federation import discovery, identity, signing
from apps.api.infrastructure.federation import outbox as federation_outbox
from apps.api.models import (
    FederationNonce,
    FederationOutbox,
    InstanceSetting,
    RemoteInstance,
)
from apps.api.runtime import SessionLocal

client = TestClient(app)
VERIFY_PATH = "/api/federation/verify"


def login():
    response = client.post(
        "/api/auth/login",
        json={"username": "owner", "password": "TestPassword123!"},
    )
    assert response.status_code == 200
    return client


def _clear_federation_rows():
    with SessionLocal() as db:
        db.execute(delete(FederationOutbox))
        db.execute(delete(FederationNonce))
        db.execute(delete(RemoteInstance))
        # Drop the owner's stored choice too, so each test starts from the env.
        db.execute(
            delete(InstanceSetting).where(
                InstanceSetting.key == identity.FEDERATION_MODE_KEY
            )
        )
        db.commit()


@pytest.fixture()
def federation(monkeypatch):
    monkeypatch.setenv("AURALITH_FEDERATION_ENABLED", "true")
    _clear_federation_rows()
    yield
    _clear_federation_rows()


def _fake_instance(monkeypatch, instance_id="remote-alpha-1", name="Otra instancia"):
    """Stand in for the network: the discovery of a healthy remote instance."""

    def fetch_identity(url):
        return {
            "instance_id": instance_id,
            "base_url": url.rstrip("/"),
            "name": name,
            "protocol": 1,
            "features": ["signed-requests", "remote-audio"],
        }

    monkeypatch.setattr(discovery, "fetch_identity", fetch_identity)


def _pair(monkeypatch, secret, instance_id="remote-bravo"):
    _fake_instance(monkeypatch, instance_id=instance_id)
    login()
    response = client.post(
        "/api/federation/instances",
        json={"url": "https://music.example", "secret": secret},
    )
    assert response.status_code == 201
    return instance_id


def test_discovery_endpoint_is_public_and_never_leaks_the_secret(federation):
    response = client.get("/.well-known/auralith")

    assert response.status_code == 200
    payload = response.json()
    assert payload["protocol"] == identity.PROTOCOL_VERSION == 14
    assert payload["federation"] is True
    assert len(payload["instance_id"]) == 32
    assert payload["discovery"] == "/.well-known/auralith"
    assert "signed-requests" in payload["features"]
    assert "symmetric-pairing" in payload["features"]
    assert "signed-unpair" in payload["features"]
    assert "approved-pairing" in payload["features"]
    assert "remote-audio" in payload["features"]
    assert "remote-library" in payload["features"]
    assert "remote-library-audio" in payload["features"]
    assert "remote-items" in payload["features"]
    assert "remote-profiles" in payload["features"]
    assert "public-playlists" in payload["features"]
    assert "remote-playlist-downloads" in payload["features"]
    assert "federated-jams" in payload["features"]
    assert "public-track-search" in payload["features"]
    assert "secret" not in response.text.lower()


def test_federation_is_off_until_the_owner_enables_it(monkeypatch):
    monkeypatch.setenv("AURALITH_FEDERATION_ENABLED", "false")
    _clear_federation_rows()
    login()

    assert client.get("/api/federation").json()["enabled"] is False
    # A private instance does not even answer discovery.
    assert client.get("/.well-known/auralith").status_code == 404
    assert client.post("/api/federation/verify").status_code == 403
    assert (
        client.post(
            "/api/federation/instances", json={"url": "https://music.example"}
        ).status_code
        == 403
    )


def test_only_the_owner_can_manage_instances(federation):
    anonymous = TestClient(app)

    assert anonymous.get("/api/federation").status_code == 401
    assert (
        anonymous.post(
            "/api/federation/instances", json={"url": "https://music.example"}
        ).status_code
        == 401
    )
    assert (
        anonymous.post(
            "/api/federation/settings", json={"mode": "federated"}
        ).status_code
        == 401
    )


def test_the_owner_makes_the_instance_private_or_federated(monkeypatch):
    monkeypatch.setenv("AURALITH_FEDERATION_ENABLED", "false")
    _clear_federation_rows()
    login()

    assert client.get("/api/federation").json()["mode"] == "private"
    assert client.get("/.well-known/auralith").status_code == 404
    assert client.post("/api/federation/verify").status_code == 403

    switched = client.post("/api/federation/settings", json={"mode": "federated"})
    assert switched.status_code == 200
    assert switched.json()["mode"] == "federated"
    assert client.get("/.well-known/auralith").status_code == 200

    back = client.post("/api/federation/settings", json={"mode": "private"})
    assert back.status_code == 200
    assert client.get("/api/federation").json()["mode"] == "private"
    # A private instance stops answering discovery entirely.
    assert client.get("/.well-known/auralith").status_code == 404


def test_the_stored_choice_beats_the_environment(federation):
    # The fixture enables federation through AURALITH_FEDERATION_ENABLED.
    login()
    assert client.get("/.well-known/auralith").status_code == 200

    client.post("/api/federation/settings", json={"mode": "private"})

    assert client.get("/.well-known/auralith").status_code == 404


def test_an_unknown_mode_is_refused(federation):
    login()

    assert (
        client.post("/api/federation/settings", json={"mode": "open"}).status_code
        == 422
    )


def test_pairing_shows_the_secret_only_once(federation, monkeypatch):
    _fake_instance(monkeypatch)
    login()

    first = client.post(
        "/api/federation/instances", json={"url": "https://music.example"}
    )
    assert first.status_code == 201
    created = first.json()
    assert created["secret_created"] is True
    assert created["status"] == "discovered"
    assert len(created["secret"]) >= 32
    assert created["instance_id"] == "remote-alpha-1"
    # What the peer announced is recorded, so later phases can gate on it.
    assert created["features"] == ["signed-requests", "remote-audio"]

    again = client.post(
        "/api/federation/instances", json={"url": "https://music.example"}
    )
    assert again.status_code == 201
    repeat = again.json()
    assert repeat["secret_created"] is False
    assert "secret" not in repeat
    assert repeat["has_secret"] is True


def test_the_same_instance_cannot_pair_with_itself(federation, monkeypatch):
    login()
    own_id = client.get("/api/federation").json()["instance_id"]
    _fake_instance(monkeypatch, instance_id=own_id)

    response = client.post(
        "/api/federation/instances", json={"url": "https://music.example"}
    )

    assert response.status_code == 400
    assert "same instance" in response.json()["detail"]


def test_a_paired_instance_proves_itself(federation, monkeypatch):
    secret = "shared-secret-" + "x" * 32
    instance_id = _pair(monkeypatch, secret)

    headers = signing.signature_headers(secret, instance_id, "POST", VERIFY_PATH)
    response = client.post(VERIFY_PATH, headers=headers)

    assert response.status_code == 200
    assert response.json()["ok"] is True
    assert response.json()["instance_id"] == client.get("/api/federation").json()[
        "instance_id"
    ]
    remote = client.get("/api/federation").json()["instances"][0]
    assert remote["status"] == "paired"
    assert remote["last_seen_at"].endswith("+00:00")


def test_replaying_a_signed_request_is_refused(federation, monkeypatch):
    secret = "shared-secret-" + "y" * 32
    instance_id = _pair(monkeypatch, secret)
    headers = signing.signature_headers(secret, instance_id, "POST", VERIFY_PATH)

    assert client.post(VERIFY_PATH, headers=headers).status_code == 200
    replay = client.post(VERIFY_PATH, headers=headers)

    assert replay.status_code == 409
    assert "Replay" in replay.json()["detail"]


def test_stale_and_tampered_signatures_are_refused(federation, monkeypatch):
    secret = "shared-secret-" + "z" * 32
    instance_id = _pair(monkeypatch, secret)

    stale = signing.signature_headers(
        secret, instance_id, "POST", VERIFY_PATH, timestamp=int(time.time()) - 3600
    )
    assert client.post(VERIFY_PATH, headers=stale).status_code == 401

    tampered = signing.signature_headers(secret, instance_id, "POST", VERIFY_PATH)
    tampered[signing.SIGNATURE_HEADER] = "0" * 64
    assert client.post(VERIFY_PATH, headers=tampered).status_code == 401


def test_an_instance_that_was_never_paired_cannot_sign_requests(federation):
    headers = signing.signature_headers(
        "another-secret-" + "q" * 32, "nobody-home-1", "POST", VERIFY_PATH
    )

    assert client.post(VERIFY_PATH, headers=headers).status_code == 401


def test_removing_an_instance_forgets_it(federation, monkeypatch):
    secret = "shared-secret-" + "w" * 32
    instance_id = _pair(monkeypatch, secret)

    removed = client.delete(f"/api/federation/instances/{instance_id}")

    assert removed.status_code == 200
    assert removed.json()["removed"] == instance_id
    assert client.get("/api/federation").json()["instances"] == []
    headers = signing.signature_headers(secret, instance_id, "POST", VERIFY_PATH)
    assert client.post(VERIFY_PATH, headers=headers).status_code == 401


@pytest.mark.parametrize(
    "url",
    [
        "http://music.example",
        "https://user:secret@music.example",
        "https://music.example/?a=1",
        "music.example",
        "",
    ],
)
def test_only_plain_https_urls_are_accepted(url):
    with pytest.raises(discovery.DiscoveryError):
        discovery.normalize_base_url(url)


@pytest.mark.parametrize(
    "address",
    ["127.0.0.1", "10.0.0.5", "192.168.1.10", "169.254.169.254", "::1", "0.0.0.0"],
)
def test_private_and_reserved_addresses_are_refused(address):
    assert discovery.is_public_address(address) is False
    with pytest.raises(discovery.DiscoveryError):
        discovery.assert_public_host(address)


def test_a_public_address_is_allowed():
    assert discovery.is_public_address("8.8.8.8") is True


def test_public_host_validation_returns_the_addresses_to_pin(monkeypatch):
    monkeypatch.setattr(
        discovery.socket,
        "getaddrinfo",
        lambda hostname, port: [
            (2, 1, 6, "", ("8.8.8.8", 0)),
            (2, 1, 6, "", ("1.1.1.1", 0)),
        ],
    )

    assert discovery.assert_public_host("peer.example") == ("8.8.8.8", "1.1.1.1")


def test_outbox_delivery_is_kept_after_the_fast_retry_window(federation):
    with SessionLocal() as db:
        row = FederationOutbox(
            instance_id="remote-alpha-1",
            resource="playlist:12:remote-key",
            path="/api/federation/playlists/revoke",
            payload="{}",
            attempts=federation_outbox.MAX_ATTEMPTS - 1,
            next_attempt_at=datetime.now(timezone.utc).replace(tzinfo=None),
        )
        db.add(row)
        db.commit()
        row_id = row.id

        federation_outbox._reschedule(db, row, "peer unavailable")
        db.commit()
        saved = db.get(FederationOutbox, row_id)

        assert saved is not None
        assert saved.attempts == federation_outbox.MAX_ATTEMPTS
        assert saved.last_error == "peer unavailable"
        assert saved.next_attempt_at > datetime.now(timezone.utc).replace(tzinfo=None)

        federation_outbox._reschedule(db, saved, "peer still unavailable")
        db.commit()
        saved = db.get(FederationOutbox, row_id)
        assert saved is not None
        assert saved.attempts == federation_outbox.MAX_ATTEMPTS


def test_federation_status_exposes_pending_delivery_details(federation):
    with SessionLocal() as db:
        db.add(
            RemoteInstance(
                instance_id="pending-peer-1",
                base_url="https://peer.example",
                name="Peer pendiente",
                status="paired",
                secret="s" * 40,
            )
        )
        db.add(
            FederationOutbox(
                instance_id="pending-peer-1",
                resource="playlist:12:remote-key",
                path="/api/federation/playlists/revoke",
                payload="{}",
                attempts=20,
                next_attempt_at=(
                    datetime.now(timezone.utc).replace(tzinfo=None)
                    + timedelta(minutes=30)
                ),
                last_error="HTTP 503",
            )
        )
        db.commit()

    login()
    response = client.get("/api/federation")
    assert response.status_code == 200
    outbox = response.json()["outbox"]
    assert outbox["pending"] == 1
    assert outbox["has_more"] is False
    assert len(outbox["deliveries"]) == 1
    delivery = outbox["deliveries"][0]
    assert delivery["instance_id"] == "pending-peer-1"
    assert delivery["instance_name"] == "Peer pendiente"
    assert delivery["path"] == "/api/federation/playlists/revoke"
    assert delivery["attempts"] == 20
    assert delivery["last_error"] == "HTTP 503"
    assert delivery["next_attempt_at"]


def test_federation_outbox_pages_through_the_full_queue(federation):
    next_attempt = datetime.now(timezone.utc).replace(tzinfo=None)
    with SessionLocal() as db:
        for index in range(12):
            db.add(
                FederationOutbox(
                    instance_id="pending-peer-1",
                    resource=f"playlist:{index}:remote-key",
                    path="/api/federation/playlists/receive",
                    payload="{}",
                    attempts=index,
                    next_attempt_at=next_attempt + timedelta(seconds=index),
                )
            )
        db.commit()

    login()
    first = client.get("/api/federation/outbox?offset=0&limit=10").json()
    second = client.get("/api/federation/outbox?offset=10&limit=10").json()

    assert first["pending"] == second["pending"] == 12
    assert len(first["deliveries"]) == 10
    assert first["has_more"] is True
    assert len(second["deliveries"]) == 2
    assert second["has_more"] is False
    first_ids = {row["id"] for row in first["deliveries"]}
    second_ids = {row["id"] for row in second["deliveries"]}
    assert first_ids.isdisjoint(second_ids)


def test_owner_can_retry_an_instance_queue(monkeypatch, federation):
    future = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=1)
    with SessionLocal() as db:
        rows = [
            FederationOutbox(
                instance_id=instance_id,
                resource=f"playlist:{index}:remote-key",
                path="/api/federation/playlists/revoke",
                payload="{}",
                attempts=20,
                next_attempt_at=future,
            )
            for instance_id, index in (
                ("retry-peer-1", 1),
                ("retry-peer-1", 2),
                ("other-peer-1", 3),
            )
        ]
        db.add_all(rows)
        db.commit()
        delivery_id = rows[0].id

    flushed = []
    monkeypatch.setattr(federation_outbox, "flush_instance", flushed.append)
    login()
    response = client.post(f"/api/federation/outbox/{delivery_id}/retry")

    assert response.status_code == 202
    assert response.json() == {"instance_id": "retry-peer-1", "scheduled": 2}
    assert flushed == ["retry-peer-1"]
    with SessionLocal() as db:
        queued = db.query(FederationOutbox).order_by(FederationOutbox.id).all()
        retry_rows = [row for row in queued if row.instance_id == "retry-peer-1"]
        untouched = next(row for row in queued if row.instance_id == "other-peer-1")
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        assert all(row.next_attempt_at <= now for row in retry_rows)
        assert untouched.next_attempt_at == future


def test_discovery_requires_federation_and_a_known_protocol():
    valid = {"instance_id": "remote-1", "name": "Otra", "protocol": 1, "federation": True}
    assert discovery.validate_identity(valid, "https://music.example")["name"] == "Otra"

    with pytest.raises(discovery.DiscoveryError):
        discovery.validate_identity({**valid, "federation": False}, "https://music.example")
    with pytest.raises(discovery.DiscoveryError):
        discovery.validate_identity({**valid, "protocol": 99}, "https://music.example")
    with pytest.raises(discovery.DiscoveryError):
        discovery.validate_identity({**valid, "instance_id": "ab"}, "https://music.example")


def test_the_signature_covers_method_path_and_body():
    secret = "s" * 32
    headers = signing.signature_headers(
        secret, "peer", "POST", VERIFY_PATH, b'{"a":1}'
    )

    assert signing.verify_request(secret, headers, "POST", VERIFY_PATH, b'{"a":1}')
    with pytest.raises(signing.FederationAuthError):
        signing.verify_request(secret, headers, "GET", VERIFY_PATH, b'{"a":1}')
    with pytest.raises(signing.FederationAuthError):
        signing.verify_request(secret, headers, "POST", "/api/federation/other", b'{"a":1}')
    with pytest.raises(signing.FederationAuthError):
        signing.verify_request(secret, headers, "POST", VERIFY_PATH, b'{"a":2}')


def test_a_timestamp_outside_the_window_is_refused():
    secret = "s" * 32
    now = 1_800_000_000

    inside = signing.signature_headers(
        secret, "peer", "POST", VERIFY_PATH, timestamp=now - signing.MAX_SKEW_SECONDS
    )
    assert signing.verify_request(secret, inside, "POST", VERIFY_PATH, now=now)

    outside = signing.signature_headers(
        secret, "peer", "POST", VERIFY_PATH, timestamp=now - signing.MAX_SKEW_SECONDS - 1
    )
    with pytest.raises(signing.FederationAuthError):
        signing.verify_request(secret, outside, "POST", VERIFY_PATH, now=now)


def test_the_instance_identity_is_stable():
    with SessionLocal() as db:
        first = identity.instance_id(db)
        assert identity.instance_id(db) == first
        assert len(first) == 32
        assert len(identity.instance_secret(db)) >= identity.MIN_SECRET_LENGTH


def test_the_pairing_proof_binds_the_instance_the_url_and_the_time():
    secret = "p" * 40
    now = 1_800_000_000
    nonce = "n" * 20
    proof = signing.pairing_proof(secret, "peer-1", "https://peer.example", now, nonce)

    signing.verify_pairing_proof(
        secret, "peer-1", "https://peer.example", now, nonce, proof, now=now
    )
    with pytest.raises(signing.FederationAuthError):
        signing.verify_pairing_proof(
            secret, "peer-2", "https://peer.example", now, nonce, proof, now=now
        )
    with pytest.raises(signing.FederationAuthError):
        signing.verify_pairing_proof(
            secret, "peer-1", "https://other.example", now, nonce, proof, now=now
        )
    with pytest.raises(signing.FederationAuthError):
        signing.verify_pairing_proof(
            secret,
            "peer-1",
            "https://peer.example",
            now - signing.MAX_SKEW_SECONDS - 1,
            nonce,
            proof,
            now=now,
        )
    with pytest.raises(signing.FederationAuthError):
        signing.verify_pairing_proof(
            secret, "peer-1", "https://peer.example", now, nonce, "0" * 64, now=now
        )
    with pytest.raises(signing.FederationAuthError):
        signing.verify_pairing_proof(
            "short", "peer-1", "https://peer.example", now, nonce, proof, now=now
        )


def test_loopback_is_refused_without_the_test_flag(monkeypatch):
    monkeypatch.setenv("AURALITH_ENV", "development")
    monkeypatch.delenv(discovery.TEST_LOOPBACK_ENV, raising=False)
    monkeypatch.delenv(discovery.TEST_HOSTS_ENV, raising=False)

    with pytest.raises(discovery.DiscoveryError):
        discovery.normalize_base_url("http://127.0.0.1:8123")


def test_loopback_is_refused_outside_a_development_instance(monkeypatch):
    monkeypatch.setenv("AURALITH_ENV", "production")
    monkeypatch.setenv(discovery.TEST_LOOPBACK_ENV, "true")
    monkeypatch.setenv(discovery.TEST_HOSTS_ENV, "127.0.0.1:8123")

    with pytest.raises(discovery.DiscoveryError):
        discovery.normalize_base_url("http://127.0.0.1:8123")


def test_only_a_listed_loopback_origin_is_allowed_in_development(monkeypatch):
    monkeypatch.setenv("AURALITH_ENV", "development")
    monkeypatch.setenv(discovery.TEST_LOOPBACK_ENV, "true")
    monkeypatch.setenv(discovery.TEST_HOSTS_ENV, "127.0.0.1:8123")

    assert discovery.normalize_base_url("http://127.0.0.1:8123") == "http://127.0.0.1:8123"
    with pytest.raises(discovery.DiscoveryError):
        discovery.normalize_base_url("http://127.0.0.1:9999")
    # HTTPS stays normal for any host here; only the resolved address is vetted.
    assert (
        discovery.normalize_base_url("https://music.example:8123")
        == "https://music.example:8123"
    )
