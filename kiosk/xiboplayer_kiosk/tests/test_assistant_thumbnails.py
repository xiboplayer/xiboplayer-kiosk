"""Tests for the thumbnails, made in a process of their own with limits."""

import subprocess
import time
import zlib

import pytest

gi = pytest.importorskip("gi")
gi.require_version("GdkPixbuf", "2.0")

from xiboplayer_kiosk.assistant import stick, thumbnails  # noqa: E402
from xiboplayer_kiosk.tests import media_samples as samples  # noqa: E402

ALL = ("jpg", "png", "webp", "gif", "mp4", "webm", "pdf")


def file_with(tmp_path, data, name="a.png"):
    (tmp_path / name).write_bytes(data)
    return stick.scan(tmp_path, ALL, 0, (1920, 1080)).files[0]


def test_a_picture_becomes_small_and_keeps_its_shape(tmp_path):
    small = thumbnails.make(file_with(tmp_path, samples.png(800, 400)), 160)
    assert (small.width, small.height) == (160, 80)
    assert len(small.rgba) == 160 * 80 * 4
    assert small.rgba[3::4] == b"\xff" * (160 * 80)


def test_a_small_picture_is_not_made_bigger(tmp_path):
    small = thumbnails.make(file_with(tmp_path, samples.png(20, 10)), 160)
    assert (small.width, small.height) == (20, 10)


def test_a_photo_taken_upright_is_shown_upright(tmp_path):
    from gi.repository import GdkPixbuf

    path = str(tmp_path / "plain.jpg")
    GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, 40, 30).savev(path, "jpeg", [], [])
    with open(path, "rb") as file:
        photo = file.read()
    exif = samples.jpeg_header(40, 30, 6)
    exif = exif[2:exif.index(b"\xff\xc2")]
    (tmp_path / "stick").mkdir()
    small = thumbnails.make(file_with(tmp_path / "stick", photo[:2] + exif + photo[2:], "a.jpg"), 160)
    assert (small.width, small.height) == (30, 40)


def test_no_thumbnail_for_what_is_not_a_picture(tmp_path):
    assert thumbnails.make(file_with(tmp_path, samples.mp4(40, 30), "a.mp4"), 160) is None


@pytest.mark.parametrize("data", [samples.jpeg_header(40, 30), b"\x89PNG\r\n\x1a\nnothing"])
def test_a_damaged_picture_has_no_thumbnail(tmp_path, data):
    assert thumbnails.make(file_with(tmp_path, data), 160) is None


def test_a_picture_cut_short_does_no_harm(tmp_path):
    """Older versions of the library give the part that is there."""
    small = thumbnails.make(file_with(tmp_path, samples.png(40, 30)[:60]), 160)
    assert small is None or (small.width, small.height) == (40, 30)


def test_a_picture_too_big_for_the_memory_is_not_opened(tmp_path, monkeypatch):
    file = file_with(tmp_path, samples.jpeg_header(30000, 30000), "a.jpg")
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: pytest.fail("it was opened"))
    assert thumbnails.make(file, 160) is None


def test_the_memory_of_the_process_has_a_limit(tmp_path, monkeypatch):
    """A small file that unpacks to more than the limit fails alone."""
    monkeypatch.setattr(thumbnails, "MAX_PIXELS", 10**9)
    file = file_with(tmp_path, samples.png(18000, 18000))
    assert file.size < 5_000_000
    assert thumbnails.make(file, 160) is None


def test_the_time_of_the_process_has_a_limit(tmp_path, monkeypatch):
    slow = tmp_path / "slow.py"
    slow.write_text("import time; time.sleep(60)")
    monkeypatch.setattr(thumbnails, "_PROGRAM", str(slow))
    monkeypatch.setattr(thumbnails, "MAX_SECONDS", 0.5)
    started = time.monotonic()
    assert thumbnails.make(file_with(tmp_path, samples.png(4, 3)), 160) is None
    assert time.monotonic() - started < 5


@pytest.mark.parametrize("output", ["b''", "b'\\0' * 7", "(9999).to_bytes(4, 'big') * 2", "bytes(10**8)",
                                    "(2).to_bytes(4, 'big') * 2 + b'x'"])
def test_a_strange_answer_of_the_process_is_not_used(tmp_path, monkeypatch, output):
    program = tmp_path / "strange.py"
    program.write_text(f"import sys; sys.stdout.buffer.write({output})")
    monkeypatch.setattr(thumbnails, "_PROGRAM", str(program))
    assert thumbnails.make(file_with(tmp_path, samples.png(4, 3)), 160) is None


def test_checksums_of_the_samples_are_right():
    data = samples.png(2, 2)
    assert int.from_bytes(data[-4:], "big") == zlib.crc32(b"IEND")
