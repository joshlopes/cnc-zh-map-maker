"""Top-down picture of a map.

The game shows ``<map name>.tga`` from the map folder in the skirmish menu.
WorldBuilder writes this file as a 128 x 128 picture with 32 bits per pixel,
and this module writes the same layout.
"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

from cnc_zh_map_maker import terrain
from cnc_zh_map_maker.map_file import MapFile

PREVIEW_SIZE = 128

# Colour of a texture, from the start of its name.
_FAMILY_COLOURS = [
    ("Snow", (228, 232, 238)),
    ("Sand", (198, 172, 122)),
    ("Greece", (198, 172, 122)),
    ("Grass", (88, 124, 64)),
    ("Crops", (140, 150, 72)),
    ("Dirt", (126, 100, 72)),
    ("Rocks", (120, 114, 106)),
    ("Cliff", (112, 104, 96)),
    ("Asphalt", (72, 72, 76)),
    ("Parking", (72, 72, 76)),
    ("Concrete", (150, 150, 146)),
    ("Cobble", (132, 122, 110)),
    ("Wood", (124, 94, 62)),
]
_DEFAULT_COLOUR = (128, 128, 128)


def texture_colour(name: str) -> tuple[int, int, int]:
    """A colour that stands for a terrain texture in the preview."""
    for prefix, colour in _FAMILY_COLOURS:
        if name.startswith(prefix):
            if "snow" in name.lower() and prefix != "Snow":
                return tuple((c + 232) // 2 for c in colour)  # type: ignore[return-value]
            return colour
    return _DEFAULT_COLOUR


def render_preview(map_file: MapFile, size: int = PREVIEW_SIZE) -> list[list[tuple[int, int, int]]]:
    """Render the playable area. Returns rows of (r, g, b), north row first."""
    hm = map_file.height_map
    bt = map_file.blend_tiles
    border = hm.border_size
    play_w = max(1, hm.playable_width)
    play_h = max(1, hm.playable_height)
    data = hm.data
    width = hm.width
    tiles = bt.tile_ndxes
    colours = [texture_colour(tex.name) for tex in bt.texture_classes] or [_DEFAULT_COLOUR]
    colour_of_tile: dict[int, tuple[int, int, int]] = {}
    if not data or len(data) < hm.width * hm.height:
        raise ValueError("the map has no usable height data")
    have_tiles = len(tiles) == hm.width * hm.height
    low = min(data) if data else 0
    high = max(data) if data else 0
    span = max(1, high - low)

    rows = []
    for py in range(size):
        # Row 0 of the picture is the north edge of the map.
        gy = border + min(play_h - 1, int((size - 1 - py + 0.5) * play_h / size))
        gy = min(max(gy, 1), hm.height - 2)
        row = []
        for px in range(size):
            gx = border + min(play_w - 1, int((px + 0.5) * play_w / size))
            gx = min(max(gx, 1), hm.width - 2)
            i = gy * width + gx
            if have_tiles:
                tile = tiles[i]
                colour = colour_of_tile.get(tile)
                if colour is None:
                    cls = terrain.texture_class_index(bt.texture_classes, tile)
                    colour = colours[cls] if cls >= 0 else _DEFAULT_COLOUR
                    colour_of_tile[tile] = colour
            else:
                colour = _DEFAULT_COLOUR
            # Light from the north-west, and higher ground is a bit lighter.
            slope = (data[i - 1] - data[i + 1]) + (data[i + width] - data[i - width])
            shade = 0.88 + 0.24 * (data[i] - low) / span + slope * 0.035
            shade = 0.45 if shade < 0.45 else 1.5 if shade > 1.5 else shade
            row.append(tuple(min(255, int(c * shade)) for c in colour))
        rows.append(row)
    return rows


def preview_tga_bytes(map_file: MapFile, size: int = PREVIEW_SIZE) -> bytes:
    """The preview as an uncompressed 32 bit TGA file."""
    rows = render_preview(map_file, size)
    header = struct.pack(
        "<BBBHHBHHHHBB",
        0,      # no image id
        0,      # no colour map
        2,      # uncompressed true colour
        0, 0, 0,
        0, 0,   # origin
        size, size,
        32,     # bits per pixel
        0,      # rows go from the bottom to the top
    )
    pixels = bytearray()
    for row in reversed(rows):
        for r, g, b in row:
            pixels += bytes((b, g, r, 255))
    return header + bytes(pixels)


def write_preview_tga(map_file: MapFile, path: str | Path, size: int = PREVIEW_SIZE) -> None:
    Path(path).write_bytes(preview_tga_bytes(map_file, size))


def preview_png_bytes(map_file: MapFile, size: int = 512) -> bytes:
    """The preview as a PNG file, for people. The game does not read it."""
    rows = render_preview(map_file, size)
    raw = bytearray()
    for row in rows:
        raw.append(0)  # no filter
        for r, g, b in row:
            raw += bytes((r, g, b))

    def chunk(kind: bytes, payload: bytes) -> bytes:
        body = kind + payload
        return struct.pack(">I", len(payload)) + body + struct.pack(">I", zlib.crc32(body))

    header = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)  # 8 bit RGB
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
        + chunk(b"IEND", b"")
    )
