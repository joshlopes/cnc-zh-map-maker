"""The container format: table of contents, chunks, strings and dicts."""

import struct

import pytest

from cnc_zh_map_maker.datachunk import (
    ChunkReader,
    ChunkWriter,
    DictType,
    MapFormatError,
    PropertyDict,
)


def write_sample() -> bytes:
    writer = ChunkWriter()
    writer.open_chunk("Outer", 3)
    writer.write_int(-7)
    writer.write_real(1.5)
    writer.write_byte(200)
    writer.write_ascii_string("Player_1_Start")
    writer.write_unicode_string("Neutral ✓")
    writer.write_dict(
        PropertyDict()
        .set_bool("objectEnabled", True)
        .set_int("objectInitialHealth", 100)
        .set_real("scale", 0.25)
        .set_ascii("originalOwner", "team")
        .set_unicode("playerDisplayName", "Neutral")
    )
    writer.open_chunk("Inner", 1)
    writer.write_int(42)
    writer.close_chunk()
    writer.close_chunk()
    return writer.get_bytes()


def test_file_starts_with_magic_and_table_of_contents():
    data = write_sample()
    assert data[:4] == b"CkMp"
    (count,) = struct.unpack_from("<i", data, 4)
    # Two chunk names and five dict keys.
    assert count == 7


def test_table_of_contents_lists_the_newest_name_first():
    reader = ChunkReader(write_sample())
    names = [reader.names[ident] for ident in reader.toc_ids]
    assert names[-1] == "Outer"          # id 1 is written last, as the game does
    assert reader.toc_ids == sorted(reader.toc_ids, reverse=True)
    assert min(reader.toc_ids) == 1


def test_values_round_trip():
    reader = ChunkReader(write_sample())
    info = reader.open_chunk()
    assert (info.name, info.version) == ("Outer", 3)
    assert reader.read_int() == -7
    assert reader.read_real() == 1.5
    assert reader.read_byte() == 200
    assert reader.read_ascii_string() == "Player_1_Start"
    assert reader.read_unicode_string() == "Neutral ✓"
    props = reader.read_dict()
    assert props.items() == [
        ("objectEnabled", DictType.BOOL, True),
        ("objectInitialHealth", DictType.INT, 100),
        ("scale", DictType.REAL, 0.25),
        ("originalOwner", DictType.ASCII, "team"),
        ("playerDisplayName", DictType.UNICODE, "Neutral"),
    ]
    inner = reader.open_chunk()
    assert (inner.name, inner.version, inner.size) == ("Inner", 1, 4)
    assert reader.read_int() == 42
    reader.close_chunk()
    reader.close_chunk()
    assert reader.at_end_of_file()


def test_dict_keeps_order_and_types():
    props = PropertyDict().set_int("b", 1).set_ascii("a", "x")
    assert props.keys() == ["b", "a"]
    assert props.get_type("a") == DictType.ASCII
    assert props.get("missing", 5) == 5
    props.set_int("b", 2)                       # a new value keeps the place
    assert props.items()[0] == ("b", DictType.INT, 2)
    assert props.to_plain() == {"b": 2, "a": "x"}


def test_bad_magic_is_an_error():
    with pytest.raises(MapFormatError, match="does not start with"):
        ChunkReader(b"NOPE" + b"\x00" * 16)


def test_truncated_file_is_an_error():
    data = write_sample()
    reader = ChunkReader(data[:-3])
    with pytest.raises(MapFormatError):
        reader.open_chunk()


def test_read_past_the_end_of_a_chunk_is_an_error():
    reader = ChunkReader(write_sample())
    reader.open_chunk()
    for _ in range(3):
        reader.read_int()
    with pytest.raises(MapFormatError):
        for _ in range(100):
            reader.read_int()


def test_unread_bytes_in_a_chunk_are_an_error():
    reader = ChunkReader(write_sample())
    reader.open_chunk()
    reader.read_int()
    with pytest.raises(MapFormatError, match="unread"):
        reader.close_chunk()


def test_unknown_chunk_id_is_an_error():
    data = bytearray(write_sample())
    reader = ChunkReader(bytes(data))
    start = reader.position
    struct.pack_into("<I", data, start, 999)
    with pytest.raises(MapFormatError, match="table of contents"):
        ChunkReader(bytes(data)).open_chunk()
