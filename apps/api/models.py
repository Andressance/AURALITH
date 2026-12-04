"""SQLAlchemy models for Auralith.

They live outside ``app.py`` so migration tooling can import the metadata without
importing the application itself (engine, storage providers, owner bootstrap,
FastAPI instance and its route table all run at import time).
"""

from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    username = Column(String, unique=True, nullable=False)
    display_name = Column(String)
    avatar_path = Column(String)
    password_hash = Column(String, nullable=False)
    role = Column(String, default="owner", nullable=False)
    # Opaque id another instance may address this account by. Created on first
    # use so accounts that predate federation need no backfill; NULL is allowed
    # and is never a valid key.
    federation_key = Column(String(32), unique=True, index=True, nullable=True)


class Session(Base):
    __tablename__ = "sessions"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    token_hash = Column(String, unique=True, nullable=False, index=True)
    expires_at = Column(DateTime, nullable=False)


def normalize_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


class Track(Base):
    __tablename__ = "tracks"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    title = Column(String, nullable=False)
    artist = Column(String)
    album = Column(String)
    year = Column(Integer)
    genre = Column(String)
    duration = Column(Integer)
    isrc = Column(String)
    sha256 = Column(String, unique=False, nullable=False, index=True)
    file_name = Column(String, nullable=False)
    stored_path = Column(String, nullable=False)
    # Which storage backend holds this file when the library is split across
    # several quotas. NULL on rows stored before the split (readable anyway,
    # because reads fall back to every backend).
    storage_provider = Column(String(40), nullable=True)
    mime_type = Column(String, nullable=False)
    cover_path = Column(String)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))


class Playlist(Base):
    __tablename__ = "playlists"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    name = Column(String, nullable=False)
    cover_path = Column(String)


class PlaylistTrack(Base):
    __tablename__ = "playlist_tracks"
    id = Column(Integer, primary_key=True)
    playlist_id = Column(Integer, ForeignKey("playlists.id"), nullable=False, index=True)
    track_id = Column(Integer, ForeignKey("tracks.id"), nullable=False, index=True)
    position = Column(Integer, nullable=False)


class PlaylistShare(Base):
    __tablename__ = "playlist_shares"
    __table_args__ = (
        UniqueConstraint("playlist_id", "user_id", name="uq_playlist_share"),
    )
    id = Column(Integer, primary_key=True)
    playlist_id = Column(Integer, ForeignKey("playlists.id"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    can_edit = Column(Boolean, nullable=False, default=False)
    saved = Column(Boolean, nullable=False, default=True)


class Friendship(Base):
    """A local friendship: a pending request, an accepted pair, or a block.

    ``requester_id`` is whoever asked (or blocked); ``addressee_id`` is who
    answers. Blocked rows point from the blocker to the blocked account.
    """

    __tablename__ = "friendships"
    __table_args__ = (
        UniqueConstraint("requester_id", "addressee_id", name="uq_friendship_direction"),
    )
    id = Column(Integer, primary_key=True)
    requester_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    addressee_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    # pending: waiting for the addressee; accepted: mutual friends;
    # blocked: the requester blocked the addressee.
    status = Column(String(16), nullable=False, default="pending")
    created_at = Column(
        DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    responded_at = Column(DateTime, nullable=True)


class Jam(Base):
    __tablename__ = "jams"

    id = Column(Integer, primary_key=True)
    code = Column(String(12), nullable=False, unique=True, index=True)
    host_user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    status = Column(String(16), nullable=False, default="active")
    current_track_id = Column(Integer, ForeignKey("tracks.id"), nullable=True)
    is_playing = Column(Boolean, nullable=False, default=False)
    position = Column(Float, nullable=False, default=0.0)
    position_updated_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))


class JamParticipant(Base):
    __tablename__ = "jam_participants"

    id = Column(Integer, primary_key=True)
    jam_id = Column(Integer, ForeignKey("jams.id"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    joined_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    __table_args__ = (UniqueConstraint("jam_id", "user_id", name="uq_jam_participant"),)


class JamQueueItem(Base):
    __tablename__ = "jam_queue_items"

    id = Column(Integer, primary_key=True)
    jam_id = Column(Integer, ForeignKey("jams.id"), nullable=False, index=True)
    track_id = Column(Integer, ForeignKey("tracks.id"), nullable=False)
    position = Column(Integer, nullable=False, default=0)
    added_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    added_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))


class ListeningPlay(Base):
    __tablename__ = "listening_plays"
    __table_args__ = (
        Index("ix_listening_plays_user_played", "user_id", "played_at"),
    )
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    track_id = Column(Integer, ForeignKey("tracks.id"), nullable=False, index=True)
    seconds = Column(Integer, nullable=False, default=0)
    played_at = Column(
        DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        index=True,
    )


class StatsDashboard(Base):
    __tablename__ = "stats_dashboards"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, unique=True, index=True)
    layout = Column(Text, nullable=False, default="[]")
    updated_at = Column(
        DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )


class Favorite(Base):
    __tablename__ = "favorites"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    track_id = Column(Integer, ForeignKey("tracks.id"), nullable=False, index=True)


class HiddenTrack(Base):
    __tablename__ = "hidden_tracks"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    track_id = Column(Integer, ForeignKey("tracks.id"), nullable=False, index=True)


class InstanceSetting(Base):
    """Small instance-wide preference, such as how media is stored."""

    __tablename__ = "instance_settings"
    key = Column(String(64), primary_key=True)
    value = Column(String(255), nullable=False)
    updated_at = Column(
        DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )


class Invitation(Base):
    __tablename__ = "invitations"
    id = Column(Integer, primary_key=True)
    code = Column(String, unique=True, nullable=False, index=True)
    display_name = Column(String)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=False)
    expires_at = Column(DateTime, nullable=False)
    used_at = Column(DateTime)


class RemoteInstance(Base):
    """Another Auralith instance this one is paired with (V2 federation)."""

    __tablename__ = "remote_instances"
    __table_args__ = (UniqueConstraint("instance_id", name="uq_remote_instance"),)
    id = Column(Integer, primary_key=True)
    instance_id = Column(String(64), nullable=False, index=True)
    base_url = Column(String(255), nullable=False)
    name = Column(String(120))
    # The secret its owner and ours exchanged when pairing. It signs every
    # request in both directions and is never returned by the API.
    secret = Column(String(128), nullable=True)
    # discovered: paired but has not signed a request yet; paired: proved it.
    status = Column(String(16), nullable=False, default="discovered")
    created_at = Column(
        DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    last_seen_at = Column(DateTime, nullable=True)


class PairingRequest(Base):
    """An instance waiting for this owner to accept the pairing.

    Kept apart from ``remote_instances`` on purpose: until the owner accepts, the
    requester is not a peer, cannot sign requests and cannot displace anyone. A
    flood of fake instances can only churn this queue, never the peer table.
    """

    __tablename__ = "pairing_requests"
    __table_args__ = (UniqueConstraint("instance_id", name="uq_pairing_request"),)
    id = Column(Integer, primary_key=True)
    instance_id = Column(String(64), nullable=False, index=True)
    base_url = Column(String(255), nullable=False)
    name = Column(String(120))
    secret = Column(String(128), nullable=False)
    # The address that asked, so one source replaces only its own requests.
    source_address = Column(String(45), nullable=False, index=True)
    created_at = Column(
        DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )


class RemoteFriendship(Base):
    """A friendship or request with an account on another paired instance.

    Rows are keyed by the remote instance and the remote account's opaque
    federation key, never by a username that could change or be re-registered.
    ``pending_out`` waits for them, ``pending_in`` waits for us, ``accepted`` is
    mutual, ``blocked`` is our block and ``remote_blocked`` is theirs.
    """

    __tablename__ = "remote_friendships"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "instance_id", "remote_key", name="uq_remote_friendship"
        ),
    )
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    instance_id = Column(String(64), nullable=False, index=True)
    remote_key = Column(String(32), nullable=False, index=True)
    remote_username = Column(String(64), nullable=False)
    remote_display_name = Column(String(120))
    status = Column(String(16), nullable=False, default="pending_out")
    created_at = Column(
        DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    responded_at = Column(DateTime, nullable=True)


class RemotePlaylistShare(Base):
    """A playlist this account shared, read-only, with a remote friend."""

    __tablename__ = "remote_playlist_shares"
    __table_args__ = (
        UniqueConstraint(
            "playlist_id",
            "instance_id",
            "remote_key",
            name="uq_remote_playlist_share",
        ),
    )
    id = Column(Integer, primary_key=True)
    playlist_id = Column(Integer, ForeignKey("playlists.id"), nullable=False, index=True)
    instance_id = Column(String(64), nullable=False, index=True)
    remote_key = Column(String(32), nullable=False, index=True)
    remote_username = Column(String(64), nullable=False)
    remote_display_name = Column(String(120))
    role = Column(String(16), nullable=False, default="viewer")
    created_at = Column(
        DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    updated_at = Column(
        DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )


class SharedRemotePlaylist(Base):
    """Metadata of a playlist another instance shared with this account.

    A reference, never a copy of the audio: this side stores the title, the owner
    and the ordered track metadata, and playback will ask the source instance for
    authorization when remote audio exists. Only an accepted remote friend can
    create one of these rows.
    """

    __tablename__ = "shared_remote_playlists"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "instance_id",
            "remote_playlist_id",
            name="uq_shared_remote_playlist",
        ),
    )
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    instance_id = Column(String(64), nullable=False, index=True)
    remote_playlist_id = Column(Integer, nullable=False)
    share_id = Column(Integer, nullable=True)
    owner_key = Column(String(32), nullable=False)
    owner_username = Column(String(64), nullable=False)
    owner_display_name = Column(String(120))
    name = Column(String(255), nullable=False)
    track_count = Column(Integer, nullable=False, default=0)
    tracks = Column(Text, nullable=False, default="[]")
    role = Column(String(16), nullable=False, default="viewer")
    updated_at = Column(
        DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    created_at = Column(
        DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )


class FederationNonce(Base):
    """Nonces already accepted, so the same signed request cannot be replayed."""

    __tablename__ = "federation_nonces"
    __table_args__ = (
        UniqueConstraint("instance_id", "nonce", name="uq_federation_nonce"),
    )
    id = Column(Integer, primary_key=True)
    instance_id = Column(String(64), nullable=False, index=True)
    nonce = Column(String(64), nullable=False)
    seen_at = Column(DateTime, nullable=False, index=True)
