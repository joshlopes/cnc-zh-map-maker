"""Top-down picture of a map.

The game shows ``<map name>.tga`` from the map folder in the skirmish menu.
WorldBuilder writes this file as a 128 x 128 picture with 32 bits per pixel,
and this module writes the same layout.

The picture shows the ground textures with light and shade, the water, the
roads and, when it is large enough, the trees and the buildings.
"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

from cnc_zh_map_maker import terrain
from cnc_zh_map_maker.terrain import clip_segment
from cnc_zh_map_maker.data_model import MAP_HEIGHT_SCALE, MAP_XY_FACTOR, ObjectFlags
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
_SHALLOW_WATER = (86, 150, 176)
_DEEP_WATER = (30, 78, 128)
_PAVED_ROAD = (62, 62, 66)
_DIRT_ROAD = (150, 124, 90)
_PAVED_START = ("TwoLane", "FourLane", "Cobble", "Sidewalk", "Asphalt")
_PLANT = (30, 66, 32)
_SNOW_PLANT = (120, 150, 132)
_ROCK = (92, 88, 82)
_SUPPLY = (240, 200, 60)
_TECH = (232, 120, 44)
_HOUSE = (84, 60, 48)
_PLANT_START = ("Tree", "Bush", "DesertShrub", "Hedge")
_ROCK_START = ("Rock", "Boulders")


def texture_colour(name: str) -> tuple[int, int, int]:
    """A colour that stands for a terrain texture in the preview."""
    for prefix, colour in _FAMILY_COLOURS:
        if name.startswith(prefix):
            if "snow" in name.lower() and prefix != "Snow":
                return tuple((c + 232) // 2 for c in colour)  # type: ignore[return-value]
            return colour
    return _DEFAULT_COLOUR


def road_colour(name: str) -> tuple[int, int, int]:
    """The colour of a road in the preview: dark for a paved road, light brown for a track."""
    colour = _PAVED_ROAD if name.startswith(_PAVED_START) else _DIRT_ROAD
    if "snow" in name.lower():
        return tuple((c + 232) // 2 for c in colour)  # type: ignore[return-value]
    return colour


def render_preview(
    map_file: MapFile, size: int = PREVIEW_SIZE, details: bool | None = None,
) -> list[list[tuple[int, int, int]]]:
    """Render the playable area. Returns rows of (r, g, b), north row first.

    With ``details`` the picture also has a dot for each tree, rock and
    building. The default is to show them from 256 pixels.
    """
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
    water = terrain.underwater_cells(hm, map_file.polygon_triggers)
    level = _water_level(map_file) if water is not None else 0.0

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
            if water is not None and water[i]:
                # Deep water is darker.
                depth = min(1.0, max(0.0, (level - data[i] * MAP_HEIGHT_SCALE) / 7.0))
                row.append(tuple(
                    int(a + (b - a) * depth) for a, b in zip(_SHALLOW_WATER, _DEEP_WATER)
                ))
                continue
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

    world_w, world_h = play_w * MAP_XY_FACTOR, play_h * MAP_XY_FACTOR

    def pixel(x: float, y: float) -> tuple[float, float]:
        return x / world_w * size, size - y / world_h * size

    def dot(x: float, y: float, colour: tuple[int, int, int], side: int) -> None:
        """A square of ``side`` pixels at a place of the map."""
        cx, cy = pixel(x, y)
        x0, y0 = int(cx) - (side - 1) // 2, int(cy) - (side - 1) // 2
        for qy in range(max(0, y0), min(size, y0 + side)):
            for qx in range(max(0, x0), min(size, x0 + side)):
                rows[qy][qx] = colour

    # A road is a pair of objects: its two ends.
    objects = map_file.objects
    thick = 1 if size >= 384 else 0
    for first, second in zip(objects, objects[1:]):
        if first.flags & ObjectFlags.ROAD_POINT1 and second.flags & ObjectFlags.ROAD_POINT2:
            colour = road_colour(first.name)
            (ax, ay), (bx, by) = pixel(first.x, first.y), pixel(second.x, second.y)
            clipped = clip_segment(ax, ay, bx, by, -1.0, -1.0, size + 1.0, size + 1.0)
            if clipped is None:
                continue
            ax, ay, bx, by = clipped
            steps = int(max(abs(bx - ax), abs(by - ay)) * 2) + 1
            for k in range(steps + 1):
                t = k / steps
                qx, qy = int(ax + (bx - ax) * t), int(ay + (by - ay) * t)
                for oy in range(qy, qy + thick + 1):
                    for ox in range(qx, qx + thick + 1):
                        if 0 <= ox < size and 0 <= oy < size:
                            rows[oy][ox] = colour

    if details if details is not None else size >= 256:
        large = 2 if size >= 384 else 0
        # A tree is about two cells wide.
        tree = 2 if size >= 1.4 * max(play_w, play_h) else 1
        for obj in objects:
            if obj.is_waypoint or obj.is_road_or_bridge or obj.name.startswith("Amb"):
                continue
            name = obj.name
            if name.startswith(_PLANT_START):
                colour = _SNOW_PLANT if "snow" in name.lower() else _PLANT
                dot(obj.x, obj.y, colour, tree if name.startswith("Tree") else 1)
            elif name.startswith(_ROCK_START):
                dot(obj.x, obj.y, _ROCK, 1)
            elif name.startswith("Supply"):
                dot(obj.x, obj.y, _SUPPLY, (3 if name == "SupplyDock" else 1) + large)
            elif name.startswith("Tech"):
                dot(obj.x, obj.y, _TECH, 3 + large)
            else:
                dot(obj.x, obj.y, _HOUSE, 1 + large)
    return rows


def _water_level(map_file: MapFile) -> float:
    """The height of the highest water surface of the map."""
    levels = [
        trigger.points[0][2] for trigger in map_file.polygon_triggers
        if trigger.is_water and trigger.points
    ]
    return float(max(levels)) if levels else 0.0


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
