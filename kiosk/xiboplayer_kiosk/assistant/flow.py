"""The steps of the assistant, without its window.

A :class:`Session` is one visit: the state of the display on the CMS and the
PIN, which is only in memory. :class:`Sending` sends the chosen files and then
puts them on the screen; until that last call nothing changes there. What was
sent stays known, so that trying again only sends the rest.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from .cms_client import MAX_ITEMS, Cancel, CmsClient, CmsError, DisplayState, Link, Media, Programme, Reply
from .contract import ensures, requires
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
        self._state: DisplayState | None = None
        self._pin = ""
        self._closed = False

    def __repr__(self) -> str:
        return f"<Session unlocked={self.unlocked}>"

    @property
    def state(self) -> DisplayState | None:
        """The display as the CMS told it last, never as it was asked for."""
        return self._state

    @property
    def unlocked(self) -> bool:
        return bool(self._pin)

    def open(self) -> DisplayState:
        """Look at the display: all of it after the PIN, before it only whether there is one."""
        self._keep(self.with_pin(self.client.state) if self.unlocked else self.client.state())
        return self._state

    def unlock(self, pin: str) -> None:
        requires(not self._closed, "nothing is changed after the window was closed")
        self.lock()
        self.client.check_pin(pin)
        self._pin = pin
        try:
            self.open()
        except CmsError:
            self.lock()
            raise

    def lock(self) -> None:
        self._pin = ""

    def close(self) -> None:
        """The end of the visit: what is on the screen stays as it is."""
        self._closed = True
        self.lock()

    def with_pin(self, call: Callable, *args, **options):
        """Make a call that needs the PIN; the PIN is forgotten when refused."""
        requires(not self._closed, "nothing is changed after the window was closed")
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
        """Put back what was there before this change, unless there was another one after it."""
        if not self.unlocked:
            raise CmsError("wrong_pin")
        now = self.open()
        if now.undo and now.programme == result.programme:
            self._shows(self.with_pin(self.client.undo))
        elif now.programme != result.before:  # else it was done, and the answer was lost
            raise CmsError("cannot_undo")

    def say(self, conversation: str | None, message: str, files: Sequence[int], cancel: Cancel | None = None) -> Reply:
        reply = self.with_pin(self.client.chat, conversation, message, files, cancel=cancel)
        self._shows(reply.programme)
        return reply

    def link(self) -> Link:
        return self.with_pin(self.client.link)

    def _shows(self, programme: Programme | None) -> None:
        if self._state:
            self._keep(replace(self._state, programme=programme))

    def _keep(self, state: DisplayState) -> None:
        ensures(state.programme is self.client.returned, "the programme that is shown is the one of the CMS")
        self._state = state


class Sending:
    """The files of one visit on their way to the screen."""

    def __init__(self, session: Session, files: Sequence[StickFile], offered: Sequence[StickFile], *,
                 sent: dict[StickFile, Media] | None = None, cancel: Cancel | None = None,
                 progress: Callable[[Step], None] = lambda step: None, settle: float = 1.5):
        self.session = session
        self.files = tuple(files)
        self._offered = frozenset(offered)  # the files on the list of this stick
        self.cancel = cancel or Cancel()
        self.refused: list[tuple[StickFile, str]] = []
        self.progress = progress  # the window has a new page for each attempt
        self._settle = settle
        self._sent = {} if sent is None else sent  # shared when the files are chosen again
        self._files_done = False
        self._all = sum(file.size for file in self.files) or 1
        self._step = Step(1, len(self.files), 0.0)

    def run(self, mode: str, seconds: int, until: datetime | None) -> Result:
        self.send_files()
        with self._telling_of_retries():
            return self._show(mode, seconds, until)

    def send_files(self) -> list[Media]:
        """Send what was not sent yet; nothing changes on the screen."""
        requires(self.files and self._offered.issuperset(self.files) and len({file.root for file in self.files}) == 1,
                 "only files that were chosen on this stick are sent")
        if len(self.files) > MAX_ITEMS:
            raise CmsError("too_many")
        with self._telling_of_retries():
            if not self._files_done:
                self._send_files()
                self._files_done = True  # from here on the stick can be gone
        self._tell(fraction=1.0, files_sent=True)
        return [self._sent[file] for file in self.files if file in self._sent]

    def _send_files(self) -> None:
        self.refused = []
        before = 0
        for index, file in enumerate(self.files):
            if self.cancel.is_set():
                raise CmsError("cancelled")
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
        if len(items) > MAX_ITEMS:
            raise CmsError("too_many")
        if self.cancel.is_set():
            raise CmsError("cancelled")
        programme = self.session.publish(list(items.items()), mode, until)
        return Result(programme, before, tuple(self.refused))

    @contextmanager
    def _telling_of_retries(self) -> Iterator[None]:
        self.session.client.on_retry = lambda: self._tell(waiting=True)
        try:
            yield
        finally:
            self.session.client.on_retry = None

    def _tell(self, waiting: bool = False, **changes) -> None:
        self._step = replace(self._step, waiting=waiting, **changes)
        self.progress(self._step)


def _is_there(file: StickFile) -> bool:
    try:
        return file.parts[0] in os.listdir(file.root)
    except OSError:
        return False
