"""The window itself, from the PIN to the programme.

These tests open windows, so they only run when XIBO_WINDOW_TESTS is set:
XIBO_WINDOW_TESTS=1 xvfb-run -a python3 -m pytest …/test_assistant_window.py
"""

import os
import threading
import time
from dataclasses import replace
from functools import partial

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
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from xiboplayer_kiosk.assistant import pages  # noqa: E402
from xiboplayer_kiosk.assistant.checks import check  # noqa: E402
from xiboplayer_kiosk.assistant.cms_client import CmsClient  # noqa: E402
from xiboplayer_kiosk.assistant.player_config import PlayerConfig  # noqa: E402
from xiboplayer_kiosk.assistant.udisks import Mounts, Volume  # noqa: E402
from xiboplayer_kiosk.assistant.window import AssistantWindow  # noqa: E402
from xiboplayer_kiosk.tests import media_samples as samples  # noqa: E402
from xiboplayer_kiosk.tests.fake_cms import FakeCms  # noqa: E402


class Disks:
    """One stick that is there until it is pulled out, and what was done with it."""

    def __init__(self, root):
        self.root, self.given_back, self.looked = root, False, 0
        self.plugged = [Volume("/stick", "/dev/sdz1", "HOLIDAYS", "vfat")]

    def volumes(self):
        self.looked += 1
        return list(self.plugged)

    def plug_in(self, volume):
        self.plugged = [*self.plugged, volume]
        self._changed()

    def pull_out(self):
        self.plugged = []
        self._changed()

    def mount(self, volume):
        self._mounted(volume, str(self.root))
        return self.root, True

    def unmount(self, volume):
        self.given_back = True
        self._mounted(volume, "")

    def _mounted(self, volume, where):
        """Listed with the folder where it is, and the system tells of the work itself too."""
        self.plugged = [replace(v, mounted=where) if v.path == volume.path else v for v in self.plugged]
        GLib.idle_add(lambda: self._changed())

    def watch(self, changed):
        self._changed = changed

    def stop(self):
        pass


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


class Person:
    """Who looks at the window and uses it."""

    def __init__(self, window):
        self.window = window

    @property
    def page(self):
        return self.window.get_content().get_visible_page()

    @property
    def focus(self):
        return self.window.get_focus()

    def tabs(self, direction=Gtk.DirectionType.TAB_FORWARD):
        self.window.child_focus(direction)

    def sees_it(self):
        """The window has been drawn again, with all that was to be done before."""
        clock = self.window.get_frame_clock()
        end = clock.get_frame_counter() + 2
        until(lambda: clock.get_frame_counter() >= end or self.window.queue_draw())

    def reads(self, text):
        return any(text in w.get_label() for w in inside(self.page) if isinstance(w, Gtk.Label) and w.get_mapped())

    def button(self, text):
        return next((w for w in inside(self.page) if isinstance(w, Gtk.Button) and w.get_label() == text), None)

    def presses(self, text):
        until(lambda: self.button(text) and self.button(text).get_sensitive())
        self.button(text).emit("clicked")

    def enters(self, pin):
        until(lambda: isinstance(self.page, pages.PinPage))
        entry = next(w for w in inside(self.page) if isinstance(w, Gtk.Editable) and w.get_mapped())
        entry.set_text(pin)
        entry.emit("activate")


@pytest.fixture
def cms():
    with FakeCms() as server:
        yield server


@pytest.fixture
def disks(tmp_path):
    root = tmp_path / "HOLIDAYS"
    root.mkdir()
    for number in range(1, 5):
        (root / f"{number}.png").write_bytes(samples.png(100 + number, 50))
    return Disks(root)


@pytest.fixture(scope="module")
def app():
    app = Adw.Application(application_id="org.xiboplayer.Test", flags=Gio.ApplicationFlags.NON_UNIQUE)
    app.register()
    return app


@pytest.fixture
def person(app, cms, disks):
    config = PlayerConfig("Chromium", "xiboplayer-chromium.service", cms.url, "server-key", "pwa-1", "Hall 2")
    closed = []
    window = AssistantWindow(app, Mounts(disks), load=lambda: config, on_closed=lambda: closed.append(True),
                             connect=lambda c: CmsClient(c, retry_delays=(0, 0)),
                             checks=partial(check, run=lambda _command: "", load=lambda: config))
    window.present()
    yield Person(window)
    if not window.is_closing:
        until(lambda: not window._busy)
        window.close()
    until(lambda: closed)


def ready_to_send(person):
    person.enters("2468")
    person.presses("Next")
    until(lambda: isinstance(person.page, pages.ChoicesPage))


def test_from_the_pin_to_the_screen_and_back(cms, disks, person):
    ready_to_send(person)
    second, shown = threading.Event(), threading.Event()
    cms.failures.update(media=[None, second], onsite=[None, shown])
    person.presses("Show now")
    until(lambda: person.reads("Sending 2 of 4"))
    second.set()
    until(lambda: person.reads("Putting it on the screen"))
    assert not person.button("Cancel").get_sensitive()
    until(lambda: disks.given_back)  # the stick is free when the last file is sent
    assert cms.programme is None
    shown.set()
    until(lambda: person.reads("Done"))
    assert len(cms.programme["items"]) == 4 and cms.programme["mode"] == "replace"
    person.presses("Undo")
    until(lambda: cms.programme is None)


def test_cancel_changes_nothing_and_goes_back(cms, person):
    ready_to_send(person)
    cms.failures["media"] = [None, threading.Event()]
    person.presses("Show now")
    until(lambda: person.reads("Sending 2 of 4"))
    person.presses("Cancel")
    until(lambda: isinstance(person.page, pages.ChoicesPage))
    assert cms.programme is None


def test_closing_while_sending_changes_nothing(cms, disks, person):
    ready_to_send(person)
    cms.failures["media"] = [None, threading.Event()]
    person.presses("Show now")
    until(lambda: person.reads("Sending 2 of 4"))
    person.window.close()
    until(lambda: disks.given_back)
    assert cms.programme is None


def test_try_again_goes_on_after_a_lost_connection(cms, person):
    ready_to_send(person)
    cms.failures["media"] = [None, "drop", "drop", "drop"]
    person.presses("Show now")
    until(lambda: person.button("Try again"))
    assert cms.programme is None and len(cms.media) == 1
    person.presses("Try again")
    until(lambda: person.reads("Done"))
    assert len(cms.programme["items"]) == len(cms.media) == 4, "no file is sent twice"


def test_a_pin_that_changes_meanwhile_is_asked_for_again(cms, person):
    ready_to_send(person)
    cms.pin = "1357"
    person.presses("Show now")
    until(lambda: person.reads("The PIN has changed"))
    assert cms.programme is None
    person.enters("1357")
    until(lambda: person.reads("Done"))
    assert len(cms.programme["items"]) == 4


def test_remove_what_was_added(cms, person):
    ready_to_send(person)
    person.presses("Show now")
    until(lambda: person.reads("Done"))
    person.window._go_home()
    person.presses("Remove")
    until(lambda: cms.programme is None)
    until(lambda: not person.button("Remove"))


def test_no_more_files_than_a_programme_can_have(cms, disks, person):
    for number in range(5, 53):
        (disks.root / f"{number}.png").write_bytes(samples.png(100 + number, 50))
    person.enters("2468")
    until(lambda: person.reads("50 of 52 files are marked. 50 at most can be shown."))
    assert person.button("Next").get_sensitive() and person.button("Mark none")
    marks = [w for w in inside(person.page) if isinstance(w, Gtk.CheckButton)]
    marks[-1].set_active(True)
    assert person.reads("51 of 52") and not person.button("Next").get_sensitive()
    person.presses("Mark none")
    assert person.reads("0 of 52") and not person.button("Next").get_sensitive()
    person.presses("Mark the first 50")
    assert person.reads("50 of 52") and person.button("Next").get_sensitive()


@pytest.fixture
def nearly_full(cms):
    """The CMS has 47 files on the screen before the window asks for them."""
    numbers = range(1, 48)
    cms.media.update({number: {"mediaId": number, "name": f"{number}.png", "type": "image", "duration": 10, "size": 1,
                               "md5": str(number)} for number in numbers})
    cms.programme = {"mode": "add", "until": None, "updatedAt": "",
                     "items": [{"mediaId": number, "duration": 10} for number in numbers]}


@pytest.mark.usefixtures("nearly_full")
def test_adding_is_only_offered_when_there_is_room(person):
    person.enters("2468")
    person.presses("Next")
    until(lambda: isinstance(person.page, pages.ChoicesPage))
    replace, add = (w for w in inside(person.page) if isinstance(w, Gtk.CheckButton))
    assert replace.is_sensitive() and not add.is_sensitive()
    assert person.reads("There is no room: 50 files at most can be shown.")


def test_the_windows_open_on_the_screen_of_xvfb_run():
    """Never on the desktop of who runs the tests."""
    assert Gdk.Display.get_default().__gtype__.name == "GdkX11Display"


def back_at_the_first_page(person, disks):
    """With the stick given back, which the system tells of as well."""
    person.enters("2468")
    until(lambda: isinstance(person.page, pages.FilesPage))
    looked = disks.looked
    person.window.get_content().pop()
    until(lambda: disks.looked > looked)
    until(lambda: isinstance(person.focus, Adw.ActionRow))
    person.sees_it()


def test_the_keyboard_goes_on_from_the_same_place_when_a_stick_leaves(disks, person):
    back_at_the_first_page(person, disks)
    place = person.focus.get_title()
    disks.pull_out()
    until(lambda: person.reads("Plug in a stick"))
    person.sees_it()
    assert isinstance(person.focus, Adw.ActionRow) and person.focus.get_title() == place
    person.tabs()
    assert person.focus.get_title() == "Check this screen"


def test_tab_goes_on_from_the_marked_row_after_going_back(disks, person):
    back_at_the_first_page(person, disks)
    assert person.focus.get_title() == "Use a phone"
    person.tabs()
    assert person.focus.get_title() == "Check this screen"


def test_the_keyboard_stays_on_a_stick_when_another_one_comes(disks, person):
    back_at_the_first_page(person, disks)
    person.tabs(Gtk.DirectionType.TAB_BACKWARD)
    assert person.focus.get_title() == "HOLIDAYS"
    disks.plug_in(Volume("/other", "/dev/sdy1", "", "vfat"))
    until(lambda: isinstance(person.page, pages.FilesPage))
    person.window.get_content().pop()
    until(lambda: person.reads("Use a phone"))
    person.sees_it()
    assert person.focus.get_title() == "HOLIDAYS"
    person.tabs()
    assert person.focus.get_title() == "USB stick"


def test_the_keyboard_comes_back_to_the_stick_that_was_opened(disks, person):
    back_at_the_first_page(person, disks)
    person.tabs(Gtk.DirectionType.TAB_BACKWARD)
    person.focus.activate()
    until(lambda: isinstance(person.page, pages.FilesPage))
    person.sees_it()
    looked = disks.looked
    person.window.get_content().pop()
    until(lambda: disks.looked > looked)
    person.sees_it()
    assert person.focus.get_title() == "HOLIDAYS"
    person.tabs()
    assert person.focus.get_title() == "Use a phone"


def test_a_screen_without_a_pin_says_which_display_needs_one(cms, person):
    cms.pin = None
    person.window.start()
    until(lambda: person.reads("Adding content here is closed"))
    assert person.reads("“Hall 2”")


def test_asking_for_the_window_again_notices_a_new_pin(cms, person):
    cms.pin = None
    person.window.start()
    until(lambda: person.reads("Adding content here is closed"))
    cms.pin = "1357"
    person.window.come_forward()
    person.enters("1357")
    until(lambda: isinstance(person.page, pages.FilesPage))


def test_asking_for_the_window_again_leaves_the_work_alone(person):
    ready_to_send(person)
    page = person.page
    person.window.come_forward()
    person.sees_it()
    assert person.page is page


def test_the_check_after_the_pin_compares_with_the_display_in_the_cms(cms, person):
    cms.display = {"name": "Stand 14", "width": 1, "height": 100_000, "orientation": "portrait"}
    person.enters("2468")
    until(lambda: isinstance(person.page, pages.FilesPage))
    person.window._show_checks()
    until(lambda: person.reads("1 × 100000"))
    assert person.reads("“Stand 14”")


def test_back_from_the_phone_with_a_pin_that_changed_meanwhile(cms, person):
    """Else the next stick would be looked at without knowing what the screen can show."""
    person.enters("2468")
    until(lambda: isinstance(person.page, pages.FilesPage))
    person.window._show_phone()
    until(lambda: isinstance(person.page, pages.PhonePage) and not person.window._busy)
    cms.pin = "1357"
    person.window.get_content().pop()
    until(lambda: person.reads("The PIN has changed. Enter the new one."))
    person.enters("1357")
    until(lambda: person.reads("Use a phone"))
    assert "png" in person.window._session.state.extensions
