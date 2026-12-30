"""Tests for telling the type of a file from its content."""

import io

import pytest

from xiboplayer_kiosk.assistant.filetypes import Problem, inspect, looks_like_media, problem_of
from xiboplayer_kiosk.tests import media_samples as samples

ALL = ("jpg", "jpeg", "png", "webp", "gif", "mp4", "webm", "pdf")


def look(data):
    return inspect(io.BytesIO(data), len(data))


@pytest.mark.parametrize("data, kind, extension", [
    (samples.png(40, 30), "image", "png"),
    (samples.jpeg_header(40, 30), "image", "jpg"),
    (samples.gif(40, 30), "image", "gif"),
    (samples.webp(40, 30), "image", "webp"),
    (samples.webp(40, 30, b"VP8L"), "image", "webp"),
    (samples.webp(40, 30, b"VP8 "), "image", "webp"),
    (samples.mp4(40, 30), "video", "mp4"),
    (samples.mp4(40, 30, media_first=True), "video", "mp4"),
    (samples.webm(40, 30), "video", "webm"),
    (samples.webm(40, 30, unknown=True), "video", "webm"),
])
def test_type_and_size(data, kind, extension):
    found = look(data)
    assert (found.kind, found.extension, found.width, found.height) == (kind, extension, 40, 30)


def test_pdf():
    assert look(samples.PDF).extension == "pdf"


@pytest.mark.parametrize("orientation, size", [(1, (40, 30)), (3, (40, 30)), (6, (30, 40)), (8, (30, 40))])
def test_a_turned_photo_has_its_visible_size(orientation, size):
    found = look(samples.jpeg_header(40, 30, orientation))
    assert (found.width, found.height) == size


def test_a_turned_video_has_its_visible_size():
    found = look(samples.mp4(1920, 1080, rotated=True))
    assert (found.width, found.height) == (1080, 1920)


@pytest.mark.parametrize("data, codec", [
    (samples.mp4(40, 30), "avc1"), (samples.mp4(40, 30, b"hvc1"), "hvc1"),
    (samples.webm(40, 30, b"V_VP8"), "vp8"), (samples.webm(40, 30, b"V_MPEGH/ISO/HEVC"), "hevc")])
def test_codec_of_a_video(data, codec):
    assert look(data).codec == codec


@pytest.mark.parametrize("data, extension", [
    (samples.mp4(40, 30, brand=b"qt  "), "mov"), (samples.box(b"ftyp", b"heic\0\0\0\0"), "heic"),
    (samples.box(b"ftyp", b"avif\0\0\0\0"), "avif"), (samples.webm(40, 30, doctype=b"matroska"), "mkv"),
    (b"RIFF\0\0\0\0AVI LIST", "avi"), (b"II*\0" + b"\0" * 20, "tif"), (b"BM" + b"\0" * 40, "bmp"),
    (b"MZ\x90", ""), (b"\x7fELF", ""), (b"PK\x03\x04", ""), (b"<html><script>", ""), (b"", ""), (b"\xff", "")])
def test_what_is_not_accepted_by_its_content(data, extension):
    found = look(data)
    assert found.extension == extension
    assert problem_of(found, 1000, ALL, 0, (1920, 1080)) is Problem.TYPE


def test_every_cut_and_damaged_file_is_read_without_an_error():
    for data in (samples.png(9, 9), samples.jpeg_header(9, 9, 6), samples.webp(9, 9), samples.mp4(9, 9),
                 samples.webm(9, 9), samples.webm(9, 9, unknown=True)):
        for end in range(len(data) if len(data) < 900 else 900):
            look(data[:end])
            look(data[:end] + b"\xff" * 40)
            look(data[:end] + b"\0" * 40)


def test_a_file_that_leads_in_circles_ends():
    many = samples.box(b"ftyp", b"isom") + samples.box(b"free") * 200_000
    assert look(many).kind == "video"
    nested = b""
    for _ in range(500):
        nested = samples.box(b"moov", nested)
    look(samples.box(b"ftyp", b"isom") + nested)


def test_only_the_needed_parts_of_a_big_file_are_read():
    class Counter(io.BytesIO):
        count = 0

        def read(self, size=-1):
            data = super().read(size)
            Counter.count += len(data)
            return data

    data = samples.box(b"ftyp", b"isom") + samples.box(b"mdat", bytes(30_000_000)) + samples.mp4(40, 30)[20:]
    assert inspect(Counter(data), len(data)).width == 40
    assert Counter.count < 300_000


@pytest.mark.parametrize("data, size, limit, screen, expected", [
    (samples.png(40, 30), 100, 1000, (1920, 1080), None),
    (samples.png(40, 30), 1001, 1000, (1920, 1080), Problem.SIZE),
    (samples.png(40, 30), 0, 1000, (1920, 1080), Problem.EMPTY),
    (samples.jpeg_header(8000, 6000), 100, 0, (1920, 1080), None),
    (samples.jpeg_header(12000, 9000), 100, 0, (1920, 1080), Problem.PIXELS),
    (samples.png(1, 1)[:20], 100, 0, (1920, 1080), Problem.DAMAGED),
    (samples.mp4(1920, 1088), 100, 0, (1920, 1080), None),
    (samples.mp4(1080, 1920), 100, 0, (1920, 1080), None),
    (samples.mp4(3840, 2160), 100, 0, (1920, 1080), Problem.HEAVY),
    (samples.mp4(3840, 2160), 100, 0, (3840, 2160), None),
    (samples.mp4(3840, 2160), 100, 0, (0, 0), None),
    (samples.mp4(1920, 1080, b"hvc1"), 100, 0, (1920, 1080), Problem.CODEC),
    (samples.box(b"ftyp", b"isom"), 100, 0, (1920, 1080), Problem.DAMAGED),
    (samples.PDF, 100, 0, (1920, 1080), None),
])
def test_what_can_be_shown(data, size, limit, screen, expected):
    assert problem_of(look(data), size, ALL, limit, screen) is expected


def test_only_a_heavy_video_can_still_be_chosen():
    assert [p for p in Problem if p.can_choose] == [Problem.HEAVY]


def test_types_the_cms_does_not_take():
    assert problem_of(look(samples.PDF), 100, ("jpg",), 0, (0, 0)) is Problem.TYPE
    assert problem_of(look(samples.jpeg_header(4, 4)), 100, ("jpeg",), 0, (0, 0)) is None


@pytest.mark.parametrize("name, expected", [("a.JPG", True), ("b.mov", True), ("c.heic", True),
                                            ("notes.txt", False), ("setup.exe", False), ("noend", False)])
def test_names_worth_showing_when_they_cannot_be_used(name, expected):
    assert looks_like_media(name) is expected

