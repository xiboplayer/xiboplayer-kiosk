"""The window of the assistant: what follows what, and who does the work.

It has a size of its own in the middle of the screen, so that the content
goes on around it. The calls to the CMS have one thread and the stick has
another; everything here runs in the thread of the window.
"""

from __future__ import annotations

import os
import subprocess
import threading
import time
from collections.abc import Callable
from datetime import datetime

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GLib, Gtk  # noqa: E402

from ..i18n import _
from . import pages, player_config, qr, stick, texts, thumbnails
from .chat import Chat
from .checks import Line, check, how_to_set_a_pin
from .cms_client import Cancel, CmsClient, CmsError, Media, Reply
from .contract import ContractViolation
from .flow import Result, Sending, Session, Step
from .player_config import PlayerConfig, PlayerConfigError
from .stick import Found, StickFile
from .udisks import Mounts, StickError, Volume
from .worker import Worker

SMALL = (440, 470)
LARGE = (780, 960)
CLOSED_AFTER = 120  # seconds without a key or the mouse, before the PIN
CLOSED_AFTER_PIN = 300
DEFAULT_LOCK = 600
_RECONFIGURE = "/usr/share/xiboplayer-kiosk/xibo-reconfigure"


class AssistantWindow(Adw.ApplicationWindow):
    def __init__(self, app: Adw.Application, mounts: Mounts, *, load: Callable = player_config.load,
                 connect: Callable = CmsClient, checks: Callable = check, device: str = "",
                 on_closed: Callable[[], None] = lambda: None):
        super().__init__(application=app, title=_("Add content"), resizable=False)
        self._mounts, self._load, self._connect, self._checks = mounts, load, connect, checks
        self._device, self._on_closed = device, on_closed
        self._cms, self._disk, self._checker, self._waker = (Worker(GLib.idle_add) for _number in range(4))

        self.screen, self._small, self.room = self._measure()
        self._session: Session | None = None  # once the CMS has answered
        self._opened: Session | None = None  # the same, for the thread of the CMS
        self._config: PlayerConfig | None = None
        self._address = ""
        self._chat: Chat | None = None  # after the PIN
        self._talking = Cancel()
        self._after_pin: Callable[[], None] = self._first_page
        self._home: pages.HomePage | None = None
        self._closed: pages.MessagePage | None = None  # says that there is no PIN
        self._sticks: tuple[Volume, ...] = ()
        self._open_stick: Volume | None = None
        self._waiting_for_stick: Callable[[Volume], None] | None = None
        self._leave_stick = threading.Event()
        self._offered: tuple[StickFile, ...] = ()  # the files on the list of the stick
        self._sent: dict[StickFile, Media] = {}
        self._sending: Sending | None = None
        self._work: Callable[[Sending], object] = Sending.send_files
        self._on_worked: Callable[[object], None] = lambda _made: None
        self._busy = False  # files are on their way
        self._last_step = Step(1, 1, 0.0)
        self._panel_open = False
        self.is_closing = False

        self._nav = Adw.NavigationView(width_request=self._small[0], height_request=self._small[1])
        self._nav.connect("popped", self._on_popped)
        self.connect("notify::is-active", self._on_active)
        self.set_content(self._nav)
        self._watch_input()
        try:
            self._mounts.disks.watch(self._look_for_sticks)
        except (GLib.Error, StickError):
            pass  # without a system bus there are no sticks, and the phone still works
        self._look_for_sticks()
        self.start()

    # -- the window itself ---------------------------------------------------

    def _measure(self) -> tuple[tuple[int, int], tuple[int, int], tuple[int, int]]:
        """The pixels of the screen, and the size of the window before and after the PIN."""
        monitors = self.get_display().get_monitors()
        monitor = monitors.get_item(0) if monitors.get_n_items() else None
        if monitor is None:
            return (1920, 1080), SMALL, (LARGE[0], 700)
        area, scale = monitor.get_geometry(), monitor.get_scale()
        room = max(320, area.width - 80), max(240, area.height - 80)
        height = min(LARGE[1], round(area.height * 0.65))
        return ((round(area.width * scale), round(area.height * scale)),
                (min(SMALL[0], room[0]), min(SMALL[1], room[1])), (min(LARGE[0], room[0]), min(height, room[1])))

    def _make_room(self) -> None:
        """From the size for the PIN to the one for lists.

        The compositor puts a window in the middle when it appears and leaves
        it there when it grows, so it appears again.
        """
        if self._nav.get_size_request() == self.room:
            return
        self._nav.set_size_request(*self.room)
        if self.get_mapped():
            self.set_visible(False)
            self.present()

    def _watch_input(self) -> None:
        self._last_input = time.monotonic()
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._on_key)
        mouse = Gtk.EventControllerMotion(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        mouse.connect("motion", lambda *_a: self._touched())
        press = Gtk.GestureClick(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        press.connect("pressed", lambda *_a: self._touched())
        for controller in (keys, mouse, press):
            self.add_controller(controller)
        self._timer = GLib.timeout_add_seconds(5, self._close_when_forgotten)

    def come_forward(self) -> None:
        """Asked for again while it is open, maybe behind something else."""
        self._touched()
        self.present()
        if self._closed and self._nav.get_visible_page() is self._closed:
            self.start()  # a PIN can have been set meanwhile

    def _touched(self) -> None:
        self._last_input = time.monotonic()

    def _on_key(self, _controller, key: int, _code: int, _modifiers) -> bool:
        self._touched()
        if key != Gdk.KEY_Escape:
            return False
        page = self._nav.get_visible_page()
        if isinstance(page, pages.ProgressPage):
            page.stop()
        elif self._nav.get_previous_page(page) is None:
            self.close()
        else:
            return False  # the page before this one
        return True

    def _close_when_forgotten(self) -> bool:
        limit = CLOSED_AFTER_PIN if self._session and self._session.unlocked else CLOSED_AFTER
        if not self._busy and time.monotonic() - self._last_input > limit:
            self._timer = 0
            self.close()
            return False
        return True

    def do_close_request(self) -> bool:  # noqa: D102
        if self._busy:
            if self._last_step.files_sent:
                return True  # it is being put on the screen, a matter of seconds
            self._sending.cancel.set()
        self._talking.set()
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0
        self._leave_stick.set()
        self._mounts.disks.stop()
        self._checker.stop()
        self._waker.stop()
        if self._session:
            self._session.close()

        def give_back() -> None:
            self._mounts.close_all()
            GLib.idle_add(self._on_closed)
        self.is_closing = True
        # First the calls end, because they can still have a file open.
        self._cms.stop(lambda: self._disk.stop(give_back))
        return False

    def _show(self, page: pages.Page, *, alone: bool = False, instead: bool = False) -> None:
        """Put a page on top; ``alone`` without a way back, ``instead`` in the place of the last one."""
        if page.wide:
            self._make_room()
        if alone:
            self._nav.replace([page])
        elif instead:
            stack = self._nav.get_navigation_stack()
            before = [stack.get_item(i) for i in range(stack.get_n_items() - 1)]
            self._nav.replace([*before, page])
        else:
            self._nav.push(page)

    def _is_on(self, kind: type) -> bool:
        return isinstance(self._nav.get_visible_page(), kind)

    def _message(self, title: str, text: str, icon: str, actions, *, alone: bool = False, instead: bool = False,
                 more: Gtk.Widget | None = None) -> pages.MessagePage:
        page = pages.MessagePage(title, self.room, icon=icon, text=text, actions=actions, more=more)
        self._show(page, alone=alone, instead=instead)
        return page

    # -- PIN -----------------------------------------------------------------

    def start(self) -> None:
        self._session = self._opened = self._chat = None
        self._after_pin = self._first_page
        self._show_pin()
        self._cms.do(self._open_session, self._on_session, self._on_no_session)

    def _show_pin(self) -> pages.PinPage:
        page = pages.PinPage(self.room, self._on_pin)
        self._show(page, alone=True)
        return page

    def _open_session(self) -> Session:
        self._config = self._load()
        self._address = self._config.cms_url
        session = Session(self._connect(self._config))
        session.open()
        self._opened = session
        return session

    def _on_session(self, session: Session) -> None:
        self._session = session
        if not session.state.enabled:
            self._no_pin()

    def _no_pin(self) -> None:
        state = self._session.state if self._session else None
        name = (state.display_name if state else "") or self._config.display_name
        self._closed = self._message(
            _("Adding content here is closed"), how_to_set_a_pin(name), "changes-prevent-symbolic",
            [(_("Try again"), self.start), (_("Check this screen"), self._show_checks)], alone=True)

    def _on_no_session(self, error: Exception) -> None:
        title, text = texts.about_error(self._code(error), self._address)
        self._message(title, text, "network-error-symbolic",
                      [(_("Check this screen"), self._show_checks), (_("Try again"), self.start)], alone=True)

    @staticmethod
    def _code(error: Exception) -> str:
        if isinstance(error, ContractViolation):
            return "stopped"
        return error.code if isinstance(error, CmsError | PlayerConfigError) else "server"

    def _on_pin(self, pin: str) -> None:
        def unlock() -> None:
            # The session was asked for before, in the same thread.
            if self._opened is None:
                raise CmsError("offline")
            self._opened.unlock(pin)
        self._cms.do(unlock, lambda _a: self._on_unlocked(), self._on_pin_refused)

    def _on_unlocked(self) -> None:
        if self._chat is None:
            chat = self._chat = Chat(self._session)
            # With a connection of its own, so that nothing else has to wait for it.
            self._waker.do(lambda: chat.greet(self._connect(self._config), self._talking),
                           lambda _a: self._hide_talk_if_none())
        self._after_pin()

    def _on_pin_refused(self, error: Exception) -> None:
        page = self._nav.get_visible_page()
        if not isinstance(page, pages.PinPage):
            return
        code = self._code(error)
        if code == "wrong_pin":
            page.refuse(_("This PIN is not right."))
        elif code == "locked":
            page.lock(error.retry_after or DEFAULT_LOCK)
        elif code == "no_pin":
            self._no_pin()
        else:
            self._on_no_session(error)

    def _pin_again(self, error: Exception, then: Callable[[], None]) -> bool:
        """When the CMS does not take the PIN any more: ask for it and go on from there."""
        code = self._code(error)
        if code not in ("wrong_pin", "locked", "no_pin"):
            return False
        self._after_pin = then
        page = self._show_pin()
        if code == "wrong_pin":
            page.refuse(_("The PIN has changed. Enter the new one."))
        else:
            self._on_pin_refused(error)
        return True

    # -- first page ----------------------------------------------------------

    def _first_page(self) -> None:
        self._go_home()
        plugged = [volume for volume in self._sticks if volume.path == self._device] or self._sticks
        if len(plugged) == 1:
            self._read_stick(plugged[0])

    def _go_home(self) -> None:
        self._release_stick()
        self._waiting_for_stick = None
        self._after_pin = self._first_page
        self._home = pages.HomePage(self.room, on_stick=self._read_stick, on_phone=self._show_phone,
                                    on_check=self._show_checks, on_remove=self._remove)
        if self._chat and self._chat.available:
            self._home.offer_talk(_("Tell me what you want"), self._say)
        self._home.show_sticks(self._sticks)
        self._home.show_state(self._session.state)
        self._show(self._home, alone=True)

    def _refresh_home(self) -> None:
        """What was added can change from a phone meanwhile."""
        self._cms.do(self._session.open, lambda state: self._home and self._home.show_state(state),
                     lambda error: self._pin_again(error, self._go_home))

    def _look_for_sticks(self) -> None:
        self._disk.do(self._mounts.disks.volumes, self._on_sticks)

    def _on_sticks(self, volumes: list[Volume]) -> None:
        known, now = {v.path for v in self._sticks}, {v.path for v in volumes}
        new = [v for v in volumes if v.path not in known]
        self._sticks = tuple(volumes)
        if self._home:
            self._home.show_sticks(self._sticks)
        if self._open_stick and self._open_stick.path not in now and not self._busy:
            was_needed = self._is_on(pages.FilesPage) or self._is_on(pages.ChoicesPage) or self._is_on(pages.WaitPage)
            self._release_stick()
            if was_needed:
                self._stick_gone()
        if new and self._session and self._session.unlocked and not self._busy:
            if self._waiting_for_stick:
                self._waiting_for_stick(new[0])
            elif self._is_on(pages.HomePage):
                self._read_stick(new[0])

    # -- stick and files -----------------------------------------------------

    def _read_stick(self, volume: Volume) -> None:
        self._release_stick()
        self._waiting_for_stick = None
        self._offered, self._sent = (), {}
        self._open_stick, self._leave_stick = volume, threading.Event()
        leave, state, wait = self._leave_stick, self._session.state, pages.WaitPage(_("Reading the USB stick…"), self.room)
        self._show(wait)

        def read() -> Found:
            return stick.scan(self._mounts.open(volume), state.extensions, state.max_bytes, self.screen,
                              stopped=leave.is_set)
        self._disk.do(read, lambda found: None if leave.is_set() else self._on_found(found),
                      lambda error: None if leave.is_set() else self._on_stick_error(error))

    def _on_stick_error(self, error: Exception) -> None:
        self._release_stick()
        title, text = texts.about_stick(error.code if isinstance(error, StickError) else "failed")
        self._message(title, text, "dialog-warning-symbolic",
                      [(_("Use a phone"), self._show_phone), (_("Back"), self._go_home)], instead=True)

    def _on_found(self, found: Found) -> None:
        state = self._session.state
        if not found.files:
            self._release_stick()
            self._message(_("Nothing to show on this stick"), _("There are no pictures, videos or PDFs on it."),
                          "folder-symbolic", [(_("Use a phone"), self._show_phone), (_("Back"), self._go_home)],
                          instead=True)
            return
        self._offered = tuple(found.files)
        page = pages.FilesPage(self.room, found, state.max_bytes, self.screen, self._on_files)
        if self._chat and self._chat.available:
            page.offer_talk(_("Or tell me: only these, until Sunday"), lambda text: self._send_and_say(page.chosen(), text))
        self._show(page, instead=True)
        leave = self._leave_stick
        for file in found.files:
            if file.info.kind == "image" and (not file.problem or file.problem.can_choose):
                self._disk.do(lambda file=file: None if leave.is_set() else thumbnails.make(file, pages.THUMBNAIL),
                              lambda made, file=file: page.show_thumbnail(file, made))

    def _on_popped(self, _view: Adw.NavigationView, page: Adw.NavigationPage) -> None:
        if isinstance(page, pages.FilesPage | pages.WaitPage):
            self._release_stick()
        elif isinstance(page, pages.PhonePage):
            self._refresh_home()

    def _release_stick(self, done: Callable[[], None] = lambda: None) -> None:
        self._leave_stick.set()
        volume, self._open_stick = self._open_stick, None
        if volume:
            self._disk.do(lambda: self._mounts.close(volume), lambda _a: done())

    def _stick_gone(self, then: Callable[[Volume], None] | None = None) -> None:
        title, text = texts.about_error("stick_gone", "")
        self._waiting_for_stick = then or self._read_stick
        self._message(title, f"{text} {texts.unchanged()}", "drive-harddisk-usb-symbolic",
                      [(_("Back"), self._go_home)], alone=True)

    def _on_files(self, files: list[StickFile]) -> None:
        self._show(pages.ChoicesPage(self.room, files, self._session.state,
                                     lambda *choice: self._send(files, choice)))

    # -- sending -------------------------------------------------------------

    def _send(self, files: list[StickFile], choice: tuple[str, int, datetime | None]) -> None:
        self._start_sending(files, lambda sending: sending.run(*choice), self._on_sent)

    def _send_and_say(self, files: list[StickFile], text: str) -> None:
        def sent() -> None:
            self._go_home()
            self._say(text, sending=self._sending)
        self._start_sending(files, Sending.send_files, lambda _media: sent())

    def _start_sending(self, files: list[StickFile], work: Callable, done: Callable) -> None:
        if not (self._sent and self._sending and self._sending.files == tuple(files)):
            self._sending = Sending(self._session, files, self._offered, sent=self._sent)
        self._work, self._on_worked = work, done
        self._run_sending()

    def _run_sending(self) -> None:
        sending, work, done = self._sending, self._work, self._on_worked
        sending.cancel = Cancel()
        page = pages.ProgressPage(self.room, sending.cancel.set)
        if self._is_on(pages.ChoicesPage) or self._is_on(pages.FilesPage):
            self._show(page)
        else:
            self._show(page, alone=True)
        self._busy, self._last_step = True, Step(1, len(sending.files), 0.0)
        told = self._last_step

        def progress(step: Step) -> None:
            nonlocal told
            if (step.number, step.files_sent, step.waiting) != (told.number, told.files_sent, told.waiting) \
                    or step.fraction - told.fraction >= 0.005:
                told = step
                self._cms.tell(self._on_step, page, step)
        sending.progress = progress

        def worked(made: object) -> None:
            self._busy = False
            self._touched()
            done(made)
        self._cms.do(lambda: work(sending), worked, self._on_not_sent)

    def _on_step(self, page: pages.ProgressPage, step: Step) -> None:
        page.show_step(step)
        if step.files_sent and not self._last_step.files_sent:
            if self._open_stick:
                self._release_stick(page.stick_is_free)
            else:
                page.stick_is_free()
        self._last_step = step

    def _on_sent(self, result: Result) -> None:
        self._go_home()
        now = datetime.now().astimezone()
        text = "\n".join((_("The screen shows it in a moment."), f"{texts.until(result.programme.until, now)}.",
                          _("You can remove the USB stick.")))
        page = self._message(_("Done"), text, "object-select-symbolic",
                             [(_("Close"), self.close), (_("Undo"), lambda: self._undo(result))],
                             more=pages.refused_list(result, self._session.state.max_bytes))
        page.set_title(_("Add content"))

    def _on_not_sent(self, error: Exception) -> None:
        self._busy = False
        self._touched()
        code = self._code(error)
        if code == "cancelled":
            self._nav.pop() if self._nav.get_previous_page(self._nav.get_visible_page()) else self._go_home()
            return
        if self._pin_again(error, self._run_sending):
            return
        if code == "stick_gone":
            self._release_stick()
            self._stick_gone(self._go_on_with)
            return
        title, text = texts.about_error(code, self._address)
        if not self._last_step.files_sent or code == "too_many":
            text = f"{text} {texts.unchanged()}"
        again = [(_("Try again"), self._run_sending)] if texts.tries_again(code) else []
        more = pages.refused_list(Result(None, None, tuple(self._sending.refused)), self._session.state.max_bytes)
        self._message(title, text, "dialog-warning-symbolic", [*again, (_("Back"), self._go_home)], alone=True,
                      more=more if code == "nothing_left" else None)

    def _go_on_with(self, volume: Volume) -> None:
        """The stick is back: go on where it stopped, if it is the same one."""
        self._waiting_for_stick = None
        files = self._sending.files

        def is_same() -> bool:
            root = self._mounts.open(volume)
            if root != files[0].root:
                return False
            files[-1].open().close()
            return True

        def answer(same: bool) -> None:
            self._open_stick = volume
            self._run_sending() if same else self._other_stick(volume)
        self._disk.do(is_same, answer, lambda _error: self._other_stick(volume))

    def _other_stick(self, volume: Volume) -> None:
        self._open_stick = volume  # so that it is closed first
        self._go_home()
        self._read_stick(volume)

    # -- saying it instead of choosing ---------------------------------------

    def _say(self, text: str, said: str = "", sending: Sending | None = None) -> None:
        """The words go to the CMS; ``said`` is what the person sees, like the name of a button."""
        self._talk(said or text, lambda: self._chat.say(text, sending, self._talking),
                   lambda: self._say(text, said, sending), sending)

    def _undo_said(self) -> None:
        self._talk(_("Undo"), lambda: self._chat.undo(_("Undo")), self._undo_said)

    def _talk(self, said: str, call: Callable[[], Reply | None], again: Callable[[], None],
              sending: Sending | None = None) -> None:
        page = self._nav.get_visible_page()
        if not isinstance(page, pages.ChatPage):
            page = pages.ChatPage(self.room, on_say=self._say, on_undo=self._undo_said, on_close=self.close)
            self._show(page)
        page.wait(said, _("You can remove the USB stick.") if sending else "")
        self._cms.do(call, lambda reply: self._on_reply(page, reply, sending),
                     lambda error: self._on_no_reply(page, error, again, sending))

    def _on_reply(self, page: pages.ChatPage, reply: Reply | None, sending: Sending | None) -> None:
        self._touched()
        state = self._session.state
        self._home.show_state(state)
        more = pages.refused_list(Result(None, None, tuple(sending.refused)), state.max_bytes) if sending else None
        if reply is None:
            page.answer(_("The screen shows again what it had before."), state.programme)
            return
        choices = [(option.label, lambda option=option: self._say(option.message, option.label))
                   for option in reply.suggestions]
        page.answer(reply.text, state.programme, choices, undo=reply.undo, more=more)

    def _on_no_reply(self, page: pages.ChatPage, error: Exception, again: Callable[[], None],
                     sending: Sending | None) -> None:
        self._touched()

        def once_more() -> None:
            self._go_home()
            again()
        if self._pin_again(error, once_more):
            return
        self._hide_talk_if_none()
        code = self._code(error)
        if not self._chat.available:
            code = "assistant_unavailable"
        title, text = texts.about_error(code, self._address)
        if self._chat.available:
            choices = [(_("Try again"), again)] if texts.tries_again(code) else []
            page.answer(f"{title}. {text}", self._session.state.programme, choices)
        elif self._nav.get_visible_page() is page:
            def go_on() -> None:
                self._go_home()
                if sending:
                    self._on_files(list(sending.files))  # they are in the CMS already
            self._message(title, text, "dialog-information-symbolic", [(_("Go on"), go_on)], instead=True)

    def _hide_talk_if_none(self) -> None:
        if self._chat and not self._chat.available:
            stack = self._nav.get_navigation_stack()
            for number in range(stack.get_n_items()):
                stack.get_item(number).no_talk()

    # -- undo and remove -----------------------------------------------------

    def _undo(self, result: Result) -> None:
        self._show(pages.WaitPage(_("Undoing…"), self.room), alone=True)
        self._cms.do(lambda: self._session.undo(result), lambda _a: self._on_undone(),
                     lambda error: self._on_not_changed(error, lambda: self._undo(result)))

    def _on_undone(self) -> None:
        self._go_home()
        self._message(_("Undone"), _("The screen shows again what it had before."), "edit-undo-symbolic",
                      [(_("Close"), self.close)])

    def _remove(self) -> None:
        before = self._session.state.programme
        self._show(pages.WaitPage(_("Removing…"), self.room), alone=True)

        def removed() -> None:
            self._go_home()
            self._message(_("Removed"), _("What was added at this screen is not shown any more."),
                          "user-trash-symbolic",
                          [(_("Close"), self.close), (_("Undo"), lambda: self._undo(Result(None, before, ())))])
        self._cms.do(self._session.remove, lambda _a: removed(),
                     lambda error: self._on_not_changed(error, self._remove))

    def _on_not_changed(self, error: Exception, again: Callable[[], None]) -> None:
        if self._pin_again(error, again):
            return
        code = self._code(error)
        title, text = texts.about_error(code, self._address)
        first = [(_("Try again"), again)] if texts.tries_again(code) else []
        self._message(title, text, "dialog-warning-symbolic", [*first, (_("Back"), self._go_home)], alone=True)

    # -- phone and checks ----------------------------------------------------

    def _show_phone(self) -> None:
        self._show(pages.WaitPage(_("Preparing the code…"), self.room), instead=not self._is_on(pages.HomePage))

        def ask():
            link = self._session.link()
            return qr.matrix(link.url), link.expires_at

        def answer(made) -> None:
            if not self._is_on(pages.WaitPage):
                return  # it was closed meanwhile
            if made[0]:
                self._show(pages.PhonePage(self.room, *made), instead=True)
            else:
                self._message(_("The code cannot be made"), _("Use a USB stick to add content."),
                              "dialog-warning-symbolic", [(_("Back"), self._go_home)], instead=True)
        self._cms.do(ask, answer, lambda error: self._on_not_changed(error, self._show_phone_from_home))

    def _show_phone_from_home(self) -> None:
        self._go_home()
        self._show_phone()

    def _show_checks(self) -> None:
        page = pages.CheckPage(self.room, lambda: run(), self._open_panel)
        self._show(page)

        def run() -> None:
            page.start()
            seen = self._session.state if self._session and self._session.unlocked else None

            def work() -> None:
                for line in self._checks(self.screen, seen):
                    self._checker.tell(show, line)

            def show(line: Line) -> None:
                page.show_line(line)
            self._checker.do(work, lambda _a: page.finish(), lambda _e: page.finish())
        self._run_checks = run
        run()

    def _on_active(self, *_a) -> None:
        """Back from the settings: look whether that solved it."""
        if self.is_active() and self._panel_open:
            self._panel_open = False
            if self._is_on(pages.CheckPage):
                self._run_checks()

    def _open_panel(self, panel: str) -> None:
        command = ["gnome-control-center", "display"] if panel == "displays" else [_RECONFIGURE, f"--panel={panel}"]
        # With this the compositor knows that it was asked for here, and gives it the keyboard.
        token = self.get_display().get_app_launch_context().get_startup_notify_id(None, [])
        try:
            subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             env={**os.environ, "XDG_ACTIVATION_TOKEN": token or ""})
            self._panel_open = True
        except OSError:
            self._message(_("The settings cannot be opened"), _("The program for them is not installed."),
                          "dialog-warning-symbolic", [(_("Back"), self._nav.pop)])
