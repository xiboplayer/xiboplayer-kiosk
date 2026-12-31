"""The words for errors, files and dates."""

import inspect
import locale
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from xiboplayer_kiosk.assistant import cms_client, flow, texts, udisks
from xiboplayer_kiosk.assistant.cms_client import Media, Programme
from xiboplayer_kiosk.assistant.filetypes import FileInfo, Problem
from xiboplayer_kiosk.assistant.stick import StickFile

ZONE = timezone(timedelta(hours=1))
NOW = datetime(2026, 12, 30, 15, 20, tzinfo=ZONE)
SCREEN = (1920, 1080)


@pytest.fixture(autouse=True)
def english_dates():
    """Whatever the language of the computer; GTK sets it for the whole process."""
    before = locale.setlocale(locale.LC_TIME)
    locale.setlocale(locale.LC_TIME, "C")
    yield
    locale.setlocale(locale.LC_TIME, before)


def file(problem=None, **info):
    return StickFile(Path("/x"), ("a.jpg",), 2_340_000, FileInfo(**info), problem)


@pytest.mark.parametrize("moment, expected", [
    (None, "Until it is removed"),
    (datetime(2026, 12, 30, 23, 59, 59, tzinfo=ZONE), "Until the end of today"),
    (datetime(2026, 12, 31, 23, 59, 59, tzinfo=ZONE), "Until the end of tomorrow"),
    (datetime(2027, 1, 2, 23, 59, 59, tzinfo=ZONE), "Until the end of Saturday 2 January"),
    (datetime(2027, 1, 2, 22, 59, 59, tzinfo=timezone.utc), "Until the end of Saturday 2 January"),
    (datetime(2027, 1, 2, 12, 0, tzinfo=ZONE), "Until Saturday 2 January at 12:00"),
])
def test_until(moment, expected):
    assert texts.until(moment, NOW) == expected


@pytest.mark.parametrize("count, expected", [(0, "0 B"), (999, "999 B"), (2_340_000, "2 MB"), (2_147_000_000, "2.1 GB")])
def test_size(count, expected):
    assert texts.size(count) == expected


@pytest.mark.parametrize("count, expected", [(1, "1 second"), (10, "10 seconds"), (60, "1 minute"), (90, "90 seconds")])
def test_seconds(count, expected):
    assert texts.seconds(count) == expected


def test_a_good_file_says_what_it_is():
    assert texts.about_file(file(kind="image", extension="jpg", width=4000, height=3000), 1, SCREEN) == \
        "Picture · 4000 × 3000 · 2 MB"
    assert texts.about_file(file(kind="pdf", extension="pdf"), 1, SCREEN) == "PDF · 2 MB"


def test_each_problem_of_a_file_has_its_own_text():
    said = [texts.about_file(file(problem, kind="video", extension="mov", width=3840, height=2160), 10**9, SCREEN)
            for problem in Problem]
    assert len(set(said)) == len(Problem)
    assert not any("{" in text for text in said)
    assert "1 GB" in said[list(Problem).index(Problem.SIZE)].replace("1.0", "1")


def codes(module):
    source = inspect.getsource(module)
    return set(re.findall(r'(?:CmsError|StickError)\(\s*"(\w+)"', source))


def test_each_code_that_stops_has_its_own_text():
    general = texts.about_error("server", "cms.example")
    handled = {"server", "bad_answer", "wrong_pin", "no_pin", "locked", "cancelled", "too_large", "bad_type", "unreadable"}
    seen = codes(cms_client) | codes(flow) | cms_client.CODES | {"no_cms", "no_identity", "stopped"}
    assert seen >= {"offline", "tls", "stick_gone", "nothing_left", "library_full", "cannot_undo", "too_many"}
    for code in seen - handled:
        title, text = texts.about_error(code, "cms.example")
        assert (title, text) != general, code
        assert "{" not in title + text


def test_each_problem_of_a_stick_has_a_text():
    general = texts.about_stick("failed")
    for code in codes(udisks) - {"failed"}:
        assert texts.about_stick(code) != general, code


@pytest.mark.parametrize("wait, minutes", [(600, "10 minutes"), (541, "10 minutes"), (60, "1 minute"), (3, "1 minute")])
def test_locked(wait, minutes):
    assert texts.minutes_left(wait) == f"Too many wrong PINs. Try again in {minutes}."


def test_programme():
    items = (Media(1, "a", "image", 10, 0), Media(2, "b", "image", 10, 0))
    assert texts.about_programme(Programme("replace", None, items), NOW) == "2 files · Until it is removed"
