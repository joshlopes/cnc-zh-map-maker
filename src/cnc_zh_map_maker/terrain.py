"""Terrain rules, ported from WorldBuilder and from the game engine.

Three rules decide what the game shows and where units can go:

* The tile index of a cell (WorldHeightMapEdit::getTileNdxForClass).
* The cliff flag of a cell (WorldHeightMap::setCellCliffFlagFromHeights).
* The blend between two textures (WorldHeightMapEdit::blendToThisClass and
  blendSpecificTiles).

The tile rule holds for every cell of 406 real maps, and the blend rule for
about 97 % of the blended cells (the rest are edits made by hand).
"""

from __future__ import annotations

import re
from array import array

from cnc_zh_map_maker.data_model import (
    MAP_HEIGHT_SCALE,
    BlendTileData,
    BlendTileInfo,
    HeightMap,
    TextureClass,
)

# A cell is a cliff when its four corners differ by more than this many world
# units (PATHFIND_CLIFF_SLOPE_LIMIT_F). Ground units cannot cross a cliff.
CLIFF_SLOPE_LIMIT = 9.8

# The same limit in height steps: (max - min) * 0.625 > 9.8.
CLIFF_STEP_LIMIT = int(CLIFF_SLOPE_LIMIT / MAP_HEIGHT_SCALE)  # 15

# Terrain texture atlas of the engine (TerrainTex.h, TileData.h).
TEXTURE_WIDTH = 2048
TILE_PIXEL_EXTENT = 64
TILE_OFFSET = 8
ATLAS_TILES_PER_ROW = TEXTURE_WIDTH // (TILE_PIXEL_EXTENT + TILE_OFFSET)  # 28


def tile_index(tex: TextureClass, x: int, y: int) -> int:
    """Tile index of cell (x, y) painted with a texture.

    A texture tile covers 2 x 2 cells, so the index holds the tile and the
    quarter of the tile that the cell shows.
    """
    source = tex.first_tile + ((x >> 1) % tex.width) + tex.width * ((y >> 1) % tex.width)
    return (source << 2) | ((y & 1) << 1) | (x & 1)


def texture_class_index(classes: list[TextureClass], tile_ndx: int) -> int:
    """Index of the texture class that owns a tile index, or -1."""
    source = tile_ndx >> 2
    for i, tex in enumerate(classes):
        if tex.first_tile <= source < tex.first_tile + tex.num_tiles:
            return i
    return -1


def is_cliff(hm: HeightMap, x: int, y: int) -> bool:
    """True if the cell with the lower-left corner (x, y) is a cliff."""
    w = hm.width
    data = hm.data
    i = y * w + x
    a, b, c, d = data[i], data[i + 1], data[i + w], data[i + w + 1]
    return max(a, b, c, d) - min(a, b, c, d) > CLIFF_STEP_LIMIT


def compute_cliff_state(hm: HeightMap, version: int = 8) -> bytearray:
    """Cliff bits of all cells, in the layout of BlendTileData."""
    w, h = hm.width, hm.height
    row_bytes = BlendTileData.cliff_row_bytes(w, version)
    state = bytearray(row_bytes * h)
    data = hm.data
    for y in range(h - 1):
        base = y * w
        row = y * row_bytes
        for x in range(w - 1):
            i = base + x
            a, b, c, d = data[i], data[i + 1], data[i + w], data[i + w + 1]
            if max(a, b, c, d) - min(a, b, c, d) > CLIFF_STEP_LIMIT:
                state[row + (x >> 3)] |= 1 << (x & 7)
    return state


def get_cliff_bit(bt: BlendTileData, width: int, x: int, y: int) -> bool:
    """Read the cliff bit of a cell from BlendTileData."""
    row_bytes = BlendTileData.cliff_row_bytes(width, bt.version)
    index = y * row_bytes + (x >> 3)
    if index >= len(bt.cell_cliff_state):
        return False
    return bool(bt.cell_cliff_state[index] & (1 << (x & 7)))


def atlas_fits(classes: list[TextureClass]) -> bool:
    """True if the textures fit in the terrain atlas of the engine.

    Port of WorldHeightMap::updateTileTexturePositions: a 28 x 28 grid of
    tile slots, filled with the widest textures first.
    """
    size = ATLAS_TILES_PER_ROW
    free = [[True] * size for _ in range(size)]
    for tile_width in range(size, 0, -1):
        for tex in classes:
            if tex.width != tile_width:
                continue
            found = False
            for row in range(size - tile_width + 1):
                for column in range(size - tile_width + 1):
                    if all(
                        free[row + j][column + i]
                        for i in range(tile_width)
                        for j in range(tile_width)
                    ):
                        for i in range(tile_width):
                            for j in range(tile_width):
                                free[row + j][column + i] = False
                        found = True
                        break
                if found:
                    break
            if not found:
                return False
    return all(tex.width <= size for tex in classes)


# ── Blends ─────────────────────────────────────────────────────────────────

_NEIGHBOURS = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]
_NONZERO_RUN = re.compile(rb"[^\x00]+")


def boundary_cells(grid: bytearray, width: int, height: int) -> list[tuple[int, int]]:
    """Cells that touch a cell of another texture class (8 neighbours).

    Most cells of a map lie inside one texture, so the blend code only looks
    at these cells. Each row is packed in one integer and compared with its
    neighbours, which keeps the scan fast without numpy.
    """
    if width <= 0 or height <= 0:
        return []
    top_shift = 8 * (width - 1)
    mask = (1 << (8 * width)) - 1
    rows = [int.from_bytes(grid[y * width:(y + 1) * width], "little") for y in range(height)]
    cells: list[tuple[int, int]] = []
    for y in range(height):
        own = rows[y]
        diff = 0
        for other in (rows[y - 1] if y > 0 else own, own, rows[y + 1] if y < height - 1 else own):
            diff |= own ^ other
            # The neighbour at x - 1, and at x + 1. The edge cell repeats.
            diff |= own ^ (((other << 8) & mask) | (other & 0xFF))
            diff |= own ^ ((other >> 8) | ((other >> top_shift) << top_shift))
        if not diff:
            continue
        for match in _NONZERO_RUN.finditer(diff.to_bytes(width, "little")):
            cells.extend((x, y) for x in range(match.start(), match.end()))
    return cells


def smooth_classes(grid: bytearray, width: int, height: int, passes: int = 2) -> None:
    """Remove single cells that a stronger texture almost surrounds.

    WorldBuilder does the same before it blends (autoBlendOut): a cell that
    has the other texture on three sides, or on six of its eight neighbours,
    takes that texture. A blend from three sides would hide the cell anyway.
    A higher class index is the stronger texture.
    """
    for _ in range(passes):
        changed = False
        source = bytes(grid)
        for x, y in boundary_cells(grid, width, height):
            own = source[y * width + x]
            sides: dict[int, int] = {}
            total: dict[int, int] = {}
            for dx, dy in _NEIGHBOURS:
                nx = min(max(x + dx, 0), width - 1)
                ny = min(max(y + dy, 0), height - 1)
                other = source[ny * width + nx]
                if other <= own:
                    continue
                total[other] = total.get(other, 0) + 1
                if dx == 0 or dy == 0:
                    sides[other] = sides.get(other, 0) + 1
            if not total:
                continue
            best = max(total, key=lambda c: (sides.get(c, 0), total[c], c))
            opposite = _has_opposite_sides(source, width, height, x, y, best)
            if sides.get(best, 0) > 2 or total[best] > 5 or opposite:
                grid[y * width + x] = best
                changed = True
        if not changed:
            break


def _has_opposite_sides(grid: bytes, width: int, height: int, x: int, y: int, cls: int) -> bool:
    def at(dx: int, dy: int) -> int:
        nx = min(max(x + dx, 0), width - 1)
        ny = min(max(y + dy, 0), height - 1)
        return grid[ny * width + nx]

    return (at(-1, 0) == cls and at(1, 0) == cls) or (at(0, -1) == cls and at(0, 1) == cls)


def blend_flags(
    left: bool, right: bool, bottom: bool, top: bool, corner: tuple[int, int] | None
) -> tuple[int, int, int, int, int, int] | None:
    """Blend flags of a cell from the neighbours that hold the stronger texture.

    ``left`` means the cell at x - 1, ``bottom`` the cell at y - 1. ``corner``
    is the offset of a diagonal neighbour that holds the texture, used when
    no side does. Returns (horiz, vert, right_diagonal, left_diagonal,
    inverted, long_diagonal), or None if the cell needs no blend.
    """
    sides = left + right + bottom + top
    if sides == 1:
        if left or right:
            return (1, 0, 0, 0, 1 if left else 0, 0)       # inverted: source at x - 1
        return (0, 1, 0, 0, 1 if bottom else 0, 0)         # inverted: source at y - 1
    if sides == 2:
        if (left and right) or (bottom and top):
            # Two opposite sides. smooth_classes removes these cells, so this
            # is only a fallback: a straight blend.
            return (1, 0, 0, 0, 0, 0) if left else (0, 1, 0, 0, 0, 0)
        # blendToThisClass moves the source away from the two sides, then
        # blendSpecificTiles flips the result because the blend is long.
        src_dx = (1 if left else 0) - (1 if right else 0)
        src_dy = (1 if bottom else 0) - (1 if top else 0)
        right_diag = 0 if src_dx > 0 else 1
        inverted = 0 if src_dy < 0 else 1
        return (0, 0, right_diag, 1 - right_diag, inverted, 1)
    if sides == 0 and corner is not None:
        right_diag = 1 if corner[0] > 0 else 0
        inverted = 1 if corner[1] < 0 else 0
        return (0, 0, right_diag, 1 - right_diag, inverted, 0)
    # Three or four sides: smooth_classes turns these cells into the stronger
    # texture. Nothing to blend if one is left.
    return None


def build_blends(
    grid: bytearray,
    width: int,
    height: int,
    classes: list[TextureClass],
) -> tuple[array, list[BlendTileInfo]]:
    """Blend every texture over the weaker textures next to it.

    ``grid`` holds the texture class index of each cell. A higher index is
    the stronger texture: it fades into the cells of a weaker texture that
    touch it. Returns the blend index of each cell and the blend tiles.

    The direction rules are the ones WorldBuilder uses:

    * one side touches the stronger texture: a straight blend from that side;
    * two sides that meet in a corner: a long diagonal blend;
    * only a corner touches: a short diagonal blend from that corner.
    """
    blend_ndxes = array("h", bytes(2 * width * height))
    tiles: list[BlendTileInfo] = []
    lookup: dict[tuple[int, ...], int] = {}

    def at(x: int, y: int) -> int:
        if 0 <= x < width and 0 <= y < height:
            return grid[y * width + x]
        return -1

    for x, y in boundary_cells(grid, width, height):
        own = grid[y * width + x]
        # The strongest texture among the eight neighbours wins.
        best = max(at(x + dx, y + dy) for dx, dy in _NEIGHBOURS)
        if best <= own:
            continue
        corner = None
        # The first corner that holds the texture, in WorldBuilder's order.
        for dx, dy in ((-1, -1), (-1, 1), (1, -1), (1, 1)):
            if at(x + dx, y + dy) == best:
                corner = (dx, dy)
                break
        flags = blend_flags(
            at(x - 1, y) == best,
            at(x + 1, y) == best,
            at(x, y - 1) == best,
            at(x, y + 1) == best,
            corner,
        )
        if flags is None:
            continue
        blend_ndx = tile_index(classes[best], x, y)
        key = (blend_ndx, *flags)
        ndx = lookup.get(key)
        if ndx is None:
            tiles.append(
                BlendTileInfo(
                    blend_ndx=blend_ndx,
                    horiz=flags[0],
                    vert=flags[1],
                    right_diagonal=flags[2],
                    left_diagonal=flags[3],
                    inverted=flags[4],
                    long_diagonal=flags[5],
                    custom_blend_edge_class=-1,
                )
            )
            ndx = len(tiles)  # entry 0 of the file means "no blend"
            lookup[key] = ndx
        blend_ndxes[y * width + x] = ndx
    return blend_ndxes, tiles
