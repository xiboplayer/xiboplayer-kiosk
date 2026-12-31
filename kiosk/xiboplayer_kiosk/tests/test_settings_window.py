"""The settings window: what happens to the player and what the person is told.

These tests open windows, so they only run when XIBO_WINDOW_TESTS is set:
XIBO_WINDOW_TESTS=1 xvfb-run -a python3 -m pytest …/test_settings_window.py
"""

import itertools
import json
import os
import threading
import time

import pytest

if not os.environ.get("XIBO_WINDOW_TESTS"):
    pytest.skip("opens windows: set XIBO_WINDOW_TESTS", allow_module_level=True)

os.environ["GDK_BACKEND"] = "x11"  # the screen of xvfb-run, also where the desktop has Wayland
os.environ.setdefault("GSETTINGS_BACKEND", "memory")
os.environ.setdefault("GSK_RENDERER", "cairo")  # the machines of the CI have no graphics drivers
os.environ.setdefault("GDK_DISABLE", "gl,vulkan")
gi = pytest.importorskip("gi")
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk  # noqa: E402

from xiboplayer_kiosk import app as program  # noqa: E402
from xiboplayer_kiosk.services import notify, player, status  # noqa: E402
from xiboplayer_kiosk.state import KioskState  # noqa: E402
from xiboplayer_kiosk.tests.fake_cms import FakeCms  # noqa: E402

NUMBERS = itertools.count(1)


def until(true, seconds=10):
    end = time.monotonic() + seconds
    while not true():
        assert time.monotonic() < end, "it did not happen"
        GLib.MainContext.default().iteration(False) or time.sleep(0.002)


def inside(widget):
    yield widget
    child = widget.get_first_child()
    while child:
        yield from inside(child)
        child = child.get_next_sibling()


class Kiosk:
    """A computer with the Electron player, and the person who opens its settings."""

    def __init__(self, folder, server):
        self.folder, self.server, self.asked, self.told = folder, server, [], []
        self.path = folder / "electron" / "config.json"
        self.path.parent.mkdir()
        self.choose("Electron")
        self.preseed = {}
        self.app = None

    def choose(self, name):
        result = {"player": name, "service": f"xiboplayer-{name.lower()}.service"}
        (self.folder / "setup-result.json").write_text(json.dumps(result))

    def store(self, **settings):
        self.path.write_text(json.dumps(settings))

    @property
    def stored(self):
        return json.loads(self.path.read_text()) if self.path.exists() else {}

    def prepare(self, mode):
        self.app = program.KioskApp(mode=mode, panel="cms")
        self.app.set_application_id(f"org.xiboplayer.Kiosk.test{next(NUMBERS)}")  # the bus keeps the former ones

    def open(self, mode="reconfigure"):
        self.prepare(mode)
        self.app.register(None)
        self.app.activate()
        self.window = self.app._window
        until(self.window.get_mapped)
        return self

    def _one(self, true):
        return next(w for w in inside(self.window) if true(w))

    def row(self, title):
        return self._one(lambda w: isinstance(w, Adw.EntryRow) and w.get_title().startswith(title))

    def press(self, label):
        self._one(lambda w: isinstance(w, Gtk.Button) and w.get_label() == label).emit("clicked")

    def save(self, url=None, key=None, name=None):
        for title, text in (("CMS Server URL", url), ("CMS Key", key), ("Display Name", name)):
            if text is not None:
                self.row(title).set_text(text)
        self.press("Save")

    def close(self):
        self.window.close()

    def answered(self):
        return not self.app._checks


@pytest.fixture
def server():
    with FakeCms() as fake:
        yield fake


@pytest.fixture
def kiosk(tmp_path, monkeypatch, server):
    it = Kiosk(tmp_path, server)

    def load():
        state = KioskState(config_dir=tmp_path, data_dir=tmp_path / "xibo", preseed_vars=dict(it.preseed))
        state.refresh_all()
        return state

    class Told:
        def __init__(self, *, subtitle, body):
            it.told.append(body)

        def present(self, parent):
            pass

    monkeypatch.setattr(program.KioskState, "load", load)
    monkeypatch.setattr(program, "ErrorDialog", Told)
    monkeypatch.setattr(status, "_run", lambda _command: "")
    monkeypatch.setattr(notify, "send", lambda *_a, **_k: None)
    monkeypatch.setattr(player, "restart", lambda service: it.asked.append(("restart", service)) or True)
    monkeypatch.setattr(player, "start", lambda service: it.asked.append(("start", service)) or True)
    yield it
    if it.app is not None:
        until(it.answered)  # or its question would end in the next test, without a server
        for window in it.app.get_windows():
            window.destroy()
        it.app.quit()


def known(kiosk):
    kiosk.store(cmsUrl=kiosk.server.url + "/", cmsKey=kiosk.server.server_key, displayName="Stand 14")
    return kiosk


@pytest.mark.parametrize("leave", ["Start player", "the cross"])
def test_new_settings_restart_the_player_when_the_window_closes(kiosk, leave):
    known(kiosk).open().save(name="Stand 15")
    assert kiosk.asked == []  # the player would come in front of the window
    kiosk.close() if leave == "the cross" else kiosk.press(leave)
    assert kiosk.asked == [("restart", "xiboplayer-electron.service")]


def test_start_player_without_new_settings_only_starts_it(kiosk):
    known(kiosk).open().press("Start player")
    assert kiosk.asked == [("start", "xiboplayer-electron.service")]


def test_closing_without_new_settings_leaves_the_player_alone(kiosk):
    known(kiosk).open().close()
    assert kiosk.asked == []


def test_at_the_first_start_the_session_starts_the_player(kiosk):
    kiosk.open("first-boot").save(kiosk.server.url, kiosk.server.server_key, "Stand 14")
    kiosk.press("Start player")
    assert kiosk.stored["cmsKey"] == kiosk.server.server_key
    assert kiosk.asked == []


def test_another_player_waits_for_the_restart_of_the_computer(kiosk):
    known(kiosk).open()
    kiosk.choose("Chromium")
    kiosk.app.state.refresh_player()
    kiosk.save(kiosk.server.url, kiosk.server.server_key)
    kiosk.press("Start player")
    assert kiosk.asked == []  # two players would share the screen


def test_the_stored_name_is_shown_and_the_key_is_not(kiosk):
    known(kiosk).preseed = {"xibo.cms_key": "of-the-installation", "xibo.display_name": "Old name"}
    kiosk.open()
    assert kiosk.row("Display Name").get_text() == "Stand 14"
    assert kiosk.row("CMS Key").get_text() == ""
    assert "leave empty" in kiosk.row("CMS Key").get_title()


def test_a_new_computer_shows_what_the_installation_was_given(kiosk):
    kiosk.preseed = {"xibo.cms_url": "https://cms.test/", "xibo.cms_key": "K", "xibo.display_name": "PC 1"}
    kiosk.open("first-boot")
    assert [kiosk.row(t).get_text() for t in ("CMS Server URL", "CMS Key", "Display Name")] == [
        "https://cms.test/", "K", "PC 1"]
    assert kiosk.row("CMS Key").get_title() == "CMS Key"


def test_an_empty_key_keeps_the_stored_one(kiosk):
    known(kiosk).open().save(name="Stand 15")
    assert kiosk.stored == {"cmsUrl": kiosk.server.url + "/", "cmsKey": kiosk.server.server_key,
                            "displayName": "Stand 15"}
    assert kiosk.told == []


def test_after_the_first_save_the_key_can_stay_empty(kiosk):
    kiosk.open("first-boot").save(kiosk.server.url, kiosk.server.server_key, "Stand 14")
    kiosk.save(key="", name="Stand 15")
    assert kiosk.stored["cmsKey"] == kiosk.server.server_key
    assert kiosk.stored["displayName"] == "Stand 15"


def test_incomplete_settings_change_nothing(kiosk):
    before = known(kiosk).stored
    kiosk.open().save(url="https://other.test/")
    assert len(kiosk.told) == 1
    assert kiosk.stored == before
    kiosk.press("Start player")
    assert kiosk.asked == [("start", "xiboplayer-electron.service")]


@pytest.mark.parametrize("mode", ["first-boot", "reconfigure"])
def test_a_wrong_key_is_told_at_once(kiosk, mode):
    kiosk.open(mode).save(kiosk.server.url, "wrong", "Stand 14")
    until(lambda: kiosk.told)
    assert "does not accept this key" in kiosk.told[0]


def test_the_right_key_says_nothing(kiosk):
    kiosk.open().save(kiosk.server.url, kiosk.server.server_key, "Stand 14")
    until(kiosk.answered)
    assert ("POST", "/auth") in kiosk.server.calls
    assert kiosk.told == []


def test_a_player_that_does_not_start_again_is_told(kiosk, monkeypatch):
    messages = []
    monkeypatch.setattr(notify, "send", lambda text, *_a, **_k: messages.append(text))
    monkeypatch.setattr(player, "restart", lambda service: False)
    known(kiosk).open().save(name="Stand 15")
    kiosk.press("Start player")
    assert "restart the computer" in messages[-1].lower()


def run_and_leave_at_once(kiosk, mode, key):
    """The whole program: save, press Start player before the CMS answered, wait for its end."""
    kiosk.prepare(mode)

    def person(app):
        kiosk.window = app._window
        kiosk.save(kiosk.server.url, key, "Stand 14")
        kiosk.press("Start player")

    kiosk.app.connect_after("activate", person)
    started = time.monotonic()
    kiosk.app.run([])
    return time.monotonic() - started


@pytest.mark.parametrize("mode", ["first-boot", "reconfigure"])
def test_a_wrong_key_is_also_told_after_the_window_closed(kiosk, monkeypatch, mode):
    messages = []
    monkeypatch.setattr(notify, "send", lambda text, *_a, **_k: messages.append(text))
    kiosk.server.delay = 0.3
    run_and_leave_at_once(kiosk, mode, "wrong")
    assert "does not accept this key" in messages[-1]
    assert kiosk.told == []


def test_the_program_ends_when_the_key_is_right(kiosk):
    assert run_and_leave_at_once(kiosk, "first-boot", kiosk.server.server_key) < 5


def test_a_silent_cms_does_not_hold_the_first_start_for_long(kiosk, monkeypatch):
    answer = threading.Event()
    monkeypatch.setattr(program, "_ANSWER_WITHIN", 1)
    kiosk.server.failures["auth"] = [answer]
    threading.Timer(6, answer.set).start()
    assert run_and_leave_at_once(kiosk, "first-boot", kiosk.server.server_key) < 4
    answer.set()
