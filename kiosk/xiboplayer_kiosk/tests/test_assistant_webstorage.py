"""Tests for reading the player's local storage (a LevelDB directory)."""

import struct

from xiboplayer_kiosk.assistant import webstorage

ORIGIN = "http://localhost:8766"


def varint(number):
    out = bytearray()
    while number > 0x7F:
        out.append(number & 0x7F | 0x80)
        number >>= 7
    out.append(number)
    return bytes(out)


def text(value):
    return b"\x01" + value.encode("latin-1")


def storage_key(name, origin=ORIGIN):
    return b"_" + origin.encode() + b"\x00" + text(name)


def batch(sequence, *entries):
    out = struct.pack("<QI", sequence, len(entries))
    for key, value in entries:
        if value is None:
            out += b"\x00" + varint(len(key)) + key
        else:
            out += b"\x01" + varint(len(key)) + key + varint(len(value)) + value
    return out


def log(*records):
    out = bytearray()
    for record in records:
        first = True
        while True:
            room = 32768 - len(out) % 32768
            if room < 7:
                out += bytes(room)
                continue
            piece, record = record[:room - 7], record[room - 7:]
            kind = {(True, True): 1, (True, False): 2, (False, False): 3, (False, True): 4}[(first, not record)]
            out += struct.pack("<IHB", 0, len(piece), kind) + piece
            first = False
            if not record:
                break
    return bytes(out)


def block(pairs):
    out = bytearray()
    previous = b""
    for key, value in pairs:
        shared = 0
        while shared < min(len(previous), len(key)) and previous[shared] == key[shared]:
            shared += 1
        out += varint(shared) + varint(len(key) - shared) + varint(len(value)) + key[shared:] + value
        previous = key
    return bytes(out) + struct.pack("<II", 0, 1)


def literal_snappy(data):
    out = varint(len(data))
    for start in range(0, len(data), 60):
        piece = data[start:start + 60]
        out += bytes([(len(piece) - 1) << 2]) + piece
    return out


def table(entries, compress=False):
    pairs = [(key + ((sequence << 8) | 1).to_bytes(8, "little"), value) for sequence, key, value in entries]
    pack = literal_snappy if compress else bytes
    kind = b"\x01" if compress else b"\x00"
    out = bytearray()

    def add(content):
        packed = pack(content)
        handle = varint(len(out)) + varint(len(packed))
        out.extend(packed + kind + bytes(4))
        return handle

    data_handle = add(block(pairs))
    index_handle = add(block([(b"\xff", data_handle)]))
    footer = varint(0) + varint(0) + index_handle
    return bytes(out) + footer.ljust(40, b"\x00") + struct.pack("<Q", 0xDB4775248B80FB57)


def test_reads_the_newest_value_of_the_log(tmp_path):
    (tmp_path / "000003.log").write_bytes(log(
        batch(1, (storage_key("xibo_global"), text("old"))),
        batch(2, (storage_key("other"), text("x")), (storage_key("xibo_global"), text("new"))),
    ))
    assert webstorage.read_item(tmp_path, "xibo_global", ORIGIN) == "new"


def test_reads_a_record_split_over_blocks(tmp_path):
    (tmp_path / "000003.log").write_bytes(log(
        batch(1, (storage_key("big"), text("z" * 90000)), (storage_key("xibo_global"), text("value"))),
    ))
    assert webstorage.read_item(tmp_path, "xibo_global", ORIGIN) == "value"


def test_reads_plain_and_compressed_tables(tmp_path):
    for compress in (False, True):
        directory = tmp_path / str(compress)
        directory.mkdir()
        (directory / "000005.ldb").write_bytes(table([
            (4, storage_key("xibo_active_cms"), text("a")),
            (5, storage_key("xibo_global"), text("from table")),
        ], compress))
        assert webstorage.read_item(directory, "xibo_global", ORIGIN) == "from table"


def test_the_log_wins_over_an_older_table(tmp_path):
    (tmp_path / "000005.ldb").write_bytes(table([(5, storage_key("xibo_global"), text("older"))]))
    (tmp_path / "000006.log").write_bytes(log(batch(9, (storage_key("xibo_global"), text("newer")))))
    assert webstorage.read_item(tmp_path, "xibo_global", ORIGIN) == "newer"


def test_a_deleted_key_is_not_found(tmp_path):
    (tmp_path / "000003.log").write_bytes(log(
        batch(1, (storage_key("xibo_global"), text("value"))),
        batch(2, (storage_key("xibo_global"), None)),
    ))
    assert webstorage.read_item(tmp_path, "xibo_global", ORIGIN) is None


def test_prefers_the_origin_of_the_player_then_any(tmp_path):
    (tmp_path / "000003.log").write_bytes(log(
        batch(1, (storage_key("xibo_global"), text("mine"))),
        batch(2, (storage_key("xibo_global", "http://localhost:9999"), text("other port"))),
    ))
    assert webstorage.read_item(tmp_path, "xibo_global", ORIGIN) == "mine"
    assert webstorage.read_item(tmp_path, "xibo_global", "http://localhost:1") == "other port"


def test_text_in_utf16(tmp_path):
    (tmp_path / "000003.log").write_bytes(log(
        batch(1, (storage_key("xibo_global"), b"\x00" + "Vitrina ñ €".encode("utf-16-le"))),
    ))
    assert webstorage.read_item(tmp_path, "xibo_global", ORIGIN) == "Vitrina ñ €"


def test_snappy_copies():
    # "abcd" and a copy of 8 bytes starting 4 back
    data = varint(12) + bytes([3 << 2]) + b"abcd" + bytes([(8 - 4) << 2 | 1, 4])
    assert webstorage.snappy_decompress(data) == b"abcdabcdabcd"


def test_damaged_files_and_a_missing_directory(tmp_path):
    good = log(batch(1, (storage_key("xibo_global"), text("value"))))
    (tmp_path / "000003.log").write_bytes(good + good[:20])
    (tmp_path / "000004.ldb").write_bytes(table([(1, storage_key("a"), text("b"))])[10:])
    (tmp_path / "000005.ldb").write_bytes(b"\x00" * 10)
    assert webstorage.read_item(tmp_path, "xibo_global", ORIGIN) == "value"
    assert webstorage.read_item(tmp_path / "none", "xibo_global", ORIGIN) is None
