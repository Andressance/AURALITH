from apps.api.infrastructure import musicbrainz


def test_artist_genre_uses_exact_artist_and_caches_lookup(monkeypatch):
    artist_id = "5b11f4ce-a62d-471e-81fc-a69a8278c7da"
    calls = []

    def fake_request(url):
        calls.append(url)
        if "/artist/?" in url:
            return {
                "artists": [
                    {"id": artist_id, "name": "Beyoncé", "score": 100},
                    {"id": "a640b45c-c173-49b1-8030-973603e895b5", "name": "Other", "score": 80},
                ]
            }
        return {
            "genres": [
                {"name": "pop", "count": 12},
                {"name": "dance-pop", "count": 8},
                {"name": "irrelevant", "count": 0},
            ]
        }

    monkeypatch.setattr(musicbrainz, "_request_json", fake_request)
    musicbrainz._lookup_artist_genres.cache_clear()
    try:
        assert musicbrainz.artist_genre("Beyoncé") == "pop, dance-pop"
        assert musicbrainz.artist_genre("Beyoncé") == "pop, dance-pop"
        assert len(calls) == 2
        assert "artist%3A%22Beyonc%C3%A9%22" in calls[0]
    finally:
        musicbrainz._lookup_artist_genres.cache_clear()


def test_artist_genre_rejects_ambiguous_exact_matches(monkeypatch):
    calls = []

    def fake_request(url):
        calls.append(url)
        return {
            "artists": [
                {"id": "5b11f4ce-a62d-471e-81fc-a69a8278c7da", "name": "Nirvana", "score": 100},
                {"id": "a640b45c-c173-49b1-8030-973603e895b5", "name": "Nirvana", "score": 100},
            ]
        }

    monkeypatch.setattr(musicbrainz, "_request_json", fake_request)
    musicbrainz._lookup_artist_genres.cache_clear()
    try:
        assert musicbrainz.artist_genre("Nirvana") is None
        assert len(calls) == 1
    finally:
        musicbrainz._lookup_artist_genres.cache_clear()
