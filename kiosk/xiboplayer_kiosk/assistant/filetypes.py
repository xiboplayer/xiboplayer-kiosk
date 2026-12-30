"""What a file is, from its content and never from its name.

Only headers are read, in few steps and with limits, because the files come
from a stick that anyone can bring. A damaged file is an answer, not an error.
"""

from __future__ import annotations

import enum
import struct
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import BinaryIO

MAX_PIXELS = 64_000_000
_MAX_STEPS = 2000
_SHOWN_WHEN_REFUSED = {
    "jpg", "jpeg", "png", "gif", "webp", "bmp", "tif", "tiff", "heic", "heif", "avif", "svg", "raw", "cr2", "nef",
    "mp4", "m4v", "mov", "avi", "mkv", "wmv", "mpg", "mpeg", "webm", "3gp", "mts", "pdf", "ppt", "pptx", "odp",
}
_MP4_CODECS = {"avc1", "avc3", "vp08", "vp09", "av01"}
_WEBM_CODECS = {"V_VP8": "vp8", "V_VP9": "vp9", "V_AV1": "av1"}
_PLAYABLE = _MP4_CODECS | set(_WEBM_CODECS.values())
_OTHER_BRANDS = {b"qt  ": "mov", b"heic": "heic", b"heix": "heic", b"mif1": "heic", b"msf1": "heic",
                 b"avif": "avif", b"avis": "avif"}


class Problem(enum.Enum):
    """Why a file is not offered, or not marked."""

    TYPE = "type"
    EMPTY = "empty"
    SIZE = "size"
    PIXELS = "pixels"
    DAMAGED = "damaged"
    CODEC = "codec"
    HEAVY = "heavy"
    UNREADABLE = "unreadable"

    @property
    def can_choose(self) -> bool:
        return self is Problem.HEAVY


@dataclass(frozen=True)
class FileInfo:
    kind: str = ""  # "image", "video", "pdf" or nothing
    extension: str = ""
    width: int = 0
    height: int = 0
    codec: str = ""


class _Damaged(Exception):
    pass


def _at(file: BinaryIO, position: int, size: int) -> bytes:
    file.seek(position)
    data = file.read(size)
    if len(data) < size:
        raise _Damaged
    return data


def looks_like_media(name: str) -> bool:
    return "." in name and name.rsplit(".", 1)[1].lower() in _SHOWN_WHEN_REFUSED


def inspect(file: BinaryIO, size: int) -> FileInfo:
    """Type, size in pixels and codec; an empty FileInfo when not known."""
    file.seek(0)
    head = file.read(64)
    kind, extension, measure = "", "", None
    if head.startswith(b"\xff\xd8\xff"):
        kind, extension, measure = "image", "jpg", _jpeg
    elif head.startswith(b"\x89PNG\r\n\x1a\n"):
        kind, extension, measure = "image", "png", _png
    elif head.startswith((b"GIF87a", b"GIF89a")):
        kind, extension, measure = "image", "gif", _gif
    elif head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        kind, extension, measure = "image", "webp", _webp
    elif head[4:8] == b"ftyp":
        other = _OTHER_BRANDS.get(head[8:12])
        if other:
            return FileInfo(extension=other)
        kind, extension, measure = "video", "mp4", _mp4
    elif head.startswith(b"\x1a\x45\xdf\xa3"):
        if b"webm" not in head:
            return FileInfo(extension="mkv")
        kind, extension, measure = "video", "webm", _webm
    elif head.startswith(b"%PDF-"):
        return FileInfo("pdf", "pdf")
    else:
        for start, name in ((b"II*\0", "tif"), (b"MM\0*", "tif"), (b"BM", "bmp")):
            if head.startswith(start):
                return FileInfo(extension=name)
        return FileInfo(extension="avi" if head[:4] == b"RIFF" and head[8:11] == b"AVI" else "")
    try:
        width, height, codec = measure(file, size)
    except (_Damaged, struct.error, IndexError, ValueError):
        width, height, codec = 0, 0, ""
    return FileInfo(kind, extension, width, height, codec)


def problem_of(info: FileInfo, size: int, extensions: Sequence[str], max_bytes: int,
               screen: tuple[int, int]) -> Problem | None:
    """Why this file cannot be shown on this screen, or None."""
    if size <= 0:
        return Problem.EMPTY
    accepted = {"jpg" if e == "jpeg" else e for e in extensions}
    if not info.kind or info.extension not in accepted:
        return Problem.TYPE
    if max_bytes and size > max_bytes:
        return Problem.SIZE
    if info.kind == "pdf":
        return None
    if not info.width or not info.height:
        return Problem.DAMAGED
    if info.kind == "image":
        return Problem.PIXELS if info.width * info.height > MAX_PIXELS else None
    if info.codec not in _PLAYABLE:
        return Problem.CODEC
    # 1088 lines is the usual 1080p, rounded up to whole blocks.
    if all(screen) and (max(info.width, info.height) > max(screen) + 16
                        or min(info.width, info.height) > min(screen) + 16):
        return Problem.HEAVY
    return None


def _png(file: BinaryIO, _size: int) -> tuple[int, int, str]:
    data = _at(file, 12, 12)
    if data[:4] != b"IHDR":
        raise _Damaged
    return *struct.unpack(">II", data[4:]), ""


def _gif(file: BinaryIO, _size: int) -> tuple[int, int, str]:
    return *struct.unpack("<HH", _at(file, 6, 4)), ""


def _webp(file: BinaryIO, _size: int) -> tuple[int, int, str]:
    data = _at(file, 12, 18)
    kind, data = data[:4], data[8:]
    if kind == b"VP8X":
        return int.from_bytes(data[4:7], "little") + 1, int.from_bytes(data[7:10], "little") + 1, ""
    if kind == b"VP8L" and data[0] == 0x2F:
        bits = int.from_bytes(data[1:5], "little")
        return (bits & 0x3FFF) + 1, (bits >> 14 & 0x3FFF) + 1, ""
    if kind == b"VP8 " and data[3:6] == b"\x9d\x01\x2a":
        width, height = struct.unpack("<HH", data[6:10])
        return width & 0x3FFF, height & 0x3FFF, ""
    raise _Damaged


def _jpeg(file: BinaryIO, _size: int) -> tuple[int, int, str]:
    position, turned = 2, False
    for _ in range(_MAX_STEPS):
        mark, code, length = struct.unpack(">BBH", _at(file, position, 4))
        if mark != 0xFF:
            raise _Damaged
        if code == 0xFF:
            position += 1
            continue
        if 0xC0 <= code <= 0xCF and code not in (0xC4, 0xC8, 0xCC):
            height, width = struct.unpack(">HH", _at(file, position + 5, 4))
            return (height, width, "") if turned else (width, height, "")
        if code == 0xE1 and length > 20:
            turned = turned or _exif_turned(_at(file, position + 4, min(length - 2, 4096)))
        position += 2 + length
    raise _Damaged


def _exif_turned(data: bytes) -> bool:
    """True when the camera was held upright, so width and height change."""
    if data[:6] != b"Exif\0\0" or data[6:8] not in (b"II", b"MM"):
        return False
    tiff, order = data[6:], "<" if data[6:8] == b"II" else ">"
    try:
        start = struct.unpack_from(order + "I", tiff, 4)[0]
        for index in range(min(struct.unpack_from(order + "H", tiff, start)[0], 200)):
            tag, _type, _count, value = struct.unpack_from(order + "HHIH", tiff, start + 2 + index * 12)
            if tag == 0x112:
                return 5 <= value <= 8
    except struct.error:
        pass
    return False


def _boxes(file: BinaryIO, position: int, end: int, steps: list[int]) -> Iterator[tuple[bytes, int, int]]:
    while position + 8 <= end:
        steps[0] -= 1
        if steps[0] < 0:
            raise _Damaged
        size, name = struct.unpack(">I4s", _at(file, position, 8))
        start = position + 8
        if size == 1:
            size, start = struct.unpack(">Q", _at(file, start, 8))[0], start + 8
        elif size == 0:
            size = end - position
        if size < start - position:
            raise _Damaged
        yield name, start, min(position + size, end)
        position += size


def _mp4(file: BinaryIO, size: int) -> tuple[int, int, str]:
    steps = [_MAX_STEPS]

    def inside(start: int, end: int, *names: bytes) -> Iterator[tuple[int, int]]:
        for name, begin, finish in _boxes(file, start, end, steps):
            if name == names[0]:
                if len(names) == 1:
                    yield begin, finish
                else:
                    yield from inside(begin, finish, *names[1:])

    for start, end in inside(0, size, b"moov", b"trak"):
        if not any(_at(file, at + 8, 4) == b"vide" for at, _ in inside(start, end, b"mdia", b"hdlr")):
            continue
        turned = False
        for at, _ in inside(start, end, b"tkhd"):
            matrix = at + (52 if _at(file, at, 1) == b"\x01" else 40)
            a, b = struct.unpack(">ii", _at(file, matrix, 8))
            turned = a == 0 and b != 0
        for at, _ in inside(start, end, b"mdia", b"minf", b"stbl", b"stsd"):
            entry = _at(file, at + 8, 36)
            width, height = struct.unpack(">HH", entry[32:36])
            codec = entry[4:8].decode("ascii", "replace")
            return (height, width, codec) if turned else (width, height, codec)
    raise _Damaged


def _elements(file: BinaryIO, position: int, end: int, steps: list[int]) -> Iterator[tuple[int, int, int]]:
    while position < end:
        steps[0] -= 1
        if steps[0] < 0:
            raise _Damaged
        first = _at(file, position, 1)[0]
        length = 9 - first.bit_length()
        if length > 4:
            raise _Damaged
        name = int.from_bytes(_at(file, position, length), "big")
        position += length
        first = _at(file, position, 1)[0]
        length = 9 - first.bit_length()
        if length > 8:
            raise _Damaged
        size = int.from_bytes(_at(file, position, length), "big") & (1 << 7 * length) - 1
        position += length
        # All ones: the size was not known when the file was recorded.
        finish = end if size == (1 << 7 * length) - 1 else position + size
        yield name, position, min(finish, end)
        position = finish


def _webm(file: BinaryIO, size: int) -> tuple[int, int, str]:
    steps = [_MAX_STEPS]

    def inside(start: int, end: int, *names: int) -> Iterator[tuple[int, int]]:
        for name, begin, finish in _elements(file, start, end, steps):
            if name == names[0]:
                if len(names) == 1:
                    yield begin, finish
                else:
                    yield from inside(begin, finish, *names[1:])

    def number(start: int, end: int, *names: int) -> int:
        for begin, finish in inside(start, end, *names):
            return int.from_bytes(_at(file, begin, min(finish - begin, 8)), "big")
        return 0

    segment, tracks, track, kind, codec_name, video = 0x18538067, 0x1654AE6B, 0xAE, 0x83, 0x86, 0xE0
    for start, end in inside(0, size, segment, tracks, track):
        if number(start, end, kind) != 1:
            continue
        codec = ""
        for begin, finish in inside(start, end, codec_name):
            codec = _at(file, begin, min(finish - begin, 64)).decode("ascii", "replace")
        return (number(start, end, video, 0xB0), number(start, end, video, 0xBA),
                _WEBM_CODECS.get(codec, codec.rsplit("/", 1)[-1].lower()))
    raise _Damaged
