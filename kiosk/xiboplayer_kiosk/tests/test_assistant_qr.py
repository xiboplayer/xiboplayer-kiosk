"""Tests for the QR codes."""

import shutil
import subprocess

import pytest

from xiboplayer_kiosk.assistant import qr

needs_qrencode = pytest.mark.skipif(not shutil.which("qrencode"), reason="qrencode is not here")


@needs_qrencode
def test_a_code_is_square_with_its_three_corners():
    rows = qr.matrix("https://cms.example.com/player/api/v2/onsite#" + "a" * 200)
    size = len(rows)
    assert size > 40 and all(len(row) == size for row in rows)
    corner = [[True] * 7, [True] + [False] * 5 + [True]]
    assert [row[:7] for row in rows[:2]] == corner
    assert [row[-7:] for row in rows[:2]] == corner
    assert [row[:7] for row in rows[-2:]] == corner[::-1]


@needs_qrencode
def test_pixels():
    rows = qr.matrix("x")
    size, data = qr.pixels(rows, 300)
    assert size <= 300 and size % (len(rows) + 8) == 0 and len(data) == size * size * 3
    scale = size // (len(rows) + 8)
    assert data[:3 * size * 4 * scale] == b"\xff" * (3 * size * 4 * scale), "the margin is white"
    first = 3 * (size * 4 * scale + 4 * scale)
    assert data[first:first + 3] == b"\0\0\0"


@pytest.mark.skipif(not shutil.which("zbarimg") or not shutil.which("qrencode"), reason="needs zbarimg")
def test_it_can_be_read(tmp_path):
    text = "https://cms.example.com/player/api/v2/onsite#eyJ0.abc-_"
    size, data = qr.pixels(qr.matrix(text), 400)
    (tmp_path / "qr.ppm").write_bytes(f"P6 {size} {size} 255\n".encode() + data)
    read = subprocess.run(["zbarimg", "-q", "--raw", tmp_path / "qr.ppm"], capture_output=True, text=True, check=True)
    assert read.stdout.strip() == text


def test_the_text_is_not_in_the_arguments(monkeypatch):
    seen = {}

    def run(command, **options):
        seen.update(command=command, input=options["input"])
        raise OSError

    monkeypatch.setattr(qr.subprocess, "run", run)
    assert qr.matrix("secret-link") == [] and seen["input"] == b"secret-link"
    assert "secret-link" not in " ".join(seen["command"])
    assert qr.pixels([], 300) == (0, b"")
