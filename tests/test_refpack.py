"""RefPack compression and the compression container of map files."""

import random
import struct
import zlib

import pytest

from cnc_zh_map_maker import refpack
from cnc_zh_map_maker.refpack import CompressionError

from tests.helpers import REAL_MAPS


def samples() -> dict[str, bytes]:
    rng = random.Random(7)
    return {
        "empty": b"",
        "one byte": b"A",
        "short": b"hello world",
        "one value": bytes(5000),
        "pattern": b"abcabcabd" * 700,
        "noise": bytes(rng.randrange(256) for _ in range(4000)),
        "mixed": b"".join(bytes([rng.randrange(4)]) * rng.randrange(1, 40) for _ in range(600)),
        "long match": (b"0123456789" * 120) + b"x" + (b"0123456789" * 120),
    }


@pytest.mark.parametrize("name", list(samples()))
def test_compress_then_decompress_gives_the_input(name):
    data = samples()[name]
    packed = refpack.compress(data)
    assert packed[:4] == b"EAR\x00"
    assert struct.unpack_from("<i", packed, 4)[0] == len(data)
    assert refpack.is_compressed(packed)
    assert refpack.decompress(packed) == data


def test_repeated_data_gets_much_smaller():
    data = samples()["one value"]
    assert len(refpack.compress(data)) < len(data) // 20


def test_plain_map_data_is_not_seen_as_compressed():
    assert not refpack.is_compressed(b"CkMp\x00\x00\x00\x00")
    assert refpack.compression_tag(b"CkMp....") is None


def test_real_maps_decompress_to_a_map():
    for path in REAL_MAPS:
        raw = path.read_bytes()
        assert refpack.compression_tag(raw) == b"EAR\x00"
        data = refpack.decompress(raw)
        assert data[:4] == b"CkMp"
        assert len(data) == struct.unpack_from("<i", raw, 4)[0]


def test_real_map_survives_our_encoder():
    data = refpack.decompress(REAL_MAPS[0].read_bytes())
    assert refpack.decompress(refpack.compress(data)) == data


def test_zlib_container_is_read():
    data = b"zero hour " * 50
    packed = b"ZL5\x00" + struct.pack("<i", len(data)) + zlib.compress(data, 5)
    assert refpack.decompress(packed) == data


def test_wrong_size_in_the_header_is_an_error():
    packed = bytearray(refpack.compress(b"abcabcabc" * 30))
    struct.pack_into("<i", packed, 4, 5)
    with pytest.raises(CompressionError):
        refpack.decompress(bytes(packed))


def test_cut_stream_is_an_error():
    packed = refpack.compress(samples()["mixed"])
    with pytest.raises(CompressionError):
        refpack.decompress(packed[: len(packed) // 2])


def test_plain_data_comes_back_unchanged():
    assert refpack.decompress(b"CkMp plain data") == b"CkMp plain data"


def test_unsupported_container_is_an_error():
    with pytest.raises(CompressionError, match="not supported"):
        refpack.decompress(b"NOX\x00" + struct.pack("<i", 4) + b"data")
