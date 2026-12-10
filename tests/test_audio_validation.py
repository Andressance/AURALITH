"""Uploaded audio is judged by its bytes, not by the name it arrives with."""

import pytest

from apps.api.core.audio_validation import has_mpeg_audio, validate_audio

FLAC = b"fLaC" + b"\x00" * 40
# A valid MPEG-1 Layer III frame header: sync, version, layer, bitrate and rate
# all exist.
MP3_FRAME = b"\xff\xfb\x90\x64" + b"\x00" * 100
ID3_TAG = b"ID3\x04\x00\x00\x00\x00\x00\x0a"


def test_a_flac_file_is_accepted_by_its_header():
    validate_audio(".flac", FLAC)


def test_an_mp3_frame_behind_an_id3_tag_is_accepted():
    validate_audio(".mp3", ID3_TAG + b"\x00" * 20 + MP3_FRAME)


@pytest.mark.parametrize(
    "payload",
    [
        b"",
        b"ID3",
        # A tag is not audio: this used to pass the old check and become a track.
        ID3_TAG + b"not audio at all",
        b"MZ\x90\x00" + b"\x00" * 256,
        b"\x7fELF" + b"\x00" * 256,
        b"<html><script>alert(1)</script></html>",
    ],
)
def test_a_payload_that_is_not_audio_is_refused(payload):
    with pytest.raises(ValueError):
        validate_audio(".mp3", payload)


def test_a_flac_that_is_really_something_else_is_refused():
    with pytest.raises(ValueError):
        validate_audio(".flac", MP3_FRAME)


def test_other_containers_are_refused():
    with pytest.raises(ValueError):
        validate_audio(".wav", b"RIFF")


def test_a_reserved_frame_header_is_not_audio():
    assert has_mpeg_audio(b"\xff\xe0\x00\x00" + b"\x00" * 16) is False
    assert has_mpeg_audio(MP3_FRAME) is True
