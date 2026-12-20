"""The validator: rules of the game, checked on real, generated and broken maps."""

import copy

import pytest

from cnc_zh_map_maker.datachunk import DictType
from cnc_zh_map_maker.map_file import MapFile
from cnc_zh_map_maker.validate import MapValidationError, validate_map

from tests.helpers import make_builder


def codes(map_file: MapFile, errors_only: bool = False) -> set[str]:
    return {issue.code for issue in validate_map(map_file) if issue.is_error or not errors_only}


def test_real_maps_have_no_error(real_maps):
    # The rules must hold for maps that work in the game.
    for name, map_file in real_maps.items():
        errors = [str(issue) for issue in validate_map(map_file) if issue.is_error]
        assert errors == [], name


def test_real_map_with_complete_computer_player_data_has_no_finding(real_maps):
    assert validate_map(real_maps["[RANK] Winter Crows ZH v1"]) == []


def test_real_map_without_attack_paths_gets_a_warning(real_maps):
    issues = validate_map(real_maps["[RANK] Target Tournament ZH v1"])
    assert {issue.code for issue in issues} == {"ai-path"}
    assert not any(issue.is_error for issue in issues)


def test_generated_map_has_no_finding(built_map):
    assert validate_map(built_map) == []


def test_generated_map_has_no_finding_after_a_round_trip(built_map):
    assert validate_map(MapFile.from_bytes(built_map.to_bytes(compress=True))) == []


def broken(built_map: MapFile, change) -> MapFile:
    map_file = copy.deepcopy(built_map)
    change(map_file)
    return map_file


def drop_height_values(m):
    m.height_map.data = m.height_map.data[:-10]


def too_big_border(m):
    m.height_map.border_size = 200


def tile_out_of_range(m):
    m.blend_tiles.tile_ndxes[5] = 30000


def blend_out_of_range(m):
    m.blend_tiles.blend_tile_ndxes[5] = len(m.blend_tiles.blended_tiles) + 50


def wrong_texture_shape(m):
    m.blend_tiles.texture_classes[0].num_tiles = 15


def texture_with_too_many_tiles(m):
    tex = m.blend_tiles.texture_classes[-1]
    tex.num_tiles, tex.width = 100, 10
    m.blend_tiles.num_bitmap_tiles = tex.first_tile + 100


def gap_between_textures(m):
    m.blend_tiles.texture_classes[1].first_tile += 4


def short_cliff_flags(m):
    m.blend_tiles.cell_cliff_state = m.blend_tiles.cell_cliff_state[:-1]


def no_script_lists(m):
    # Another side holds scripts, so the engine does not load the standard ones.
    from cnc_zh_map_maker.data_model import ScriptGroup
    m.sides.script_lists = m.sides.script_lists[:2]
    m.sides.script_lists[0].groups.append(ScriptGroup(name="G"))


def duplicate_player(m):
    m.sides.sides.append(copy.deepcopy(m.sides.sides[3]))


def player_name_with_wrong_type(m):
    m.sides.sides[2].props.set("playerName", DictType.UNICODE, "SkirmishAmerica")


def object_position_not_a_number(m):
    m.objects[0].x = float("nan")


def owner_with_wrong_type(m):
    m.objects[0].props.set("originalOwner", DictType.INT, 3)


def two_waypoints_with_one_id(m):
    first, second = m.waypoints[:2]
    second.props.set_int("waypointID", first.waypoint_id)


@pytest.mark.parametrize(
    "change, code",
    [
        (drop_height_values, "height-map-data"),
        (too_big_border, "height-map-border"),
        (tile_out_of_range, "tile-index"),
        (blend_out_of_range, "blend-index"),
        (wrong_texture_shape, "texture-shape"),
        (texture_with_too_many_tiles, "texture-shape"),
        (gap_between_textures, "texture-tiles"),
        (short_cliff_flags, "cliff-state"),
        (no_script_lists, "skirmish-scripts"),
        (duplicate_player, "sides-duplicate"),
        (player_name_with_wrong_type, "sides-type"),
        (object_position_not_a_number, "object-position"),
        (owner_with_wrong_type, "object-owner"),
        (two_waypoints_with_one_id, "waypoint-id"),
    ],
    ids=lambda value: value.__name__ if callable(value) else value,
)
def test_broken_map_gives_an_error(built_map, change, code):
    assert code in codes(broken(built_map, change), errors_only=True)


def remove_start_two(m):
    m.objects = [obj for obj in m.objects if not (obj.is_waypoint and obj.waypoint_name == "Player_2_Start")]


def remove_supplies(m):
    m.objects = [obj for obj in m.objects if obj.name != "SupplyDock"]


def remove_attack_paths(m):
    m.objects = [obj for obj in m.objects if not (obj.is_waypoint and obj.props.get("waypointPathLabel1"))]
    m.waypoint_links = []


def remove_areas(m):
    m.polygon_triggers = []


def unknown_object(m):
    m.objects[0].name = "GenericTree01"


def unknown_texture(m):
    m.blend_tiles.texture_classes[0].name = "MudType1"


def map_name_label(m):
    m.world_info.set_ascii("mapName", "Test Map")


def no_skirmish_sides(m):
    m.sides.sides = m.sides.sides[:2]
    m.sides.teams = m.sides.teams[:2]
    m.sides.script_lists = m.sides.script_lists[:2]


@pytest.mark.parametrize(
    "change, code",
    [
        (remove_start_two, "start-count"),
        (remove_supplies, "supply"),
        (remove_attack_paths, "ai-path"),
        (remove_areas, "ai-area"),
        (unknown_object, "object-unknown"),
        (unknown_texture, "texture-unknown"),
        (map_name_label, "map-name"),
        (no_skirmish_sides, "skirmish-sides"),
    ],
    ids=lambda value: value.__name__ if callable(value) else value,
)
def test_map_that_plays_badly_gives_a_warning(built_map, change, code):
    map_file = broken(built_map, change)
    assert code in codes(map_file)
    assert codes(map_file, errors_only=True) == set()


def test_wall_between_the_bases_is_found():
    builder = make_builder("Wall")
    builder.add_ridge((0, 100), (100, 0), height=40.0, width=4.0)   # from edge to edge
    assert "reach-start" in codes(builder.build())


def test_wall_with_a_gap_is_fine():
    builder = make_builder("Gap")
    builder.add_ridge((0, 100), (100, 0), height=40.0, width=4.0)
    builder.add_ramp((40, 40), (60, 60), width=5.0)
    assert "reach-start" not in codes(builder.build())


def test_gap_of_one_cell_is_too_narrow_for_a_vehicle(built_map):
    map_file = copy.deepcopy(built_map)
    hm, bt = map_file.height_map, map_file.blend_tiles
    row_bytes = bt.cliff_row_bytes(hm.width, bt.version)
    middle = hm.height // 2
    state = bytearray(bt.cell_cliff_state)
    for x in range(hm.width):
        if x != hm.width // 2:                  # a wall of cliff flags with one open cell
            for y in (middle, middle + 1):
                state[y * row_bytes + (x >> 3)] |= 1 << (x & 7)
    bt.cell_cliff_state = bytes(state)
    assert "reach-start" in codes(map_file)


def test_builder_refuses_to_give_a_map_with_errors(monkeypatch):
    from cnc_zh_map_maker import builder as builder_module

    real = builder_module.standard_sides

    def sides_without_scripts():
        sides = real()
        from cnc_zh_map_maker.data_model import ScriptGroup, ScriptList
        sides.script_lists = [ScriptList(groups=[ScriptGroup(name="G")])]
        return sides

    monkeypatch.setattr(builder_module, "standard_sides", sides_without_scripts)
    with pytest.raises(MapValidationError) as caught:
        make_builder().build()
    assert any(issue.code == "skirmish-scripts" for issue in caught.value.issues)


def test_missing_script_lists_are_only_a_warning_when_no_side_has_scripts(built_map):
    m = MapFile.from_bytes(built_map.to_bytes(compress=True))
    m.sides.script_lists = []
    assert "skirmish-scripts" not in codes(m, errors_only=True)
