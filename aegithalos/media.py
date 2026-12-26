"""Strict, bounded validation of a small subset of PNG and PCM WAVE."""

import struct
import zlib
from collections.abc import Iterable, Iterator

BLOCK = 64 * 1024
MAX_MEDIA = 64 << 20


def inflate(chunks: Iterable[bytes | memoryview], size: int, *, raw: bool) -> Iterator[bytes]:
    """Require exactly one stream, exactly size bytes and no trailing data."""
    decoder = zlib.decompressobj(-15 if raw else 15)
    try:
        for chunk in chunks:
            while chunk:
                data = decoder.decompress(chunk, min(BLOCK, size + 1))
                size -= len(data)
                if size < 0 or decoder.unused_data:
                    raise ValueError("Excess compressed data")
                if data:
                    yield data
                chunk = decoder.unconsumed_tail
    except zlib.error as exc:
        raise ValueError("Invalid compressed data") from exc
    if size or not decoder.eof:
        raise ValueError("Truncated compressed data")


def _wave(data: bytearray) -> bool:
    if len(data) < 44:
        return False
    riff, length, kind, fmt, code, channels, rate, speed, frame, bits, tag, n = (
        struct.unpack_from("<4sI8sIHHIIHH4sI", data)
    )
    return (
        riff == b"RIFF" and length == len(data) - 8 and kind == b"WAVEfmt "
        and fmt == 16 and code == 1 and channels in (1, 2)
        and 8000 <= rate <= 192000 and bits in (8, 16, 24, 32)
        and frame == channels * (bits // 8) and speed == rate * frame
        and tag == b"data" and n > 0 and n % frame == 0
        and len(data) == 44 + n + n % 2 and (n % 2 == 0 or data[-1] == 0)
    )


def _image_data(image: memoryview) -> Iterator[memoryview]:
    # IHDR is fixed-length. Its CRC is checked along with every other chunk.
    pos = 8
    for _ in range(4096):
        if pos + 12 > len(image):
            break
        length, tag = struct.unpack_from(">I4s", image, pos)
        end = pos + 8 + length
        if end + 4 > len(image) or zlib.crc32(image[pos + 4:end]) != struct.unpack_from(">I", image, end)[0]:
            raise ValueError("Invalid PNG chunk")
        if pos == 8:
            if tag != b"IHDR" or length != 13:
                raise ValueError("Missing IHDR")
        elif tag == b"IDAT":
            for start in range(pos + 8, end, BLOCK):
                yield image[start:min(end, start + BLOCK)]
        elif tag == b"IEND" and length == 0 and end + 4 == len(image):
            return
        else:
            raise ValueError("Unexpected PNG chunk or trailing bytes")
        pos = end + 4
    raise ValueError("PNG has too many chunks or no IEND")


class Media:
    """Charge even invalid PNG attempts to a shared decoded-byte budget."""

    def __init__(self):
        self.remaining = 512 << 20

    def validate(self, path: str, data: bytearray) -> str | None:
        if path.lower().endswith(".wav"):
            return "PCM_WAV" if _wave(data) else None
        if len(data) < 33 or not data.startswith(b"\x89PNG\r\n\x1a\n"):
            return None
        width, height, bits, color, compression, filters, interlace = struct.unpack_from(">IIBBBBB", data, 16)
        channels = {0: 1, 2: 3, 4: 2, 6: 4}.get(color)
        if (not channels or bits not in (8, 16) or compression or filters or interlace
                or not 0 < width <= 8192 or not 0 < height <= 8192):
            return None
        stride = 1 + width * channels * (bits // 8)
        size = stride * height
        if size > MAX_MEDIA:
            return None
        self.remaining -= size
        if self.remaining < 0:
            raise ValueError("APK exceeds decoded PNG budget")
        offset = 0
        try:
            for block in inflate(_image_data(memoryview(data)), size, raw=False):
                if any(f > 4 for f in block[(-offset) % stride::stride]):
                    return None
                offset += len(block)
        except ValueError:
            return None
        return "PNG"
