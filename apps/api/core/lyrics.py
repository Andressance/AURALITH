"""Read lyrics embedded in an audio file's tags.

No external service and no new database column: the text comes from the
USLT/TXXX frames of an MP3 or the LYRICS/UNSYNCEDLYRICS comment of a FLAC,
OGG or MP4. Anything unreadable simply returns None so playback never breaks.
"""

from io import BytesIO

MAX_LYRICS_CHARS = 20000
# Tags live at the start of the file. Reading a bounded prefix keeps a huge
# upload from being loaded into memory just to answer this endpoint.
MAX_LYRICS_BYTES = 16 * 1024 * 1024


def _clean(value) -> str | None:
    if value is None:
        return None
    text = str(value).replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        return None
    return text[:MAX_LYRICS_CHARS]


def _id3_lyrics(tags) -> str | None:
    getall = getattr(tags, "getall", None)
    if not callable(getall):
        return None
    frames = list(getall("USLT"))
    # Prefer Spanish, then English, when the file carries several translations.
    priority = {"spa": 0, "eng": 1}
    frames.sort(key=lambda frame: priority.get(str(getattr(frame, "lang", "")).lower(), 2))
    for frame in frames:
        found = _clean(getattr(frame, "text", None))
        if found:
            return found
    for frame in getall("TXXX"):
        if "LYRIC" in str(getattr(frame, "desc", "")).upper():
            found = _clean("".join(getattr(frame, "text", []) or []))
            if found:
                return found
    return None


def extract_lyrics(content: bytes) -> str | None:
    if not content:
        return None
    sample = content[:MAX_LYRICS_BYTES]

    audio = None
    try:
        from mutagen import File as MutagenFile

        audio = MutagenFile(BytesIO(sample))
    except Exception:
        audio = None

    if audio is not None:
        tags = getattr(audio, "tags", None)
        if tags is not None:
            try:
                found = _id3_lyrics(tags)
                if found:
                    return found
                if hasattr(tags, "get"):
                    for key in ("lyrics", "unsyncedlyrics", "LYRICS", "UNSYNCEDLYRICS", "©lyr"):
                        value = tags.get(key)
                        if isinstance(value, (list, tuple)) and value:
                            found = _clean(value[0])
                        else:
                            found = _clean(value)
                        if found:
                            return found
            except Exception:
                pass

    # Last attempt: an ID3 tag even when the audio frames confuse the sniffer.
    try:
        from mutagen.id3 import ID3

        return _id3_lyrics(ID3(BytesIO(sample)))
    except Exception:
        return None
