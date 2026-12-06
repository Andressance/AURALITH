"""Signed wire paths for playlist-bound jams between paired instances."""

from sqlalchemy import delete, select

from apps.api.models import Jam, JamRemoteParticipant, RemoteJam

INVITE_PATH = "/api/federation/jams/invite"
STATE_PATH = "/api/federation/jams/state"
CONTROL_PATH = "/api/federation/jams/control"
LEAVE_PATH = "/api/federation/jams/leave"


def purge_playlist_reference(db, playlist_row_id: int) -> int:
    return db.execute(
        delete(RemoteJam).where(RemoteJam.playlist_row_id == playlist_row_id)
    ).rowcount or 0


def purge_friend_references(
    db, user_id: int, instance_id: str, remote_key: str
) -> int:
    return db.execute(
        delete(RemoteJam).where(
            RemoteJam.user_id == user_id,
            RemoteJam.instance_id == instance_id,
            RemoteJam.owner_key == remote_key,
        )
    ).rowcount or 0


def purge_instance_references(db, instance_id: str) -> int:
    return db.execute(
        delete(RemoteJam).where(RemoteJam.instance_id == instance_id)
    ).rowcount or 0


def purge_friend_participants(
    db, user_id: int, instance_id: str, remote_key: str
) -> int:
    return purge_playlist_participants(
        db, host_user_id=user_id, instance_id=instance_id, remote_key=remote_key
    )


def purge_playlist_participants(
    db,
    host_user_id: int,
    playlist_id: int | None = None,
    instance_id: str | None = None,
    remote_key: str | None = None,
) -> int:
    jam_filter = [Jam.host_user_id == host_user_id]
    if playlist_id is not None:
        jam_filter.append(Jam.federated_playlist_id == playlist_id)
    jam_ids = select(Jam.id).where(*jam_filter)
    participant_filter = [JamRemoteParticipant.jam_id.in_(jam_ids)]
    if instance_id is not None:
        participant_filter.append(JamRemoteParticipant.instance_id == instance_id)
    if remote_key is not None:
        participant_filter.append(JamRemoteParticipant.remote_key == remote_key)
    return db.execute(
        delete(JamRemoteParticipant).where(*participant_filter)
    ).rowcount or 0


def purge_instance_participants(db, instance_id: str) -> int:
    return db.execute(
        delete(JamRemoteParticipant).where(
            JamRemoteParticipant.instance_id == instance_id
        )
    ).rowcount or 0
