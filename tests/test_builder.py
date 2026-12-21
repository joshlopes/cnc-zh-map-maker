"""The map builder: what a built map must hold to work in the game."""

from __future__ import annotations

import math
import struct

import pytest

from cnc_zh_map_maker import MapBuilder, MapFile, terrain
from cnc_zh_map_maker.builder import LightingPreset, MapSize, TerrainPreset, safe_map_name
from cnc_zh_map_maker.catalog import UnknownTextureError, is_known_object, is_known_texture
from cnc_zh_map_maker.data_model import Weather
from cnc_zh_map_maker.datachunk import DictType
from cnc_zh_map_maker.validate import SKIRMISH_SIDES, validate_map

from tests.helpers import make_builder


def test_example_of_the_readme_builds_a_valid_map(tmp_path):
    builder = MapBuilder("Desert Clash", size=MapSize.SMALL_2P)
    builder.set_terrain(TerrainPreset.DESERT)
    builder.add_player_start(1, (30, 30))
    builder.add_player_start(2, (120, 120))
    builder.add_supply_dock(1, (40, 60))
    builder.add_supply_dock(2, (110, 90))
    builder.add_hill(center=(75, 75), radius=30, height=15.0)
    builder.add_trees((50, 50, 100, 100), count=20, seed=42)
    path = builder.build_and_save(tmp_path)

    assert path == tmp_path / "Desert Clash" / "Desert Clash.map"
    assert (tmp_path / "Desert Clash" / "Desert Clash.tga").exists()
    map_file = MapFile.from_file(path)
    assert validate_map(map_file) == []
    assert map_file.num_start_positions == 2


def test_map_has_a_border_around_the_playable_area(built_map):
    hm = built_map.height_map
    assert (hm.playable_width, hm.playable_height) == (100, 100)
    assert hm.border_size == 30
    assert (hm.width, hm.height) == (160, 160)
    assert hm.boundaries == [(100, 100)]
    assert len(hm.data) == 160 * 160


def test_positions_are_cells_and_the_file_holds_world_units(built_map):
    start = built_map.waypoint("Player_1_Start")
    assert (start.x, start.y, start.z) == (220.0, 220.0, 0.0)      # cell 22 * 10
    dock = next(obj for obj in built_map.objects if obj.name == "SupplyDock")
    assert (dock.x, dock.y) == (220.0, 500.0)


def test_objects_sit_on_the_ground(built_map):
    # The game adds the ground height to z. A z of the ground height would
    # put the object in the air.
    assert all(obj.z == 0.0 for obj in built_map.objects)


def test_map_has_the_players_of_a_skirmish_map(built_map):
    sides = built_map.sides
    names = [side.name for side in sides.sides]
    assert names[:2] == ["", "PlyrCivilian"]
    assert names[2:] == SKIRMISH_SIDES
    assert len(sides.script_lists) == len(names) == 14
    assert [team.name for team in sides.teams] == ["team" + name for name in names]
    america = sides.sides[2]
    assert america.props.get("playerFaction") == "FactionAmerica"
    assert america.props.get("playerIsHuman") is False
    assert america.props.get_type("playerDisplayName") == DictType.UNICODE


def test_objects_have_the_properties_worldbuilder_writes(built_map):
    dock = next(obj for obj in built_map.objects if obj.name == "SupplyDock")
    assert dock.props.keys() == [
        "objectInitialHealth", "objectEnabled", "objectIndestructible", "objectUnsellable",
        "objectPowered", "objectRecruitableAI", "objectTargetable", "originalOwner",
        "uniqueID", "objectLayer",
    ]
    assert dock.props.get("originalOwner") == "teamPlyrCivilian"
    assert dock.props.get_type("uniqueID") == DictType.ASCII
    unique = [obj.props.get("uniqueID") for obj in built_map.objects]
    assert len(set(unique)) == len(unique)


def test_start_positions_are_waypoint_objects(built_map):
    start = built_map.waypoint("Player_2_Start")
    assert start.name == "*Waypoints/Waypoint"
    assert start.props.get("waypointName") == "Player_2_Start"
    assert start.props.get_type("waypointID") == DictType.INT
    assert start.props.get("originalOwner") == "team"
    ids = [obj.waypoint_id for obj in built_map.waypoints]
    assert len(set(ids)) == len(ids)


def test_computer_player_gets_attack_paths_into_each_base(built_map):
    waypoints = {obj.waypoint_id: obj for obj in built_map.waypoints}
    following = dict(built_map.waypoint_links)
    targets = set(following.values())
    for player in (1, 2):
        base = built_map.waypoint(f"Player_{player}_Start")
        for kind in ("Center", "Flank", "Backdoor"):
            label = f"{kind}{player}"
            path = [obj for obj in built_map.waypoints if obj.props.get("waypointPathLabel1") == label]
            assert len(path) >= 3, label
            first = next(obj for obj in path if obj.waypoint_id not in targets)
            last = first
            while last.waypoint_id in following:
                last = waypoints[following[last.waypoint_id]]
            assert last.props.get("waypointPathLabel1") == label

            def to_base(obj) -> float:
                return math.hypot(obj.x - base.x, obj.y - base.y)

            # The path leads into the base of this player.
            assert to_base(last) < to_base(first), label
            assert to_base(last) < 400


def test_computer_player_gets_base_areas(built_map):
    names = {trigger.name for trigger in built_map.polygon_triggers}
    assert names == {"InnerPerimeter1", "OuterPerimeter1", "InnerPerimeter2", "OuterPerimeter2", "CombatZone"}
    ids = [trigger.id for trigger in built_map.polygon_triggers]
    assert len(set(ids)) == len(ids)
    inner = next(t for t in built_map.polygon_triggers if t.name == "InnerPerimeter1")
    base = built_map.waypoint("Player_1_Start")
    xs, ys = [p[0] for p in inner.points], [p[1] for p in inner.points]
    assert min(xs) <= base.x <= max(xs) and min(ys) <= base.y <= max(ys)


def test_textures_and_objects_are_names_of_the_game(built_map):
    assert all(is_known_texture(tex.name) for tex in built_map.blend_tiles.texture_classes)
    assert all(is_known_object(obj.name) for obj in built_map.objects if not obj.is_waypoint)


@pytest.mark.parametrize("preset", list(TerrainPreset), ids=lambda preset: preset.name)
def test_every_terrain_preset_gives_a_valid_map(preset):
    builder = make_builder(preset.name)
    builder.set_terrain(preset)
    assert validate_map(builder.build()) == []


def test_unknown_texture_is_refused_with_a_hint():
    builder = MapBuilder("T", size=(60, 60))
    with pytest.raises(UnknownTextureError, match="SandType"):
        builder.set_terrain("SandTipe6")


def test_ground_under_a_base_is_flat(built_map):
    hm = built_map.height_map
    gx, gy = 22 + hm.border_size, 22 + hm.border_size
    values = {hm.get(gx + dx, gy + dy) for dx in range(-8, 9) for dy in range(-8, 9)}
    assert max(values) - min(values) <= 2


def test_trees_stay_out_of_the_bases():
    builder = make_builder("Trees")
    builder.add_trees((0, 0, 100, 100), count=400, seed=1)
    map_file = builder.build()
    for player in (1, 2):
        base = map_file.waypoint(f"Player_{player}_Start")
        for obj in map_file.objects:
            if obj.name.startswith("Tree"):
                assert math.hypot(obj.x - base.x, obj.y - base.y) >= 140


def test_hill_raises_the_ground():
    builder = MapBuilder("Hill", size=(60, 60))
    builder.set_base_elevation(10.0)
    builder.add_hill(center=(30, 30), radius=15, height=20.0)
    hm = builder.build().height_map
    assert hm.world_height(30 + 30, 30 + 30) == pytest.approx(30.0, abs=0.7)
    assert hm.world_height(5 + 30, 5 + 30) == pytest.approx(10.0, abs=0.7)


def _two_bases(name: str) -> MapBuilder:
    builder = MapBuilder(name, size=(100, 100))
    builder.add_skirmish_players(2, [(50, 20), (50, 80)])
    builder.add_supply_dock(1, (25, 20))
    builder.add_supply_dock(2, (75, 80))
    return builder


def _codes(map_file) -> set[str]:
    return {issue.code for issue in validate_map(map_file)}


def test_wall_stops_ground_units_and_a_ramp_opens_it():
    walled = _two_bases("Walled")
    walled.add_cliff((-10, 50), (110, 50), height=20.0, width=4.0)
    walled.paint_cliffs()
    map_file = walled.build()
    assert "reach-start" in _codes(map_file)

    hm, bt = map_file.height_map, map_file.blend_tiles
    border = hm.border_size
    for x in (5, 50, 95):
        assert terrain.get_cliff_bit(bt, hm.width, border + x, border + 50)
    assert not terrain.get_cliff_bit(bt, hm.width, border + 50, border + 30)
    # The wall is higher than the ground, and it shows the cliff texture.
    assert hm.world_height(border + 50, border + 50) > hm.world_height(border + 50, border + 30) + 15
    cliff = next(i for i, cls in enumerate(bt.texture_classes) if cls.name == TerrainPreset.GRASS.value.cliff)
    assert terrain.texture_class_index(bt.texture_classes, bt.tile_ndxes[(border + 50) * hm.width + border + 20]) == cliff

    opened = _two_bases("Opened")
    opened.add_cliff((-10, 50), (110, 50), height=20.0, width=4.0)
    opened.add_ramp((50, 38), (50, 62), width=5.0)
    map_file = opened.build()
    assert not _codes(map_file) & {"reach-start", "reach-supply"}
    assert not terrain.get_cliff_bit(map_file.blend_tiles, hm.width, border + 50, border + 50)
    assert terrain.get_cliff_bit(map_file.blend_tiles, hm.width, border + 20, border + 50)


def test_low_ridge_is_ground_that_units_can_cross():
    builder = _two_bases("Ridge")
    builder.add_ridge((-10, 50), (110, 50), height=12.0, width=8.0)
    assert not _codes(builder.build()) & {"reach-start", "reach-supply"}


def test_plateau_with_cliff_sides_needs_a_ramp():
    closed = _two_bases("Closed")
    closed.add_plateau((50, 50), radius=14, height=20.0, edge_width=3.0, cliff=True)
    closed.add_supply_dock(None, (50, 50))
    codes = _codes(closed.build())
    assert "reach-supply" in codes and "reach-start" not in codes

    ramped = _two_bases("Ramped")
    ramped.add_plateau((50, 50), radius=14, height=20.0, edge_width=3.0, cliff=True)
    ramped.add_ramp((50, 44), (50, 24), width=4.0)
    ramped.add_supply_dock(None, (50, 50))
    assert not _codes(ramped.build()) & {"reach-start", "reach-supply"}


def test_ramp_with_a_slope_limit_is_never_a_cliff():
    def build(max_slope):
        builder = _two_bases("Steep")
        builder.set_base_elevation(10.0)
        builder.add_plateau((22, 50), radius=12, height=145.0, edge_width=3.0, cliff=True)
        builder.add_supply_dock(None, (22, 50))
        # 145 world units in 12 cells: 12 for each cell.
        builder.add_ramp((26, 50), (38, 50), width=4.0, max_slope=max_slope)
        return builder.build()

    assert "reach-supply" in _codes(build(None))

    map_file = build(5.0)
    assert "reach-supply" not in _codes(map_file)
    # The ramp starts 60 units above its foot: it digs into the plateau.
    hm = map_file.height_map
    border = hm.border_size
    assert hm.world_height(border + 38, border + 50) == pytest.approx(10.0, abs=0.7)
    assert hm.world_height(border + 26, border + 50) == pytest.approx(70.0, abs=0.7)
    assert hm.world_height(border + 16, border + 50) == pytest.approx(155.0, abs=0.7)


def test_ramp_ends_at_heights_that_the_file_can_hold():
    """Two plateaus on top of each other are higher than a height byte."""
    builder = _two_bases("Stack")
    builder.set_base_elevation(10.0)
    for _ in range(2):
        builder.add_plateau((22, 50), radius=10, height=120.0, edge_width=3.0)
    builder.add_ramp((22, 50), (62, 50), width=4.0)
    hm = builder.build().height_map
    border = hm.border_size
    top = 255 * 0.625
    assert hm.world_height(border + 22, border + 50) == pytest.approx(top, abs=0.7)
    assert hm.world_height(border + 62, border + 50) == pytest.approx(10.0, abs=0.7)
    # An even slope from the top to the foot: half way is half the height.
    assert hm.world_height(border + 42, border + 50) == pytest.approx((top + 10.0) / 2.0, abs=1.5)


def test_same_input_gives_the_same_bytes():
    assert make_builder().build().to_bytes() == make_builder().build().to_bytes()


def test_build_can_run_twice():
    builder = make_builder()
    assert builder.build().to_bytes() == builder.build().to_bytes()


def test_snow_map_and_time_of_day():
    builder = make_builder("Snow")
    builder.weather = Weather.SNOWY
    builder.set_terrain(TerrainPreset.SNOW)
    builder.set_lighting(LightingPreset.URBAN_NIGHT)
    map_file = builder.build()
    assert map_file.world_info.get("weather") == 1
    assert int(map_file.lighting.time_of_day) == 4
    assert len(map_file.lighting.times) == 4


def test_map_name_is_not_stored_as_a_label(built_map):
    # The game reads "mapName" as a label of map.str. Without the key the
    # game shows the file name.
    assert "mapName" not in built_map.world_info


def test_preview_file_is_the_format_the_game_reads(tmp_path):
    path = make_builder("Preview").build_and_save(tmp_path)
    tga = path.with_suffix(".tga").read_bytes()
    id_length, colour_map, image_type = struct.unpack_from("<BBB", tga, 0)
    width, height, bits, descriptor = struct.unpack_from("<HHBB", tga, 12)
    assert (id_length, colour_map, image_type) == (0, 0, 2)
    assert (width, height, bits, descriptor) == (128, 128, 32, 0)
    assert len(tga) == 18 + 128 * 128 * 4


def test_bad_arguments():
    with pytest.raises(ValueError):
        MapBuilder("Tiny", size=(5, 5))
    builder = MapBuilder("P", size=(60, 60))
    with pytest.raises(ValueError):
        builder.add_player_start(9, (10, 10))
    builder.add_player_start(1, (10, 10))
    with pytest.raises(ValueError):
        builder.add_player_start(1, (20, 20))


def test_safe_map_name():
    assert safe_map_name("  Desert: Clash / 2!  ") == "Desert Clash 2"
    assert safe_map_name("") == "Generated Map"
    # A letter with an accent keeps its letter.
    assert safe_map_name("Ünïcödé Mäp") == "Unicode Map"
    assert safe_map_name("Desfiladeiro São João") == "Desfiladeiro Sao Joao"
