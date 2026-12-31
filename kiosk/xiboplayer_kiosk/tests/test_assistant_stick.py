"""Tests for listing the files of a USB stick that nobody trusts."""

import os

import pytest

from xiboplayer_kiosk.assistant import stick
from xiboplayer_kiosk.assistant.filetypes import Problem
from xiboplayer_kiosk.tests import media_samples as samples

ALL = ("jpg", "png", "webp", "gif", "mp4", "webm", "pdf")


@pytest.fixture
def root(tmp_path):
    (tmp_path / "stick").mkdir()
    return tmp_path / "stick"


def put(root, name, data=None):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(samples.png(4, 3) if data is None else data)


def scan(root, **options):
    return stick.scan(root, ALL, 1_000_000, (1920, 1080), **options)


def names(found):
    return [file.name for file in found.files]


def test_files_in_the_order_a_person_expects(root):
    for name in ("photo10.png", "photo2.png", "Photo1.png", "b/photo3.png", "a/photo4.png"):
        put(root, name)
    assert names(scan(root)) == ["Photo1.png", "photo2.png", "photo10.png", "photo4.png", "photo3.png"]


def test_the_content_counts_and_not_the_name(root):
    put(root, "photo", samples.png(4, 3))
    put(root, "photo.png", b"MZ a program")
    put(root, "film.mp4", samples.mp4(40, 30))
    put(root, "notes.txt", b"text")
    found = scan(root)
    assert {f.name: (f.info.kind, f.problem) for f in found.files} == {
        "film.mp4": ("video", None), "photo": ("image", None), "photo.png": ("", Problem.TYPE)}
    assert found.others == 1 and not found.cut


def test_reasons(root):
    put(root, "big.png", samples.png(4, 3) + bytes(1_000_001))
    put(root, "heavy.mp4", samples.mp4(3840, 2160))
    put(root, "empty.jpg", b"")
    assert {f.name: f.problem for f in scan(root).files} == {
        "big.png": Problem.SIZE, "heavy.mp4": Problem.HEAVY, "empty.jpg": Problem.EMPTY}


def test_links_are_not_followed(root, tmp_path):
    put(tmp_path, "secret/private.png")
    (root / "link.png").symlink_to(tmp_path / "secret" / "private.png")
    (root / "folder").symlink_to(tmp_path / "secret")
    (root / "loop").symlink_to(".")
    put(root, "own.png")
    assert names(scan(root)) == ["own.png"]


def test_a_file_changed_into_a_link_after_the_list_is_not_opened(root, tmp_path):
    put(tmp_path, "secret/private.png")
    put(root, "a/own.png")
    file = scan(root).files[0]
    with file.open() as opened:
        assert opened.read() == samples.png(4, 3)
    (root / "a" / "own.png").unlink()
    (root / "a" / "own.png").symlink_to(tmp_path / "secret" / "private.png")
    with pytest.raises(OSError):
        file.open()
    (root / "a" / "own.png").unlink()
    (root / "a").rmdir()
    (root / "a").symlink_to(tmp_path / "secret")
    (tmp_path / "secret" / "own.png").write_bytes(b"x")
    with pytest.raises(OSError):
        file.open()


def test_pipes_and_devices_do_not_block(root):
    os.mkfifo(root / "pipe.png")
    put(root, "own.png")
    assert names(scan(root)) == ["own.png"]


def test_hidden_and_system_files_are_left_out(root):
    for name in (".hidden.png", "._photo.png", "System Volume Information/a.png", "$RECYCLE.BIN/b.png",
                 ".Trashes/c.png", "photo.png"):
        put(root, name)
    found = scan(root)
    assert names(found) == ["photo.png"] and found.others == 0


def test_limits(root):
    for index in range(30):
        put(root, f"{index}.png")
    put(root, "1/2/3/4/deep.png")
    put(root, "1/2/3/4/5/too-deep.png")
    everything = scan(root)
    assert "deep.png" in names(everything) and "too-deep.png" not in names(everything) and everything.cut
    few = scan(root, max_files=10)
    assert len(few.files) == 10 and few.cut
    assert scan(root, max_entries=5).cut
    ticks = iter(range(0, 1000, 7))
    slow = scan(root, clock=lambda: next(ticks))
    assert slow.cut and len(slow.files) < 5


def test_it_can_be_stopped(root):
    for index in range(30):
        put(root, f"{index}.png")
    seen = iter(range(100))
    assert len(scan(root, stopped=lambda: next(seen) > 5).files) < 10


@pytest.mark.parametrize("name, shown", [
    ("photo\u202egnp.exe.png", "photogpn.exe.png"[:5] + "\ufffdgnp.exe.png"), ("a\nb.png", "a\ufffdb.png"),
    ("<b>x</b>&.png".replace("/", "-"), "<b>x<-b>&.png"), ("fiança 日本.png", "fiança 日本.png")])
def test_names_are_shown_without_tricks(root, name, shown):
    put(root, name)
    file = scan(root).files[0]
    assert file.name == shown
    file.open().close()


def test_a_name_in_an_old_encoding(root):
    with open(os.fsencode(root) + b"/fian\xe7a.png", "wb") as file:
        file.write(samples.png(4, 3))
    found = scan(root).files[0]
    assert found.name == "fian\ufffda.png"
    found.open().close()


def test_a_stick_that_is_gone(root):
    put(root, "a.png")
    file = scan(root).files[0]
    (root / "a.png").unlink()
    root.rmdir()
    with pytest.raises(OSError):
        file.open()
    with pytest.raises(OSError):
        scan(root)
