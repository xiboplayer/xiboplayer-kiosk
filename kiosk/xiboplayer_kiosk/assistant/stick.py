"""The files of a USB stick, or of any folder, that can go on the screen.

A stick can come from anyone: links are not followed, only regular files are
opened, and the number of files, the depth and the time have a limit. The
same care is taken each time a file is opened again, for its thumbnail and
for the upload, because the stick can change in between.
"""

from __future__ import annotations

import fcntl
import itertools
import os
import re
import stat
import time
import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from .contract import ensures
from .filetypes import FileInfo, Problem, inspect, looks_like_media, problem_of

MAX_DEPTH = 4
MAX_ENTRIES = 5000
MAX_FILES = 200
MAX_SECONDS = 20
_SYSTEM_FOLDERS = {"system volume information", "$recycle.bin", "recycler", "found.000", "lost+found"}
_FOLDER = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
_FILE = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOCTTY | os.O_CLOEXEC


@dataclass(frozen=True)
class StickFile:
    root: Path
    parts: tuple[str, ...]
    size: int
    info: FileInfo
    problem: Problem | None

    @property
    def name(self) -> str:
        return shown_name(self.parts[-1])

    def open(self) -> BinaryIO:
        folder = _open_folder(self.root, self.parts[:-1])
        try:
            return _open_file(self.parts[-1], folder)
        finally:
            os.close(folder)


@dataclass(frozen=True)
class Found:
    files: tuple[StickFile, ...]
    others: int  # files that have nothing to do with pictures or videos
    cut: bool  # there is more on the stick than what is listed


def shown_name(name: str) -> str:
    """The name without characters that change how the line is read."""
    return "".join("\ufffd" if unicodedata.category(c) in ("Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp") else c
                   for c in name)


def _natural(name: str) -> list:
    return [(0, int(part), "") if part.isdecimal() and part.isascii() else (1, 0, part)
            for part in re.split(r"([0-9]{1,18})", name.casefold())]


def _open_file(name: str, folder: int) -> BinaryIO:
    descriptor = os.open(name, _FILE, dir_fd=folder)
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise OSError("not a regular file")
        ensures(fcntl.fcntl(descriptor, fcntl.F_GETFL) & os.O_ACCMODE == os.O_RDONLY, "the stick is only read")
        return os.fdopen(descriptor, "rb")
    except BaseException:
        os.close(descriptor)
        raise


def scan(root: Path, extensions: Sequence[str], max_bytes: int, screen: tuple[int, int], *,
         max_files: int = MAX_FILES, max_entries: int = MAX_ENTRIES, stopped: Callable[[], bool] = lambda: False,
         clock: Callable[[], float] = time.monotonic) -> Found:
    """List what is on the stick, the folders nearest to the top first."""
    files: list[StickFile] = []
    others, cut, left, end = 0, False, max_entries, clock() + MAX_SECONDS
    waiting: list[tuple[str, ...]] = [()]
    while waiting:
        folder_parts = waiting.pop(0)
        try:
            folder = _open_folder(root, folder_parts)
        except OSError:
            if not folder_parts:
                raise
            continue
        try:
            with os.scandir(folder) as listing:
                entries = list(itertools.islice(listing, left + 1))
            if len(entries) > left:
                entries, cut = entries[:left], True
            left -= len(entries)
            for entry in sorted(entries, key=lambda e: _natural(e.name)):
                if stopped() or clock() > end or len(files) >= max_files:
                    return Found(tuple(files), others, True)
                name = entry.name
                if name.startswith(".") or name.casefold() in _SYSTEM_FOLDERS or entry.is_symlink():
                    continue
                parts = (*folder_parts, name)
                if entry.is_dir(follow_symlinks=False):
                    if len(parts) > MAX_DEPTH:
                        cut = True
                    else:
                        waiting.append(parts)
                elif entry.is_file(follow_symlinks=False):
                    file = _look(root, parts, folder, extensions, max_bytes, screen)
                    if file.info.kind or file.info.extension or looks_like_media(name):
                        files.append(file)
                    else:
                        others += 1
        except OSError:
            cut = True  # a damaged folder, or the stick was pulled out
        finally:
            os.close(folder)
    return Found(tuple(files), others, cut)


def _open_folder(root: Path, parts: tuple[str, ...]) -> int:
    folder = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    for part in parts:
        try:
            inner = os.open(part, _FOLDER, dir_fd=folder)
        finally:
            os.close(folder)
        folder = inner
    return folder


def _look(root: Path, parts: tuple[str, ...], folder: int, extensions: Sequence[str], max_bytes: int,
          screen: tuple[int, int]) -> StickFile:
    try:
        with _open_file(parts[-1], folder) as file:
            size = os.fstat(file.fileno()).st_size
            info = inspect(file, size)
    except OSError:
        return StickFile(root, parts, 0, FileInfo(), Problem.UNREADABLE)
    return StickFile(root, parts, size, info, problem_of(info, size, extensions, max_bytes, screen))
