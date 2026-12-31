"""Waits for USB sticks and starts the assistant for them.

It runs for as long as the session, without a window and without GTK. What is
already plugged in when it starts is left alone: it may belong to the computer.
"""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable

from gi.repository import GLib

from . import stick
from .udisks import Mounts, StickError, UDisks

ASSISTANT = "/usr/share/xiboplayer-kiosk/xibo-assistant"


class Watch:
    def __init__(self, disks: UDisks, start: Callable[[str], None]):
        self._disks, self._start = disks, start
        self._known: set[str] = set()

    def start(self) -> None:
        self._known = {volume.path for volume in self._disks.volumes()}
        self._disks.watch(self._changed)

    def _changed(self) -> None:
        try:
            now = [volume.path for volume in self._disks.volumes()]
        except StickError:
            return
        new = [path for path in now if path not in self._known]
        self._known = set(now)
        for path in new:
            self._start(path)


def is_worth_opening(disks: UDisks, path: str) -> bool:
    """True when the stick has something for a screen, or needs an explanation."""
    volume = next((volume for volume in disks.volumes() if volume.path == path), None)
    if volume is None:
        return False
    mounts = Mounts(disks)
    try:
        return bool(stick.scan(mounts.open(volume), (), sys.maxsize, (0, 0), max_files=1).files)
    except StickError as error:
        return error.code == "format"
    except OSError:
        return False
    finally:
        mounts.close_all()


def _open_assistant(path: str) -> None:
    try:
        subprocess.Popen([ASSISTANT, "--plugged", "--device", path], start_new_session=True)
    except OSError as error:
        print(f"The assistant does not start: {error}", file=sys.stderr)


def main() -> int:
    loop = GLib.MainLoop()
    try:
        Watch(UDisks(), _open_assistant).start()
    except (StickError, GLib.Error) as error:
        print(f"USB sticks are not watched: {error}", file=sys.stderr)
        return 0
    loop.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
