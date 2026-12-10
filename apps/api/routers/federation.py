"""Federation: public identity, pairing and signed requests.

Nothing here reads another instance's library. This layer only answers who an
instance is, lets the owner pair with another instance, and proves that a request
really came from it: the pieces remote friends and remote playlists stand on.

A private instance (the default) exposes nothing: its discovery endpoint answers
404 and signed requests are refused, so a stranger cannot even learn its id.
"""

import json
import logging
import os
import secrets
import time
from datetime import datetime, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from apps.api.core.security import SlidingWindowRateLimiter, get_client_ip
from apps.api.deps import current_user, db_session, require_owner
from apps.api.infrastructure.federation import (
    client,
    discovery,
    identity,
    jams as jam_wire,
    outbox as federation_outbox,
    signing,
)
from apps.api.infrastructure.offline_copies import purge_instance
from apps.api.instance_settings import set_setting
from apps.api.models import (
    BlockedRemoteInstance,
    FederationNonce,
    FederationOutbox,
    PairingRequest,
    RemoteAudioGrant,
    RemoteFriendship,
    RemoteInstance,
    RemoteItemShare,
    RemoteLibraryShare,
    RemotePlaylistShare,
    SharedRemoteItem,
    SharedRemoteLibrary,
    SharedRemotePlaylist,
    User,
    normalize_utc,
)

logger = logging.getLogger(__name__)

router = APIRouter()

# A paired instance may call the verification endpoint on a loop; anything much
# faster than a handshake is a misbehaving or hostile peer.
verified_rate_limiter = SlidingWindowRateLimiter()
VERIFY_LIMIT = 60
VERIFY_LIMIT_ENV = "AURALITH_FEDERATION_REQUEST_LIMIT_PER_MINUTE"
VERIFY_WINDOW_SECONDS = 60

# Pairing is the only unauthenticated call, and it stores a row: it is limited per
# client address and the table has a ceiling, so a stranger cannot fill it.
pair_rate_limiter = SlidingWindowRateLimiter()
DEFAULT_PAIR_LIMIT = 10
PAIR_LIMIT_ENV = "AURALITH_FEDERATION_PAIR_LIMIT_PER_MINUTE"
PAIR_WINDOW_SECONDS = 60
# A ceiling keeps the table bounded. It is only reached by the owner accepting
# requests, so a full table is resolved by removing one, never by churn. It can
# be lowered on a small instance.
DEFAULT_MAX_INSTANCES = 100
MAX_INSTANCES_ENV = "AURALITH_FEDERATION_MAX_INSTANCES"
# Requests that wait for the owner are not peers and have their own queue.
DEFAULT_MAX_PENDING = 100
DEFAULT_MAX_PENDING_PER_ADDRESS = 10
MAX_PENDING_ENV = "AURALITH_FEDERATION_MAX_PENDING"
MAX_PENDING_PER_ADDRESS_ENV = "AURALITH_FEDERATION_MAX_PENDING_PER_ADDRESS"
PAIR_PATH = "/api/federation/pair"
UNPAIR_PATH = "/api/federation/unpair"
VERIFY_PATH = "/api/federation/verify"
OUTBOX_STATUS_LIMIT = 10
OUTBOX_STATUS_MAX_LIMIT = 50


class InstancePayload(BaseModel):
    url: str = Field(min_length=8, max_length=255)
    secret: str | None = Field(
        default=None,
        min_length=identity.MIN_SECRET_LENGTH,
        max_length=128,
    )
    # Skip the one-step exchange and keep the secret to paste by hand.
    manual: bool = False


class PairPayload(BaseModel):
    """What an instance sends to be stored by the other side in one step."""

    instance_id: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    base_url: str = Field(min_length=8, max_length=255)
    name: str | None = Field(default=None, max_length=identity.NAME_LIMIT)
    secret: str = Field(min_length=signing.MIN_PAIRING_SECRET_LENGTH, max_length=128)
    timestamp: int
    nonce: str = Field(min_length=16, max_length=64)
    proof: str = Field(
        min_length=signing.SIGNATURE_HEX_LENGTH,
        max_length=signing.SIGNATURE_HEX_LENGTH,
    )


class FederationModePayload(BaseModel):
    mode: Literal["private", "federated"]


def _require_enabled(db: Session) -> None:
    if not identity.federation_enabled(db):
        raise HTTPException(
            status_code=403,
            detail="This instance is private; switch it to federated first",
        )


def _serialize(remote: RemoteInstance) -> dict:
    return {
        "instance_id": remote.instance_id,
        "base_url": remote.base_url,
        "name": remote.name,
        "status": remote.status,
        "features": identity.parse_features(remote.features),
        "has_secret": bool(remote.secret),
        "last_seen_at": (
            normalize_utc(remote.last_seen_at).isoformat() if remote.last_seen_at else None
        ),
        "created_at": (
            normalize_utc(remote.created_at).isoformat() if remote.created_at else None
        ),
    }


def _serialize_blocked(blocked: BlockedRemoteInstance) -> dict:
    return {
        "instance_id": blocked.instance_id,
        "base_url": blocked.base_url,
        "name": blocked.name,
        "blocked_at": normalize_utc(blocked.created_at).isoformat(),
    }


def _is_blocked(db: Session, instance_id: str) -> bool:
    return db.scalar(
        select(BlockedRemoteInstance.id).where(
            BlockedRemoteInstance.instance_id == instance_id
        )
    ) is not None


def _outbox_page(db: Session, offset: int = 0, limit: int = OUTBOX_STATUS_LIMIT) -> dict:
    limit = min(OUTBOX_STATUS_MAX_LIMIT, max(1, limit))
    pending_deliveries = (
        db.scalar(select(func.count()).select_from(FederationOutbox)) or 0
    )
    next_delivery = db.scalar(select(func.min(FederationOutbox.next_attempt_at)))
    pending_rows = db.scalars(
        select(FederationOutbox)
        .order_by(FederationOutbox.next_attempt_at, FederationOutbox.id)
        .offset(offset)
        .limit(limit)
    ).all()
    remote_names = {
        remote.instance_id: remote.name
        for remote in db.scalars(select(RemoteInstance)).all()
    }
    return {
        "pending": int(pending_deliveries),
        "offset": offset,
        "limit": limit,
        "has_more": offset + len(pending_rows) < pending_deliveries,
        "next_attempt_at": (
            normalize_utc(next_delivery).isoformat() if next_delivery else None
        ),
        "deliveries": [
            {
                "id": row.id,
                "instance_id": row.instance_id,
                "instance_name": remote_names.get(row.instance_id),
                "path": row.path,
                "attempts": row.attempts,
                "last_error": row.last_error,
                "next_attempt_at": normalize_utc(row.next_attempt_at).isoformat(),
            }
            for row in pending_rows
        ],
    }


def _status(db: Session) -> dict:
    remotes = db.scalars(select(RemoteInstance).order_by(RemoteInstance.id)).all()
    mode = identity.federation_mode(db)
    outbox_status = _outbox_page(db)
    return {
        "mode": mode,
        "enabled": mode == identity.MODE_FEDERATED,
        "protocol": identity.PROTOCOL_VERSION,
        "instance_id": identity.instance_id(db),
        "name": identity.instance_name(),
        "discovery": discovery.WELL_KNOWN_PATH,
        "instances": [_serialize(remote) for remote in remotes],
        "blocked_instances": [
            _serialize_blocked(blocked)
            for blocked in db.scalars(
                select(BlockedRemoteInstance).order_by(BlockedRemoteInstance.id)
            ).all()
        ],
        "requests": [
            _serialize_request(pending)
            for pending in db.scalars(
                select(PairingRequest).order_by(PairingRequest.id)
            ).all()
        ],
        # Deliveries a peer could not take yet: retried in the background.
        "outbox": outbox_status,
    }


def _find(db: Session, instance_id: str) -> RemoteInstance | None:
    return db.scalar(
        select(RemoteInstance).where(RemoteInstance.instance_id == instance_id)
    )


def _verify_limit() -> int:
    try:
        value = int(os.getenv(VERIFY_LIMIT_ENV, str(VERIFY_LIMIT)))
    except ValueError:
        return VERIFY_LIMIT
    return max(1, value)


def _pair_limit() -> int:
    try:
        value = int(os.getenv(PAIR_LIMIT_ENV, str(DEFAULT_PAIR_LIMIT)))
    except ValueError:
        return DEFAULT_PAIR_LIMIT
    return max(1, value)


def _instance_limit() -> int:
    try:
        value = int(os.getenv(MAX_INSTANCES_ENV, str(DEFAULT_MAX_INSTANCES)))
    except ValueError:
        return DEFAULT_MAX_INSTANCES
    return max(2, value)


def _pending_limits() -> tuple[int, int]:
    """(per address, total) requests that may wait for the owner."""
    try:
        total = int(os.getenv(MAX_PENDING_ENV, str(DEFAULT_MAX_PENDING)))
    except ValueError:
        total = DEFAULT_MAX_PENDING
    try:
        per_address = int(
            os.getenv(MAX_PENDING_PER_ADDRESS_ENV, str(DEFAULT_MAX_PENDING_PER_ADDRESS))
        )
    except ValueError:
        per_address = DEFAULT_MAX_PENDING_PER_ADDRESS
    return max(1, per_address), max(1, total)


def _serialize_request(pending: PairingRequest) -> dict:
    return {
        "instance_id": pending.instance_id,
        "base_url": pending.base_url,
        "name": pending.name,
        "requested_at": (
            normalize_utc(pending.created_at).isoformat()
            if pending.created_at
            else None
        ),
    }


def _store_pairing_request(
    db: Session, found: dict, payload: "PairPayload", address: str
) -> None:
    """Queue an unknown instance for the owner instead of making it a peer.

    This is the churn defence: a fake instance can only add or replace its own
    requests, never a peer, so it cannot evict a legitimate pairing. A single
    source replaces only its own oldest request even when the queue is full.
    """
    existing = db.scalar(
        select(PairingRequest).where(
            PairingRequest.instance_id == found["instance_id"]
        )
    )
    if existing is not None:
        existing.base_url = found["base_url"]
        existing.name = found["name"]
        existing.secret = payload.secret
        existing.source_address = address
        db.commit()
        return

    per_address, total = _pending_limits()
    own = db.scalars(
        select(PairingRequest)
        .where(PairingRequest.source_address == address)
        .order_by(PairingRequest.created_at, PairingRequest.id)
    ).all()
    if len(own) >= per_address:
        db.delete(own[0])
        db.commit()

    current = db.scalar(select(func.count()).select_from(PairingRequest)) or 0
    if current >= total:
        raise HTTPException(
            status_code=429,
            detail="Too many pairing requests are waiting for approval",
        )
    db.add(
        PairingRequest(
            instance_id=found["instance_id"],
            base_url=found["base_url"],
            name=found["name"],
            secret=payload.secret,
            source_address=address,
        )
    )
    db.commit()


def _confirm_peer(db: Session, remote: RemoteInstance) -> tuple[bool, str]:
    """Prove this instance to a peer with a signed request and record the answer."""
    if not remote.secret:
        return False, "No shared secret"
    try:
        status, body = client.post_signed(
            remote.base_url,
            VERIFY_PATH,
            {},
            remote.secret,
            identity.instance_id(db),
        )
    except client.FederationClientError as error:
        return False, str(error)
    if status != 200:
        return False, str(
            body.get("detail") or f"The other instance answered HTTP {status}"
        )
    if isinstance(body.get("features"), list):
        # A peer that predates features answers without the field; keep what
        # discovery already taught us instead of wiping it.
        remote.features = json.dumps(identity.clean_features(body["features"]))
    remote.status = "paired"
    remote.last_seen_at = datetime.now(timezone.utc).replace(tzinfo=None)
    db.commit()
    return True, ""


def _pair_symmetric(db: Session, remote: RemoteInstance, request: Request) -> dict:
    """Store this instance on the peer in one step, instead of pasting a secret twice.

    The initiator generates the secret, stores it here and sends it to the other
    instance inside a TLS request together with a proof. The receiver checks that
    URL against its own discovery document, so it cannot be told to pair with a
    third instance's id, and then proves itself back with a signed request. If the
    peer is unreachable or older, the caller falls back to the manual secret.
    """
    if not remote.secret:
        return {"mode": "manual", "paired": False, "detail": "No shared secret yet"}
    try:
        base_url = discovery.normalize_base_url(identity.public_base_url(request))
    except discovery.DiscoveryError as error:
        return {
            "mode": "manual",
            "paired": False,
            "detail": f"Set {identity.PUBLIC_URL_ENV} to this instance's public URL: {error}",
        }
    own_id = identity.instance_id(db)
    timestamp = int(time.time())
    nonce = secrets.token_urlsafe(signing.NONCE_BYTES)
    payload = {
        "instance_id": own_id,
        "base_url": base_url,
        "name": identity.instance_name(),
        "secret": remote.secret,
        "timestamp": timestamp,
        "nonce": nonce,
        "proof": signing.pairing_proof(remote.secret, own_id, base_url, timestamp, nonce),
    }
    try:
        status, body = client.post_json(remote.base_url, PAIR_PATH, payload)
    except client.FederationClientError as error:
        return {
            "mode": "manual",
            "paired": False,
            "detail": f"The other instance did not answer: {error}",
        }
    if status == 201 and body.get("status") == "pending":
        # The peer stored the secret with the request, so there is nothing to
        # paste; the pairing only waits for its owner.
        return {
            "mode": "symmetric",
            "paired": False,
            "pending": True,
            "detail": "Waiting for the other instance's owner to accept the pairing",
        }
    if status != 201 or not body.get("verified"):
        return {
            "mode": "symmetric",
            "paired": False,
            "detail": str(body.get("detail") or f"The other instance answered HTTP {status}"),
        }
    remote.status = "paired"
    remote.last_seen_at = datetime.now(timezone.utc).replace(tzinfo=None)
    db.commit()
    logger.info("Symmetric pairing completed with instance %s", remote.instance_id)
    return {"mode": "symmetric", "paired": True}


def _notify_unpair(db: Session, remote: RemoteInstance) -> bool:
    """Tell a peer this instance forgot it, so the pair ends on both sides."""
    if not remote.secret:
        return False
    try:
        status, _ = client.post_signed(
            remote.base_url,
            UNPAIR_PATH,
            {},
            remote.secret,
            identity.instance_id(db),
        )
    except client.FederationClientError:
        return False
    return status == 200


def _purge_instance_records(db: Session, instance_id: str) -> None:
    """Remove every friendship, share, grant and queued delivery for a peer."""
    purge_instance(db, instance_id)
    db.execute(delete(FederationNonce).where(FederationNonce.instance_id == instance_id))
    db.execute(delete(RemoteFriendship).where(RemoteFriendship.instance_id == instance_id))
    db.execute(delete(RemoteAudioGrant).where(RemoteAudioGrant.instance_id == instance_id))
    db.execute(delete(RemotePlaylistShare).where(RemotePlaylistShare.instance_id == instance_id))
    jam_wire.purge_instance_references(db, instance_id)
    jam_wire.purge_instance_participants(db, instance_id)
    db.execute(delete(SharedRemotePlaylist).where(SharedRemotePlaylist.instance_id == instance_id))
    db.execute(delete(RemoteLibraryShare).where(RemoteLibraryShare.instance_id == instance_id))
    db.execute(delete(SharedRemoteLibrary).where(SharedRemoteLibrary.instance_id == instance_id))
    db.execute(delete(RemoteItemShare).where(RemoteItemShare.instance_id == instance_id))
    db.execute(delete(SharedRemoteItem).where(SharedRemoteItem.instance_id == instance_id))
    db.execute(delete(FederationOutbox).where(FederationOutbox.instance_id == instance_id))
    db.execute(delete(PairingRequest).where(PairingRequest.instance_id == instance_id))


@router.get("/.well-known/auralith")
def well_known(db: Annotated[Session, Depends(db_session)]):
    """Public identity: what another instance reads before pairing.

    A private instance does not answer at all, so its id, name and existence stay
    with its owner.
    """
    if not identity.federation_enabled(db):
        raise HTTPException(status_code=404, detail="Not found")
    return {
        **identity.public_identity(db),
        "discovery": discovery.WELL_KNOWN_PATH,
        "api": "/api/federation/verify",
        "signature": {
            "algorithm": "hmac-sha256",
            "headers": [
                signing.INSTANCE_HEADER,
                signing.TIMESTAMP_HEADER,
                signing.NONCE_HEADER,
                signing.SIGNATURE_HEADER,
            ],
            "max_skew_seconds": signing.MAX_SKEW_SECONDS,
        },
    }


@router.get("/api/federation")
def federation_status(
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    """This instance's federation identity and the instances paired with it."""
    require_owner(user)
    return _status(db)


@router.get("/api/federation/outbox")
def federation_outbox_page(
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=OUTBOX_STATUS_LIMIT, ge=1, le=OUTBOX_STATUS_MAX_LIMIT),
):
    """List one bounded page of deliveries waiting for a peer."""
    require_owner(user)
    return _outbox_page(db, offset, limit)


@router.post("/api/federation/outbox/{delivery_id}/retry", status_code=202)
def retry_federation_delivery(
    delivery_id: int,
    background_tasks: BackgroundTasks,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    """Move this peer's ordered queue forward and retry it immediately."""
    require_owner(user)
    delivery = db.get(FederationOutbox, delivery_id)
    if delivery is None:
        raise HTTPException(status_code=404, detail="Unknown federation delivery")

    peer_id = delivery.instance_id
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    scheduled = db.execute(
        update(FederationOutbox)
        .where(FederationOutbox.instance_id == peer_id)
        .values(next_attempt_at=now)
    )
    db.commit()
    background_tasks.add_task(federation_outbox.flush_instance, peer_id)
    return {
        "instance_id": peer_id,
        "scheduled": scheduled.rowcount or 0,
    }


@router.post("/api/federation/settings")
def update_federation_settings(
    payload: FederationModePayload,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    """Switch between private and federated, now and after the next restart."""
    require_owner(user)
    set_setting(db, identity.FEDERATION_MODE_KEY, payload.mode)
    db.commit()
    logger.info("Federation mode set to %s", payload.mode)
    return _status(db)


@router.post("/api/federation/instances", status_code=201)
def add_instance(
    payload: InstancePayload,
    request: Request,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    """Pair with an instance by URL, learning who it is from its own discovery.

    Without a ``secret`` this instance creates one and returns it once so both
    owners can paste the same value on both sides. The pair is confirmed when the
    other instance signs its first request.
    """
    require_owner(user)
    _require_enabled(db)
    try:
        found = discovery.fetch_identity(payload.url)
    except discovery.DiscoveryError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    own_id = identity.instance_id(db)
    if found["instance_id"] == own_id:
        raise HTTPException(status_code=400, detail="That URL is this same instance")
    if _is_blocked(db, found["instance_id"]):
        raise HTTPException(status_code=403, detail="That instance is blocked here")

    remote = _find(db, found["instance_id"])
    created_secret = None
    if remote is None:
        remote = RemoteInstance(
            instance_id=found["instance_id"],
            base_url=found["base_url"],
            name=found["name"],
            status="discovered",
        )
        db.add(remote)
    remote.base_url = found["base_url"]
    remote.name = found["name"]
    remote.features = json.dumps(found.get("features") or [])
    if payload.secret:
        remote.secret = payload.secret
        remote.status = "discovered"
    elif not remote.secret:
        created_secret = identity.new_shared_secret()
        remote.secret = created_secret
        remote.status = "discovered"
    db.commit()
    db.refresh(remote)

    pairing = None
    if remote.secret and not payload.manual:
        pairing = _pair_symmetric(db, remote, request)

    body = _serialize(remote)
    body["pairing"] = pairing or {
        "mode": "manual",
        "paired": False,
        "detail": "Send this secret to the other instance's owner",
    }
    # A secret is only shown when the owner still has to paste it somewhere: with
    # a symmetric pairing both sides already stored it.
    manual_secret = bool(
        created_secret
        and not (
            pairing and (pairing.get("paired") or pairing.get("pending"))
        )
    )
    body["secret_created"] = manual_secret
    if manual_secret:
        body["secret"] = created_secret
        body["note"] = (
            "Give this secret to the other instance's owner: it is not shown again. "
            "The pairing is confirmed when that instance signs its first request."
        )
    return body


@router.delete("/api/federation/instances/{instance_id}")
def remove_instance(
    instance_id: str,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    """Forget an instance, and ask it to forget this one too."""
    require_owner(user)
    remote = _find(db, instance_id)
    if remote is None:
        raise HTTPException(status_code=404, detail="Unknown instance")
    peer_notified = _notify_unpair(db, remote)
    db.delete(remote)
    _purge_instance_records(db, instance_id)
    db.commit()
    logger.info("Removed instance %s (peer notified: %s)", instance_id, peer_notified)
    return {"removed": instance_id, "peer_notified": peer_notified}


@router.post("/api/federation/instances/{instance_id}/block")
def block_instance(
    instance_id: str,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    """Block a peer, unpair it and remove all of its local federation data."""
    require_owner(user)
    remote = _find(db, instance_id)
    pending = db.scalar(
        select(PairingRequest).where(PairingRequest.instance_id == instance_id)
    )
    blocked = db.scalar(
        select(BlockedRemoteInstance).where(
            BlockedRemoteInstance.instance_id == instance_id
        )
    )
    if remote is None and pending is None and blocked is None:
        raise HTTPException(status_code=404, detail="Unknown instance")

    base_url = remote.base_url if remote else pending.base_url if pending else blocked.base_url
    name = remote.name if remote else pending.name if pending else blocked.name
    if blocked is None:
        db.add(
            BlockedRemoteInstance(
                instance_id=instance_id,
                base_url=base_url,
                name=name,
            )
        )
    else:
        blocked.base_url = base_url
        blocked.name = name

    peer_notified = _notify_unpair(db, remote) if remote else False
    if remote is not None:
        db.delete(remote)
    _purge_instance_records(db, instance_id)
    db.commit()
    logger.info("Blocked federation instance %s", instance_id)
    return {"blocked": instance_id, "peer_notified": peer_notified}


@router.delete("/api/federation/blocked/{instance_id}")
def unblock_instance(
    instance_id: str,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    """Allow a blocked instance to be discovered and paired again."""
    require_owner(user)
    blocked = db.scalar(
        select(BlockedRemoteInstance).where(
            BlockedRemoteInstance.instance_id == instance_id
        )
    )
    if blocked is None:
        raise HTTPException(status_code=404, detail="Instance is not blocked")
    db.delete(blocked)
    db.commit()
    return {"unblocked": instance_id}


@router.post(PAIR_PATH, status_code=201)
def pair_from_peer(
    payload: PairPayload,
    request: Request,
    db: Annotated[Session, Depends(db_session)],
):
    """Accept an instance that pairs in one step, proving it holds the secret.

    Pairing only exchanges identity and a signing secret: it grants no access to
    anything, and every resource still checks its own permissions. The caller is
    checked against its own discovery document, so it cannot claim another
    instance's id, and the proof binds the secret to that id and URL. It is
    unauthenticated by nature (there is no shared secret yet), so it is rate
    limited per client address and the table has a ceiling.
    """
    _require_enabled(db)
    retry_after = pair_rate_limiter.check(
        f"federation-pair:{get_client_ip(request)}",
        limit=_pair_limit(),
        window_seconds=PAIR_WINDOW_SECONDS,
    )
    if retry_after:
        raise HTTPException(
            status_code=429,
            detail="Too many pairing requests",
            headers={"Retry-After": str(retry_after)},
        )
    try:
        found = discovery.fetch_identity(payload.base_url)
    except discovery.DiscoveryError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    if found["instance_id"] != payload.instance_id:
        raise HTTPException(
            status_code=400,
            detail="The instance at that URL is not the one that sent this request",
        )
    own_id = identity.instance_id(db)
    if found["instance_id"] == own_id:
        raise HTTPException(status_code=400, detail="That URL is this same instance")
    try:
        signing.verify_pairing_proof(
            payload.secret,
            payload.instance_id,
            found["base_url"],
            payload.timestamp,
            payload.nonce,
            payload.proof,
        )
    except signing.FederationAuthError as error:
        raise HTTPException(status_code=401, detail=str(error)) from error

    if _is_blocked(db, found["instance_id"]):
        raise HTTPException(status_code=403, detail="That instance is blocked here")

    remote = _find(db, payload.instance_id)
    if remote is None:
        # Nothing becomes a peer here: the owner decides. A fake instance can only
        # add a request to the queue, never a peer, so churn cannot evict anyone.
        _store_pairing_request(db, found, payload, get_client_ip(request))
        logger.info(
            "Pairing request from %s (%s) waiting for the owner",
            found["instance_id"],
            found["base_url"],
        )
        return {
            "instance_id": found["instance_id"],
            "status": "pending",
            "verified": False,
            "detail": "Waiting for this instance's owner to accept the pairing",
        }

    # The owner here already added that instance by URL, so this completes it.
    remote.base_url = found["base_url"]
    remote.name = found["name"] or payload.name
    remote.secret = payload.secret
    remote.status = "discovered"
    db.commit()
    db.refresh(remote)
    verified, detail = _confirm_peer(db, remote)
    logger.info("Confirmed pairing with %s (verified: %s)", remote.instance_id, verified)
    return {
        "instance_id": remote.instance_id,
        "status": remote.status,
        "verified": verified,
        "detail": detail or None,
    }


@router.get("/api/federation/requests")
def pairing_requests(
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    """Instances waiting for this owner to accept or reject them."""
    require_owner(user)
    rows = db.scalars(select(PairingRequest).order_by(PairingRequest.id)).all()
    return {"requests": [_serialize_request(row) for row in rows]}


@router.post("/api/federation/requests/{instance_id}/accept")
def accept_pairing_request(
    instance_id: str,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    """Turn a waiting request into a peer; only the owner can do this."""
    require_owner(user)
    _require_enabled(db)
    pending = db.scalar(
        select(PairingRequest).where(PairingRequest.instance_id == instance_id)
    )
    if pending is None:
        raise HTTPException(status_code=404, detail="Pairing request not found")
    limit = _instance_limit()
    total = db.scalar(select(func.count()).select_from(RemoteInstance)) or 0
    if total >= limit:
        raise HTTPException(
            status_code=409,
            detail=f"Remove one of the {limit} paired instances first",
        )
    remote = _find(db, instance_id)
    if remote is None:
        remote = RemoteInstance(
            instance_id=pending.instance_id, base_url=pending.base_url
        )
        db.add(remote)
    remote.base_url = pending.base_url
    remote.name = pending.name or remote.name
    remote.secret = pending.secret
    remote.status = "discovered"
    db.delete(pending)
    db.commit()
    verified, detail = _confirm_peer(db, remote)
    logger.info("Owner accepted pairing with %s (verified: %s)", instance_id, verified)
    body = _serialize(remote)
    body.update({"verified": verified, "detail": detail or None})
    return body


@router.delete("/api/federation/requests/{instance_id}")
def reject_pairing_request(
    instance_id: str,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    """Discard a waiting request and tell the requester to forget this instance."""
    require_owner(user)
    pending = db.scalar(
        select(PairingRequest).where(PairingRequest.instance_id == instance_id)
    )
    if pending is None:
        raise HTTPException(status_code=404, detail="Pairing request not found")
    try:
        client.post_signed(
            pending.base_url,
            UNPAIR_PATH,
            {},
            pending.secret,
            identity.instance_id(db),
        )
    except client.FederationClientError:
        logger.warning("Could not tell %s the pairing was rejected", instance_id)
    db.delete(pending)
    db.commit()
    logger.info("Owner rejected pairing with %s", instance_id)
    return {"rejected": instance_id}


async def authenticated_sender(
    db: Session,
    request: Request,
    instance: str | None,
    timestamp: str | None,
    nonce: str | None,
    signature: str | None,
) -> RemoteInstance:
    """Check a signed request and return the peer that sent it."""
    _require_enabled(db)
    sender = (instance or "").strip()
    if not sender:
        raise HTTPException(status_code=401, detail="Signed request headers are missing")
    retry_after = verified_rate_limiter.check(
        f"federation:{sender}",
        limit=_verify_limit(),
        window_seconds=VERIFY_WINDOW_SECONDS,
    )
    if retry_after:
        raise HTTPException(
            status_code=429,
            detail="Too many federation requests",
            headers={"Retry-After": str(retry_after)},
        )
    remote = _find(db, sender)
    if remote is None or not remote.secret:
        raise HTTPException(status_code=401, detail="Unknown instance")

    body = await request.body()
    headers = {
        signing.INSTANCE_HEADER: sender,
        signing.TIMESTAMP_HEADER: timestamp or "",
        signing.NONCE_HEADER: nonce or "",
        signing.SIGNATURE_HEADER: signature or "",
    }
    try:
        accepted_nonce = signing.verify_request(
            remote.secret, headers, request.method, request.url.path, body
        )
    except signing.FederationAuthError as error:
        raise HTTPException(status_code=401, detail=str(error)) from error
    if not signing.remember_nonce(db, sender, accepted_nonce):
        raise HTTPException(status_code=409, detail="Replayed request")
    return remote


async def signed_instance(
    request: Request,
    db: Annotated[Session, Depends(db_session)],
    instance: Annotated[str | None, Header(alias=signing.INSTANCE_HEADER)] = None,
    timestamp: Annotated[str | None, Header(alias=signing.TIMESTAMP_HEADER)] = None,
    nonce: Annotated[str | None, Header(alias=signing.NONCE_HEADER)] = None,
    signature: Annotated[str | None, Header(alias=signing.SIGNATURE_HEADER)] = None,
) -> RemoteInstance:
    """FastAPI dependency: the paired instance that signed this request."""
    return await authenticated_sender(
        db, request, instance, timestamp, nonce, signature
    )


@router.post(VERIFY_PATH)
async def verify_instance(
    request: Request,
    db: Annotated[Session, Depends(db_session)],
    instance: Annotated[str | None, Header(alias=signing.INSTANCE_HEADER)] = None,
    timestamp: Annotated[str | None, Header(alias=signing.TIMESTAMP_HEADER)] = None,
    nonce: Annotated[str | None, Header(alias=signing.NONCE_HEADER)] = None,
    signature: Annotated[str | None, Header(alias=signing.SIGNATURE_HEADER)] = None,
):
    """Prove a paired instance, refusing stale signatures and replayed nonces."""
    remote = await authenticated_sender(
        db, request, instance, timestamp, nonce, signature
    )
    remote.status = "paired"
    remote.last_seen_at = datetime.now(timezone.utc).replace(tzinfo=None)
    db.commit()
    return {
        "ok": True,
        "instance_id": identity.instance_id(db),
        "name": identity.instance_name(),
        "protocol": identity.PROTOCOL_VERSION,
        "features": identity.federation_features(),
    }


@router.post(UNPAIR_PATH)
async def unpair_instance(
    request: Request,
    db: Annotated[Session, Depends(db_session)],
    instance: Annotated[str | None, Header(alias=signing.INSTANCE_HEADER)] = None,
    timestamp: Annotated[str | None, Header(alias=signing.TIMESTAMP_HEADER)] = None,
    nonce: Annotated[str | None, Header(alias=signing.NONCE_HEADER)] = None,
    signature: Annotated[str | None, Header(alias=signing.SIGNATURE_HEADER)] = None,
):
    """A signed peer ends the pair; both sides forget each other."""
    remote = await authenticated_sender(
        db, request, instance, timestamp, nonce, signature
    )
    sender = remote.instance_id
    db.delete(remote)
    _purge_instance_records(db, sender)
    db.commit()
    logger.info("Instance %s ended the pairing", sender)
    return {"unpaired": sender}
