"""Opt-in MusicBrainz genre lookup for tracks with missing metadata."""

import json
import re
import threading
import time
import unicodedata
from functools import lru_cache
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


class MusicBrainzLookupError(Exception):
    """Raised when MusicBrainz cannot be queried reliably."""


_API_BASE = "https://musicbrainz.org/ws/2"
_USER_AGENT = "Auralith/1.0 (https://github.com/Andressance/AURALITH)"
_MIN_REQUEST_INTERVAL = 1.0
_RATE_LOCK = threading.Lock()
_LAST_REQUEST_AT = 0.0


def _fold(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value)
    return "".join(char for char in decomposed if not unicodedata.combining(char)).casefold()


def _request_json(url: str) -> dict:
    global _LAST_REQUEST_AT

    with _RATE_LOCK:
        delay = _MIN_REQUEST_INTERVAL - (time.monotonic() - _LAST_REQUEST_AT)
        if delay > 0:
            time.sleep(delay)
        _LAST_REQUEST_AT = time.monotonic()

    request = Request(url, headers={"Accept": "application/json", "User-Agent": _USER_AGENT})
    try:
        with urlopen(request, timeout=5) as response:
            payload = response.read(256 * 1024 + 1)
    except (HTTPError, URLError, TimeoutError) as error:
        raise MusicBrainzLookupError("MusicBrainz request failed") from error
    if len(payload) > 256 * 1024:
        raise MusicBrainzLookupError("MusicBrainz response exceeded the size limit")
    try:
        result = json.loads(payload)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise MusicBrainzLookupError("MusicBrainz returned invalid JSON") from error
    if not isinstance(result, dict):
        raise MusicBrainzLookupError("MusicBrainz returned an unexpected response")
    return result


def _select_genres(entries: object) -> str | None:
    if not isinstance(entries, list):
        return None

    ranked: list[tuple[int, str]] = []
    seen: set[str] = set()
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        name = entry.get("name")
        try:
            count = int(entry.get("count", 0))
        except (TypeError, ValueError):
            continue
        if not isinstance(name, str) or count <= 0:
            continue
        cleaned = re.sub(r"[\x00-\x1f\x7f]", "", name).strip()[:80]
        folded = _fold(cleaned)
        if not cleaned or not folded or folded in seen:
            continue
        seen.add(folded)
        ranked.append((count, cleaned))

    ranked.sort(key=lambda item: (-item[0], _fold(item[1])))
    if not ranked:
        return None
    return ", ".join(name for _, name in ranked[:2])


@lru_cache(maxsize=512)
def _lookup_artist_genres(artist: str) -> str | None:
    escaped_artist = artist.replace("\\", "\\\\").replace('"', '\\"')
    search_url = f"{_API_BASE}/artist/?{urlencode({'query': f'artist:"{escaped_artist}"', 'fmt': 'json', 'limit': 5, 'inc': 'genres'})}"
    search = _request_json(search_url)
    artists = search.get("artists")
    if not isinstance(artists, list):
        return None

    candidates: list[tuple[int, dict]] = []
    for candidate in artists:
        if not isinstance(candidate, dict) or not isinstance(candidate.get("name"), str):
            continue
        if _fold(candidate["name"]) != _fold(artist):
            continue
        try:
            score = int(candidate.get("score", 0))
        except (TypeError, ValueError):
            continue
        candidates.append((score, candidate))
    if not candidates:
        return None
    best_score = max(score for score, _ in candidates)
    best = [candidate for score, candidate in candidates if score == best_score]
    if len(best) != 1 or best_score < 90:
        return None

    artist_id = best[0].get("id")
    if not isinstance(artist_id, str) or not re.fullmatch(r"[0-9a-fA-F-]{36}", artist_id):
        return None

    genre = _select_genres(best[0].get("genres"))
    if genre:
        return genre
    details = _request_json(f"{_API_BASE}/artist/{artist_id}?{urlencode({'inc': 'genres', 'fmt': 'json'})}")
    return _select_genres(details.get("genres"))


def artist_genre(artist: str | None) -> str | None:
    """Return up to two MusicBrainz genres for an exact, unambiguous artist match."""
    if not isinstance(artist, str):
        return None
    normalized = re.sub(r"\s+", " ", artist).strip()
    if not normalized or len(normalized) > 200:
        return None
    return _lookup_artist_genres(normalized)
