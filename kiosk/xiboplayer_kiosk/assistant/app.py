"""The assistant as a program: one window, however many times it is asked for."""

from __future__ import annotations

import argparse
from collections.abc import Sequence

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib  # noqa: E402

from ..app import _apply_dark_theme  # noqa: E402
from .udisks import Mounts, UDisks  # noqa: E402
from .watcher import is_worth_opening  # noqa: E402
from .window import AssistantWindow  # noqa: E402
from .worker import Worker  # noqa: E402


def options(arguments: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="xibo-assistant", description="Add content to this screen, or check it.")
    parser.add_argument("--device", default="", help="the USB stick to open, as UDisks2 names it")
    parser.add_argument("--plugged", action="store_true",
                        help="only open the window if the stick has something for the screen")
    return parser.parse_args(list(arguments))


class AssistantApp(Adw.Application):
    """The first start stays; the others only tell it what they were started for."""

    def __init__(self):
        super().__init__(application_id="org.xiboplayer.Assistant", flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        self._window: AssistantWindow | None = None

    def do_startup(self) -> None:
        Adw.Application.do_startup(self)
        _apply_dark_theme()

    def do_command_line(self, line: Gio.ApplicationCommandLine) -> int:
        try:
            chosen = options(line.get_arguments()[1:])
        except SystemExit as wrong:
            return int(wrong.code or 0)
        if self._is_open():
            # It watches the sticks itself, so there is nothing more to tell it.
            self._window.come_forward()
        elif chosen.plugged:
            self._look_first(chosen.device)
        else:
            self._open(chosen.device)
        return 0

    def _is_open(self) -> bool:
        return self._window is not None and not self._window.is_closing

    def _look_first(self, device: str) -> None:
        self.hold()
        worker = Worker(GLib.idle_add)

        def done(worth: bool) -> None:
            if worth and not self._is_open():
                self._open(device)
            worker.stop()
            self.release()
        worker.do(lambda: is_worth_opening(UDisks(), device), done, lambda _error: done(False))

    def _open(self, device: str) -> None:
        self.hold()  # until the stick is given back
        self._window = AssistantWindow(self, Mounts(UDisks()), device=device, on_closed=self.release)
        self._window.present()
