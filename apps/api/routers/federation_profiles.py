"""A remote friend asking for this account's profile.

Only a paired instance may call it, and only for an account that has accepted
that instance's remote friendship. The owner's visibility switch is checked on
every request, so turning the profile private takes effect immediately.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.deps import db_session
from apps.api.infrastructure.federation import profiles
from apps.api.models import RemoteFriendship, RemoteInstance, User
from apps.api.routers.federation import signed_instance

router = APIRouter()

KEY_PATTERN = r"^[A-Za-z0-9_-]+$"


class ProfilePayload(BaseModel):
    from_key: str = Field(min_length=8, max_length=64, pattern=KEY_PATTERN)
    to_key: str = Field(min_length=8, max_length=64, pattern=KEY_PATTERN)


@router.post(profiles.PROFILE_PATH)
def read_profile(
    payload: ProfilePayload,
    remote: Annotated[RemoteInstance, Depends(signed_instance)],
    db: Annotated[Session, Depends(db_session)],
):
    """Answer a remote profile request, respecting the owner's switches."""
    target = db.scalar(select(User).where(User.federation_key == payload.to_key))
    if target is None:
        raise HTTPException(status_code=404, detail="User not found")
    friendship = db.scalar(
        select(RemoteFriendship).where(
            RemoteFriendship.user_id == target.id,
            RemoteFriendship.instance_id == remote.instance_id,
            RemoteFriendship.remote_key == payload.from_key,
            RemoteFriendship.status == "accepted",
        )
    )
    if friendship is None:
        raise HTTPException(
            status_code=403,
            detail="Only accepted remote friends can see this profile",
        )
    if profiles.visibility(target) != profiles.VISIBILITY_FRIENDS:
        raise HTTPException(status_code=403, detail="That profile is private")
    return profiles.payload(db, target, remote.instance_id, payload.from_key)
