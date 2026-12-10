"""Content checks for uploaded audio, before the bytes are trusted.

The file extension and the browser's Content-Type both come from the uploader, so
they only decide which structure has to be present. An ID3 tag on its own is not
audio: the payload also has to carry a real MPEG frame with an existing bitrate,
sample rate and layer. Anything else is refused before it is written to storage,
and the uploader only learns that the file is not valid audio.
"""

# Real files can carry padding after an ID3v2 tag, so the first frame is searched
# for in the head of the file instead of assuming it starts right after the tag.
MP3_SCAN_BYTES = 64 * 1024

MPEG_VERSIONS_RESERVED = 0b01
MPEG_LAYERS_RESERVED = 0b00
BITRATES_FREE_OR_INVALID = (0x00, 0x0F)
SAMPLE_RATES_RESERVED = 0b11


def _valid_mpeg_header(content: bytes, offset: int) -> bool:
    if offset + 4 > len(content):
        return False
    first, second, third = content[offset], content[offset + 1], content[offset + 2]
    if first != 0xFF or (second & 0xE0) != 0xE0:
        return False
    version = (second >> 3) & 0b11
    layer = (second >> 1) & 0b11
    if version == MPEG_VERSIONS_RESERVED or layer == MPEG_LAYERS_RESERVED:
        return False
    bitrate_index = (third >> 4) & 0x0F
    sample_rate_index = (third >> 2) & 0b11
    if bitrate_index in BITRATES_FREE_OR_INVALID:
        return False
    if sample_rate_index == SAMPLE_RATES_RESERVED:
        return False
    return True


def has_mpeg_audio(content: bytes) -> bool:
    """True when a plausible MPEG audio frame header appears near the start."""
    limit = min(len(content), MP3_SCAN_BYTES)
    for offset in range(max(0, limit - 3)):
        if content[offset] == 0xFF and _valid_mpeg_header(content, offset):
            return True
    return False


def validate_audio(suffix: str, content: bytes) -> None:
    """Refuse anything that is not the audio container its name claims to be.

    Raises ``ValueError`` with a message safe to show to the uploader.
    """
    if suffix == ".flac":
        if not content.startswith(b"fLaC") or len(content) < 8:
            raise ValueError("Invalid FLAC file")
        return
    if suffix == ".mp3":
        if len(content) < 4 or not has_mpeg_audio(content):
            raise ValueError("Invalid MP3 file")
        return
    raise ValueError("Only MP3 and FLAC files are supported")
