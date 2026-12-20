"""The preview picture: the game shows <map>.tga in the map list."""

from __future__ import annotations

import struct
import zlib

from cnc_zh_map_maker import MapBuilder
from cnc_zh_map_maker.preview import (
    PREVIEW_SIZE,
    preview_png_bytes,
    preview_tga_bytes,
    render_preview,
    texture_colour,
)


def _hill_in_the_north_east():
    builder = MapBuilder("Preview", size=(100, 100))
    builder.add_hill(center=(75, 75), radius=20, height=40.0)
    return builder.build()


def test_render_gives_rows_of_colours(built_map):
    rows = render_preview(built_map, 32)
    assert len(rows) == 32 and all(len(row) == 32 for row in rows)
    assert all(0 <= value <= 255 for row in rows for pixel in row for value in pixel)


def test_north_is_at_the_top_and_east_at_the_right():
    rows = render_preview(_hill_in_the_north_east(), 64)

    def brightness(column: int, row: int) -> int:
        return sum(rows[row][column])

    hill = brightness(48, 16)            # x = 75, y = 75: right of the middle, above it
    assert hill > brightness(16, 16) and hill > brightness(48, 48) and hill > brightness(16, 48)


def test_tga_is_the_format_the_game_reads(built_map):
    data = preview_tga_bytes(built_map)
    id_length, colour_map, image_type = data[0], data[1], data[2]
    width, height, bits, descriptor = struct.unpack_from("<HHBB", data, 12)
    assert (id_length, colour_map, image_type) == (0, 0, 2)
    assert (width, height, bits) == (PREVIEW_SIZE, PREVIEW_SIZE, 32)
    assert descriptor & 0x20 == 0, "the first row in the file is the south row"
    assert len(data) == 18 + PREVIEW_SIZE * PREVIEW_SIZE * 4
    # Pixels are blue, green, red, alpha. The first one is the south-west corner.
    rows = render_preview(built_map)
    red, green, blue = rows[-1][0]
    assert data[18:22] == bytes((blue, green, red, 255))


def test_png_is_a_valid_picture(built_map):
    data = preview_png_bytes(built_map, 48)
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    chunks = {}
    position = 8
    while position < len(data):
        length, kind = struct.unpack_from(">I4s", data, position)
        payload = data[position + 8:position + 8 + length]
        (crc,) = struct.unpack_from(">I", data, position + 8 + length)
        assert crc == zlib.crc32(kind + payload), kind
        chunks[kind] = payload
        position += 12 + length
    assert list(chunks) == [b"IHDR", b"IDAT", b"IEND"]
    assert struct.unpack(">IIBBBBB", chunks[b"IHDR"]) == (48, 48, 8, 2, 0, 0, 0)
    raw = zlib.decompress(chunks[b"IDAT"])
    assert len(raw) == 48 * (1 + 48 * 3)
    assert tuple(raw[1:4]) == render_preview(built_map, 48)[0][0]


def test_each_texture_family_has_its_colour():
    sand, grass, snow = texture_colour("SandMedium"), texture_colour("GrassLightType1"), texture_colour("SnowHeavy")
    assert len({sand, grass, snow}) == 3
    assert texture_colour("NoSuchTexture") == (128, 128, 128)
