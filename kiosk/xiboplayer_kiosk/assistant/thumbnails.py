"""Thumbnails of files that nobody trusts.

A picture is decoded in a process of its own, with a limit of memory and of
time, so that a bad one can only lose its thumbnail.
"""

from __future__ import annotations

import os
import signal
import struct
import subprocess
import sys
import threading
from dataclasses import dataclass
from pathlib import Path

from .filetypes import MAX_PIXELS
from .stick import StickFile

MAX_MEMORY = 768 * 1024 * 1024
MAX_SECONDS = 15
_PROGRAM = str(Path(__file__).with_name("thumbnailer.py"))


@dataclass(frozen=True)
class Thumbnail:
    width: int
    height: int
    rgba: bytes


def make(file: StickFile, size: int) -> Thumbnail | None:
    """A picture of at most ``size`` pixels a side, or None."""
    info = file.info
    if info.kind != "image" or not 0 < info.width * info.height <= MAX_PIXELS:
        return None
    try:
        with file.open() as opened:
            process = subprocess.Popen(
                [sys.executable, "-I", _PROGRAM, str(size), str(MAX_MEMORY), str(max(1, round(MAX_SECONDS)))],
                stdin=opened, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        return None
    limit = 8 + size * size * 4
    timer = threading.Timer(MAX_SECONDS, _stop, [process])
    timer.start()
    try:
        with process.stdout:
            data = process.stdout.read(limit + 1)
    finally:
        timer.cancel()
        _stop(process)
        process.wait()
    if not 8 < len(data) <= limit:
        return None
    width, height = struct.unpack(">II", data[:8])
    if not 0 < width <= size or not 0 < height <= size or len(data) != 8 + width * height * 4:
        return None
    return Thumbnail(width, height, data[8:])


def _stop(process: subprocess.Popen) -> None:
    """End the process and the decoders it may have started."""
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
