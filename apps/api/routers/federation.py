"""Federation: public identity, pairing and signed requests.

Nothing here reads another instance's library. This layer only answers who an
instance is, lets the owner pair with another instance, and proves that a request
really came from it: the pieces remote friends and remote sharing will stand on.

A private instance (the default) exposes nothing: its discovery endpoint answers
404 and signed requests are refused, so a stranger cannot even learn its id.
"""

import logging
from datetime import datetime, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from apps.api.core.security import SlidingWindowRateLimiter
from apps.api.deps import current_user, db_session, require_owner
from apps.api.infrastructure.federation import discovery, identity, signing
from apps.api.instance_settings import set_setting
from apps.api.models import FederationNonce, RemoteInstance, User, normalize_utc

logger = logging.getLogger(__name__)

router = APIRouter()

# A paired instance may call the verification endpoint on a loop; anything much
# faster than a handshake is a misbehaving or hostile peer.
verified_rate_limiter = SlidingWindowRateLimiter()
VERIFY_LIMIT = 60
VERIFY_WINDOW_SECONDS = 60


class InstancePayload(BaseModel):
    url: str = Field(min_length=8, max_length=255)
    secret: str | None = Field(
        default=None,
        min_length=identity.MIN_SECRET_LENGTH,
        max_length=128,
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
        "has_secret": bool(remote.secret),
        "last_seen_at": (
            normalize_utc(remote.last_seen_at).isoformat() if remote.last_seen_at else None
        ),
        "created_at": (
            normalize_utc(remote.created_at).isoformat() if remote.created_at else None
        ),
    }


def _status(db: Session) -> dict:
    remotes = db.scalars(select(RemoteInstance).order_by(RemoteInstance.id)).all()
    mode = identity.federation_mode(db)
    return {
        "mode": mode,
        "enabled": mode == identity.MODE_FEDERATED,
        "protocol": identity.PROTOCOL_VERSION,
        "instance_id": identity.instance_id(db),
        "name": identity.instance_name(),
        "discovery": discovery.WELL_KNOWN_PATH,
        "instances": [_serialize(remote) for remote in remotes],
    }


def _find(db: Session, instance_id: str) -> RemoteInstance | None:
    return db.scalar(
        select(RemoteInstance).where(RemoteInstance.instance_id == instance_id)
    )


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
    if payload.secret:
        remote.secret = payload.secret
        remote.status = "discovered"
    elif not remote.secret:
        created_secret = identity.new_shared_secret()
        remote.secret = created_secret
        remote.status = "discovered"
    db.commit()
    db.refresh(remote)

    body = _serialize(remote)
    body["secret_created"] = created_secret is not None
    if created_secret:
        # Shown once. The other owner pastes it there; the sender keeps the copy
        # already stored here, so it never has to be returned again.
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
    require_owner(user)
    remote = _find(db, instance_id)
    if remote is None:
        raise HTTPException(status_code=404, detail="Unknown instance")
    db.delete(remote)
    db.execute(delete(FederationNonce).where(FederationNonce.instance_id == instance_id))
    db.commit()
    return {"removed": instance_id}


@router.post("/api/federation/verify")
async def verify_instance(
    request: Request,
    db: Annotated[Session, Depends(db_session)],
    instance: Annotated[str | None, Header(alias=signing.INSTANCE_HEADER)] = None,
    timestamp: Annotated[str | None, Header(alias=signing.TIMESTAMP_HEADER)] = None,
    nonce: Annotated[str | None, Header(alias=signing.NONCE_HEADER)] = None,
    signature: Annotated[str | None, Header(alias=signing.SIGNATURE_HEADER)] = None,
):
    """Prove a paired instance, refusing stale signatures and replayed nonces."""
    _require_enabled(db)
    sender = (instance or "").strip()
    if not sender:
        raise HTTPException(status_code=401, detail="Signed request headers are missing")
    retry_after = verified_rate_limiter.check(
        f"federation:{sender}", limit=VERIFY_LIMIT, window_seconds=VERIFY_WINDOW_SECONDS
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

    remote.status = "paired"
    remote.last_seen_at = datetime.now(timezone.utc).replace(tzinfo=None)
    db.commit()
    return {
        "ok": True,
        "instance_id": identity.instance_id(db),
        "name": identity.instance_name(),
        "protocol": identity.PROTOCOL_VERSION,
    }
