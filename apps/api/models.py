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
    # What an accepted remote friend may see on this account's profile. NULL is
    # the pre-migration default: visible to friends, statistics off.
    remote_profile_visibility = Column(String(16), nullable=True)
    remote_profile_stats = Column(Boolean, nullable=True)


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
    visibility = Column(String(16), nullable=False, default="private")
    allow_downloads = Column(Boolean, nullable=False, default=False)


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
    federated_playlist_id = Column(Integer, ForeignKey("playlists.id"), nullable=True)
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
    added_by_remote_key = Column(String(32), nullable=True)
    added_by_instance_id = Column(String(64), nullable=True)
    added_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))


class JamRemoteParticipant(Base):
    __tablename__ = "jam_remote_participants"
    __table_args__ = (
        UniqueConstraint(
            "jam_id", "instance_id", "remote_key", name="uq_jam_remote_participant"
        ),
    )
    id = Column(Integer, primary_key=True)
    jam_id = Column(Integer, ForeignKey("jams.id"), nullable=False, index=True)
    instance_id = Column(String(64), nullable=False, index=True)
    remote_key = Column(String(32), nullable=False, index=True)
    username = Column(String(64), nullable=False)
    display_name = Column(String(120))
    created_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))


class RemoteJam(Base):
    __tablename__ = "remote_jams"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "instance_id", "remote_code", name="uq_remote_jam_user_room"
        ),
    )
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    instance_id = Column(String(64), nullable=False, index=True)
    owner_key = Column(String(32), nullable=False, index=True)
    remote_code = Column(String(12), nullable=False)
    remote_playlist_id = Column(Integer, nullable=False)
    playlist_row_id = Column(
        Integer, ForeignKey("shared_remote_playlists.id"), nullable=False
    )
    host_username = Column(String(64), nullable=False)
    host_display_name = Column(String(120))
    joined = Column(Boolean, nullable=False, default=False)
    status = Column(String(16), nullable=False, default="invited")
    created_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))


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
    # Protocol features the peer announced, as a JSON list. Recorded when it is
    # discovered or proves itself, so this side can hide an action the peer does
    # not speak instead of calling an endpoint that would answer 404.
    features = Column(Text, nullable=False, default="[]")
    created_at = Column(
        DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    last_seen_at = Column(DateTime, nullable=True)


class BlockedRemoteInstance(Base):
    """An instance the owner refuses to pair with or accept requests from."""

    __tablename__ = "blocked_remote_instances"
    __table_args__ = (
        UniqueConstraint("instance_id", name="uq_blocked_remote_instance"),
    )
    id = Column(Integer, primary_key=True)
    instance_id = Column(String(64), nullable=False)
    base_url = Column(String(255), nullable=False)
    name = Column(String(120), nullable=True)
    created_at = Column(
        DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )


class PairingRequest(Base):
    """An instance waiting for this owner to accept the pairing.

    Kept apart from ``remote_instances`` on purpose: until the owner accepts, the
    requester is not a peer, cannot sign requests and cannot displace anyone. A
    flood of fake instances can only churn this queue, never the peer table.
    """

    __tablename__ = "pairing_requests"
    __table_args__ = (UniqueConstraint("instance_id", name="uq_pairing_request"),)
    id = Column(Integer, primary_key=True)
    # The unique constraint already indexes this column.
    instance_id = Column(String(64), nullable=False)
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
    # The owner chose to share the playlist metadata only, not its audio. Playback
    # still needs a per-track grant, but this switch turns it off entirely.
    allow_audio = Column(Boolean, nullable=False, default=True)
    allow_downloads = Column(Boolean, nullable=False, default=False)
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
    owner_key = Column(String(32), nullable=False)
    owner_username = Column(String(64), nullable=False)
    owner_display_name = Column(String(120))
    name = Column(String(255), nullable=False)
    visibility = Column(String(16), nullable=False, default="private")
    track_count = Column(Integer, nullable=False, default=0)
    allow_downloads = Column(Boolean, nullable=False, default=False)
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


class RemoteLibraryShare(Base):
    """A library this account made readable, read-only, to one remote friend.

    A row is the whole permission: without one, the account's library is not
    visible to any other instance, not even a paired friend. The remote account
    is addressed by its opaque federation key, never by username.
    """

    __tablename__ = "remote_library_shares"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "instance_id", "remote_key", name="uq_remote_library_share"
        ),
    )
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    instance_id = Column(String(64), nullable=False, index=True)
    remote_key = Column(String(32), nullable=False, index=True)
    remote_username = Column(String(64), nullable=False)
    remote_display_name = Column(String(120))
    # Sharing the catalogue says nothing about letting the friend stream it.
    # Audio is a separate opt-in, so grants made before this switch keep meaning
    # "metadata only" instead of silently exposing every track.
    allow_audio = Column(Boolean, nullable=False, default=False)
    allow_downloads = Column(Boolean, nullable=False, default=False)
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


class SharedRemoteLibrary(Base):
    """A remote friend's library this account may browse, by reference only.

    Nothing is copied: the row only says who granted it and how much there was
    when it was last opened. Tracks are fetched from the source each time, so a
    revoked grant stops working immediately and no catalogue stays here.
    """

    __tablename__ = "shared_remote_libraries"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "instance_id", "owner_key", name="uq_shared_remote_library"
        ),
    )
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    instance_id = Column(String(64), nullable=False, index=True)
    owner_key = Column(String(32), nullable=False, index=True)
    owner_username = Column(String(64), nullable=False)
    owner_display_name = Column(String(120))
    track_count = Column(Integer, nullable=False, default=0)
    artist_count = Column(Integer, nullable=False, default=0)
    album_count = Column(Integer, nullable=False, default=0)
    allow_downloads = Column(Boolean, nullable=False, default=False)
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


class RemoteItemShare(Base):
    """One track or album this account shared, read-only, with a remote friend.

    A track is addressed by its local id; an album by the display name and
    artist the library groups tracks by. ``item_key`` is the stable, opaque
    handle the other instance sends back when refreshing or revoking, so two
    different albums can never collide on the same share. Audio is part of the
    share: the point of sending one track or one album is listening to it.
    """

    __tablename__ = "remote_item_shares"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "instance_id",
            "remote_key",
            "item_key",
            name="uq_remote_item_share",
        ),
    )
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    instance_id = Column(String(64), nullable=False, index=True)
    remote_key = Column(String(32), nullable=False, index=True)
    remote_username = Column(String(64), nullable=False)
    remote_display_name = Column(String(120))
    kind = Column(String(8), nullable=False)
    item_key = Column(String(255), nullable=False)
    track_id = Column(Integer, ForeignKey("tracks.id"), nullable=True, index=True)
    album_name = Column(String(500), nullable=True)
    album_artist = Column(String(500), nullable=True)
    allow_downloads = Column(Boolean, nullable=False, default=False)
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


class SharedRemoteItem(Base):
    """A track or album another instance shared with this account.

    A reference, never a copy: the source keeps the audio and every playback
    asks it for a short-lived grant. The row is refreshed from the source when
    opened, so hiding or deleting a track upstream removes it here without a
    push, and revoking the share removes the row outright.
    """

    __tablename__ = "shared_remote_items"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "instance_id",
            "owner_key",
            "item_key",
            name="uq_shared_remote_item",
        ),
    )
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    instance_id = Column(String(64), nullable=False, index=True)
    owner_key = Column(String(32), nullable=False, index=True)
    owner_username = Column(String(64), nullable=False)
    owner_display_name = Column(String(120))
    kind = Column(String(8), nullable=False)
    item_key = Column(String(255), nullable=False)
    name = Column(String(255), nullable=False)
    artist = Column(String(500), nullable=True)
    album = Column(String(500), nullable=True)
    track_count = Column(Integer, nullable=False, default=0)
    tracks = Column(Text, nullable=False, default="[]")
    allow_downloads = Column(Boolean, nullable=False, default=False)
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


class RemoteAudioGrant(Base):
    """Permission for one remote listener to stream one track of one resource.

    It is a capability, not a copy: the audio stays on this instance and the
    listener's browser fetches it directly.     A grant points at exactly one
    resource, a shared playlist, a granted library or a shared track/album, and
    every request that uses it re-checks that resource, the friendship and the
    track's membership. Only the digest of the token is stored, so a leaked database
    cannot mint a working URL; ``requests`` is a backstop against turning one
    grant into an unlimited download link.
    """

    __tablename__ = "remote_audio_grants"
    __table_args__ = (
        UniqueConstraint("token_hash", name="uq_remote_audio_grant_token"),
        Index(
            "ix_remote_audio_grants_listener",
            "user_id",
            "instance_id",
            "listener_key",
        ),
        Index("ix_remote_audio_grants_resource", "playlist_id", "track_id"),
        Index(
            "ix_remote_audio_grants_library_resource",
            "library_owner_key",
            "track_id",
        ),
        Index(
            "ix_remote_audio_grants_item_resource",
            "item_share_id",
            "track_id",
        ),
    )
    id = Column(Integer, primary_key=True)
    token_hash = Column(String(64), nullable=False)
    instance_id = Column(String(64), nullable=False, index=True)
    # The account that owns the audio and shared the playlist or library.
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    # The remote account allowed to listen, by its opaque federation key.
    listener_key = Column(String(32), nullable=False, index=True)
    # Exactly one of these is set: a playlist grant names the playlist, a library
    # grant names the owner's federation key, an item grant names the share.
    playlist_id = Column(
        Integer, ForeignKey("playlists.id"), nullable=True, index=True
    )
    # The composite library/track index below covers lookups by this column.
    library_owner_key = Column(String(32), nullable=True)
    item_share_id = Column(
        Integer, ForeignKey("remote_item_shares.id"), nullable=True
    )
    track_id = Column(Integer, ForeignKey("tracks.id"), nullable=False, index=True)
    created_at = Column(
        DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    expires_at = Column(DateTime, nullable=False, index=True)
    requests = Column(Integer, nullable=False, default=0)
    download = Column(Boolean, nullable=False, default=False)


class OfflineDownload(Base):
    """A user-authorized local copy of one remotely shared track."""

    __tablename__ = "offline_downloads"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "instance_id",
            "source_type",
            "source_id",
            "source_track_id",
            name="uq_offline_download_source",
        ),
        Index("ix_offline_downloads_owner_created", "user_id", "created_at"),
    )
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    instance_id = Column(String(64), nullable=False, index=True)
    owner_key = Column(String(32), nullable=False, index=True)
    source_type = Column(String(16), nullable=False)
    source_id = Column(String(255), nullable=False)
    source_track_id = Column(Integer, nullable=False)
    title = Column(String(500), nullable=False)
    artist = Column(String(500))
    album = Column(String(500))
    year = Column(Integer)
    genre = Column(String(200))
    duration = Column(Integer)
    isrc = Column(String(12))
    stored_path = Column(String(1024), nullable=False)
    storage_provider = Column(String(40))
    mime_type = Column(String(100), nullable=False)
    size_bytes = Column(Integer, nullable=False)
    sha256 = Column(String(64), nullable=False)
    created_at = Column(
        DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )


class FederationOutbox(Base):
    """A signed delivery a peer could not take yet, retried with backoff.

    Federation is fire-and-forget over HTTP, so an instance that is down would
    otherwise lose a new snapshot or, worse, a revocation. Rows are flushed in
    id order per instance: a revocation can never overtake the snapshot it
    replaced. ``resource`` groups the pending state of one playlist or library,
    so a newer payload replaces the older one instead of piling up.
    """

    __tablename__ = "federation_outbox"
    id = Column(Integer, primary_key=True)
    instance_id = Column(String(64), nullable=False, index=True)
    resource = Column(String(160), nullable=False, index=True)
    path = Column(String(120), nullable=False)
    payload = Column(Text, nullable=False)
    attempts = Column(Integer, nullable=False, default=0)
    next_attempt_at = Column(DateTime, nullable=False, index=True)
    last_error = Column(String(255), nullable=True)
    created_at = Column(
        DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
