"""Small files of each type for the tests, built by hand."""

import struct
import zlib


def png(width, height):
    head = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    packer = zlib.compressobj(1)
    rows = b"".join(packer.compress(b"\0" + bytes([y % 256]) * width) for y in range(height)) + packer.flush()

    def chunk(name, data):
        return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))

    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + chunk(b"IDAT", rows) + chunk(b"IEND", b"")


def jpeg_header(width, height, orientation=None):
    """The start of a photo: enough to know its size, not a picture."""
    exif = b""
    if orientation:
        tiff = b"MM\0*\0\0\0\x08\0\x01" + struct.pack(">HHIHH", 0x112, 3, 1, orientation, 0) + b"\0\0\0\0"
        payload = b"Exif\0\0" + tiff
        exif = b"\xff\xe1" + struct.pack(">H", len(payload) + 2) + payload
    return (b"\xff\xd8" + exif + b"\xff\xc2" + struct.pack(">HBHHB", 11, 8, height, width, 1)
            + b"\x01\x11\x00" + b"\xff\xd9")


def gif(width, height):
    return b"GIF89a" + struct.pack("<HH", width, height) + b"\0\0\0;"


def webp(width, height, kind=b"VP8X"):
    if kind == b"VP8X":
        data = b"\0\0\0\0" + (width - 1).to_bytes(3, "little") + (height - 1).to_bytes(3, "little")
    elif kind == b"VP8L":
        data = b"\x2f" + ((width - 1) | (height - 1) << 14).to_bytes(4, "little") + b"\0" * 20
    else:
        data = b"\0\0\0\x9d\x01\x2a" + struct.pack("<HH", width, height)
    body = b"WEBP" + kind + struct.pack("<I", len(data)) + data + b"\0" * (len(data) % 2)
    return b"RIFF" + struct.pack("<I", len(body)) + body


def box(name, *parts):
    data = b"".join(parts)
    return struct.pack(">I", len(data) + 8) + name + data


def mp4(width, height, codec=b"avc1", brand=b"isom", media_first=False, rotated=False):
    entry = box(codec, b"\0" * 6 + b"\0\x01" + b"\0" * 16 + struct.pack(">HH", width, height) + b"\0" * 50)
    video = box(b"mdia", box(b"hdlr", b"\0" * 8 + b"vide" + b"\0" * 12),
                box(b"minf", box(b"stbl", box(b"stsd", b"\0" * 4 + b"\0\0\0\x01", entry))))
    one = 0x10000
    matrix = (0, one, 0, -one, 0, 0, 0, 0, 0x40000000) if rotated else (one, 0, 0, 0, one, 0, 0, 0, 0x40000000)
    head = box(b"tkhd", b"\0" * 40 + struct.pack(">9i", *matrix) + struct.pack(">II", width << 16, height << 16))
    sound = box(b"trak", box(b"mdia", box(b"hdlr", b"\0" * 8 + b"soun" + b"\0" * 12)))
    movie = box(b"moov", box(b"mvhd", b"\0" * 100), sound, box(b"trak", head, video))
    parts = [box(b"mdat", b"\0" * 5000), movie] if media_first else [movie, box(b"mdat", b"\0" * 5000)]
    return box(b"ftyp", brand + b"\0\0\0\0" + brand) + b"".join(parts)


def element(identifier, data, unknown=False):
    size = b"\x01" + b"\xff" * 7 if unknown else (len(data) | 1 << 56).to_bytes(8, "big")
    return bytes.fromhex(identifier) + size + data


def webm(width, height, codec=b"V_VP9", doctype=b"webm", unknown=False):
    video = element("e0", element("b0", width.to_bytes(2, "big")) + element("ba", height.to_bytes(2, "big")))
    tracks = element("1654ae6b", element("ae", element("83", b"\x02") + element("86", b"A_OPUS"))
                     + element("ae", element("83", b"\x01") + element("86", codec) + video))
    return (element("1a45dfa3", element("4282", doctype))
            + element("18538067", element("114d9b74", b"\0" * 20) + element("1549a966", b"") + tracks, unknown))


PDF = b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n"
