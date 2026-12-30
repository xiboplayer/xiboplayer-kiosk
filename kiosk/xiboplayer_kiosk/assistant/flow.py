"""The steps of the assistant, without its window.

A :class:`Session` is one visit: the state of the display on the CMS and the
PIN, which is only in memory. :class:`Sending` sends the chosen files and then
puts them on the screen; until that last call nothing changes there. What was
sent stays known, so that trying again only sends the rest.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from .cms_client import Cancel, CmsClient, CmsError, DisplayState, Link, Media, Programme
from .stick import StickFile

DEFAULT_SECONDS = 10
DAYS_OFFERED = 14
_LEFT_OUT = {"too_large", "bad_type", "invalid", "unreadable"}


def last_days(now: datetime, current: datetime | None = None) -> list[datetime | None]:
    """Until when the content can stay: None is until someone removes it."""
    days: list[datetime | None] = [None]
    for number in range(DAYS_OFFERED):
        day = now.date() + timedelta(days=number)
        days.append(datetime(day.year, day.month, day.day, 23, 59, 59).astimezone())
    if current and current > now and current not in days:
        days.append(current)
    return days


@dataclass(frozen=True)
class Step:
    number: int  # the file being sent, from 1
    count: int
    fraction: float  # of all the bytes
    files_sent: bool = False  # the stick is not needed any more
    waiting: bool = False  # the connection was lost, it tries again


@dataclass(frozen=True)
class Result:
    programme: Programme
    before: Programme | None
    refused: tuple[tuple[StickFile, str], ...]


class Session:
    def __init__(self, client: CmsClient):
        self.client = client
        self.state: DisplayState | None = None
        self._pin = ""

    def __repr__(self) -> str:
        return f"<Session unlocked={self.unlocked}>"

    @property
    def unlocked(self) -> bool:
        return bool(self._pin)

    def open(self) -> DisplayState:
        self.state = self.client.state()
        return self.state

    def unlock(self, pin: str) -> None:
        self.lock()
        self.client.check_pin(pin)
        self._pin = pin

    def lock(self) -> None:
        self._pin = ""

    def with_pin(self, call: Callable, *args, **options):
        """Make a call that needs the PIN; the PIN is forgotten when refused."""
        try:
            return call(*args, pin=self._pin, **options)
        except CmsError as error:
            if error.code in ("wrong_pin", "locked", "no_pin"):
                self.lock()
            raise

    def publish(self, items: Sequence[tuple[int, int]], mode: str, until: datetime | None) -> Programme:
        programme = self.with_pin(self.client.publish, items, mode, until)
        self._shows(programme)
        return programme

    def remove(self) -> None:
        self.with_pin(self.client.remove)
        self._shows(None)

    def undo(self, result: Result) -> None:
        """Bring back what was added before, or nothing if there was nothing."""
        before = result.before
        if before and before.items and (before.until is None or before.until > datetime.now().astimezone()):
            self.publish([(item.media_id, item.duration) for item in before.items], before.mode, before.until)
        else:
            self.remove()

    def link(self) -> Link:
        return self.with_pin(self.client.link)

    def _shows(self, programme: Programme | None) -> None:
        if self.state:
            self.state = replace(self.state, programme=programme)


class Sending:
    """The files of one visit on their way to the screen."""

    def __init__(self, session: Session, files: Sequence[StickFile], *, sent: dict[StickFile, Media] | None = None,
                 cancel: Cancel | None = None,
                 progress: Callable[[Step], None] = lambda step: None, settle: float = 1.5):
        self.session = session
        self.files = tuple(files)
        self.cancel = cancel or Cancel()
        self.refused: list[tuple[StickFile, str]] = []
        self._progress = progress
        self._settle = settle
        self._sent = {} if sent is None else sent  # shared when the files are chosen again
        self._files_done = False
        self._all = sum(file.size for file in self.files) or 1
        self._step = Step(1, len(self.files), 0.0)

    def run(self, mode: str, seconds: int, until: datetime | None) -> Result:
        self.session.client.on_retry = lambda: self._tell(waiting=True)
        try:
            if not self._files_done:
                self._send_files()
                self._files_done = True  # from here on the stick can be gone
            self._tell(fraction=1.0, files_sent=True)
            return self._show(mode, seconds, until)
        finally:
            self.session.client.on_retry = None

    def _send_files(self) -> None:
        self.refused = []
        before = 0
        for index, file in enumerate(self.files):
            self._step = replace(self._step, number=index + 1)
            if file not in self._sent:
                self._tell(fraction=max(self._step.fraction, before / self._all))
                try:
                    self._sent[file] = self.session.with_pin(
                        self.session.client.upload, file, cancel=self.cancel,
                        progress=lambda sent, _total, before=before: self._tell(
                            fraction=max(self._step.fraction, (before + sent) / self._all)))
                except CmsError as error:
                    if error.code not in _LEFT_OUT:
                        raise
                    self.refused.append((file, error.code))
            before += file.size
        if any(code == "unreadable" for _file, code in self.refused):
            # A stick that was pulled out needs a moment until it is gone.
            if self.cancel.wait(self._settle):
                raise CmsError("cancelled")
            if not any(_is_there(file) for file in self.files):
                raise CmsError("stick_gone")
        if not any(file in self._sent for file in self.files):
            raise CmsError("nothing_left")

    def _show(self, mode: str, seconds: int, until: datetime | None) -> Result:
        before = self.session.open().programme  # the phone may have changed it meanwhile
        items: dict[int, int] = {}
        if mode == "add" and before:
            items = {item.media_id: item.duration for item in before.items}
            mode = before.mode if before.items else mode
        for media in (self._sent[file] for file in self.files if file in self._sent):
            items[media.media_id] = seconds if media.kind == "image" else media.duration or seconds
        if self.cancel.is_set():
            raise CmsError("cancelled")
        programme = self.session.publish(list(items.items()), mode, until)
        return Result(programme, before, tuple(self.refused))

    def _tell(self, waiting: bool = False, **changes) -> None:
        self._step = replace(self._step, waiting=waiting, **changes)
        self._progress(self._step)


def _is_there(file: StickFile) -> bool:
    try:
        return file.parts[0] in os.listdir(file.root)
    except OSError:
        return False
