"""The map generator: every spec must give a map that plays."""

from __future__ import annotations

import math
import random

import pytest

from cnc_zh_map_maker import generator, terrain
from cnc_zh_map_maker.builder import safe_map_name
from cnc_zh_map_maker.generator import (
    MIDDLES,
    THEMES,
    Feature,
    MapOptions,
    MapSpec,
    auto_name,
    build_map,
    map_size,
    options_from_text,
    scaled_size,
    spec_from_options,
    spec_from_text,
    start_positions,
    unfair_buildings,
)
from cnc_zh_map_maker.validate import validate_map

PLAY_CODES = {"reach-start", "reach-supply", "start-cliff", "start-slope", "ai-path", "ai-area", "supply"}


@pytest.mark.parametrize("players", range(2, 9))
def test_default_map_for_each_number_of_players(players):
    generated = build_map(MapSpec(name=f"Auto {players}", players=players))
    map_file = generated.map_file
    assert generated.issues == []
    assert generated.repairs == []
    assert map_file.num_start_positions == players
    docks = [obj for obj in map_file.objects if obj.name == "SupplyDock"]
    assert len(docks) == 2 * players
    for kind in ("Center", "Flank", "Backdoor"):
        labels = {obj.props.get("waypointPathLabel1") for obj in map_file.waypoints}
        assert {f"{kind}{n}" for n in range(1, players + 1)} <= labels


@pytest.mark.parametrize("theme", sorted(THEMES))
def test_each_theme(theme):
    generated = build_map(MapSpec(name=theme, players=2, theme=theme, features=[Feature("hill", radius=0.15)]))
    assert generated.issues == []
    assert generated.map_file.world_info.get("weather") == (1 if theme == "snow" else 0)


PROMPTS = [
    "2 player desert map with a central plateau and oil derricks",
    "4p snow mountains with chokepoints",
    "8p urban sprawl",
    "2p forest chokepoints",
    "6 player large grass valley with villages",
    "3 player rocky canyon at night",
    "5 player rich muddy swamp, evening",
    "tiny 2p flat beach",
    "7p huge dirt wasteland with hills",
    "",
]


@pytest.mark.parametrize("prompt", PROMPTS)
def test_map_from_keywords_is_valid_and_plays(prompt):
    generated = build_map(spec_from_text(prompt))
    assert not any(issue.is_error for issue in generated.issues)
    assert not {issue.code for issue in generated.issues} & PLAY_CODES
    assert validate_map(generated.map_file) == generated.issues


def test_keywords_set_the_spec():
    spec = spec_from_text("Large 4 player snow map at night with a plateau, rich in oil")
    assert spec.players == 4
    assert spec.theme == "snow"
    assert spec.time_of_day == "night"
    assert spec.oil_per_player == 2
    assert spec.supplies_per_player == 3
    assert spec.size[0] > map_size(MapSpec(players=4))[0]
    assert [feature.type for feature in spec.features] == ["plateau"]
    assert spec_from_text("2v2 city").players == 4
    assert spec_from_text("8p urban sprawl at night").name == "8p Urban Sprawl"


def test_spec_from_bad_data_is_clamped():
    spec = MapSpec.from_dict({
        "name": "Bad / Name?",
        "players": 99,
        "size": [5, 100000],
        "theme": "lava",
        "time_of_day": "noon",
        "layout": "spiral",
        "roughness": "very",
        "trees": float("nan"),
        "supplies_per_player": -4,
        "oil_per_player": 7,
        "features": [
            {"type": "volcano"},
            "not a feature",
            {"type": "hill", "x": 5, "y": -3, "radius": 99, "height": 1e9},
            {"type": "tech", "kind": "SuperWeapon"},
        ],
    })
    assert spec.name == "Bad Name"
    assert spec.players == 8
    assert spec.size == (100, 500)
    assert (spec.theme, spec.time_of_day, spec.layout) == ("grass", "afternoon", "auto")
    assert spec.roughness == 0.4 and spec.trees == 0.4
    assert (spec.supplies_per_player, spec.oil_per_player) == (1, 2)
    assert [feature.type for feature in spec.features] == ["hill", "tech"]
    hill = spec.features[0]
    assert (hill.x, hill.y, hill.radius, hill.height) == (1.0, 0.0, 0.4, 60.0)
    assert spec.features[1].kind == "TechOilDerrick"
    assert len(spec.notes) == 3
    generated = build_map(spec)
    assert not any(issue.is_error for issue in generated.issues)


def test_spec_that_is_not_an_object_gives_the_default_map():
    assert MapSpec.from_dict(["nonsense"]).players == 2


def test_spec_survives_a_trip_through_plain_data():
    spec = spec_from_text("4p snow mountains with chokepoints")
    again = MapSpec.from_dict(spec.to_dict())
    assert again.to_dict() == spec.to_dict()
    assert build_map(again).map_file.to_bytes() == build_map(spec).map_file.to_bytes()


def test_same_spec_gives_the_same_map():
    spec = spec_from_text("3 player rocky canyon at night")
    assert build_map(spec).map_file.to_bytes() == build_map(spec).map_file.to_bytes()


def test_seed_changes_the_map():
    first = build_map(MapSpec(players=2, seed=1)).map_file.to_bytes()
    second = build_map(MapSpec(players=2, seed=2)).map_file.to_bytes()
    assert first != second


@pytest.mark.parametrize("players", [2, 3, 4, 6, 8])
def test_map_is_fair(players):
    """Every player has the same distance to the middle and to supplies."""
    spec = MapSpec(players=players, features=[Feature("hill", x=0.5, y=0.3, radius=0.1)])
    map_file = build_map(spec).map_file
    width, height = map_size(spec)
    centre = (width * 5.0, height * 5.0)
    docks = [obj for obj in map_file.objects if obj.name == "SupplyDock"]
    to_centre, to_dock = [], []
    for n in range(1, players + 1):
        base = map_file.waypoint(f"Player_{n}_Start")
        to_centre.append(math.hypot(base.x - centre[0], base.y - centre[1]))
        to_dock.append(min(math.hypot(base.x - dock.x, base.y - dock.y) for dock in docks))
    assert max(to_centre) - min(to_centre) < 1.0
    assert max(to_dock) - min(to_dock) < 1.0
    # Real maps have the first supply dock 280 to 590 world units from the start.
    assert 250 <= min(to_dock) <= 600


def test_a_building_without_a_copy_is_not_fair():
    generated = build_map(spec_from_options(MapOptions(players=4, village=True)))
    assert unfair_buildings(generated) == []

    objects = generated.map_file.objects
    dock = next(obj for obj in objects if obj.name == "SupplyDock")
    objects.remove(dock)
    problems = unfair_buildings(generated)
    # The dock before it in the turn has no copy now.
    assert len(problems) == 1 and problems[0].startswith("SupplyDock at (")

    # A map that is not mirrored has no copies to compare.
    assert unfair_buildings(build_map(MapSpec(players=4, mirror=False))) == []


def test_start_positions_keep_away_from_the_edge():
    for players in range(2, 9):
        spec = MapSpec(players=players)
        width, height = map_size(spec)
        for x, y in start_positions(spec):
            assert min(x, y, width - x, height - y) >= 30


def _walled_spec() -> MapSpec:
    """Two bases with a wall between them, and a second wall that closes its gap."""
    return MapSpec(
        name="Walled",
        players=2,
        mirror=False,
        roughness=0.0,
        features=[
            Feature("ridge", x=0.0, y=1.0, x2=1.0, y2=0.0, height=30.0, width=0.06),
            Feature("ridge", x=0.4, y=0.4, x2=0.6, y2=0.6, height=30.0, width=0.06),
        ],
    )


def test_blocked_bases_are_repaired():
    spec = _walled_spec()
    # The spec as given: no ground unit can go from one base to the other.
    as_given = generator._make_builder(spec, 0).build()
    assert "reach-start" in {issue.code for issue in validate_map(as_given)}

    generated = build_map(spec)
    assert generated.repairs == ["cut ramps from each base to the map centre and to the supply docks"]
    codes = {issue.code for issue in generated.issues}
    assert not codes & {"reach-start", "reach-supply", "start-cliff"}
    assert not any(issue.is_error for issue in generated.issues)


def test_plateau_is_only_open_at_its_ramps():
    spec = MapSpec(
        players=2, roughness=0.0, trees=0.0, center_tech=False,
        features=[Feature("plateau", x=0.5, y=0.5, radius=0.2, height=20.0, ramps=2)],
    )
    map_file = build_map(spec).map_file
    hm, bt = map_file.height_map, map_file.blend_tiles
    width, _ = map_size(spec)
    centre = hm.border_size + width // 2
    rim = int(0.2 * width) - 1                       # one cell inside the edge of the plateau

    def blocked(dx: int, dy: int) -> bool:
        return terrain.get_cliff_bit(bt, hm.width, centre + dx, centre + dy)

    # The bases are in two corners, and a ramp faces each of them.
    away = int(rim * math.sqrt(0.5))
    assert not blocked(-away, -away) and not blocked(away, away)
    # Every other side of the plateau is a wall.
    assert blocked(rim, 0) and blocked(-rim, 0) and blocked(0, rim) and blocked(0, -rim)
    assert blocked(-away, away) and blocked(away, -away)
    # The top is higher than the ground around it, and units can stand on it.
    assert hm.world_height(centre, centre) > hm.world_height(centre + rim + 12, centre) + 15
    assert not blocked(0, 0)


def test_wall_from_keywords_has_a_way_through():
    """A "chokepoint" map: the walls reach the map edge, and each has one gap."""
    spec = spec_from_text("4 player snow chokepoints")
    map_file = build_map(spec).map_file
    hm, bt = map_file.height_map, map_file.blend_tiles
    width, height = map_size(spec)
    border = hm.border_size
    # The wall between players 1 and 2 runs from the middle down to the edge.
    column = border + width // 2
    cells = [terrain.get_cliff_bit(bt, hm.width, column, border + y) for y in range(height // 2)]
    assert cells[0] and cells[1], "the wall must reach the map edge"
    gaps = sum(1 for before, after in zip(cells, cells[1:]) if before and not after)
    assert gaps == 2, "one gap in the wall, and the open middle of the map"


def test_buildings_keep_off_the_walls():
    spec = spec_from_text("8 player huge desert plateau chokepoints village oil rich")
    generated = build_map(spec)
    hm, bt = generated.map_file.height_map, generated.map_file.blend_tiles
    for obj in generated.map_file.objects:
        if obj.name in ("SupplyDock", "TechOilDerrick", "TechArtilleryPlatform"):
            gx, gy = int(obj.x / 10) + hm.border_size, int(obj.y / 10) + hm.border_size
            near = [
                terrain.get_cliff_bit(bt, hm.width, gx + dx, gy + dy)
                for dx in range(-3, 4) for dy in range(-3, 4)
            ]
            assert not any(near), f"{obj.name} at {obj.x:.0f}, {obj.y:.0f} stands on a wall"
    assert not generated.repairs


def _random_spec(seed: int) -> MapSpec:
    """A spec with random values in the full range that the reader accepts."""
    rng = random.Random(seed)
    return MapSpec.from_dict({
        "name": f"Random {seed}",
        "players": rng.randint(2, 8),
        "size": rng.choice(["small", "medium", [rng.randint(100, 260), rng.randint(100, 260)]]),
        "theme": rng.choice(sorted(THEMES)),
        "layout": rng.choice(generator.LAYOUTS),
        "roughness": rng.random(),
        "trees": rng.random() * 0.5,
        "supplies_per_player": rng.randint(1, 3),
        "oil_per_player": rng.randint(0, 2),
        "center_tech": rng.random() < 0.5,
        "mirror": rng.random() < 0.8,
        "seed": seed,
        "features": [
            {
                "type": rng.choice(generator.FEATURE_TYPES), "x": rng.random(), "y": rng.random(),
                "x2": rng.random(), "y2": rng.random(), "radius": rng.uniform(0.02, 0.4),
                "height": rng.uniform(1, 60), "width": rng.uniform(0.01, 0.15),
                "density": rng.random(), "count": rng.randint(1, 12),
                "kind": rng.choice(generator.TECH_KINDS), "ramps": rng.randint(1, 8),
            }
            for _ in range(rng.randint(0, 10))
        ],
    })


@pytest.mark.parametrize("seed", range(1000, 1012))
def test_random_specs_give_maps_that_play(seed):
    """Whatever the model answers, the map must be valid and every base in reach."""
    generated = build_map(_random_spec(seed))
    assert not any(issue.is_error for issue in generated.issues)
    assert not {issue.code for issue in generated.issues} & PLAY_CODES
    assert len(generated.repairs) < 3, "the repair took all terrain features away"
    assert generated.map_file.num_start_positions == generated.spec.players


# ── Options: the form of the GUI and the flags of the CLI ──────────────────

def test_default_options_give_a_small_map_with_a_hill():
    spec = spec_from_options(MapOptions())
    assert (spec.name, spec.players, spec.theme, spec.time_of_day) == ("Grass Hill 2P", 2, "grass", "afternoon")
    assert spec.size == scaled_size(2, 1.0)
    assert [feature.type for feature in spec.features] == ["hill"]


def test_options_set_the_spec_and_place_the_features():
    spec = spec_from_options(MapOptions(
        name="  My Map ", players=4, theme="desert", time_of_day="night", size="large", layout="sides",
        ground="flat", middle="plateau", chokepoints=True, forests=True, rocks=True, village=True,
        trees="none", supplies=3, oil=2, center_tech=False, seed=9,
    ))
    assert spec.name == "My Map"
    assert (spec.players, spec.theme, spec.time_of_day, spec.layout, spec.seed) == (4, "desert", "night", "sides", 9)
    assert spec.size == scaled_size(4, 1.3)
    assert (spec.roughness, spec.trees, spec.supplies_per_player, spec.oil_per_player) == (0.1, 0.0, 3, 2)
    assert spec.center_tech is False
    assert [feature.type for feature in spec.features] == ["plateau", "ridge", "village", "rocks", "forest", "forest"]
    assert spec.features[0].ramps == 4


def test_the_name_follows_the_options_when_it_is_empty():
    assert auto_name(MapOptions(players=4, theme="desert", middle="plateau")) == "Desert Plateau 4P"
    assert auto_name(MapOptions(players=3, theme="snow", chokepoints=True)) == "Snow Pass 3P"
    assert spec_from_options(MapOptions(players=8, theme="urban", middle="open")).name == "Urban Plains 8P"


def test_the_name_of_a_map_with_no_name_follows_the_language():
    assert auto_name(MapOptions(players=4, theme="desert", middle="plateau"), "pt") == "Planalto do Deserto 4P"
    assert auto_name(MapOptions(players=2, theme="snow", edge="sea"), "pt") == "Ilha Nevada 2P"
    assert auto_name(MapOptions(players=3, theme="rock", chokepoints=True), "pt") == "Desfiladeiro Rochoso 3P"
    assert auto_name(MapOptions(players=3, theme="rock", mountains=True), "pt-PT") == "Serra Rochosa 3P"
    assert auto_name(MapOptions(players=2, theme="grass", river=True), "fr") == "Grass River 2P"
    assert spec_from_options(MapOptions(players=8, theme="urban", middle="open"), "pt").name == "Campina Urbana 8P"
    # A name that a person gave stays.
    assert spec_from_options(MapOptions(name="My Map"), "pt").name == "My Map"
    # Each choice has a name in the two languages, in plain letters: the game shows the name of the file.
    for theme in THEMES:
        for options in (
            MapOptions(theme=theme, chokepoints=True), MapOptions(theme=theme, edge="sea"),
            MapOptions(theme=theme, river=True), MapOptions(theme=theme, lakes=True),
            MapOptions(theme=theme, mountains=True),
        ) + tuple(MapOptions(theme=theme, middle=middle) for middle in MIDDLES):
            english, portuguese = auto_name(options), auto_name(options, "pt")
            assert english != portuguese and english.endswith(" 2P") and portuguese.endswith(" 2P")
            assert portuguese.isascii() and safe_map_name(portuguese) == portuguese


def test_bad_option_values_become_defaults():
    options = MapOptions.from_dict({
        "players": 99, "theme": "lava", "middle": 5, "supplies": "many", "oil": 7, "seed": -3,
        "chokepoints": 1, "size": "LARGE", "name": None,
    })
    assert (options.players, options.theme, options.middle, options.supplies, options.oil) == (8, "grass", "hill", 2, 2)
    assert (options.seed, options.chokepoints, options.size, options.name) == (0, True, "large", "")
    assert MapOptions.from_dict(None) == MapOptions()
    assert MapOptions.from_dict("text") == MapOptions()
    choices = MapOptions(players=5, village=True, trees="many", name="Five")
    assert MapOptions.from_dict(choices.to_dict()) == choices
    # A spec from options with bad values is still a spec that builds.
    assert spec_from_options(MapOptions(players=40, theme="lava", middle="lake")).players == 8


def test_keywords_give_options():
    options = options_from_text("Large 4 player snow map at night with a plateau, rich in oil")
    assert (options.players, options.theme, options.time_of_day, options.size) == (4, "snow", "night", "large")
    assert (options.middle, options.supplies, options.oil) == ("plateau", 3, 2)
    assert options_from_text("2p forest chokepoints").middle == "open"
    assert options_from_text("").middle == "hill"
    assert options_from_text("6 player grass valley").middle == "valley"
    passes = options_from_text("4p desert canyon pass with a village")
    assert (passes.chokepoints, passes.rocks, passes.village, passes.forests) == (True, True, True, False)


OPTION_SETS = [
    dict(players=2, layout="corners", middle="plateau", chokepoints=True, village=True),
    dict(players=2, layout="sides", size="small", ground="flat", middle="open", supplies=1, oil=0,
         center_tech=False, trees="none"),
    dict(players=3, middle="valley", chokepoints=True, forests=True, rocks=True),
    dict(players=4, layout="sides", size="large", ground="hilly", middle="hill", chokepoints=True, supplies=3, oil=2),
    dict(players=4, layout="circle", middle="plateau", village=True, rocks=True, forests=True, trees="many"),
    dict(players=5, size="small", middle="plateau", chokepoints=True),
    dict(players=6, ground="hilly", middle="valley", village=True, supplies=3),
    dict(players=7, size="large", middle="open", chokepoints=True, rocks=True),
    dict(players=8, middle="plateau", chokepoints=True, village=True, forests=True, rocks=True, supplies=3, oil=2),
    dict(players=8, size="small", ground="flat", middle="hill", trees="few"),
]


@pytest.mark.parametrize("choices", OPTION_SETS, ids=lambda choices: f"{choices['players']}p-{choices['middle']}")
def test_a_map_from_options_plays_without_a_repair(choices):
    # tools/options_sweep.py builds all 2376 combinations; this is a sample.
    generated = build_map(spec_from_options(MapOptions(**choices)))
    assert generated.issues == []
    assert generated.repairs == []
    assert generated.map_file.num_start_positions == choices["players"]
    # Every player has the same buildings, at the same place of their part.
    assert unfair_buildings(generated) == []
