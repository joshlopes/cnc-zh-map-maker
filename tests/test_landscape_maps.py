"""Maps with water, mountains and roads, and the maps that chance designs."""

from __future__ import annotations

import math
import random

import pytest

from cnc_zh_map_maker import generator, terrain, themes
from cnc_zh_map_maker.data_model import ObjectFlags
from cnc_zh_map_maker.generator import (
    EDGES,
    MIDDLES,
    Feature,
    MapOptions,
    MapSpec,
    build_map,
    map_size,
    options_from_text,
    random_name,
    random_options,
    spec_from_options,
    start_positions,
    unfair_buildings,
)

PLANTS = ("Tree", "Bush", "DesertShrub", "Hedge")


def water_cells(map_file) -> bytearray:
    return terrain.underwater_cells(map_file.height_map, map_file.polygon_triggers) or bytearray()


def water_near(map_file, x: float, y: float, reach: int) -> int:
    """The number of cells under water within ``reach`` cells of a place of the playable area."""
    hm = map_file.height_map
    cells = water_cells(map_file)
    if not cells:
        return 0
    gx, gy = int(x) + hm.border_size, int(y) + hm.border_size
    return sum(
        cells[row * hm.width + column]
        for row in range(max(0, gy - reach), min(hm.height, gy + reach + 1))
        for column in range(max(0, gx - reach), min(hm.width, gx + reach + 1))
        if math.hypot(column - gx, row - gy) <= reach
    )


def assert_good(generated, players: int) -> None:
    assert generated.issues == []
    assert generated.repairs == []
    assert unfair_buildings(generated) == []
    assert generated.map_file.num_start_positions == players


# ── Water ──────────────────────────────────────────────────────────────────

def test_a_river_with_a_ford_keeps_the_bases_in_reach():
    spec = MapSpec(
        players=2, roughness=0.2,
        features=[Feature("river", x=0.0, y=1.0, x2=1.0, y2=0.0, width=0.018, height=7.0, ramps=1)],
    )
    generated = build_map(spec)
    assert_good(generated, 2)
    map_file = generated.map_file
    # The river is water, and the map has the water area that the game needs.
    assert sum(water_cells(map_file)) > 300
    areas = [trigger for trigger in map_file.polygon_triggers if trigger.is_water]
    assert len(areas) == 1 and areas[0].name == "Default Water"


def test_a_map_without_water_has_no_water_area():
    map_file = build_map(MapSpec(players=2)).map_file
    assert not any(trigger.is_water for trigger in map_file.polygon_triggers)
    assert not water_cells(map_file)


def test_a_lake_on_a_base_is_left_out():
    """Whatever the spec says, a base keeps the land around it."""
    spec = MapSpec(players=2, roughness=0.0)
    width, height = map_size(spec)
    x, y = start_positions(spec)[0]
    spec.features = [Feature("lake", x=x / width, y=y / height, radius=0.2, height=9.0)]
    generated = build_map(spec)
    assert_good(generated, 2)
    for sx, sy in start_positions(spec):
        assert water_near(generated.map_file, sx, sy, 26) == 0


def test_a_mountain_on_a_base_is_left_out():
    spec = MapSpec(players=4, roughness=0.0)
    width, height = map_size(spec)
    x, y = start_positions(spec)[0]
    spec.features = [
        Feature("peak", x=x / width, y=y / height, radius=0.15, height=40.0),
        Feature("mountains", x=x / width, y=y / height, x2=0.5, y2=0.5, width=0.04, height=40.0),
    ]
    assert_good(build_map(spec), 4)


@pytest.mark.parametrize("players, layout", [(2, "corners"), (2, "sides"), (3, "auto"), (4, "corners"), (6, "auto"), (8, "auto")])
def test_an_island_keeps_land_around_every_base(players, layout):
    options = MapOptions(players=players, layout=layout, edge="sea", middle="open", seed=5)
    spec = spec_from_options(options)
    generated = build_map(spec)
    assert_good(generated, players)
    map_file = generated.map_file
    width, height = map_size(spec)
    # The sea lies around the land: the four corners of the playable area are under water or near it.
    assert sum(water_cells(map_file)) > width * height * 0.04
    for sx, sy in start_positions(spec):
        assert water_near(map_file, sx, sy, 30) == 0


@pytest.mark.parametrize("players", [2, 4, 7])
def test_mountains_around_the_map_leave_the_bases_free(players):
    spec = spec_from_options(MapOptions(players=players, edge="mountains", mountains=True, seed=3))
    generated = build_map(spec)
    assert_good(generated, players)
    hm, bt = generated.map_file.height_map, generated.map_file.blend_tiles
    cells = terrain.unpack_cells(bt, hm.width, hm.height)
    assert sum(cells) > 500, "the mountains are a wall for ground units"
    for sx, sy in start_positions(spec):
        gx, gy = int(sx) + hm.border_size, int(sy) + hm.border_size
        assert not any(
            cells[(gy + dy) * hm.width + gx + dx] for dx in range(-12, 13) for dy in range(-12, 13)
        )


# ── Roads ──────────────────────────────────────────────────────────────────

def road_objects(map_file) -> list:
    return [obj for obj in map_file.objects if obj.is_road_or_bridge]


@pytest.mark.parametrize("players", [2, 3, 4, 6])
def test_roads_are_pairs_of_points(players):
    spec = spec_from_options(MapOptions(players=players, roads=True, seed=4))
    generated = build_map(spec)
    assert_good(generated, players)
    roads = road_objects(generated.map_file)
    assert len(roads) >= 8 and len(roads) % 2 == 0
    palette = themes.palette(spec.theme)
    for first, second in zip(roads[0::2], roads[1::2]):
        assert first.flags & ObjectFlags.ROAD_POINT1 and second.flags & ObjectFlags.ROAD_POINT2
        assert first.name == second.name and first.name in palette.roads + palette.tracks
        # No piece is longer than the game can draw.
        assert 0.0 < math.hypot(second.x - first.x, second.y - first.y) < 2000.0


def test_a_map_without_roads():
    generated = build_map(spec_from_options(MapOptions(players=4, roads=False, seed=4)))
    assert_good(generated, 4)
    assert road_objects(generated.map_file) == []


def test_no_building_stands_on_a_road():
    generated = build_map(spec_from_options(MapOptions(players=4, village=True, roads=True, supplies=3, oil=2, seed=6)))
    assert_good(generated, 4)
    roads = road_objects(generated.map_file)
    pieces = list(zip(roads[0::2], roads[1::2]))
    assert pieces
    for obj in generated.map_file.objects:
        if obj.name in ("SupplyDock", "TechOilDerrick", "TechArtilleryPlatform"):
            for first, second in pieces:
                gap = generator._line_distance(obj.x, obj.y, first.x, first.y, second.x, second.y)
                assert gap > 30.0, f"{obj.name} stands on a road"


# ── The options for the landscape ──────────────────────────────────────────

LANDSCAPES = [
    dict(players=2, layout="corners", size="large", edge="sea", middle="lake", river=True, village=True),
    dict(players=2, layout="sides", edge="mountains", middle="hill", mountains=True, lakes=True),
    dict(players=3, edge="forest", middle="mountain", river=True, forests=True, trees="many"),
    dict(players=4, layout="corners", edge="mountains", middle="plateau", mountains=True, lakes=True, village=True),
    dict(players=4, layout="circle", edge="sea", middle="open", river=True, mountains=True, chokepoints=True),
    dict(players=4, layout="sides", edge="open", middle="lake", lakes=True, rocks=True, supplies=3, oil=2),
    dict(players=5, edge="open", middle="mountain", mountains=True, chokepoints=True),
    dict(players=6, size="large", edge="sea", middle="hill", river=True, mountains=True, village=True),
    dict(players=7, edge="forest", middle="lake", lakes=True, forests=True, trees="many"),
    dict(players=8, edge="mountains", middle="plateau", mountains=True, lakes=True, village=True, forests=True),
    dict(players=8, edge="sea", middle="mountain", river=True, village=True, supplies=3, oil=2),
    dict(players=8, size="small", edge="sea", middle="lake", river=True, mountains=True, lakes=True),
]


@pytest.mark.parametrize(
    "choices", LANDSCAPES, ids=lambda choices: f"{choices['players']}p-{choices['edge']}-{choices['middle']}",
)
def test_a_landscape_from_options_plays_without_a_repair(choices):
    # tools/options_sweep.py builds many more combinations; this is a sample.
    generated = build_map(spec_from_options(MapOptions(seed=11, **choices)))
    assert_good(generated, choices["players"])


def test_the_options_have_the_landscape():
    options = MapOptions.from_dict({
        "players": 4, "edge": "SEA", "middle": "lake", "river": 1, "lakes": True, "mountains": "yes", "roads": 0,
    })
    assert (options.edge, options.middle, options.river, options.lakes, options.mountains, options.roads) == (
        "sea", "lake", True, True, True, False,
    )
    assert MapOptions.from_dict({"edge": "lava", "middle": "volcano"}).edge == "open"
    assert MapOptions.from_dict(options.to_dict()) == options
    spec = spec_from_options(options)
    assert (spec.edge, spec.roads) == ("sea", False)
    kinds = {feature.type for feature in spec.features}
    assert {"lake", "river"} <= kinds and kinds & {"mountains", "peak"}
    again = MapSpec.from_dict(spec.to_dict())
    assert (again.edge, again.roads) == ("sea", False)
    assert [feature.type for feature in again.features] == [feature.type for feature in spec.features]
    assert set(MIDDLES) >= {"lake", "mountain"} and set(EDGES) == {"open", "forest", "mountains", "sea"}


def test_keywords_in_english_and_portuguese_give_the_landscape():
    island = options_from_text("4 player island with a river and mountains, no roads")
    assert (island.players, island.edge, island.river, island.mountains, island.roads) == (4, "sea", True, True, False)
    ilha = options_from_text("mapa de 4 jogadores na neve, uma ilha com rio, lagos e montanhas, à noite")
    assert (ilha.players, ilha.theme, ilha.time_of_day) == (4, "snow", "night")
    assert (ilha.edge, ilha.river, ilha.lakes, ilha.mountains) == ("sea", True, True, True)
    deserto = options_from_text("deserto com planalto central para 2 jogadores")
    assert (deserto.players, deserto.theme, deserto.middle) == (2, "desert", "plateau")
    assert deserto.name == "Deserto com Planalto Central"


# ── Scenery ────────────────────────────────────────────────────────────────

def test_a_large_map_has_no_more_plants_than_the_game_draws():
    """W3DTreeBuffer of the game holds 4000 trees; the real maps have up to 3852 plants."""
    options = MapOptions(players=8, edge="forest", forests=True, trees="many", seed=2)
    generated = build_map(spec_from_options(options))
    assert_good(generated, 8)
    names = [obj.name for obj in generated.map_file.objects]
    plants = sum(1 for name in names if name.startswith(PLANTS))
    rocks = sum(1 for name in names if name.startswith(("Rock", "Boulder")))
    assert 1500 < plants <= generator._MAX_PLANTS < 4000
    assert rocks <= generator._MAX_ROCKS


def test_a_map_has_sounds_and_details():
    generated = build_map(spec_from_options(MapOptions(players=4, village=True, forests=True, seed=8)))
    names = [obj.name for obj in generated.map_file.objects]
    assert sum(1 for name in names if name.startswith("Amb_")) >= 4
    palette = themes.palette("grass")
    houses = {name for name, _room in palette.houses}
    assert sum(1 for name in names if name in houses) >= 4
    assert sum(1 for name in names if name.startswith(PLANTS)) > 200


# ── A map by chance ────────────────────────────────────────────────────────

@pytest.mark.parametrize("players", range(2, 9))
def test_a_map_by_chance_plays(players):
    for seed in (players * 7 + 1, players * 13 + 5):
        options = random_options(players, seed=seed)
        assert options.players == players and options.seed == seed
        assert options.name.endswith(f"{players}P")
        generated = build_map(spec_from_options(options))
        assert_good(generated, players)
        assert generated.name == options.name
        plants = sum(1 for obj in generated.map_file.objects if obj.name.startswith(PLANTS))
        assert plants <= generator._MAX_PLANTS


def test_chance_follows_the_seed():
    first, again, other = random_options(4, seed=21), random_options(4, seed=21), random_options(4, seed=22)
    assert first == again
    assert first != other
    # Without a seed, each call gives another map.
    assert random_options(4).seed != random_options(4).seed
    assert random_options(99, seed=1).players == 8 and random_options(0, seed=1).players == 2


def test_chance_uses_all_the_kinds_of_landscape():
    """A hundred maps by chance are not a hundred times the same map."""
    many = [random_options(2 + seed % 7, seed=seed) for seed in range(1, 141)]
    assert {options.edge for options in many} == set(EDGES)
    assert {options.middle for options in many} == set(MIDDLES)
    assert len({options.theme for options in many}) == 8
    for key in ("river", "lakes", "mountains", "village", "roads", "forests", "rocks"):
        share = sum(1 for options in many if getattr(options, key)) / len(many)
        assert 0.15 < share < 0.97, key
    assert len({options.name for options in many}) > 100
    # A wall is not a landscape: a narrow way by chance is a ford or a pass.
    assert all(options.river or options.mountains for options in many if options.chokepoints)
    # Many players need the room.
    assert all(options.size != "small" for options in many)
    assert all(options.size == "medium" for options in many if options.players >= 7)


def test_a_size_for_a_map_by_chance():
    """The Quick tab can fix the size. The other choices of the seed stay."""
    chosen = random_options(4, seed=21)
    for size in ("small", "medium", "large"):
        sized = random_options(4, seed=21, size=size)
        assert sized.size == size
        assert sized.to_dict() | {"size": "", "name": ""} == chosen.to_dict() | {"size": "", "name": ""}
    assert random_options(4, seed=21, size="huge").size == chosen.size
    assert random_options(4, seed=21, cells=333).cells == 333
    # A side out of the range moves into it.
    assert random_options(8, seed=1, cells=120).cells == generator.cell_range(8)[0] == 200
    assert random_options(2, seed=1, cells=900).cells == 500


def test_the_range_of_a_side_in_cells():
    assert [generator.cell_range(players) for players in (2, 4, 8)] == [(100, 500), (125, 500), (200, 500)]
    assert generator.valid_cells(4, 50) == 125 and generator.valid_cells(4, 300) == 300
    assert generator.valid_cells(4, 600) == 500


@pytest.mark.parametrize("players, cells", [(2, 100), (4, 333), (8, 200)])
def test_a_map_with_a_side_in_cells_plays(players, cells):
    options = random_options(players, seed=5, cells=cells)
    generated = build_map(spec_from_options(options))
    assert_good(generated, players)
    hm = generated.map_file.height_map
    assert (hm.playable_width, hm.playable_height) == (cells, cells)
    # The side goes through plain data: the form, the config, a JSON file.
    assert MapOptions.from_dict(options.to_dict()) == options
    assert MapOptions.from_dict({"cells": "x"}).cells == 0 and MapOptions.from_dict({"cells": 9000}).cells == 500


def test_the_name_of_a_map_by_chance():
    english = random_options(4, seed=30)
    portuguese = random_options(4, seed=30, language="pt")
    assert english.to_dict() | {"name": ""} == portuguese.to_dict() | {"name": ""}
    assert english.name != portuguese.name
    assert english.name.isascii() and portuguese.name.isascii()      # the game needs a plain name
    # A name that exists is not used again.
    taken = {english.name}
    renamed = random_options(4, seed=30, taken=taken)
    assert renamed.name not in taken and renamed.name.endswith("4P")
    names = set()
    for _ in range(40):
        name = random_name(english, random.Random(30), "en", names)
        assert name not in names
        names.add(name)


def test_a_portuguese_name_needs_no_accent():
    # The game shows the name of the map file, which holds plain letters only. A word with an accent
    # would lose it ("Baia" for "Baía"), so the words of the names have none.
    for table in (generator._NOME_COISA, generator._NOME_COMO):
        for words in table.values():
            assert all(word.isascii() for pair in words for word in pair), words
    assert all(word.isascii() for pair in generator._NOME_NOITE for word in pair)
    # The second word follows the first: "Ilha Gelada", "Rio Gelado".
    options = MapOptions(players=2, theme="snow", edge="sea", time_of_day="afternoon")
    names = {random_name(options, random.Random(seed), "pt") for seed in range(200)}
    assert len(names) > 20
    for name in names:
        thing, like, players = name.split(" ")
        assert players == "2P"
        gender = dict(generator._NOME_COISA["sea"])[thing]
        assert like in {pair[0 if gender == "m" else 1] for pair in generator._NOME_COMO["snow"]}


# ── The options sweep ──────────────────────────────────────────────────────

def sweep_tool():
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parent.parent / "tools" / "options_sweep.py"
    spec = importlib.util.spec_from_file_location("options_sweep", path)
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    return tool


def test_the_sweep_builds_the_options_the_landscape_and_maps_by_chance():
    tool = sweep_tool()
    parts = (tool.combinations(), tool.landscapes(), tool.by_chance())
    assert [len(part) for part in parts] == [2376, 704, 294]
    for part in parts:
        assert {choice["players"] for choice in part} == set(range(2, 9))
        for choice in part:
            # Each set of choices is one that the form can hold.
            assert MapOptions.from_dict(choice).to_dict() == dict(MapOptions().to_dict(), **choice)
    # The landscape part has each map edge with and without each kind of feature.
    seen = {(choice["edge"], choice["river"], choice["lakes"], choice["mountains"]) for choice in parts[1]}
    assert len(seen) == len(EDGES) * 8
    # The maps by chance are the maps of the Quick tab.
    assert parts[2][0] == random_options(2, seed=1).to_dict()


def test_the_parts_of_the_sweep_hold_each_map_once():
    tool = sweep_tool()
    maps = list(range(3374))
    parts = [tool.share(maps, f"{part}/4") for part in range(1, 5)]
    assert sorted(number for part in parts for number in part) == maps
    assert max(len(part) for part in parts) - min(len(part) for part in parts) <= 1
    assert tool.share(maps, "1/1") == maps
    for wrong in ("0/4", "5/4", "x/4", "2"):
        with pytest.raises(ValueError):
            tool.share(maps, wrong)
