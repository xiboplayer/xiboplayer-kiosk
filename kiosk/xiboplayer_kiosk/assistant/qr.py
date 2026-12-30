"""QR codes, made by qrencode and drawn by the window."""

from __future__ import annotations

import subprocess

MARGIN = 4  # white modules around it, that phones need to find it


def matrix(text: str) -> list[list[bool]]:
    """The code as rows of dark and light, without margin; empty if it cannot be made."""
    try:
        # The text goes through a pipe: arguments can be read by other programs.
        done = subprocess.run(["qrencode", "--type=ASCII", "--margin=0", "--level=M", "--output=-"],
                              input=text.encode(), capture_output=True, timeout=10, check=True)
    except (OSError, subprocess.SubprocessError):
        return []
    rows = [[line[i] == "#" for i in range(0, len(line), 2)] for line in done.stdout.decode("ascii").splitlines()]
    return rows if rows and all(len(row) == len(rows) for row in rows) else []


def pixels(rows: list[list[bool]], size: int) -> tuple[int, bytes]:
    """RGB pixels of a square of about ``size``, each module a whole number of them."""
    if not rows:
        return 0, b""
    count = len(rows) + 2 * MARGIN
    scale = max(1, size // count)
    empty = [False] * count
    padded = [empty] * MARGIN + [[False] * MARGIN + row + [False] * MARGIN for row in rows] + [empty] * MARGIN
    data = b"".join(b"".join((b"\0\0\0" if dark else b"\xff\xff\xff") * scale for dark in row) * scale for row in padded)
    return count * scale, data
