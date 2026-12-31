"""Read one value from the local storage of a Chromium-based browser.

The Electron and Chromium players keep the identity of the display in the
browser's local storage, which is a LevelDB directory. Only what is needed to
read one key is here: the write-ahead log and the sorted tables, never writing
and never taking the lock, so it can run while the player has it open.
"""

from __future__ import annotations

import struct
from collections.abc import Iterator
from pathlib import Path

_LOG_BLOCK = 32768
_TABLE_MAGIC = 0xDB4775248B80FB57
_MAX_FILE = 64 * 1024 * 1024
_MAX_BLOCK = 16 * 1024 * 1024

_FULL, _FIRST, _MIDDLE, _LAST = 1, 2, 3, 4

# (sequence number, key, value); the value is None for a deleted key.
Entry = tuple[int, bytes, bytes | None]


class _Truncated(Exception):
    """The data ends earlier than its own lengths say."""


def _varint(data: bytes, pos: int) -> tuple[int, int]:
    result = shift = 0
    while True:
        if pos >= len(data) or shift > 63:
            raise _Truncated
        byte = data[pos]
        pos += 1
        result |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return result, pos
        shift += 7


def _take(data: bytes, pos: int, length: int) -> tuple[bytes, int]:
    if length < 0 or pos + length > len(data):
        raise _Truncated
    return data[pos:pos + length], pos + length


def _log_records(data: bytes) -> Iterator[bytes]:
    """Reassemble the records that the log splits over blocks of 32 KiB."""
    parts: list[bytes] = []
    for start in range(0, len(data), _LOG_BLOCK):
        block = data[start:start + _LOG_BLOCK]
        pos = 0
        while pos + 7 <= len(block):
            length, kind = struct.unpack_from("<HB", block, pos + 4)
            if kind not in (_FULL, _FIRST, _MIDDLE, _LAST):
                break  # zeros at the end of a block, or space not written yet
            pos += 7
            if pos + length > len(block):
                return  # the player was writing this record
            piece = block[pos:pos + length]
            pos += length
            if kind == _FULL:
                parts = []
                yield piece
            elif kind == _FIRST:
                parts = [piece]
            elif parts:
                parts.append(piece)
                if kind == _LAST:
                    yield b"".join(parts)
                    parts = []


def _batch_entries(record: bytes) -> Iterator[Entry]:
    if len(record) < 12:
        return
    sequence, count = struct.unpack_from("<QI", record, 0)
    pos = 12
    for number in range(count):
        if pos >= len(record):
            return
        tag = record[pos]
        length, pos = _varint(record, pos + 1)
        key, pos = _take(record, pos, length)
        value = None
        if tag == 1:
            length, pos = _varint(record, pos)
            value, pos = _take(record, pos, length)
        elif tag != 0:
            return
        yield sequence + number, key, value


def _log_entries(data: bytes) -> Iterator[Entry]:
    for record in _log_records(data):
        try:
            yield from _batch_entries(record)
        except _Truncated:
            continue


def snappy_decompress(data: bytes) -> bytes:
    """Raw Snappy format, as used for the blocks of a table."""
    size, pos = _varint(data, 0)
    if size > _MAX_BLOCK:
        raise _Truncated
    out = bytearray()
    while pos < len(data):
        tag = data[pos]
        pos += 1
        kind = tag & 3
        if kind == 0:
            length = tag >> 2
            if length >= 60:
                extra, pos = _take(data, pos, length - 59)
                length = int.from_bytes(extra, "little")
            literal, pos = _take(data, pos, length + 1)
            out += literal
        else:
            if kind == 1:
                length = 4 + ((tag >> 2) & 7)
                low, pos = _take(data, pos, 1)
                offset = ((tag >> 5) << 8) | low[0]
            else:
                length = (tag >> 2) + 1
                raw, pos = _take(data, pos, 2 if kind == 2 else 4)
                offset = int.from_bytes(raw, "little")
            if offset == 0 or offset > len(out):
                raise _Truncated
            for _ in range(length):
                out.append(out[-offset])
        if len(out) > size:
            raise _Truncated
    return bytes(out)


def _block(data: bytes, offset: int, size: int) -> bytes:
    raw, pos = _take(data, offset, size)
    kind, _ = _take(data, pos, 1)
    if kind == b"\x00":
        return raw
    if kind == b"\x01":
        return snappy_decompress(raw)
    raise _Truncated


def _block_pairs(block: bytes) -> Iterator[tuple[bytes, bytes]]:
    if len(block) < 4:
        return
    restarts = struct.unpack_from("<I", block, len(block) - 4)[0]
    end = len(block) - 4 - 4 * restarts
    pos = 0
    key = b""
    while pos < end:
        shared, pos = _varint(block, pos)
        fresh, pos = _varint(block, pos)
        length, pos = _varint(block, pos)
        delta, pos = _take(block, pos, fresh)
        value, pos = _take(block, pos, length)
        key = key[:shared] + delta
        yield key, value


def _table_entries(data: bytes) -> Iterator[Entry]:
    if len(data) < 48 or struct.unpack_from("<Q", data, len(data) - 8)[0] != _TABLE_MAGIC:
        return
    footer = data[-48:]
    _, pos = _varint(footer, 0)
    _, pos = _varint(footer, pos)
    offset, pos = _varint(footer, pos)
    size, pos = _varint(footer, pos)
    for _, handle in _block_pairs(_block(data, offset, size)):
        block_offset, pos = _varint(handle, 0)
        block_size, _ = _varint(handle, pos)
        for key, value in _block_pairs(_block(data, block_offset, block_size)):
            if len(key) < 8:
                continue
            trailer = int.from_bytes(key[-8:], "little")
            yield trailer >> 8, key[:-8], value if trailer & 0xFF else None


def _entries(directory: Path) -> Iterator[Entry]:
    try:
        names = sorted(directory.iterdir())
    except OSError:
        return
    for path in names:
        if path.suffix not in (".log", ".ldb", ".sst"):
            continue
        try:
            if path.stat().st_size > _MAX_FILE:
                continue
            data = path.read_bytes()
            yield from _log_entries(data) if path.suffix == ".log" else _table_entries(data)
        except (OSError, _Truncated, struct.error):
            continue  # removed or being written by the player


def _decode(raw: bytes) -> str:
    """Local storage marks each text as Latin-1 (1) or UTF-16 (0)."""
    if raw[:1] == b"\x01":
        return raw[1:].decode("latin-1")
    if raw[:1] == b"\x00":
        return raw[1:].decode("utf-16-le", "replace")
    return ""


def read_item(directory: Path, name: str, origin: str | None = None) -> str | None:
    """Newest value of *name*; of *origin* if it has one, else of any origin."""
    best: dict[bytes, tuple[int, bytes | None]] = {}
    for sequence, key, value in _entries(directory):
        if not key.startswith(b"_") or b"\x00" not in key:
            continue
        owner, _, item = key[1:].partition(b"\x00")
        if _decode(item) != name:
            continue
        if owner not in best or sequence >= best[owner][0]:
            best[owner] = (sequence, value)
    if origin is not None:
        found = best.get(origin.encode())
        if found is not None and found[1] is not None:
            return _decode(found[1])
    alive = [(sequence, value) for sequence, value in best.values() if value is not None]
    return _decode(max(alive)[1]) if alive else None
