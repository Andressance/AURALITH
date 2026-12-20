from io import BytesIO

from mutagen.id3 import ID3, TXXX, USLT

from apps.api.core.lyrics import MAX_LYRICS_CHARS, extract_lyrics


def mp3_with_lyrics(text: str, lang: str = "spa") -> bytes:
    frames = (b"\xff\xfb\x90\x64" + b"\x00" * 413) * 4
    buffer = BytesIO()
    tags = ID3()
    tags.add(USLT(encoding=3, lang=lang, desc="", text=text))
    tags.save(buffer)
    return buffer.getvalue() + frames


def test_reads_uslt_lyrics_from_an_mp3():
    content = mp3_with_lyrics("Primera línea\nSegunda línea")
    assert extract_lyrics(content) == "Primera línea\nSegunda línea"


def test_prefers_spanish_over_other_translations():
    buffer = BytesIO()
    tags = ID3()
    tags.add(USLT(encoding=3, lang="eng", desc="", text="English line"))
    tags.add(USLT(encoding=3, lang="spa", desc="", text="Línea en español"))
    tags.save(buffer)
    content = buffer.getvalue() + (b"\xff\xfb\x90\x64" + b"\x00" * 413) * 4
    assert extract_lyrics(content) == "Línea en español"


def test_reads_txxx_lyrics_and_normalizes_line_endings():
    buffer = BytesIO()
    tags = ID3()
    tags.add(TXXX(encoding=3, desc="LYRICS", text=["Uno\r\nDos"]))
    tags.save(buffer)
    content = buffer.getvalue() + (b"\xff\xfb\x90\x64" + b"\x00" * 413) * 4
    assert extract_lyrics(content) == "Uno\nDos"


def test_caps_very_long_lyrics():
    content = mp3_with_lyrics("a" * (MAX_LYRICS_CHARS + 500))
    assert len(extract_lyrics(content)) == MAX_LYRICS_CHARS


def test_missing_or_broken_files_return_none():
    assert extract_lyrics(b"") is None
    assert extract_lyrics(b"not audio at all") is None
    assert extract_lyrics(mp3_with_lyrics("   ")) is None
