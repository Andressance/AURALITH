"""Upload, listing, search, playback and cover endpoints for tracks."""

import hashlib
import logging
import os
import re
import tempfile
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, UploadFile
from mutagen import File as MutagenFile
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from apps.api.core.lyrics import MAX_LYRICS_BYTES, extract_lyrics
from apps.api.core.audio_validation import validate_audio
from apps.api.core.playlist_import import normalize_isrc
from apps.api.deps import current_user, db_session, is_track_hidden, media_user
from apps.api.infrastructure.federation import items as item_wire
from apps.api.infrastructure.musicbrainz import MusicBrainzLookupError, artist_genre
from apps.api.media import (
    ALLOWED_SUFFIXES,
    audio_stream_response,
    extract_cover,
    image_response,
    optimize_image_with_limit,
)
from apps.api.models import (
    Favorite,
    HiddenTrack,
    ListeningPlay,
    Playlist,
    PlaylistTrack,
    RemoteAudioGrant,
    Track,
    User,
)
from apps.api.runtime import storage
from apps.api.serializers import track_to_dict

logger = logging.getLogger(__name__)

router = APIRouter()

@router.post("/api/tracks")
async def upload_track(
    file: UploadFile,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in ALLOWED_SUFFIXES:
        raise HTTPException(status_code=400, detail="Only MP3 and FLAC files are supported")
    content = await file.read(100 * 1024 * 1024 + 1)
    if len(content) > 100 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="File exceeds 100 MB")
    try:
        validate_audio(suffix, content)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    digest = hashlib.sha256(content).hexdigest()
    existing = db.scalar(select(Track).where(Track.sha256 == digest))
    if existing:
        return {"id": existing.id, "duplicate": True}
    stored_name = f"{digest}{suffix}"
    try:
        stored_key = storage.upload(stored_name, content, ALLOWED_SUFFIXES[suffix])
        locate = getattr(storage, "locate", None)
        storage_provider = locate(stored_key) if callable(locate) else None
    except Exception as error:
        code = getattr(error, "response", {}).get("Error", {}).get("Code")
        if code in {"401", "403", "InvalidAccessKeyId", "SignatureDoesNotMatch"}:
            raise HTTPException(
                status_code=502,
                detail="Object storage authentication failed",
            ) from error
        raise HTTPException(
            status_code=502,
            detail="Unable to store uploaded audio",
        ) from error
    try:
        # Parse the bytes that were validated, not a second copy read back
        # from storage: nothing unvalidated is ever parsed here.
        audio_bytes = content
        # Mutagen needs a named file here (BytesIO returns no easy tags), and Windows cannot
        # reopen a NamedTemporaryFile while it is still open, so write, close, then parse.
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as probe:
            probe.write(audio_bytes)
        try:
            # "is not None": a file without ID3 tags is falsy in mutagen but still has a duration.
            tags = MutagenFile(probe.name, easy=True)
            info = tags.info if tags is not None else None
            # Zero trust: an ID3 header followed by arbitrary bytes parses as nothing,
            # and such a file must not become a zero-duration track in the library.
            # A FLAC named .mp3 (or the reverse) is refused too, so the stored
            # Content-Type always describes the audio that is actually inside.
            if tags is None or info is None:
                raise ValueError("Invalid or unreadable audio file")
            expected = {".mp3": {"EasyMP3", "MP3"}, ".flac": {"EasyFLAC", "FLAC"}}[suffix]
            if type(tags).__name__ not in expected:
                raise ValueError("Invalid or unreadable audio file")
            length = float(getattr(info, "length", 0) or 0)
            if length <= 0:
                raise ValueError("Invalid or unreadable audio file")
            duration = int(length)
            metadata = tags.tags if tags.tags else {}
            cover = None
            raw_tags = MutagenFile(probe.name)
            if raw_tags is not None:
                cover = extract_cover(raw_tags)
        finally:
            os.unlink(probe.name)

        def first(key: str):
            value = metadata.get(key)
            return value[0] if isinstance(value, list) and value else None

        def clean_metadata(value, fallback: str = "") -> str | None:
            if value is None:
                return fallback or None
            cleaned = re.sub(r"[\x00-\x1f\x7f]", "", str(value)).strip()
            return (cleaned[:500] or fallback or None)

        title = clean_metadata(first("title"), Path(file.filename or "").stem[:500])
        artist = clean_metadata(first("artist"))
        album = clean_metadata(first("album"))
        genre = clean_metadata(first("genre"))
        year_value = first("date") or first("year")
        try:
            year = int(str(year_value)[:4]) if year_value else None
        except (TypeError, ValueError):
            year = None
        isrc_value = first("isrc") or first("tsrc")
        if not isrc_value and raw_tags and getattr(raw_tags, "tags", None):
            getall = getattr(raw_tags.tags, "getall", None)
            for frame in getall("TXXX") if callable(getall) else []:
                if str(getattr(frame, "desc", "")).casefold() == "isrc":
                    values = getattr(frame, "text", [])
                    isrc_value = values[0] if values else None
                    break
        isrc = normalize_isrc(str(isrc_value)) if isrc_value else None
    except Exception:
        logger.exception("Could not read uploaded audio %s", stored_key)
        storage.delete(stored_key)
        raise HTTPException(status_code=400, detail="Invalid or unreadable audio file")
    cover_path = None
    if cover:
        try:
            cover_bytes = await optimize_image_with_limit(cover[0])
            cover_path = f"covers/{digest}.webp"
            storage.upload(cover_path, cover_bytes, "image/webp")
        except ValueError as error:
            logger.warning("Skipping invalid or oversized embedded artwork: %s", error)
            cover_path = None
        except Exception:
            logger.exception("Unable to store embedded artwork for track %s", digest)
            cover_path = None
    track = Track(
        user_id=user.id,
        title=str(title),
        artist=str(artist) if artist else None,
        album=str(album) if album else None,
        year=year,
        genre=str(genre) if genre else None,
        duration=duration,
        isrc=isrc,
        sha256=digest,
        file_name=clean_metadata(Path(file.filename or "").name, stored_name) or stored_name,
        stored_path=stored_key,
        storage_provider=storage_provider,
        mime_type=ALLOWED_SUFFIXES[suffix],
        cover_path=cover_path,
    )
    db.add(track)
    db.commit()
    db.refresh(track)
    return track_to_dict(track, user)

@router.get("/api/tracks")
def list_tracks(db: Annotated[Session, Depends(db_session)], user: Annotated[User, Depends(current_user)]):
    hidden_ids = db.scalars(
        select(HiddenTrack.track_id).where(HiddenTrack.user_id == user.id)
    ).all()
    statement = select(Track)
    if hidden_ids:
        statement = statement.where(Track.id.not_in(hidden_ids))
    tracks = db.scalars(statement.order_by(Track.created_at.desc()))
    return [track_to_dict(track, user) for track in tracks]


@router.post("/api/tracks/{track_id}/enrich-genre")
def enrich_track_genre(
    track_id: int,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    track = db.get(Track, track_id)
    if not track or is_track_hidden(db, user, track_id):
        raise HTTPException(status_code=404, detail="Track not found")
    if track.genre:
        return {"updated": False, "found": True, "track": track_to_dict(track, user)}
    if not track.artist:
        return {"updated": False, "found": False, "track": track_to_dict(track, user)}

    try:
        genre = artist_genre(track.artist)
    except MusicBrainzLookupError as error:
        logger.warning("MusicBrainz genre lookup failed for track %s", track.id)
        raise HTTPException(status_code=502, detail="MusicBrainz lookup unavailable") from error

    if genre:
        track.genre = genre
        db.commit()
        db.refresh(track)
    return {
        "updated": bool(genre),
        "found": bool(genre),
        "track": track_to_dict(track, user),
    }


@router.get("/api/tracks/{track_id}/cover")
async def track_cover(
    track_id: int,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(media_user)],
):
    track = db.scalar(select(Track).where(Track.id == track_id))
    if not track or is_track_hidden(db, user, track_id) or not getattr(track, "cover_path", None):
        raise HTTPException(status_code=404, detail="Cover not found")

    def save_path(path: str) -> None:
        track.cover_path = path
        db.commit()

    response = await image_response(track.cover_path, "Cover not found", save_path)
    # Streamed image bodies must not hold a pooled database connection.
    db.close()
    return response

def escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")

@router.get("/api/search")
def search_tracks(
    q: str,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    query = q.strip()[:200]
    if not query:
        return []
    escaped = escape_like(query.lower())
    pattern = f"%{escaped}%"
    hidden_ids = db.scalars(
        select(HiddenTrack.track_id).where(HiddenTrack.user_id == user.id)
    ).all()
    statement = select(Track).where(
        (Track.title.ilike(pattern, escape="\\"))
        | (Track.artist.ilike(pattern, escape="\\"))
        | (Track.album.ilike(pattern, escape="\\"))
        | (Track.genre.ilike(pattern, escape="\\"))
    )
    if hidden_ids:
        statement = statement.where(Track.id.not_in(hidden_ids))
    tracks = db.scalars(statement.order_by(Track.title).limit(100))
    return [track_to_dict(track, user) for track in tracks]

@router.get("/api/tracks/{track_id}/stream")
def stream_track(
    track_id: int,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(media_user)],
    range_header: Annotated[str | None, Header(alias="Range")] = None,
):
    track = db.scalar(select(Track).where(Track.id == track_id))
    if not track or is_track_hidden(db, user, track_id):
        raise HTTPException(status_code=404, detail="Track not found")
    # Return the pooled connection before streaming: the response body can last
    # for minutes and must not keep a database connection checked out.
    db.close()
    return audio_stream_response(track, range_header)

@router.get("/api/tracks/{track_id}/lyrics")
def track_lyrics(
    track_id: int,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    track = db.scalar(select(Track).where(Track.id == track_id))
    if not track or is_track_hidden(db, user, track_id):
        raise HTTPException(status_code=404, detail="Track not found")
    stored_path = track.stored_path
    # Release the connection before reading the file from storage.
    db.close()
    try:
        with storage.open(stored_path) as source:
            content = source.read(MAX_LYRICS_BYTES + 1)
    except Exception:
        return {"lyrics": None}
    try:
        lyrics = extract_lyrics(content[:MAX_LYRICS_BYTES])
    except Exception:
        lyrics = None
    return {"lyrics": lyrics}


@router.delete("/api/tracks/{track_id}")
def delete_track(
    track_id: int,
    db: Annotated[Session, Depends(db_session)],
    user: Annotated[User, Depends(current_user)],
):
    track = db.scalar(select(Track).where(Track.id == track_id))
    if not track:
        raise HTTPException(status_code=404, detail="Track not found")
    if user.role != "owner":
        hidden = db.scalar(
            select(HiddenTrack).where(
                HiddenTrack.user_id == user.id,
                HiddenTrack.track_id == track_id,
            )
        )
        if not hidden:
            db.add(HiddenTrack(user_id=user.id, track_id=track_id))
            db.query(Favorite).filter(
                Favorite.user_id == user.id,
                Favorite.track_id == track_id,
            ).delete()
            guest_playlist_ids = db.scalars(
                select(Playlist.id).where(Playlist.user_id == user.id)
            ).all()
            if guest_playlist_ids:
                db.query(PlaylistTrack).filter(
                    PlaylistTrack.playlist_id.in_(guest_playlist_ids),
                    PlaylistTrack.track_id == track_id,
                ).delete(synchronize_session=False)
            db.commit()
        return {"ok": True, "hidden": True}
    storage.delete(track.stored_path)
    # A track shared on its own is revoked before its row goes; album shares
    # stay and simply lose this track on the next refresh.
    item_wire.revoke_track_shares(db, track)
    # A grant points at the track: drop it before the row so a strict database
    # never refuses the delete on the foreign key.
    db.execute(
        delete(RemoteAudioGrant).where(RemoteAudioGrant.track_id == track_id)
    )
    db.query(PlaylistTrack).filter(PlaylistTrack.track_id == track_id).delete()
    db.query(Favorite).filter(Favorite.track_id == track_id).delete()
    # Listening history rows point at the track, so they go with it.
    db.query(ListeningPlay).filter(ListeningPlay.track_id == track_id).delete()
    db.delete(track)
    db.commit()
    return {"ok": True}
