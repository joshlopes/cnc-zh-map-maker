"""Water, mountains and roads: what the builder writes, what the validator finds, what the preview shows."""

from __future__ import annotations

import copy
import math

from cnc_zh_map_maker import MapBuilder, landscape, terrain, themes
from cnc_zh_map_maker.builder import LAND_ABOVE_WATER, WATER_AREA_NAME, is_scenery
from cnc_zh_map_maker.data_model import MapObject, ObjectFlags, PolygonTrigger
from cnc_zh_map_maker.preview import render_preview, road_colour
from cnc_zh_map_maker.validate import validate_map


def two_bases(name: str = "Two Bases") -> MapBuilder:
    builder = MapBuilder(name, size=(100, 100))
    builder.add_skirmish_players(2, [(50, 20), (50, 80)])
    builder.add_supply_dock(1, (25, 20))
    builder.add_supply_dock(2, (75, 80))
    return builder


def codes(map_file) -> set[str]:
    return {issue.code for issue in validate_map(map_file)}


def water(map_file) -> bytearray:
    return terrain.underwater_cells(map_file.height_map, map_file.polygon_triggers) or bytearray()


def is_wet(map_file, x: int, y: int) -> bool:
    hm = map_file.height_map
    return bool(water(map_file)[(hm.border_size + y) * hm.width + hm.border_size + x])


# ── Water ──────────────────────────────────────────────────────────────────

def test_a_lake_is_water_and_units_go_around_it():
    builder = two_bases("Lake")
    builder.add_lake((50, 50), 12)
    map_file = builder.build()
    assert codes(map_file) == set()
    assert is_wet(map_file, 50, 50) and not is_wet(map_file, 50, 20) and not is_wet(map_file, 20, 50)
    # The game needs one water area over the whole map. Its height is the height of its first point.
    areas = [trigger for trigger in map_file.polygon_triggers if trigger.is_water]
    assert [(area.name, len(area.points)) for area in areas] == [(WATER_AREA_NAME, 4)]
    level = builder.water_level
    assert level is not None and areas[0].points[0][2] == level
    hm = map_file.height_map
    assert hm.world_height(hm.border_size + 50, hm.border_size + 50) < level
    assert hm.world_height(hm.border_size + 50, hm.border_size + 20) >= level + LAND_ABOVE_WATER


def test_a_map_without_water_has_no_water_area():
    map_file = two_bases("Dry").build()
    assert not any(trigger.is_water for trigger in map_file.polygon_triggers)
    assert terrain.underwater_cells(map_file.height_map, map_file.polygon_triggers) is None


def test_a_river_from_edge_to_edge_needs_a_ford():
    river = two_bases("River")
    river.add_river([(-10, 50), (110, 50)], width=4.0)
    assert {"reach-start", "reach-supply"} <= codes(river.build())

    ford = two_bases("Ford")
    ford.add_river([(-10, 50), (110, 50)], width=4.0)
    ford.add_ford((50, 36), (50, 64))
    map_file = ford.build()
    assert codes(map_file) == set()
    assert not is_wet(map_file, 50, 50) and is_wet(map_file, 20, 50) and is_wet(map_file, 80, 50)


def test_the_sea_lies_around_the_land():
    builder = two_bases("Island")
    builder.add_sea(46)
    map_file = builder.build()
    assert codes(map_file) == set()
    assert is_wet(map_file, 3, 3) and is_wet(map_file, 96, 96) and not is_wet(map_file, 50, 50)


def test_a_base_and_a_building_stand_on_dry_land():
    """A flat place for a base or a building is never under water."""
    builder = two_bases("Small Lake")
    builder.add_lake((50, 20), 10)                    # a lake where the first base is
    map_file = builder.build()
    assert codes(map_file) == set()
    assert not any(water(map_file))

    island = two_bases("Large Lake")
    island.add_lake((50, 20), 30)                     # the base is an island now
    map_file = island.build()
    assert not is_wet(map_file, 50, 20) and is_wet(map_file, 50, 44)
    assert "reach-start" in codes(map_file)


def test_a_ramp_can_stay_dry():
    wet = two_bases("Wet Ramp")
    wet.add_river([(-10, 50), (110, 50)], width=4.0)
    wet.add_ramp((50, 46), (50, 54), width=5.0)       # from the river bed to the river bed
    assert "reach-start" in codes(wet.build())

    dry = two_bases("Dry Ramp")
    dry.add_river([(-10, 50), (110, 50)], width=4.0)
    dry.add_ramp((50, 46), (50, 54), width=5.0, dry=True)
    map_file = dry.build()
    assert not is_wet(map_file, 50, 50)


# ── Mountains ──────────────────────────────────────────────────────────────

def test_units_go_around_a_chain_of_mountains_or_through_its_pass():
    chain = two_bases("Chain")
    chain.add_mountains([(20, 50), (80, 50)], height=30.0, width=6.0)
    map_file = chain.build()
    hm, bt = map_file.height_map, map_file.blend_tiles
    border = hm.border_size
    assert codes(map_file) == set()
    assert terrain.get_cliff_bit(bt, hm.width, border + 50, border + 50)
    assert not terrain.get_cliff_bit(bt, hm.width, border + 5, border + 50)
    assert hm.world_height(border + 50, border + 50) > hm.world_height(border + 50, border + 20) + 20

    wall = two_bases("Range")
    wall.add_mountains([(-10, 50), (110, 50)], height=30.0, width=6.0)
    assert "reach-start" in codes(wall.build())

    opened = two_bases("Pass")
    opened.add_mountains([(-10, 50), (110, 50)], height=30.0, width=6.0)
    opened.add_ramp((50, 34), (50, 66), width=6.0)
    assert codes(opened.build()) == set()


def test_low_mountains_are_hills():
    builder = two_bases("Hills")
    builder.add_mountains([(-10, 50), (110, 50)], height=10.0, width=10.0, impassable=False)
    assert codes(builder.build()) == set()


def test_a_mound_is_a_mountain_and_a_mesa_has_a_flat_top():
    builder = two_bases("Shapes")
    builder.add_mound((30, 50), 9, 30.0, impassable=True)
    builder.add_mesa((72, 50), 10, 18.0, cliff=True)
    map_file = builder.build()
    hm, bt = map_file.height_map, map_file.blend_tiles
    border = hm.border_size
    assert terrain.get_cliff_bit(bt, hm.width, border + 30, border + 50)
    top = [hm.world_height(border + 72 + dx, border + 50 + dy) for dx in (-3, 0, 3) for dy in (-3, 0, 3)]
    assert max(top) - min(top) < 1.5 and min(top) > hm.world_height(border + 50, border + 20) + 15
    assert not terrain.get_cliff_bit(bt, hm.width, border + 72, border + 50)


def test_relief_is_the_same_for_every_player():
    builder = MapBuilder("Relief", size=(120, 120))
    builder.add_relief(amplitude=6.0, scale=30.0, order=4, seed=5)
    ground = builder.survey()
    heights = [ground.height_at(60 + dx, 60 + dy) for dx, dy in ((30, 12), (-12, 30), (-30, -12), (12, -30))]
    assert max(heights) - min(heights) < 0.7          # one step of the height map is 0.625
    assert len({round(ground.height_at(x, 60), 1) for x in range(10, 110, 10)}) > 3     # it is not flat


def test_hills_near_the_centre_are_not_higher_than_the_others():
    """Eight turned copies of the same noise meet in the centre: the mean is evened out there."""
    field = landscape.relief_field(260, 260, 30, 100.0, 100.0, 8, 50.0, 5)

    def spread(low: float, high: float) -> float:
        values = [
            field[y * 260 + x] for y in range(0, 260, 3) for x in range(0, 260, 3)
            if low <= math.hypot(x - 130, y - 130) < high
        ]
        mean = sum(values) / len(values)
        return math.sqrt(sum((value - mean) ** 2 for value in values) / len(values))

    assert spread(0, 25) < 1.6 * spread(40, 90)


# ── The survey ─────────────────────────────────────────────────────────────

def test_the_survey_tells_where_units_can_go():
    river = two_bases("Survey")
    river.add_river([(-10, 50), (110, 50)], width=4.0)
    ground = river.survey()
    assert ground.is_water(50, 50) and not ground.is_free(50, 50)
    assert ground.is_free(50, 20) and not ground.is_water(50, 20)
    assert ground.water_near(50, 44, 6) and not ground.water_near(50, 20, 6)
    assert not ground.connected((50, 20), (50, 80))
    assert ground.route((50, 22), (50, 78)) is None

    ford = two_bases("Survey Ford")
    ford.add_river([(-10, 50), (110, 50)], width=4.0)
    ford.add_ford((80, 36), (80, 64))
    ground = ford.survey()
    assert ground.connected((50, 20), (50, 80))
    route = ground.route((50, 22), (50, 78))
    assert route and route[0] == (50, 22) and route[-1] == (50, 78)
    crossing = [x for x, y in landscape.resample(route, 2.0) if 46 <= y <= 54]
    assert crossing and all(72 <= x <= 88 for x in crossing), "the way goes over the ford"
    # The survey keeps its work: the map that is built is the map that was surveyed.
    assert codes(ford.build()) == set()


# ── Scenery ────────────────────────────────────────────────────────────────

def test_scenery_stays_out_of_the_water_and_out_of_the_bases():
    assert is_scenery("TreeDogwood1") and is_scenery("RocksG02") and is_scenery("Bush11")
    assert not is_scenery("SupplyDock") and not is_scenery("Amb_WaterLakeLapping")
    builder = two_bases("Scenery")
    builder.add_lake((50, 50), 12)
    builder.add_object("TreeDogwood1", (50, 50))                     # in the lake
    builder.add_object("TreeDogwood2", (50, 52), scenery=False)      # the caller wants it there
    builder.add_object("TreeDogwood3", (50, 20))                     # in the first base
    builder.add_object("TreeDogwood5", (20, 50))                     # on open land
    trees = sorted(obj.name for obj in builder.build().objects if obj.name.startswith("Tree"))
    assert trees == ["TreeDogwood2", "TreeDogwood5"]


def test_the_shore_and_the_bed_get_their_textures():
    palette = themes.palette("grass")
    builder = two_bases("Shore")
    builder.add_lake((50, 50), 14)
    builder.paint_shore(palette.shore, palette.bed, land=2, shallow=2)
    map_file = builder.build()
    hm, bt = map_file.height_map, map_file.blend_tiles
    border = hm.border_size

    def texture(x: int, y: int) -> str:
        tile = bt.tile_ndxes[(border + y) * hm.width + border + x]
        return bt.texture_classes[terrain.texture_class_index(bt.texture_classes, tile)].name

    assert texture(50, 50) == palette.bed
    assert texture(50, 20) not in (palette.bed, palette.shore)
    assert palette.shore in {texture(x, 50) for x in range(30, 50)}
    assert codes(map_file) == set()


# ── Roads ──────────────────────────────────────────────────────────────────

def road_objects(map_file) -> list[MapObject]:
    return [obj for obj in map_file.objects if obj.is_road_or_bridge]


def test_a_road_is_a_pair_of_points_for_each_piece():
    builder = two_bases("Roads")
    builder.add_road([(10, 10), (50, 10), (50, 50.04)], "DirtRoad")
    map_file = builder.build()
    assert codes(map_file) == set()
    roads = road_objects(map_file)
    assert [(obj.name, obj.flags) for obj in roads] == [
        ("DirtRoad", ObjectFlags.ROAD_POINT1), ("DirtRoad", ObjectFlags.ROAD_POINT2),
        ("DirtRoad", ObjectFlags.ROAD_POINT1), ("DirtRoad", ObjectFlags.ROAD_POINT2),
    ]
    # Two pieces join only at exactly the same place, on the grid of the roads.
    assert (roads[1].x, roads[1].y) == (roads[2].x, roads[2].y) == (500.0, 100.0)
    assert (roads[3].x, roads[3].y) == (500.0, 500.0)
    assert all(obj.z == 0.0 and obj.angle == 0.0 for obj in roads)


def test_a_road_with_one_point_is_no_road():
    builder = two_bases("No Road")
    builder.add_road([(10, 10)], "DirtRoad")
    builder.add_road([(20, 20), (20, 20)], "DirtRoad")
    assert road_objects(builder.build()) == []


def test_the_validator_knows_the_rules_for_roads():
    builder = two_bases("Bad Roads")
    builder.add_road([(10, 10), (50, 10), (50, 50)], "DirtRoad")
    builder.add_road([(50, 50), (90, 50)], "NoSuchRoad")
    map_file = builder.build()
    assert codes(map_file) == {"road-unknown"}

    lone = copy.deepcopy(map_file)
    lone.objects.remove(road_objects(lone)[1])          # a first point without its second point
    assert "road-pair" in codes(lone)

    bridge = copy.deepcopy(map_file)
    bridge.objects.append(MapObject(
        x=300.0, y=300.0, z=0.0, angle=0.0, flags=int(ObjectFlags.BRIDGE_POINT1), name="WoodenSectional",
        props=copy.deepcopy(bridge.objects[0].props),
    ))
    assert "bridge-pair" in codes(bridge)


def test_a_bridge_is_a_way_over_the_water():
    builder = two_bases("Bridge")
    builder.add_river([(-10, 50), (110, 50)], width=4.0)
    map_file = builder.build()
    assert "reach-start" in codes(map_file)
    props = map_file.objects[0].props
    for flag, y in ((ObjectFlags.BRIDGE_POINT1, 380.0), (ObjectFlags.BRIDGE_POINT2, 620.0)):
        map_file.objects.append(MapObject(
            x=500.0, y=y, z=0.0, angle=0.0, flags=int(flag), name="WoodenSectional", props=copy.deepcopy(props),
        ))
    assert not codes(map_file) & {"reach-start", "reach-supply", "bridge-pair"}


def test_a_start_at_the_water_gets_a_warning(built_map):
    """BuildAssistant of the game refuses a building on a water cell."""
    map_file = copy.deepcopy(built_map)
    hm = map_file.height_map
    far = (hm.width - hm.border_size) * 10
    high = int(hm.world_height(hm.border_size + 22, hm.border_size + 22)) + 30
    map_file.polygon_triggers.append(PolygonTrigger(
        name=WATER_AREA_NAME, id=99, is_water=1,
        points=[(-300, -300, high), (far, -300, high), (far, far, high), (-300, far, high)],
    ))
    found = codes(map_file)
    assert "start-water" in found
    assert not any(issue.is_error for issue in validate_map(map_file))


# ── The preview ────────────────────────────────────────────────────────────

def test_the_preview_shows_water_and_roads():
    builder = two_bases("Picture")
    builder.add_lake((50, 50), 14)
    builder.add_road([(10, 30), (90, 30)], "DirtRoad")
    rows = render_preview(builder.build(), 128)
    red, green, blue = rows[64][64]
    assert blue > red + 40 and blue > green, "the lake is blue"
    land = rows[64][10]
    assert land[1] > land[2], "the land is not"
    # North is at the top: the road at y = 30 is in the lower part of the picture.
    road = road_colour("DirtRoad")
    assert [y for y in range(128) if rows[y][64] == road] == [89]
    assert all(rows[89][x] == road for x in range(16, 112, 8))
    assert road_colour("TwoLaneOld2") != road
