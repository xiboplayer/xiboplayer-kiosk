"""Makes one small picture; run as a program of its own by thumbnails.py.

The picture comes on the standard input, already opened. The answer is width
and height, four bytes each, and the pixels as RGBA. The limits of memory and
time are set before anything of the picture is read.
"""

import resource
import signal
import struct
import sys

# Room for the libraries and the memory shared with the decoder, which takes
# addresses but little memory.
LIBRARIES = 1280 * 1024 * 1024


def main() -> int:
    size, memory, seconds = (int(value) for value in sys.argv[1:4])
    resource.setrlimit(resource.RLIMIT_DATA, (memory, memory))
    resource.setrlimit(resource.RLIMIT_AS, (memory + LIBRARIES, memory + LIBRARIES))
    resource.setrlimit(resource.RLIMIT_CPU, (seconds, seconds))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    signal.alarm(seconds * 2)
    try:  # if the memory ends, it is this program that has to go and not the player
        with open("/proc/self/oom_score_adj", "w") as score:
            score.write("1000")
    except OSError:
        pass

    import gi

    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf, Gio, GLib

    try:
        gi.require_version("GioUnix", "2.0")
        from gi.repository import GioUnix

        stream = GioUnix.InputStream.new(0, False)
    except (ImportError, ValueError):
        stream = Gio.UnixInputStream.new(0, False)
    try:
        picture = GdkPixbuf.Pixbuf.new_from_stream(stream, None)
        scale = min(1, size / max(picture.get_width(), picture.get_height()))
        width, height = (max(1, round(side * scale)) for side in (picture.get_width(), picture.get_height()))
        small = picture.scale_simple(width, height, GdkPixbuf.InterpType.BILINEAR)
        picture.copy_options(small)
        picture = small.apply_embedded_orientation() or small
        if not picture.get_has_alpha():
            picture = picture.add_alpha(False, 0, 0, 0)
    except (GLib.Error, AttributeError):
        return 1
    width, height, stride = picture.get_width(), picture.get_height(), picture.get_rowstride()
    pixels = picture.read_pixel_bytes().get_data()
    rows = (pixels[y * stride:y * stride + width * 4] for y in range(height))
    sys.stdout.buffer.write(struct.pack(">II", width, height) + b"".join(rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
