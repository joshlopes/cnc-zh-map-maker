"""Terrain rules of the game: tile indexes, cliffs and texture blends."""

from array import array

from cnc_zh_map_maker import terrain
from cnc_zh_map_maker.data_model import HeightMap, TextureClass


def flat_height_map(width: int, height: int, value: int = 16) -> HeightMap:
    return HeightMap(
        width=width, height=height, border_size=0,
        boundaries=[(width, height)], data=bytearray([value]) * (width * height),
    )


def test_tile_index_follows_the_formula_of_worldbuilder():
    tex = TextureClass(first_tile=16, num_tiles=16, width=4, name="SandType6")
    # A texture of 4 x 4 tiles covers 8 x 8 cells: each tile has 4 quarters.
    assert terrain.tile_index(tex, 0, 0) == 16 << 2
    assert terrain.tile_index(tex, 1, 0) == (16 << 2) + 1
    assert terrain.tile_index(tex, 0, 1) == (16 << 2) + 2
    assert terrain.tile_index(tex, 2, 0) == 17 << 2
    assert terrain.tile_index(tex, 0, 2) == 20 << 2
    assert terrain.tile_index(tex, 8, 8) == terrain.tile_index(tex, 0, 0)


def test_every_cell_of_a_real_map_follows_the_tile_formula(real_maps):
    for name, map_file in real_maps.items():
        hm, bt = map_file.height_map, map_file.blend_tiles
        classes = bt.texture_classes
        wrong = 0
        for y in range(hm.height):
            row = y * hm.width
            for x in range(hm.width):
                tile = bt.tile_ndxes[row + x]
                cls = terrain.texture_class_index(classes, tile)
                if cls < 0 or terrain.tile_index(classes[cls], x, y) != tile:
                    wrong += 1
        assert wrong == 0, name


def test_generated_map_follows_the_tile_formula(built_map):
    hm, bt = built_map.height_map, built_map.blend_tiles
    for y in range(hm.height):
        for x in range(hm.width):
            tile = bt.tile_ndxes[y * hm.width + x]
            cls = terrain.texture_class_index(bt.texture_classes, tile)
            assert cls >= 0
            assert terrain.tile_index(bt.texture_classes[cls], x, y) == tile


def test_cliff_is_a_cell_with_more_than_9_8_units_between_its_corners():
    hm = flat_height_map(6, 6)
    hm.set(3, 3, 16 + 15)            # 15 steps * 0.625 = 9.375: not a cliff
    assert not terrain.is_cliff(hm, 2, 2)
    hm.set(3, 3, 16 + 16)            # 16 steps * 0.625 = 10.0: a cliff
    for x, y in ((2, 2), (3, 2), (2, 3), (3, 3)):
        assert terrain.is_cliff(hm, x, y)
    assert not terrain.is_cliff(hm, 0, 0)
    assert not terrain.is_cliff(hm, 4, 4)


def test_cliff_flags_use_one_bit_for_each_cell():
    hm = flat_height_map(20, 5)
    hm.set(10, 2, 60)
    state = terrain.compute_cliff_state(hm)
    row_bytes = (20 + 7) // 8
    assert len(state) == 5 * row_bytes
    assert state[1 * row_bytes + (9 >> 3)] & (1 << (9 & 7))
    assert state[2 * row_bytes + (10 >> 3)] & (1 << (10 & 7))
    assert not state[0] & 1


def test_cliff_flags_of_a_generated_map_hold_every_steep_cell(built_map):
    hm, bt = built_map.height_map, built_map.blend_tiles
    for y in range(hm.height - 1):
        for x in range(hm.width - 1):
            if terrain.is_cliff(hm, x, y):
                assert terrain.get_cliff_bit(bt, hm.width, x, y)


def test_blend_of_a_patch_in_a_field():
    width = height = 6
    classes = [
        TextureClass(first_tile=0, num_tiles=16, width=4, name="SandType6"),
        TextureClass(first_tile=16, num_tiles=16, width=4, name="RocksType2"),
    ]
    grid = bytearray(width * height)
    for y in (2, 3):
        for x in (2, 3):
            grid[y * width + x] = 1          # the stronger texture
    indexes, blends = terrain.build_blends(grid, width, height, classes)
    assert len(indexes) == width * height

    def blend_at(x: int, y: int):
        index = indexes[y * width + x]
        return blends[index - 1] if index else None

    # The ring around the patch blends, the patch and the far cells do not.
    ring = [(x, y) for y in range(1, 5) for x in range(1, 5) if not (2 <= x <= 3 and 2 <= y <= 3)]
    assert sum(1 for i in indexes if i) == len(ring) == 12
    assert all(blend_at(x, y) is not None for x, y in ring)
    assert blend_at(2, 2) is None and blend_at(0, 0) is None

    left = blend_at(1, 2)        # the patch is to the right of this cell
    assert (left.horiz, left.vert, left.inverted) == (1, 0, 0)
    right = blend_at(4, 2)       # the patch is to the left
    assert (right.horiz, right.vert, right.inverted) == (1, 0, 1)
    below = blend_at(2, 1)       # the patch is above
    assert (below.horiz, below.vert, below.inverted) == (0, 1, 0)
    above = blend_at(2, 4)       # the patch is below
    assert (above.horiz, above.vert, above.inverted) == (0, 1, 1)
    corner = blend_at(1, 1)      # the patch touches only the corner
    assert corner.horiz == 0 and corner.vert == 0
    assert corner.right_diagonal or corner.left_diagonal
    # A blend draws the stronger texture, with the tile index of that cell.
    assert left.blend_ndx == terrain.tile_index(classes[1], 1, 2)
    assert all(blend.custom_blend_edge_class == -1 for blend in blends)


def test_no_blend_in_a_field_of_one_texture():
    classes = [TextureClass(first_tile=0, num_tiles=16, width=4, name="SandType6")]
    indexes, blends = terrain.build_blends(bytearray(25), 5, 5, classes)
    assert not any(indexes) and blends == []
    assert isinstance(indexes, array)


def test_textures_must_fit_the_terrain_texture_of_the_game():
    few = [TextureClass(first_tile=i * 16, num_tiles=16, width=4, name=f"T{i}") for i in range(10)]
    assert terrain.atlas_fits(few)
    many = [TextureClass(first_tile=i * 100, num_tiles=100, width=10, name=f"T{i}") for i in range(12)]
    assert not terrain.atlas_fits(many)
