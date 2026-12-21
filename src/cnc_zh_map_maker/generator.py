"""Make a complete skirmish map from a short description (a MapSpec).

The spec says what the map looks like: size, players, theme and terrain
features. This module decides everything a playable map needs and that a
designer easily gets wrong: where the bases are, that every base has money
and room, that ground units can go from each base to the others, and that
the map is fair (each feature is repeated for every player).

A spec is plain data, so it can come from a command line, from keywords, or
from a language model. Wrong values are clamped; they cannot make a broken
map. After the build, the engine rules in validate.py check the result, and
this module repairs the terrain if units cannot reach a base.

The work goes in this order:

1. the land: soft hills, plateaus, walls, mountains;
2. the water: the sea around the land, lakes, rivers, and the fords;
3. a look at the finished terrain (``MapBuilder.survey``): from here on,
   every place is checked against the real ground;
4. the bases with their supplies, then the roads between them;
5. the other buildings, off the roads, and the villages along them;
6. trees, rocks, sounds and the textures of the ground.

``random_options`` makes the choices of a person with a seed: a map from
one number, the number of players.
"""

from __future__ import annotations

import math
import random
import re
import unicodedata
from dataclasses import dataclass, field

from cnc_zh_map_maker import landscape, themes
from cnc_zh_map_maker.builder import (
    MapBuilder,
    MapSize,
    TerrainPreset,
    is_scenery,
    safe_map_name,
)
from cnc_zh_map_maker.data_model import MAP_XY_FACTOR, TimeOfDay, Weather
from cnc_zh_map_maker.landscape import TWO_PI, Ground
from cnc_zh_map_maker.map_file import MapFile
from cnc_zh_map_maker.validate import Issue, validate_map

THEMES = {preset.name.lower(): preset for preset in TerrainPreset}
TIMES = {
    "morning": TimeOfDay.MORNING,
    "afternoon": TimeOfDay.AFTERNOON,
    "evening": TimeOfDay.EVENING,
    "night": TimeOfDay.NIGHT,
}
LAYOUTS = ("auto", "corners", "sides", "circle")
EDGES = ("open", "forest", "mountains", "sea")                         # what lies around the land
FEATURE_TYPES = (
    "hill", "valley", "plateau", "ridge", "forest", "rocks", "village", "tech", "supply",
    "lake", "river", "mountains", "peak",
)
TECH_KINDS = (
    "TechOilDerrick", "TechOilRefinery", "TechArtilleryPlatform",
    "TechRepairbay", "TechReinforcementPad", "TechHospital",
)

# Playable size for a number of players, when the spec gives no size.
_AUTO_SIZE = {2: (160, 160), 3: (220, 220), 4: (250, 250), 5: (300, 300), 6: (320, 320), 7: (380, 380), 8: (400, 400)}
MIN_SIZE, MAX_SIZE = 100, 500
# A size word scales the size that fits the number of players.
SIZE_WORDS = {"small": 0.8, "medium": 1.0, "auto": 1.0, "large": 1.3}

# What a repair run may do to make all bases reachable.
_REPAIR_CODES = {"reach-start", "reach-supply", "start-cliff", "start-water"}
# The steepest ramp of a repair, in world units for each cell. A cell is a
# cliff from 9.8 units between its corners: that is 6.5 for a diagonal ramp.
# The soft edge of the flat ground of a base makes a ramp up to 1.3 times
# as steep where they meet.
_REPAIR_SLOPE = 4.0
# What the generator did to a map with a base that no unit could reach, from
# the smallest change to the largest. The GUI has a translation for each text.
REPAIRS = (
    "cut ramps from each base to the map centre and to the supply docks",
    "made the walls and hills into low slopes that units can cross, and took the water away",
    "removed the terrain features that block the bases",
    "used flat terrain",
)
# The shore of a lake and the line of a river come from the seed. When a
# shape does not leave room for a fair map, the next one is tried.
_SHAPE_TRIES = 3
# The water surface lies this far below the flat ground. Real maps have the
# water at 7 and the land at 10 to 12.
_WATER_BELOW_LAND = 5.0
# The game draws at most 4000 trees (W3DTreeBuffer::MAX_TREES). The real maps
# have up to 3852 trees and bushes and up to 627 rocks; 97 of 100 have fewer
# plants than this limit.
_MAX_PLANTS = 2400
_MAX_ROCKS = 500
_ROCK_NAMES = ("Rock", "Boulder")


@dataclass
class Feature:
    """One terrain feature. Positions and sizes are fractions of the map (0..1)."""

    type: str
    x: float = 0.5
    y: float = 0.5
    radius: float = 0.1
    height: float = 12.0          # world units; depth for a valley, a lake or a river
    x2: float = 0.5               # end point of a ridge, a river or a chain of mountains
    y2: float = 0.5
    width: float = 0.03           # half width of a ridge, a river or a chain of mountains
    density: float = 0.5          # forest, rocks: 0..1
    count: int = 4                # village: number of buildings
    kind: str = "TechOilDerrick"  # tech: object name
    ramps: int = 2                # ways up a plateau, fords of a river, passes through mountains
    rugged: float = 0.0           # hill, plateau: 0 is round, 1 has a very irregular outline


@dataclass
class MapSpec:
    name: str = "Generated Map"
    players: int = 2
    size: tuple[int, int] | None = None     # playable cells; None = by players
    theme: str = "grass"
    time_of_day: str = "afternoon"
    layout: str = "auto"
    base_height: float = 12.0               # world units
    roughness: float = 0.4                  # 0 = flat, 1 = rolling ground
    trees: float = 0.4                      # 0..1
    supplies_per_player: int = 2            # 1..3 supply docks for each base
    oil_per_player: int = 1                 # 0..2 oil derricks near each base
    center_tech: bool = True                # a tech building in the middle
    mirror: bool = True                     # repeat each feature for every player
    edge: str = "open"                      # around the land: open, forest, mountains, sea
    roads: bool = True                      # roads between the bases
    seed: int = 1
    features: list[Feature] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)   # what was changed on input

    @classmethod
    def from_dict(cls, data: dict) -> "MapSpec":
        """Read a spec from plain data. Unknown or bad values are dropped."""
        spec = cls()
        notes = spec.notes
        if not isinstance(data, dict):
            notes.append("the spec is not an object; defaults are used")
            return spec
        spec.name = safe_map_name(str(data.get("name") or spec.name))
        spec.players = _int(data.get("players"), 2, 2, 8)
        size = data.get("size")
        if isinstance(size, str) and size.upper() in MapSize.__members__:
            spec.size = MapSize[size.upper()].value
        elif isinstance(size, str) and size.lower() in SIZE_WORDS:
            spec.size = scaled_size(spec.players, SIZE_WORDS[size.lower()])
        elif isinstance(size, (list, tuple)) and len(size) == 2:
            spec.size = (_int(size[0], 160, MIN_SIZE, MAX_SIZE), _int(size[1], 160, MIN_SIZE, MAX_SIZE))
        theme = str(data.get("theme") or "grass").lower()
        if theme not in THEMES:
            notes.append(f"unknown theme {theme!r}; grass is used")
            theme = "grass"
        spec.theme = theme
        time_of_day = str(data.get("time_of_day") or "afternoon").lower()
        spec.time_of_day = time_of_day if time_of_day in TIMES else "afternoon"
        layout = str(data.get("layout") or "auto").lower()
        spec.layout = layout if layout in LAYOUTS else "auto"
        spec.base_height = _float(data.get("base_height"), 12.0, 4.0, 60.0)
        spec.roughness = _float(data.get("roughness"), 0.4, 0.0, 1.0)
        spec.trees = _float(data.get("trees"), 0.4, 0.0, 1.0)
        spec.supplies_per_player = _int(data.get("supplies_per_player"), 2, 1, 3)
        spec.oil_per_player = _int(data.get("oil_per_player"), 1, 0, 2)
        spec.center_tech = bool(data.get("center_tech", True))
        spec.mirror = bool(data.get("mirror", True))
        edge = str(data.get("edge") or "open").lower()
        spec.edge = edge if edge in EDGES else "open"
        spec.roads = bool(data.get("roads", True))
        spec.seed = _int(data.get("seed"), 1, 0, 2**31 - 1)
        features = data.get("features") or []
        if not isinstance(features, list):
            features = []
        for raw in features[:40]:
            feature = _feature_from_dict(raw, notes)
            if feature:
                spec.features.append(feature)
        return spec

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "players": self.players,
            "size": list(self.size) if self.size else None,
            "theme": self.theme,
            "time_of_day": self.time_of_day,
            "layout": self.layout,
            "base_height": self.base_height,
            "roughness": self.roughness,
            "trees": self.trees,
            "supplies_per_player": self.supplies_per_player,
            "oil_per_player": self.oil_per_player,
            "center_tech": self.center_tech,
            "mirror": self.mirror,
            "edge": self.edge,
            "roads": self.roads,
            "seed": self.seed,
            "features": [
                {key: value for key, value in vars(feature).items()}
                for feature in self.features
            ],
        }


@dataclass
class GeneratedMap:
    map_file: MapFile
    name: str
    spec: MapSpec
    issues: list[Issue]
    repairs: list[str]
    # Weak points that are not errors: a base near the water, a building that
    # found no good place. A map without them is the better map.
    problems: list[str] = field(default_factory=list)

    @property
    def warnings(self) -> list[Issue]:
        return [issue for issue in self.issues if not issue.is_error]


def _int(value: object, default: int, low: int, high: int) -> int:
    try:
        number = int(float(value))  # type: ignore[arg-type]
    except (TypeError, ValueError, OverflowError):
        return default
    return min(max(number, low), high)


def _float(value: object, default: float, low: float, high: float) -> float:
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default
    if not math.isfinite(number):
        return default
    return min(max(number, low), high)


def _feature_from_dict(raw: object, notes: list[str]) -> Feature | None:
    if not isinstance(raw, dict):
        return None
    kind = str(raw.get("type") or "").lower()
    if kind not in FEATURE_TYPES:
        notes.append(f"unknown feature type {kind!r} was dropped")
        return None
    feature = Feature(type=kind)
    feature.x = _float(raw.get("x"), 0.5, 0.0, 1.0)
    feature.y = _float(raw.get("y"), 0.5, 0.0, 1.0)
    feature.x2 = _float(raw.get("x2"), feature.x, 0.0, 1.0)
    feature.y2 = _float(raw.get("y2"), feature.y, 0.0, 1.0)
    feature.radius = _float(raw.get("radius"), 0.1, 0.02, 0.4)
    feature.height = _float(raw.get("height", raw.get("depth")), 12.0, 1.0, 60.0)
    feature.width = _float(raw.get("width"), 0.03, 0.01, 0.08)
    feature.density = _float(raw.get("density"), 0.5, 0.0, 1.0)
    feature.count = _int(raw.get("count"), 4, 1, 12)
    feature.ramps = _int(raw.get("ramps"), 2, 1, 8)
    feature.rugged = _float(raw.get("rugged"), 0.0, 0.0, 1.0)
    tech = str(raw.get("kind") or "TechOilDerrick")
    if tech not in TECH_KINDS:
        notes.append(f"unknown tech building {tech!r}; an oil derrick is used")
        tech = "TechOilDerrick"
    feature.kind = tech
    return feature


# ── Layout ─────────────────────────────────────────────────────────────────

def scaled_size(players: int, factor: float) -> tuple[int, int]:
    """The size for a number of players, made smaller or larger."""
    width, height = _AUTO_SIZE[min(max(players, 2), 8)]
    return (
        min(MAX_SIZE, max(MIN_SIZE, int(width * factor))),
        min(MAX_SIZE, max(MIN_SIZE, int(height * factor))),
    )


def cell_range(players: int) -> tuple[int, int]:
    """The smallest and the largest side of a square map with a size in cells.

    The smallest side is half the medium size for the number of players: a
    smaller map has no room between the bases.
    """
    width, _ = _AUTO_SIZE[min(max(players, 2), 8)]
    return max(MIN_SIZE, width // 2), MAX_SIZE


def valid_cells(players: int, cells: int) -> int:
    """A side in cells, moved into ``cell_range``."""
    low, high = cell_range(players)
    return min(max(int(cells), low), high)


def map_size(spec: MapSpec) -> tuple[int, int]:
    if spec.size:
        return spec.size
    return _AUTO_SIZE[min(max(spec.players, 2), 8)]


def _layout(spec: MapSpec) -> str:
    layout = spec.layout
    if layout == "auto":
        layout = "corners" if spec.players in (2, 4) else "circle"
    if layout in ("corners", "sides") and spec.players not in (2, 4):
        layout = "circle"
    return layout


def start_angles(spec: MapSpec) -> list[float]:
    """Direction of each start from the map centre, in degrees."""
    first = {"corners": 225.0, "sides": 180.0, "circle": 90.0}[_layout(spec)]
    return [first + i * 360.0 / spec.players for i in range(spec.players)]


def ring_point(spec: MapSpec, angle: float, scale: float = 1.0) -> tuple[float, float]:
    """Point on the ring of the start positions, in a direction from the centre."""
    width, height = map_size(spec)
    cx, cy = width / 2.0, height / 2.0
    # Real maps keep a start 300 to 600 world units away from the map edge.
    margin = max(32.0, min(width, height) * 0.17)
    rx, ry = (cx - margin) * scale, (cy - margin) * scale
    dx, dy = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    if _layout(spec) == "circle":
        return cx + rx * dx, cy + ry * dy
    # Corners and sides: the ring is a box, so that a corner start is in a corner.
    reach = min(rx / abs(dx) if abs(dx) > 1e-6 else 1e9, ry / abs(dy) if abs(dy) > 1e-6 else 1e9)
    return cx + dx * reach, cy + dy * reach


def start_positions(spec: MapSpec) -> list[tuple[float, float]]:
    """Start positions in cells, placed evenly around the map centre."""
    return [ring_point(spec, angle) for angle in start_angles(spec)]


def symmetry_order(spec: MapSpec) -> int:
    """How many times a feature is repeated around the centre."""
    if not spec.mirror:
        return 1
    width, height = map_size(spec)
    if width == height:
        return spec.players
    return 2 if spec.players % 2 == 0 else 1


def _rotations(spec: MapSpec, x: float, y: float, unique: bool = True) -> list[tuple[float, float]]:
    """A point in cells, repeated for every player by a turn around the centre.

    With ``unique``, turns that give the same point again are left out.
    """
    width, height = map_size(spec)
    order = symmetry_order(spec)
    cx, cy = width / 2.0, height / 2.0
    points: list[tuple[float, float]] = []
    for i in range(order):
        angle = 2.0 * math.pi * i / order
        dx, dy = x - cx, y - cy
        px = cx + dx * math.cos(angle) - dy * math.sin(angle)
        py = cy + dx * math.sin(angle) + dy * math.cos(angle)
        if not unique or not any(math.hypot(px - qx, py - qy) < 1.0 for qx, qy in points):
            points.append((px, py))
    return points


def _line_rotations(
    spec: MapSpec, x1: float, y1: float, x2: float, y2: float,
) -> list[tuple[float, float, float, float]]:
    """A line in cells, repeated for every player. The same line is given once."""
    lines: list[tuple[float, float, float, float]] = []
    starts = _rotations(spec, x1, y1, unique=False)
    ends = _rotations(spec, x2, y2, unique=False)
    for (px, py), (qx, qy) in zip(starts, ends):
        same = any(
            (math.hypot(px - a, py - b) < 1.0 and math.hypot(qx - c, qy - d) < 1.0)
            or (math.hypot(px - c, py - d) < 1.0 and math.hypot(qx - a, qy - b) < 1.0)
            for a, b, c, d in lines
        )
        if not same:
            lines.append((px, py, qx, qy))
    return lines


# ── Build ──────────────────────────────────────────────────────────────────

def build_map(spec: MapSpec | dict) -> GeneratedMap:
    """Build a playable map from a spec and check it with the engine rules."""
    if isinstance(spec, dict):
        spec = MapSpec.from_dict(spec)
    repairs: list[str] = []
    shapes = _SHAPE_TRIES if _has_free_shapes(spec) else 1

    def checked(maker: "_Maker", builder: MapBuilder) -> tuple[GeneratedMap, bool]:
        map_file = builder.build()
        issues = validate_map(map_file)
        good = not any(issue.code in _REPAIR_CODES for issue in issues)
        return GeneratedMap(map_file, builder.name, spec, issues, list(repairs), list(maker.problems)), good

    # First the spec as given, with each shape of its water and mountains. A
    # shape without a weak point wins; if each one has a weak point, the shape
    # with the fewest.
    weak: list[tuple[int, int, _Maker, MapBuilder]] = []
    for shape in range(shapes):
        maker = _Maker(spec, 0, shape)
        builder = maker.make()
        if maker.problems and shapes > 1:
            weak.append((len(maker.problems), shape, maker, builder))
            continue
        generated, good = checked(maker, builder)
        if good:
            return generated
    for _, _, maker, builder in sorted(weak, key=lambda entry: entry[:2]):
        generated, good = checked(maker, builder)
        if good:
            return generated
    # Then the repairs: each level changes the terrain more.
    for level in (1, 2, 3):
        repairs.append(REPAIRS[level - 1])
        maker = _Maker(spec, level, 0)
        generated, good = checked(maker, maker.make())
        if good:
            return generated
    generated.repairs.append(REPAIRS[3])
    return generated


def _has_free_shapes(spec: MapSpec) -> bool:
    """True if the spec has a shape that the seed draws: a shore, a river, mountains."""
    return spec.edge in ("mountains", "sea") or any(
        feature.type in ("lake", "river", "mountains", "peak") or feature.rugged > 0
        for feature in spec.features
    )


def _make_builder(spec: MapSpec, repair_level: int = 0, shape: int = 0) -> MapBuilder:
    """The builder with everything of the map in it, before ``build``."""
    return _Maker(spec, repair_level, shape).make()


class _Places:
    """Circles on the map that are found fast: the room of each building, the dots of a road."""

    def __init__(self, cell: float = 16.0):
        self._cell = cell
        self._buckets: dict[tuple[int, int], list[tuple[float, float, float]]] = {}
        self._largest = 0.0

    def add(self, x: float, y: float, room: float = 0.0) -> None:
        key = (int(x // self._cell), int(y // self._cell))
        self._buckets.setdefault(key, []).append((x, y, room))
        self._largest = max(self._largest, room)

    def touches(self, x: float, y: float, margin: float) -> bool:
        """True if a circle is nearer than its room and ``margin``."""
        reach = margin + self._largest
        cell = self._cell
        buckets = self._buckets
        for by in range(int((y - reach) // cell), int((y + reach) // cell) + 1):
            for bx in range(int((x - reach) // cell), int((x + reach) // cell) + 1):
                for ox, oy, room in buckets.get((bx, by), ()):
                    if math.hypot(x - ox, y - oy) < room + margin:
                        return True
        return False


class _Maker:
    """Makes one map from a spec: the terrain, the buildings on it, the details."""

    def __init__(self, spec: MapSpec, repair_level: int = 0, shape: int = 0):
        self.spec = spec
        self.level = repair_level
        self.width, self.height = map_size(spec)
        self.cx, self.cy = self.width / 2.0, self.height / 2.0
        self.scale = min(self.width, self.height)
        self.order = symmetry_order(spec)
        self._turns = [
            (math.cos(TWO_PI * k / self.order), math.sin(TWO_PI * k / self.order)) for k in range(self.order)
        ]
        self.starts = start_positions(spec)
        self.home = self.starts[0]
        self.palette = themes.palette(spec.theme)
        # Three sources of chance, so that a change in one part of the map
        # leaves the other parts as they are.
        self.rng = random.Random(spec.seed)                                # plants, rocks, small things
        self.shapes = random.Random(spec.seed * 7919 + shape * 104729 + 13)   # shores, rivers, mountains
        self.look = random.Random(spec.seed * 31 + 7)                      # which textures, trees and roads

        weather = Weather.SNOWY if spec.theme == "snow" else Weather.NORMAL
        self.builder = MapBuilder(spec.name, size=(self.width, self.height), weather=weather)
        self.builder.set_terrain(THEMES[spec.theme])
        self.textures = self.look.choice(self.palette.grounds)
        self.builder.set_terrain(self.textures[0])
        self.builder.set_lighting(TIMES[spec.time_of_day])
        self.builder.set_base_elevation(spec.base_height)

        # Repair level 2 keeps the shape of the land, but every slope is gentle,
        # no wall stops a unit and there is no water.
        self.factor = {0: 1.0, 1: 1.0, 2: 0.5}.get(repair_level, 0.0)
        self.walls = repair_level < 2
        self.wet = repair_level < 2 and (
            spec.edge == "sea" or any(feature.type in ("lake", "river") for feature in spec.features)
        )
        self.ground: Ground | None = None
        self.problems: list[str] = []      # why this shape of the map is not a good one

        self.taken = _Places()             # the room of every building
        self.road_dots = _Places(8.0)      # points along the roads
        self.docks: list[tuple[float, float]] = []
        self.expansions: list[tuple[float, float]] = []   # the far supply docks of the first player
        # Where no building may stand: the walls, and the ways through them.
        self.rims: list[tuple[float, float, float, float]] = []            # centre, inner and outer radius
        self.lines: list[tuple[float, float, float, float, float]] = []    # start, end, half width
        self.forests: list[tuple[float, float, float, float]] = []
        self.rock_fields: list[tuple[float, float, float, float]] = []
        self.villages: list[tuple[int, Feature]] = []
        self.tech: list[tuple[str, float, float]] = []
        self.extra_supplies: list[tuple[float, float]] = []
        self.fords: list[tuple[tuple[float, float], tuple[float, float]]] = []
        self.main_roads: list[list[tuple[float, float]]] = []
        self.pads: list[tuple[float, float, float]] = []      # worn ground: centre and radius
        self.high_ground = False
        self.outline: list[float] | None = None               # the land inside a sea or a mountain rim
        # A base needs the land around it: water and mountains stay this far from a start.
        self.home_room = self.builder.base_radius + 14.0

    def make(self) -> MapBuilder:
        self._terrain()
        self._survey()
        self._bases()
        self._roads()
        self._buildings()
        self._scenery()
        self._paint()
        self._repair_ramps()
        return self.builder

    # ── places ──

    def _turned(self, x: float, y: float, k: int) -> tuple[float, float]:
        """A place after ``k`` steps of the turn that takes each player to the next."""
        if k == 0:
            return x, y
        cos, sin = self._turns[k % self.order]
        dx, dy = x - self.cx, y - self.cy
        return self.cx + dx * cos - dy * sin, self.cy + dx * sin + dy * cos

    def _copies(self, x: float, y: float) -> list[tuple[float, float, int]]:
        """A place and its copies for the other players, each with the number of its turn.

        A place so near the map centre that its copies would touch is one
        place: the centre itself, which is the same for every player.
        """
        order = self.order
        if order < 2:
            return [(x, y, 0)]
        if 2.0 * math.hypot(x - self.cx, y - self.cy) * math.sin(math.pi / order) < 1.0:
            return [(self.cx, self.cy, 0)]
        return [(*self._turned(x, y, k), k) for k in range(order)]

    def _turned_line(self, points: list[tuple[float, float]], k: int) -> list[tuple[float, float]]:
        return [self._turned(x, y, k) for x, y in points]

    def _line_turns(self, a: tuple[float, float], b: tuple[float, float]) -> list[int]:
        """The turns that give each copy of the line from ``a`` to ``b`` once."""
        seen: list[tuple[tuple[float, float], tuple[float, float]]] = []
        turns: list[int] = []

        def near(p: tuple[float, float], q: tuple[float, float]) -> bool:
            return math.hypot(p[0] - q[0], p[1] - q[1]) < 1.0

        for k in range(self.order):
            p, q = self._turned(*a, k), self._turned(*b, k)
            if not any((near(p, s) and near(q, t)) or (near(p, t) and near(q, s)) for s, t in seen):
                seen.append((p, q))
                turns.append(k)
        return turns

    def _degrees(self, k: int) -> float:
        return 360.0 * k / self.order

    def _inside(self, x: float, y: float, margin: float) -> bool:
        return margin <= x <= self.width - margin and margin <= y <= self.height - margin

    def _through_centre(self, a: tuple[float, float], b: tuple[float, float]) -> bool:
        """True for a line that a half turn puts on itself: it goes through the map centre."""
        middle = ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0)
        return (
            self.order % 2 == 0
            and math.hypot(middle[0] - self.cx, middle[1] - self.cy) < 1.5
            and math.hypot(b[0] - a[0], b[1] - a[1]) > 16.0
        )

    def _wavy(self, a: tuple[float, float], b: tuple[float, float], swing: float) -> list[tuple[float, float]]:
        """A line from ``a`` to ``b`` that swings like a river. It is fair for the players."""
        if self._through_centre(a, b):
            # One half from the centre, and the same half turned for the other side.
            centre = (self.cx, self.cy)
            half = landscape.wavy_line(self.shapes, centre, b, swing)
            mirror = [(2.0 * self.cx - x, 2.0 * self.cy - y) for x, y in reversed(half[1:])]
            return mirror + half
        return landscape.wavy_line(self.shapes, a, b, swing)

    def _run_off(self, line: list[tuple[float, float]]) -> list[tuple[float, float]]:
        """The line, made longer where it ends at the map edge: it leaves the map there."""
        if len(line) < 2:
            return line
        reach = self.builder.border + 16.0
        result = list(line)
        for end, other, at_end in ((line[-1], line[0], True), (line[0], line[-1], False)):
            near_edge = min(end[0], end[1], self.width - end[0], self.height - end[1]) <= 2.5
            length = math.hypot(end[0] - other[0], end[1] - other[1])
            if near_edge and length > 1.0:
                ux, uy = (end[0] - other[0]) / length, (end[1] - other[1]) / length
                point = (end[0] + ux * reach, end[1] + uy * reach)
                if at_end:
                    result.append(point)
                else:
                    result.insert(0, point)
        return result

    def _land_share(self, line: list[tuple[float, float]]) -> float:
        """The share of a line, from its start, that lies on the land inside the sea or the mountain rim."""
        table = self.outline
        if not table or len(line) < 2:
            return 1.0
        total = landscape.line_length(line)
        if total < 1.0:
            return 1.0
        steps = max(2, int(total / 2.0))
        for i in range(steps + 1):
            x, y, _, _ = landscape.point_along(line, i / steps)
            dx, dy = x - self.cx, y - self.cy
            # Stay off the beach and the foot of the mountains.
            if math.hypot(dx, dy) > landscape.outline_radius(table, dx, dy) - 8.0:
                return i / steps
        return 1.0

    def _base_gap(self, x: float, y: float) -> float:
        """How far a place is from the nearest start."""
        return min(math.hypot(x - sx, y - sy) for sx, sy in self.starts)

    def _line_gap(self, a: tuple[float, float], b: tuple[float, float]) -> float:
        """How far the line from ``a`` to ``b`` is from the nearest start."""
        return min(_line_distance(sx, sy, a[0], a[1], b[0], b[1]) for sx, sy in self.starts)

    def _shares(self, count: int, line: list[tuple[float, float]], symmetric: bool) -> list[float]:
        """Where the fords or passes of a line are, as shares of its length. They are on the land."""
        count = min(max(count, 1), 3)
        if symmetric:
            # The line goes through the map centre: the land is its middle part.
            half = line[len(line) // 2:]
            land = self._land_share(half) if len(half) > 1 else 1.0
            reach = 1.0 if land >= 1.0 else land * 0.92
            shares = {1: [0.5], 2: [0.27, 0.73], 3: [0.2, 0.5, 0.8]}[count]
            return [0.5 + (share - 0.5) * reach for share in shares]
        shares = {1: [0.5], 2: [0.3, 0.72], 3: [0.2, 0.5, 0.8]}[count]
        land = self._land_share(line)
        if land < 1.0:
            # The far end of the line is in the sea or in the mountains.
            shares = [share * land * 0.92 for share in shares]
        return [share + self.shapes.uniform(-0.04, 0.04) for share in shares]

    # ── 1 and 2: the land and the water ──

    def _terrain(self) -> None:
        spec, builder = self.spec, self.builder
        width, height, scale = self.width, self.height, self.scale
        cx, cy = self.cx, self.cy
        factor, walls = self.factor, self.walls
        if self.wet:
            builder.set_water_level(max(3.0, spec.base_height - _WATER_BELOW_LAND))
        if spec.roughness > 0 and self.level < 3:
            # Soft hills, the same for every player.
            builder.add_relief(
                amplitude=1.0 + 6.0 * spec.roughness, scale=34.0 + 30.0 * spec.roughness,
                order=self.order, seed=spec.seed,
            )

        outline = self.outline = self._land_outline() if spec.edge in ("mountains", "sea") else None
        water: list[Feature] = []
        for index, feature in enumerate(spec.features):
            kind = feature.type
            fx, fy = feature.x * width, feature.y * height
            radius = feature.radius * scale
            if kind == "village":
                self.villages.append((index, feature))
            elif kind == "tech":
                self.tech.append((feature.kind, fx, fy))
            elif kind == "supply":
                self.extra_supplies.append((fx, fy))
            elif kind in ("lake", "river"):
                water.append(feature)
            elif kind == "forest":
                self.forests.extend((px, py, radius, feature.density) for px, py, _ in self._copies(fx, fy))
            elif kind == "rocks":
                self.rock_fields.extend((px, py, radius, feature.density) for px, py, _ in self._copies(fx, fy))
            elif not factor:
                continue
            elif kind == "hill":
                self._hill(feature)
            elif kind == "valley":
                depth = min(feature.height * factor, spec.base_height - 2.0)
                if depth > 0:
                    for px, py, _ in self._copies(fx, fy):
                        builder.add_valley((px, py), radius, depth)
            elif kind == "plateau":
                self._plateau(feature)
            elif kind == "ridge":
                self._ridge(feature)
            elif kind == "mountains":
                self._mountains(feature, index)
            elif kind == "peak":
                self._peak(feature, index)

        if spec.edge == "mountains" and factor and walls and outline:
            builder.add_mountain_rim(
                0.0, height=self.shapes.uniform(30.0, 40.0), edge_width=12.0, rough=0.3,
                seed=spec.seed + 71, outline=outline,
            )
            self.high_ground = True
        if not self.wet:
            return
        if spec.edge == "sea" and outline:
            builder.add_sea(0.0, depth=9.0, beach=self.shapes.uniform(8.0, 11.0), outline=outline)
        for feature in water:
            if feature.type == "lake":
                self._lake(feature)
            else:
                self._river(feature)
        for start, end in self.fords:
            # Wide enough for the largest vehicles, also where the ford is not
            # in line with the cells of the map.
            builder.add_ford(start, end, width=6.5)

    def _hill(self, feature: Feature) -> None:
        builder = self.builder
        fx, fy = feature.x * self.width, feature.y * self.height
        radius = feature.radius * self.scale
        top = feature.height * self.factor
        if not self.walls:
            top = min(top, radius * 3.0)
        if feature.rugged <= 0.0:
            for px, py, _ in self._copies(fx, fy):
                builder.add_hill((px, py), radius, top)
            return
        copies = self._copies(fx, fy)
        waves = landscape.lobes(self.shapes, self.order if len(copies) == 1 else 1, 3, 0.26 * feature.rugged)
        seed = self.shapes.randrange(1 << 30)
        for px, py, k in copies:
            builder.add_mound(
                (px, py), radius, top, waves=waves, turn=TWO_PI * k / self.order,
                rough=0.12 * feature.rugged if self.walls else 0.0, seed=seed,
            )

    def _plateau(self, feature: Feature) -> None:
        builder = self.builder
        cx, cy = self.cx, self.cy
        fx, fy = feature.x * self.width, feature.y * self.height
        radius = feature.radius * self.scale
        top = feature.height * self.factor
        copies = self._copies(fx, fy)
        if not self.walls:
            for px, py, _ in copies:
                builder.add_plateau((px, py), radius, top, edge_width=max(4.0, top / 4.0))
            return
        # The side is a cliff: only the ramps lead up.
        edge = max(2.0, top / 9.0)
        waves = ()
        if feature.rugged > 0.0:
            waves = landscape.lobes(self.shapes, self.order if len(copies) == 1 else 1, 3, 0.2 * feature.rugged)
        for px, py, k in copies:
            turn = TWO_PI * k / self.order
            if waves:
                table = landscape.outline(radius, waves, turn)
                builder.add_mesa((px, py), radius, top, edge_width=edge, waves=waves, turn=turn, cliff=True)
            else:
                table = None
                builder.add_plateau((px, py), radius, top, edge_width=edge, cliff=True)
                self.rims.append((px, py, radius - edge, radius))
            # Ways up. A plateau in the middle has one for each base; another
            # plateau has its first way up on the side of the map centre.
            if math.hypot(px - cx, py - cy) < 2.0:
                first = math.atan2(self.starts[0][1] - py, self.starts[0][0] - px)
            else:
                first = math.atan2(cy - py, cx - px)
            # A ramp is short: it cuts a notch in the side and runs out on the
            # ground below, so the plateau keeps its shape. It climbs 1.6
            # world units for each cell at most.
            length = max(9.0, top / 1.6)
            for i in range(feature.ramps):
                angle = first + TWO_PI * i / feature.ramps
                dx, dy = math.cos(angle), math.sin(angle)
                side = landscape.outline_radius(table, dx, dy) if table else radius
                high = max(side * 0.45, side - edge - length * 0.45)
                foot = side + length * 0.55
                sx, sy = px + dx * high, py + dy * high
                ex, ey = px + dx * foot, py + dy * foot
                builder.add_ramp((sx, sy), (ex, ey), width=4.0)
                # Keep the ramp free.
                self.lines.append((sx, sy, ex, ey, 4.0))

    def _ridge(self, feature: Feature) -> None:
        builder = self.builder
        spec = self.spec
        fx, fy = feature.x * self.width, feature.y * self.height
        x2, y2 = feature.x2 * self.width, feature.y2 * self.height
        for px, py, qx, qy in _line_rotations(spec, fx, fy, x2, y2):
            top = feature.height * self.factor
            half = max(3.0, feature.width * self.scale)
            if not self.walls:
                builder.add_ridge((px, py), (qx, qy), min(top, half * 4.5), width=half)
                continue
            # A wall of rock: no unit can cross it.
            builder.add_ridge((px, py), (qx, qy), top, width=half, cliff=True)
            self.lines.append((px, py, qx, qy, half))
            # A gap in the middle keeps both sides connected.
            mx, my = (px + qx) / 2.0, (py + qy) / 2.0
            nx, ny = -(qy - py), qx - px
            length = math.hypot(nx, ny)
            if length < 1.0:
                continue
            reach = half + 9.0
            gap = (
                mx - nx / length * reach, my - ny / length * reach,
                mx + nx / length * reach, my + ny / length * reach,
            )
            builder.add_ramp(gap[:2], gap[2:], width=7.0)
            self.lines.append((*gap, 7.0))

    def _mountains(self, feature: Feature, index: int) -> None:
        """A chain of mountains that no unit can cross, with passes."""
        builder = self.builder
        a = (feature.x * self.width, feature.y * self.height)
        b = (feature.x2 * self.width, feature.y2 * self.height)
        length = math.hypot(b[0] - a[0], b[1] - a[1])
        half = min(max(feature.width * self.scale, 5.0), 15.0)
        if length < 2.0 * half:
            self._peak(feature, index, radius=half * 1.8)
            return
        # A chain near a base is thinner and straighter. With no room, it is not there.
        room = self._line_gap(a, b) - (self.builder.base_radius + 12.0)
        if room < 8.0:
            return
        half = min(half, max(5.0, room * 0.5))
        top = max(feature.height, 18.0) * self.factor
        symmetric = self._through_centre(a, b)
        line = self._wavy(a, b, min(length * 0.12, half * 1.6, max(0.0, room - half * 1.3)))
        total = landscape.line_length(line)
        seed = self.shapes.randrange(1 << 30)
        turns = self._line_turns(a, b)
        self.high_ground = True

        if not self.walls:
            # Low hills that units can cross.
            points = self._run_off(landscape.resample(line, 7.0))
            for k in turns:
                builder.add_mountains(
                    self._turned_line(points, k), min(top, half * 2.5), width=half, rough=0.0, impassable=False,
                )
            return

        # The passes cut the chain into pieces. Units go around a short chain.
        gap = 18.0 + 0.5 * half
        on_land = length * self._land_share(line)
        # A short chain has one pass too: units do not have to go around it.
        passes = feature.ramps if symmetric else min(feature.ramps, 0 if on_land < 36.0 else 1 if on_land < 150.0 else 2)
        shares = self._shares(passes, line, symmetric) if passes > 0 else []
        cuts = sorted(share * total for share in shares)
        pieces: list[tuple[float, float, bool, bool]] = []     # from, to, open start, open end
        at = 0.0
        open_start = False
        for cut in cuts:
            if cut - gap / 2.0 - at >= half:
                pieces.append((at, cut - gap / 2.0, open_start, True))
            at, open_start = cut + gap / 2.0, True
        if total - at >= half:
            pieces.append((at, total, open_start, False))

        for number, (begin, end, taper_begin, taper_end) in enumerate(pieces):
            steps = max(2, int((end - begin) / 6.0))
            points, strengths, widths = [], [], []
            for i in range(steps + 1):
                t = i / steps
                x, y, _, _ = landscape.point_along(line, (begin + (end - begin) * t) / total)
                points.append((x, y))
                # A piece is low at a pass and high between two passes.
                strength = 0.65 + 0.4 * math.sin(math.pi * t) + self.shapes.uniform(-0.2, 0.2)
                if taper_begin:
                    strength *= min(1.0, 0.35 + 2.2 * t)
                if taper_end:
                    strength *= min(1.0, 0.35 + 2.2 * (1.0 - t))
                strengths.append(strength)
                widths.append(half * self.shapes.uniform(0.7, 1.3))
            if number == len(pieces) - 1:
                longer = self._run_off([line[0], points[-1]])
                if len(longer) > 2 and longer[-1] != points[-1]:
                    points.append(longer[-1])
                    strengths.append(strengths[-1])
                    widths.append(widths[-1])
            if number == 0:
                longer = self._run_off([points[0], line[-1]])
                if len(longer) > 2 and longer[0] != points[0]:
                    points.insert(0, longer[0])
                    strengths.insert(0, strengths[0])
                    widths.insert(0, widths[0])
            for k in turns:
                builder.add_mountains(
                    self._turned_line(points, k), top, width=widths, strengths=strengths,
                    rough=0.35, seed=seed + number, impassable=True,
                )
        for cut in cuts:
            x, y, ux, uy = landscape.point_along(line, cut / total)
            reach = half + 7.0
            first, second = (x + uy * reach, y - ux * reach), (x - uy * reach, y + ux * reach)
            for k in turns:
                start, end = self._turned(*first, k), self._turned(*second, k)
                # An even way through the pass, whatever the two ends of the chain did.
                builder.add_ramp(start, end, width=7.0)
                self.lines.append((*start, *end, 8.0))

    def _peak(self, feature: Feature, index: int, radius: float | None = None) -> None:
        """A mountain on its own: no unit can cross its higher part."""
        builder = self.builder
        fx, fy = feature.x * self.width, feature.y * self.height
        radius = radius or min(max(feature.radius * self.scale, 8.0), 0.3 * self.scale)
        top = max(feature.height, 18.0) * self.factor
        copies = self._copies(fx, fy)
        # A mountain near a base is smaller. With no room, it is not there.
        limit = (min(self._base_gap(px, py) for px, py, _ in copies) - self.builder.base_radius - 12.0) / 1.3
        if limit < 7.0:
            return
        radius = min(radius, limit)
        seed = self.shapes.randrange(1 << 30)
        self.high_ground = True
        if len(copies) == 1 and self.order > 1 and self.walls:
            # A mountain in the middle is the same from every base. One round
            # shape would look like a star: it is a group of peaks.
            shapes = self.shapes
            builder.add_mound(
                (fx, fy), radius * 0.6, top, waves=landscape.lobes(shapes, self.order, 2, 0.08),
                rough=0.3, seed=seed, impassable=True,
            )
            for ring, (share, size) in enumerate(((0.5, 0.52), (0.72, 0.3))):
                turn = shapes.uniform(0.0, TWO_PI)
                waves = landscape.lobes(shapes, 1, 3, 0.26)
                ring_height = top * shapes.uniform(0.75, 1.0)
                x, y = fx + math.cos(turn) * radius * share, fy + math.sin(turn) * radius * share
                for px, py, k in self._copies(x, y):
                    builder.add_mound(
                        (px, py), radius * size, ring_height, waves=waves,
                        turn=TWO_PI * k / self.order, rough=0.3, seed=seed + 1 + ring, impassable=True,
                    )
            return
        waves = landscape.lobes(self.shapes, self.order if len(copies) == 1 else 1, 3, 0.26)
        for px, py, k in copies:
            if self.walls:
                builder.add_mound(
                    (px, py), radius, top, waves=waves, turn=TWO_PI * k / self.order,
                    rough=0.3, seed=seed, impassable=True,
                )
            else:
                builder.add_mound(
                    (px, py), radius, min(top, radius * 2.0), waves=waves, turn=TWO_PI * k / self.order,
                )

    def _lake(self, feature: Feature) -> None:
        builder = self.builder
        fx, fy = feature.x * self.width, feature.y * self.height
        radius = min(max(feature.radius * self.scale, 6.0), 0.3 * self.scale)
        depth = min(max(feature.height, 4.0), 14.0)
        copies = self._copies(fx, fy)
        # A lake near a base is smaller. With no room, it is not there.
        limit = (min(self._base_gap(px, py) for px, py, _ in copies) - self.home_room - 4.0) / 1.3
        if limit < 6.0:
            return
        radius = min(radius, limit)
        bank = min(max(radius * 0.35, 4.0), 7.0)
        shapes = self.shapes
        if len(copies) == 1 and self.order > 2 and radius >= 14.0:
            # A lake in the middle is the same from every base. One round
            # shape would look like a star: it is a lake with bays.
            builder.add_lake(
                (fx, fy), radius * 0.74, depth=depth, bank=bank, waves=landscape.lobes(shapes, self.order, 2, 0.07),
            )
            turn = shapes.uniform(0.0, TWO_PI)
            waves = landscape.lobes(shapes, 1, 3, 0.24)
            x, y = fx + math.cos(turn) * radius * 0.62, fy + math.sin(turn) * radius * 0.62
            for px, py, k in self._copies(x, y):
                builder.add_lake(
                    (px, py), radius * 0.4, depth=depth, bank=bank, waves=waves, turn=TWO_PI * k / self.order,
                )
            return
        waves = landscape.lobes(shapes, self.order if len(copies) == 1 else 1, 3, 0.2)
        for px, py, k in copies:
            builder.add_lake((px, py), radius, depth=depth, bank=bank, waves=waves, turn=TWO_PI * k / self.order)

    def _river(self, feature: Feature) -> None:
        builder = self.builder
        a = (feature.x * self.width, feature.y * self.height)
        b = (feature.x2 * self.width, feature.y2 * self.height)
        length = math.hypot(b[0] - a[0], b[1] - a[1])
        if length < 12.0:
            return
        half = min(max(feature.width * self.scale, 2.5), 7.0)
        depth = min(max(feature.height, 4.0), 12.0)
        bank = 4.0
        # A river near a base is thinner and straighter. With no room, it is not there.
        room = self._line_gap(a, b) - self.home_room
        if room < 7.0:
            return
        half = min(half, max(2.5, room * 0.3))
        symmetric = self._through_centre(a, b)
        line = self._wavy(a, b, min(length * 0.16, 22.0, max(0.0, room - half * 1.3 - bank)))
        points = self._run_off(line)
        # A river gets wider on its way. One that goes through the middle of
        # the map is the same for both sides.
        last = max(1, len(points) - 1)
        widths = [half * (1.0 if symmetric else 0.8 + 0.5 * i / last) for i in range(len(points))]
        turns = self._line_turns(a, b)
        for k in turns:
            builder.add_river(self._turned_line(points, k), width=widths, depth=depth, bank=bank)
        total = landscape.line_length(line)
        # A short river has one ford: more would leave no river.
        on_land = length * self._land_share(line)
        fords = feature.ramps if symmetric else min(feature.ramps, 1 if on_land < 120.0 else 2 if on_land < 220.0 else 3)
        reach = half * 1.3 + bank + 4.0
        for share in self._shares(fords, line, symmetric):
            x, y, ux, uy = landscape.point_along(line, share)
            first, second = (x + uy * reach, y - ux * reach), (x - uy * reach, y + ux * reach)
            for k in turns:
                start, end = self._turned(*first, k), self._turned(*second, k)
                self.fords.append((start, end))
                self.lines.append((*start, *end, 8.0))

    def _land_outline(self) -> list[float]:
        """The outline of the land: it reaches out to every base and has a bay between two bases."""
        spec, shapes = self.spec, self.shapes
        order = self.order
        inset = 7.0 if spec.edge == "sea" else 12.0
        strength = shapes.uniform(0.09, 0.15) if spec.edge == "sea" else shapes.uniform(0.07, 0.12)
        if order >= 2:
            front = math.radians(start_angles(spec)[0])
            first = min(strength, 0.7 / order)
            waves = [(order, first, math.pi / 2.0 - order * front)]
            for i in (2, 3):
                number = order * i
                waves.append((number, min(strength * shapes.uniform(0.2, 0.45), 0.5 / number), shapes.uniform(0.0, TWO_PI)))
        else:
            waves = list(landscape.lobes(shapes, 1, 3, strength))
            first = strength
        grow = 1.0 + first
        half_w, half_h = (self.cx - inset) / grow, (self.cy - inset) / grow
        if _layout(spec) != "circle":
            table = landscape.box_outline(half_w, half_h, power=5.0, waves=tuple(waves))
        elif self.width == self.height:
            table = landscape.outline(half_w, tuple(waves))
        else:
            table = landscape.box_outline(half_w, half_h, power=2.6, waves=tuple(waves))
        return self._land_at_bases(table, self.builder.base_radius + (26.0 if spec.edge == "sea" else 22.0))

    def _land_at_bases(self, table: list[float], clear: float) -> list[float]:
        """Move the outline of the land out where a base is: a circle of ``clear`` cells around each start is land."""
        steps = len(table)

        def reach_out() -> None:
            for sx, sy in self.starts:
                dx, dy = sx - self.cx, sy - self.cy
                distance = math.hypot(dx, dy)
                if distance <= clear:
                    continue
                facing = math.atan2(dy, dx)
                spread = math.asin(clear / distance)
                first = int(math.floor((facing - spread) * steps / TWO_PI))
                last = int(math.ceil((facing + spread) * steps / TWO_PI))
                for i in range(first, last + 1):
                    across = distance * math.sin(TWO_PI * i / steps - facing)
                    inside = clear * clear - across * across
                    if inside > 0.0:
                        need = distance * math.cos(TWO_PI * i / steps - facing) + math.sqrt(inside)
                        if table[i % steps] < need:
                            table[i % steps] = need

        reach_out()
        # A soft line from the land of a base to the coast beside it.
        window = 8
        soft = []
        for i in range(steps):
            soft.append(sum(table[(i + j) % steps] for j in range(-window, window + 1)) / (2 * window + 1))
        table[:] = soft
        reach_out()
        return table

    # ── 3: the finished terrain ──

    def _survey(self) -> None:
        builder = self.builder
        builder.add_skirmish_players(self.spec.players, self.starts)
        self.ground = ground = builder.survey()
        if self.level > 0:
            return
        reach = int(builder.base_radius) + 8
        for sx, sy in self.starts:
            if ground.water_near(sx, sy, reach):
                self.problems.append("a base is at the water")
            elif not ground.connected((sx, sy), self.home):
                self.problems.append("a base is cut off")

    def _site(self, x: float, y: float, room: float, care: int) -> bool:
        """True if the real ground at a place can take a building."""
        ground = self.ground
        if ground is None or care <= 0:
            return True
        if not ground.is_free(x, y, room + 2.0):
            return False
        reach = max(2, int(room))
        if ground.slope_at(x, y, reach) > 2.0 + 0.9 * reach:
            return False
        return care < 2 or ground.on_main_land(x, y, self.home)

    def _off_the_walls(self, x: float, y: float, room: float) -> bool:
        if any(
            inner - room - 2.0 < math.hypot(x - ox, y - oy) < outer + room + 2.0
            for ox, oy, inner, outer in self.rims
        ):
            return False
        return all(
            _line_distance(x, y, ax, ay, bx, by) >= half + room + 1.0 for ax, ay, bx, by, half in self.lines
        )

    def _is_free(self, x: float, y: float, room: float, care: int) -> bool:
        """Is the place free for every player? The copies must not touch each other.

        ``care`` 2 asks for good ground that units reach from the first base,
        1 for ground without water and cliffs, 0 for the plan of the map only.
        """
        points = self._copies(x, y)
        for i, (px, py, _) in enumerate(points):
            if not self._inside(px, py, room + 4.0) or not self._off_the_walls(px, py, room):
                return False
            if self.taken.touches(px, py, room + 3.0) or self.road_dots.touches(px, py, room + 2.5):
                return False
            if any(math.hypot(px - qx, py - qy) < 2.0 * room + 3.0 for qx, qy, _ in points[i + 1:]):
                return False
            if not self._site(px, py, room, care):
                return False
        return True

    @property
    def _most_care(self) -> int:
        # A repair cuts ways to the bases later: the ground need not be in reach now.
        return 2 if self.level == 0 else 1

    def _find(
        self, x: float, y: float, room: float, turn: float, rings: int, care: int,
    ) -> tuple[float, float] | None:
        """The free place nearest to (x, y); ``turn`` is the direction of the first try."""
        if self._is_free(x, y, room, care):
            return x, y
        for ring in range(1, rings + 1):
            for k in range(8):
                point = _keep_inside(
                    x + math.cos(turn + math.pi * k / 4.0) * ring * 5.0,
                    y + math.sin(turn + math.pi * k / 4.0) * ring * 5.0,
                    self.width, self.height, room + 4.0,
                )
                if self._is_free(point[0], point[1], room, care):
                    return point
        return None

    def _place(
        self, name: str, x: float, y: float, angle: float, room: float, turn: float = 0.0,
        needed: bool = True, rings: int = 8, must: bool = False,
    ) -> tuple[float, float] | None:
        """Put a building on flat ground, with a copy for every other player.

        If something is in the way, the building moves; ``turn`` is the
        direction of the first try. A building that is not ``needed`` is left
        out when no place is good. A ``needed`` building takes a place with
        less good ground then; if there is none, it is left out too, and the
        map has a weak point. A building that ``must`` exist goes to its
        place whatever the ground is. Returns the place of the first building.
        """
        x, y = _keep_inside(x, y, self.width, self.height, room + 4.0)
        spot = self._find(x, y, room, turn, rings, self._most_care)
        if spot is None:
            if not needed:
                return None
            self.problems.append(f"no good place for {name}")
            for care in range(self._most_care - 1, -1 if must else 0, -1):
                spot = self._find(x, y, room, turn, rings, care)
                if spot:
                    break
            if spot is None and not must:
                return None
        x, y = spot or (x, y)
        for px, py, k in self._copies(x, y):
            px, py = _keep_inside(px, py, self.width, self.height, room + 4.0)
            self.builder.flatten((px, py), room, blend=5.0)
            self.builder.add_object(name, (px, py), angle=angle + self._degrees(k))
            self.taken.add(px, py, room)
            if name == "SupplyDock":
                self.docks.append((px, py))
        return x, y

    def _small(self, name: str, x: float, y: float, angle: float, room: float = 1.5) -> bool:
        """Put a small thing on the ground as it is, with a copy for every other player."""
        ground = self.ground
        points = self._copies(x, y)
        for px, py, _ in points:
            if not self._inside(px, py, 3.0) or not self._off_the_walls(px, py, room):
                return False
            if self.taken.touches(px, py, room + 1.0) or self.road_dots.touches(px, py, room + 1.0):
                return False
            if ground is not None and not ground.is_free(px, py, room):
                return False
        for px, py, k in points:
            self.builder.add_object(name, (px, py), angle=angle + self._degrees(k), scenery=False)
            self.taken.add(px, py, room)
        return True

    # ── 4: the bases and the roads ──

    def _bases(self) -> None:
        spec = self.spec
        width, height = self.width, self.height
        cx, cy = self.cx, self.cy
        starts = self.starts
        for x, y in starts:
            self.taken.add(x, y, self.builder.base_radius)
            self.pads.append((x, y, self.look.uniform(7.0, 10.0)))

        # Distances come from real maps: the first supply dock is about 400 world
        # units from the start, the second one about 900, an oil derrick 500 to 750.
        nearest = min(
            math.hypot(ax - bx, ay - by)
            for i, (ax, ay) in enumerate(starts) for bx, by in starts[i + 1:]
        )
        # A fair map: a building for one player has a copy for every other player,
        # at the same place of their part of the map. The first players are
        # placed; the others are their copies.
        for sx, sy in starts[:max(1, spec.players // self.order)]:
            to_centre = math.atan2(cy - sy, cx - sx)
            ux, uy = math.cos(to_centre), math.sin(to_centre)      # to the map centre
            px, py = -uy, ux                                        # to the side
            # Use the side of the base with more room to the map edge.
            left = _room(sx + px * 30, sy + py * 30, width, height)
            right = _room(sx - px * 30, sy - py * 30, width, height)
            side = -1.0 if right > left + 1.0 else 1.0
            facing = math.degrees(to_centre)

            def at(along: float, across: float) -> tuple[float, float]:
                return sx + ux * along + px * side * across, sy + uy * along + py * side * across

            # The first supply dock sits beside the command center. On a map
            # with water or mountains, the first of these places that is free.
            dock = None
            flip = 1.0
            for along, across in ((15.0, 33.0), (15.0, -33.0), (-8.0, 36.0), (-8.0, -36.0), (30.0, 28.0), (30.0, -28.0)):
                if self._is_free(*at(along, across), 9.0, self._most_care):
                    dock = self._place("SupplyDock", *at(along, across), facing, 9.0, to_centre, must=True)
                    flip = 1.0 if across > 0 else -1.0
                    break
            if dock is None:
                # A base without a supply dock is no base.
                dock = self._place("SupplyDock", *at(15.0, 33.0), facing, 9.0, to_centre, rings=12, must=True)
            dock_x, dock_y = dock or at(15.0, 33.0)
            for x, y, _ in self._copies(dock_x, dock_y):
                self.pads.append((x, y, 6.0))

            def by_dock(along: float, across: float) -> tuple[float, float]:
                x = dock_x + ux * along + px * side * flip * across
                y = dock_y + uy * along + py * side * flip * across
                return _keep_inside(x, y, width, height, 5.0)

            for k in range(3):
                # Supply piles behind the dock, away from the command center. If
                # the map edge or a wall is there, they go in front of the dock.
                for pile_x, pile_y in (by_dock((k - 1) * 9.0, 12.0 + 2.0 * (k % 2)), by_dock((k - 1) * 12.0, -12.0)):
                    piles = self._copies(pile_x, pile_y)
                    if math.hypot(pile_x - dock_x, pile_y - dock_y) >= 9.0 and all(
                        self._inside(x, y, 5.0) and self._off_the_walls(x, y, 2.0)
                        and (self.ground is None or self.ground.is_free(x, y, 2.0))
                        for x, y, _ in piles
                    ):
                        for x, y, _ in piles:
                            self.builder.add_supply_pile((x, y), angle=self.rng.uniform(0, 360))
                            self.taken.add(x, y, 2.0)
                        break
            for k in range(spec.oil_per_player):
                self._place("TechOilDerrick", *(at(28.0, -30.0) if k == 0 else at(50.0, -12.0)), -45.0, 5.0, to_centre)
            if spec.supplies_per_player >= 2:
                # A place to expand to, on the other side of the base.
                reach = min(max(nearest * 0.42, 56.0), 80.0)
                turn = math.radians(-40.0)
                spot = self._place(
                    "SupplyDock", *at(reach * math.cos(turn), reach * math.sin(turn)), facing + 90, 9.0, to_centre,
                    rings=12,
                )
                if spot:
                    self.expansions.append(spot)
            if spec.supplies_per_player >= 3:
                reach = math.hypot(cx - sx, cy - sy) * 0.6
                spot = self._place("SupplyDock", *at(reach, 18.0), facing, 9.0, to_centre, rings=12)
                if spot:
                    self.expansions.append(spot)

    def _plan_ground(self) -> Ground:
        """The ground with the room of every building closed: a road goes around them."""
        ground = self.ground
        assert ground is not None
        cells = bytearray(ground.blocked)
        tw, th = ground.tw, ground.th
        full = b"\x01" * tw
        for bucket in self.taken._buckets.values():
            for x, y, room in bucket:
                if room >= self.builder.base_radius:
                    continue                    # a road goes into a base
                # The room of a building is larger than the building: a road can pass in it.
                reach = max(1, int(room * 0.6))
                gx, gy = ground.cell(x, y)
                lo, hi = max(0, gx - reach), min(tw - 1, gx + reach)
                for row in range(max(0, gy - reach), min(th - 1, gy + reach) + 1):
                    cells[row * tw + lo:row * tw + hi + 1] = full[:hi - lo + 1]
        return Ground(tw, th, ground.border, ground.heights, cells, ground.water)

    def _roads(self) -> None:
        """Roads between the bases. A road is a picture on the ground: it follows a way that units can go."""
        spec = self.spec
        if not spec.roads or self.level >= 3 or self.ground is None:
            return
        plan = self._plan_ground()
        players = spec.players
        starts = self.starts
        home = self.home
        centre = (self.cx, self.cy)
        flat = self.builder.base_radius
        kind = self.look.choice(self.palette.roads)
        track = self.look.choice(self.palette.tracks)
        style = self.look.choice(("ring", "ring", "star"))
        share = self.look.uniform(0.42, 0.6)

        def gate(start: tuple[float, float], toward: tuple[float, float]) -> tuple[float, float]:
            """Where a road leaves a base."""
            distance = math.hypot(toward[0] - start[0], toward[1] - start[1])
            if distance < flat:
                return start
            reach = flat - 6.0
            return start[0] + (toward[0] - start[0]) * reach / distance, start[1] + (toward[1] - start[1]) * reach / distance

        def way(a: tuple[float, float], b: tuple[float, float]) -> list[tuple[float, float]] | None:
            route = plan.route(a, b)
            if not route or len(route) < 2 or landscape.line_length(route) < 6.0:
                return None
            return _road_line(route)

        lines: list[list[tuple[float, float]]] = []
        centre_free = plan.is_free(centre[0], centre[1], 4.0)
        if self.order == players and style == "star" and players <= 4 and centre_free:
            # A road from each base to the middle of the map.
            spoke = way(gate(home, centre), centre)
            if spoke:
                spoke[-1] = centre
                for k in range(players):
                    line = self._turned_line(spoke, k)
                    line[-1] = centre
                    lines.append(line)
        elif self.order == players:
            # A ring around the middle, and a road from each base to the ring.
            reach = math.hypot(home[0] - centre[0], home[1] - centre[1]) * share
            ux, uy = (home[0] - centre[0]), (home[1] - centre[1])
            length = math.hypot(ux, uy) or 1.0
            node = plan.snap(centre[0] + ux / length * reach, centre[1] + uy / length * reach, home)
            spoke = piece = None
            if node:
                nodes = [_on_grid(self._turned(node[0], node[1], k)) for k in range(players)]
                spoke = way(gate(home, nodes[0]), nodes[0])
                piece = self._arc(plan, nodes[0], nodes[1], reach)
                straight = math.hypot(nodes[1][0] - nodes[0][0], nodes[1][1] - nodes[0][1])
                # With two players, the ring is two half circles.
                if piece and landscape.line_length(piece) > (1.5 if players > 2 else 2.0) * straight + 10.0:
                    piece = None
            if not (spoke and piece):
                # A river or mountains lie between two bases: the ring goes
                # from base to base, over the ford or through the pass.
                spoke = None
                nodes = [_on_grid(self._turned(*gate(home, centre), k)) for k in range(players)]
                piece = way(nodes[0], nodes[1])
            if piece:
                for k in range(players):
                    if spoke:
                        line = self._turned_line(spoke, k)
                        line[-1] = nodes[k]
                        lines.append(line)
                    line = self._turned_line(piece, k)
                    line[0], line[-1] = nodes[k], nodes[(k + 1) % players]
                    lines.append(line)
        if not lines:
            # From each base to the next one around the map.
            pairs = [(0, 1)] if players == 2 else [(i, (i + 1) % players) for i in range(players)]
            for first, second in pairs:
                a = gate(starts[first], starts[second] if players == 2 else centre)
                b = gate(starts[second], starts[first] if players == 2 else centre)
                line = way(a, b)
                if line:
                    lines.append(line)
        if sum(len(line) - 1 for line in lines) > 420:
            return
        for line in lines:
            self._lay_road(line, kind)
        self.main_roads = lines

        # A track from each far supply dock to the road.
        if not lines:
            return
        fair = self.order == players
        for x, y in self.expansions:
            vertex = min(
                (point for line in lines for point in line[1:-1]),
                key=lambda point: math.hypot(point[0] - x, point[1] - y), default=None,
            )
            if vertex is None:
                continue
            distance = math.hypot(vertex[0] - x, vertex[1] - y)
            if not 16.0 <= distance <= 70.0:
                continue
            begin = (x + (vertex[0] - x) * 12.0 / distance, y + (vertex[1] - y) * 12.0 / distance)
            line = way(begin, vertex)
            if not line or landscape.line_length(line) > 1.7 * distance + 12.0:
                continue
            line[-1] = vertex
            for k in (range(self.order) if fair else (0,)):
                self._lay_road(self._turned_line(line, k), track)

    def _arc(
        self, plan: Ground, first: tuple[float, float], second: tuple[float, float], reach: float,
    ) -> list[tuple[float, float]] | None:
        """A road from one point of the ring to the next. It goes around the middle, not straight."""
        cx, cy = self.cx, self.cy
        direct = plan.route(first, second)
        if not direct or len(direct) < 2:
            return None
        straight = math.hypot(second[0] - first[0], second[1] - first[1])
        if landscape.line_length(direct) > 1.12 * straight:
            # Something is in the way: the road goes around it as units do.
            return _road_line(direct) if landscape.line_length(direct) >= 6.0 else None
        begin = math.atan2(first[1] - cy, first[0] - cx)
        sweep = TWO_PI / self.order
        parts = {2: 4, 3: 3, 4: 3, 5: 2, 6: 2}.get(self.order, 1)
        stops = [first]
        for i in range(1, parts):
            angle = begin + sweep * i / parts
            x, y = cx + math.cos(angle) * reach, cy + math.sin(angle) * reach
            if plan.is_free(x, y, 4.0):
                stops.append((x, y))
        stops.append(second)
        route: list[tuple[float, float]] = [first]
        for a, b in zip(stops, stops[1:]):
            part = plan.route(a, b)
            if not part or len(part) < 2:
                return None
            route.extend(part[1:])
        if landscape.line_length(route) < 6.0:
            return None
        return _road_line(route)

    def _lay_road(self, line: list[tuple[float, float]], kind: str) -> None:
        self.builder.add_road(line, kind)
        for x, y in landscape.resample(line, 3.0):
            self.road_dots.add(x, y)

    # ── 5: the other buildings ──

    def _buildings(self) -> None:
        spec = self.spec
        cx, cy = self.cx, self.cy
        for name, x, y in self.tech:
            self._place(name, x, y, 0.0, 6.0)
        for x, y in self.extra_supplies:
            self._place("SupplyDock", x, y, 0.0, 8.0)
        if spec.center_tech and not any(math.hypot(x - cx, y - cy) < 12 for _, x, y in self.tech):
            name = "TechOilDerrick" if spec.players == 2 else "TechArtilleryPlatform"
            # In the middle. With a lake or a mountain there: around it, or not at all.
            self._place(name, cx, cy, 0.0, 6.0, turn=math.atan2(self.home[1] - cy, self.home[0] - cx),
                        needed=False, rings=18)
        for index, feature in self.villages:
            self._village(index, feature)

    def _village(self, index: int, feature: Feature) -> None:
        """Houses around a place. With a road near, the village stands along the road."""
        spec = self.spec
        plan = random.Random(spec.seed * 1009 + index)
        x, y = feature.x * self.width, feature.y * self.height
        radius = feature.radius * self.scale
        count = feature.count
        houses = list(self.palette.houses)
        kinds = plan.sample(houses, min(3, len(houses)))
        along_road = False
        keep_off = self.builder.base_radius + 22.0
        vertices = [
            point for line in self.main_roads for point in line
            if all(math.hypot(point[0] - sx, point[1] - sy) > keep_off for sx, sy in self.starts)
        ]
        if vertices:
            vertex = min(vertices, key=lambda point: math.hypot(point[0] - x, point[1] - y))
            if math.hypot(vertex[0] - x, vertex[1] - y) <= 0.3 * self.scale:
                x, y = vertex
                along_road = True
        if math.hypot(x - self.cx, y - self.cy) < 1.0:
            # A village in the middle is one village for all players.
            count = max(1, round(count / self.order))
        placed = 0
        for i in range(count):
            angle = TWO_PI * i / count + plan.uniform(-0.3, 0.3)
            dist = plan.uniform(7.0, 9.0 + radius * 0.6) if along_road else plan.uniform(0.3, 0.9) * radius
            name, room = plan.choice(kinds)
            facing = plan.choice((0.0, 90.0, 180.0, 270.0))
            spot = self._place(
                name, x + math.cos(angle) * dist, y + math.sin(angle) * dist, facing, room, needed=False, rings=4,
            )
            if not spot:
                continue
            placed += 1
            for _ in range(plan.randint(1, 3)):
                turn = plan.uniform(0.0, TWO_PI)
                reach = room + plan.uniform(1.5, 3.5)
                self._small(
                    plan.choice(self.palette.props), spot[0] + math.cos(turn) * reach,
                    spot[1] + math.sin(turn) * reach, plan.uniform(0.0, 360.0),
                )
        if placed:
            for px, py, _ in self._copies(x, y):
                self.pads.append((px, py, min(max(radius * 0.45, 6.0), 10.0)))

    # ── 6: plants, rocks, sounds and textures ──

    def _fits(
        self, x: float, y: float, room: float = 3.0, off_road: float = 2.2, edge: float = 2.0, around: bool = False,
    ) -> bool:
        """True where a plant or a rock can stand. The builder has the same rule for the ground.

        ``around`` is for the land around the playable area, where no unit goes.
        """
        ground = self.ground
        if not (0.0 <= x <= self.width and 0.0 <= y <= self.height):
            # Outside the playable area: the land that players see.
            return around and (ground is None or not (ground.is_water(x, y) or ground.slope_at(x, y, 1) > 7.0))
        if not around and not (edge < x < self.width - edge and edge < y < self.height - edge):
            return False
        if self.taken.touches(x, y, room) or self.road_dots.touches(x, y, off_road):
            return False
        keep_free = self.builder.base_radius * 0.8
        if any(math.hypot(x - sx, y - sy) < keep_free for sx, sy in self.starts):
            return False
        return ground is None or ground.is_free(x, y)

    def _clump(
        self, x: float, y: float, radius: float, count: int, names: tuple[str, ...],
    ) -> list[tuple[float, float, str, float]]:
        rng = self.rng
        things = []
        for _ in range(count):
            angle = rng.uniform(0, TWO_PI)
            dist = radius * math.sqrt(rng.random())
            things.append((x + math.cos(angle) * dist, y + math.sin(angle) * dist, rng.choice(names), rng.uniform(0, 360)))
        return things

    def _scenery(self) -> None:
        spec, rng = self.spec, self.rng
        palette = self.palette
        width, height = self.width, self.height
        order = self.order
        ground = self.ground
        area = width * height
        trees = self.look.choice(palette.trees)
        # Each entry is one clump: the plants or rocks that stay together or go together.
        clumps: list[list[tuple[float, float, str, float]]] = []

        def once(things: list[tuple[float, float, str, float]], room: float = 3.0, off_road: float = 2.2,
                 edge: float = 2.0, around: bool = False) -> None:
            clumps.append([thing for thing in things if self._fits(thing[0], thing[1], room, off_road, edge, around)])

        def for_all(things: list[tuple[float, float, str, float]]) -> None:
            """The same clump for every player."""
            turned = []
            for x, y, name, angle in things:
                for k in range(order):
                    px, py = self._turned(x, y, k)
                    if self._fits(px, py):
                        turned.append((px, py, name, angle + self._degrees(k)))
            clumps.append(turned)

        # Woods and rock fields of the spec. Their places are copies already.
        for x, y, radius, density in self.forests:
            once(self._clump(x, y, radius, int(8 + density * radius * radius * 0.4), palette.woods))
            once(self._clump(x, y, radius * 1.2, int(4 + density * radius), palette.bushes))
        for x, y, radius, density in self.rock_fields:
            once(self._clump(x, y, radius, int(3 + density * radius * 0.8), palette.rocks))

        if spec.trees > 0:
            # Small groups of trees over the whole map. A group has one or two kinds of tree.
            for _ in range(int(spec.trees * area / 950.0 / order) + 1):
                gx, gy = rng.uniform(8, width - 8), rng.uniform(8, height - 8)
                size = rng.uniform(4.0, 10.0)
                kinds = tuple(rng.sample(trees, min(2, len(trees))))
                for_all(self._clump(gx, gy, size, rng.randint(5, 13), kinds))
                for_all(self._clump(gx, gy, size * 1.3, rng.randint(2, 6), palette.bushes))
            for _ in range(int(spec.trees * area / 2600.0 / order)):
                for_all(self._clump(rng.uniform(4, width - 4), rng.uniform(4, height - 4), 5.0, rng.randint(1, 3), palette.bushes))
        if ground is not None and self.level < 3:
            # Rocks at the foot of a cliff, plants at the water.
            for _ in range(int(area / 420.0 / order)):
                x, y = rng.uniform(4, width - 4), rng.uniform(4, height - 4)
                if not ground.is_free(x, y):
                    continue
                if not ground.is_free(x, y, 3.0) and not ground.water_near(x, y, 4):
                    for_all(self._clump(x, y, 2.5, rng.randint(1, 3), palette.rocks))
                elif spec.trees > 0 and self.wet and ground.water_near(x, y, 6):
                    for_all(self._clump(x, y, 3.0, rng.randint(1, 3), trees))
                    for_all(self._clump(x, y, 3.5, rng.randint(1, 2), palette.bushes))

        if spec.edge == "forest" and self.level < 3:
            # Dense woods along the edge of the map, deeper in some places than in others.
            step = 6.0
            deep = min(18.0, self.scale * 0.07)
            for side in range(4):
                length = width if side < 2 else height
                for i in range(int(length / step) + 1):
                    along = i * step + rng.uniform(-2.0, 2.0)
                    reach = deep * (0.55 + 0.45 * math.sin(along / 23.0 + side * 1.7) ** 2)
                    for depth in (rng.uniform(1.0, reach * 0.5), rng.uniform(reach * 0.4, reach)):
                        x, y = {
                            0: (along, depth), 1: (along, height - depth), 2: (depth, along), 3: (width - depth, along),
                        }[side]
                        once(self._clump(x, y, 3.5, rng.randint(2, 4), palette.woods), room=4.0, off_road=3.0, edge=1.0)
        if spec.edge != "sea" and self.level < 3 and spec.trees > 0:
            # The land around the map is not bare.
            border = self.builder.border
            for _ in range(int((width + height) * 2 * border / 420.0 * (0.4 + spec.trees))):
                depth = rng.uniform(2.0, border - 8.0)
                side = rng.randrange(4)
                along = rng.uniform(-border * 0.8, (width if side < 2 else height) + border * 0.8)
                x, y = {
                    0: (along, -depth), 1: (along, height + depth), 2: (-depth, along), 3: (width + depth, along),
                }[side]
                once(self._clump(x, y, 4.0, rng.randint(2, 5), palette.woods), around=True)

        self._spread(clumps)
        self._sounds()

    def _spread(self, clumps: list[list[tuple[float, float, str, float]]]) -> None:
        """Add the clumps to the map. With more than the game can draw, leave whole clumps out."""
        clumps = [clump for clump in clumps if clump]
        keep = [True] * len(clumps)
        pick = random.Random(self.spec.seed * 53 + 11)
        for rocks, limit in ((False, _MAX_PLANTS), (True, _MAX_ROCKS)):
            group = [i for i, clump in enumerate(clumps) if clump[0][2].startswith(_ROCK_NAMES) == rocks]
            if sum(len(clumps[i]) for i in group) <= limit:
                continue
            pick.shuffle(group)
            total = 0
            for i in group:
                if total + len(clumps[i]) <= limit:
                    total += len(clumps[i])
                else:
                    keep[i] = False
        builder = self.builder
        for clump, kept in zip(clumps, keep):
            if kept:
                for x, y, name, angle in clump:
                    builder.add_object(name, (x, y), angle=angle)

    def _sounds(self) -> None:
        """Sounds of the land: wind, birds, water. The players hear them when they look at the place."""
        if self.level >= 3:
            return
        rng = self.rng
        width, height = self.width, self.height
        ground = self.ground
        order = self.order
        builder = self.builder
        count = min(max(int(width * height / 3200.0), 6), 40)
        water = themes.SEA_SOUNDS if self.spec.edge == "sea" else themes.LAKE_SOUNDS
        for _ in range(max(1, count // order)):
            x, y = rng.uniform(6, width - 6), rng.uniform(6, height - 6)
            name = rng.choice(self.palette.sounds)
            if self.wet and ground is not None and ground.water_near(x, y, 8):
                name = rng.choice(water)
            points = [self._turned(x, y, k) for k in range(order)]
            if all(1 < px < width - 1 and 1 < py < height - 1 for px, py in points):
                for px, py in points:
                    builder.add_object(name, (px, py), scenery=False)

    def _paint(self) -> None:
        spec, builder, look = self.spec, self.builder, self.look
        palette = self.palette
        _, large, small = self.textures
        order = self.order
        builder.paint_patches(large, coverage=look.uniform(0.28, 0.4), scale=look.uniform(20.0, 30.0), seed=spec.seed, order=order)
        builder.paint_patches(small, coverage=look.uniform(0.1, 0.18), scale=look.uniform(8.0, 13.0), seed=spec.seed + 1, order=order)
        # Worn ground under the bases, the supply docks and the villages.
        waves = landscape.lobes(look, 1, 3, 0.25)
        for x, y, radius in self.pads:
            builder.paint_shape(palette.dirt, (x, y), radius, waves=waves, turn=look.uniform(0.0, TWO_PI))
        if self.high_ground and self.level < 2:
            builder.paint_heights(palette.peak, spec.base_height + 20.0)
        if self.level < 3:
            builder.paint_slopes(palette.stone, 3.5, 6.0)
        builder.paint_cliffs(look.choice(palette.cliffs))
        if self.wet:
            builder.paint_shore(palette.shore, palette.bed, land=2, shallow=2)
            for start, end in self.fords:
                builder.paint_line(palette.dirt, [start, end], half_width=3.2)

    def _repair_ramps(self) -> None:
        if self.level < 1:
            return
        # Cut a way from every base to the centre, and from every supply dock
        # to the base next to it, through whatever is there. The bases get
        # their flat ground first: a ramp must end at the height of the base.
        # A ramp that is too steep is a cliff too, so each one has a limit:
        # the ground at its far end moves up or down to the ramp. A ramp
        # stays above the water.
        builder = self.builder
        cx, cy = self.cx, self.cy
        starts = self.starts
        flat = builder.base_radius

        def base_edge(sx: float, sy: float, x: float, y: float) -> tuple[float, float] | None:
            """The point at the edge of the base at (sx, sy), on the way to (x, y)."""
            distance = math.hypot(x - sx, y - sy)
            if distance <= flat + 2.0:
                return None
            return sx + (x - sx) * flat / distance, sy + (y - sy) * flat / distance

        for sx, sy in starts:
            builder.flatten((sx, sy), flat, blend=flat * 0.6)
        for sx, sy in starts:
            edge = base_edge(sx, sy, cx, cy)
            if edge:
                builder.add_ramp((cx, cy), edge, width=7.0, max_slope=_REPAIR_SLOPE, dry=True)
        for x, y in self.docks:
            sx, sy = min(starts, key=lambda start: math.hypot(start[0] - x, start[1] - y))
            edge = base_edge(sx, sy, x, y)
            if edge:
                builder.add_ramp((x, y), edge, width=6.0, max_slope=_REPAIR_SLOPE, dry=True)


def _on_grid(point: tuple[float, float]) -> tuple[float, float]:
    """The place on the grid of the roads: two roads join only at the same point."""
    return round(point[0] * 8.0) / 8.0, round(point[1] * 8.0) / 8.0


def _road_line(route: list[tuple[float, float]], spacing: float = 13.0) -> list[tuple[float, float]]:
    """The points of a road along a way: no sharp corner, no long piece."""
    points = landscape.resample(route, spacing)
    if len(points) > 2:
        # Cut each corner once.
        cut = [points[0]]
        for (ax, ay), (bx, by) in zip(points, points[1:]):
            cut.append((0.75 * ax + 0.25 * bx, 0.75 * ay + 0.25 * by))
            cut.append((0.25 * ax + 0.75 * bx, 0.25 * ay + 0.75 * by))
        cut.append(points[-1])
        points = cut
    # Leave out the points on a straight piece.
    line = [points[0]]
    for i in range(1, len(points) - 1):
        (ax, ay), (bx, by), (nx, ny) = line[-1], points[i], points[i + 1]
        turn = abs(math.atan2((bx - ax) * (ny - by) - (by - ay) * (nx - bx), (bx - ax) * (nx - bx) + (by - ay) * (ny - by)))
        if turn > 0.05 or math.hypot(nx - ax, ny - ay) > 16.0:
            line.append((bx, by))
    line.append(points[-1])
    return line


def unfair_buildings(generated: GeneratedMap) -> list[str]:
    """The buildings that the next player does not have at the same place.

    A fair map gives an empty list: a turn around the map centre, from one
    player to the next, puts every building on a building of the same kind.
    Plants, rocks and roads do not count. A map that is not mirrored has no
    copies to compare, so its list is empty too.
    """
    spec = generated.spec
    order = symmetry_order(spec)
    if order < 2:
        return []
    width, height = map_size(spec)
    cx, cy = width * MAP_XY_FACTOR / 2.0, height * MAP_XY_FACTOR / 2.0
    buildings = [
        (obj.name, obj.x, obj.y)
        for obj in generated.map_file.objects
        if not obj.is_waypoint and not obj.is_road_or_bridge and not is_scenery(obj.name)
    ]
    cos, sin = math.cos(2.0 * math.pi / order), math.sin(2.0 * math.pi / order)
    problems: list[str] = []
    for name, x, y in buildings:
        tx = cx + (x - cx) * cos - (y - cy) * sin
        ty = cy + (x - cx) * sin + (y - cy) * cos
        if not any(other == name and abs(ox - tx) <= 2.0 and abs(oy - ty) <= 2.0 for other, ox, oy in buildings):
            problems.append(
                f"{name} at ({x / MAP_XY_FACTOR:.0f}, {y / MAP_XY_FACTOR:.0f}) has no copy for the next player"
            )
    return problems


def _line_distance(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
    """Distance from a point to the line from a to b."""
    dx, dy = bx - ax, by - ay
    length2 = dx * dx + dy * dy
    t = 0.0 if length2 <= 0 else min(1.0, max(0.0, ((px - ax) * dx + (py - ay) * dy) / length2))
    return math.hypot(px - ax - dx * t, py - ay - dy * t)


def _room(x: float, y: float, width: int, height: int) -> float:
    return min(x, y, width - x, height - y)


def _keep_inside(x: float, y: float, width: int, height: int, margin: float) -> tuple[float, float]:
    return min(max(x, margin), width - margin), min(max(y, margin), height - margin)


# ── Specs from choices ─────────────────────────────────────────────────────

SIZES = ("small", "medium", "large")
GROUNDS = {"flat": 0.1, "rolling": 0.4, "hilly": 0.8}                  # roughness
MIDDLES = ("open", "hill", "plateau", "valley", "lake", "mountain")
TREE_AMOUNTS = {"none": 0.0, "few": 0.2, "some": 0.4, "many": 0.9}


@dataclass
class MapOptions:
    """The choices of a person: the form of the GUI and the options of the CLI.

    There are no coordinates here. ``spec_from_options`` puts each feature in
    a place that is fair for every player.
    """

    name: str = ""                  # empty: a name from the choices
    players: int = 2                # 2..8
    theme: str = "grass"            # a key of THEMES
    time_of_day: str = "afternoon"  # a key of TIMES
    size: str = "medium"            # small, medium, large: for the number of players
    cells: int = 0                  # > 0: a square map of this side in cells; replaces size
    layout: str = "auto"            # where the bases are: auto, corners, sides, circle
    ground: str = "rolling"         # flat, rolling, hilly
    middle: str = "hill"            # the centre of the map: open, hill, plateau, valley, lake, mountain
    edge: str = "open"              # around the land: open, forest, mountains, sea
    chokepoints: bool = False       # few ways between two bases: a wall with a gap, one ford, one pass
    mountains: bool = False         # mountains that no unit can cross, with passes
    river: bool = False             # rivers with fords
    lakes: bool = False             # lakes between the bases
    forests: bool = False           # woods between the bases
    rocks: bool = False             # rock fields between the bases
    village: bool = False           # civilian buildings that infantry can enter
    roads: bool = True              # roads between the bases
    trees: str = "some"             # loose trees: none, few, some, many
    supplies: int = 2               # supply docks for each player: 1..3
    oil: int = 1                    # oil derricks for each player: 0..2
    center_tech: bool = True        # a tech building in the middle
    seed: int = 1                   # other seed: other shapes and other small details

    @classmethod
    def from_dict(cls, data: object) -> "MapOptions":
        """Read choices from plain data. A bad value gives the default."""
        options = cls()
        if not isinstance(data, dict):
            return options

        def choice(key: str, allowed) -> str:
            value = str(data.get(key) or "").lower()
            return value if value in allowed else getattr(options, key)

        options.name = str(data.get("name") or "")[:60]
        options.players = _int(data.get("players"), 2, 2, 8)
        options.theme = choice("theme", THEMES)
        options.time_of_day = choice("time_of_day", TIMES)
        options.size = choice("size", SIZES)
        options.cells = _int(data.get("cells"), 0, 0, MAX_SIZE)
        options.layout = choice("layout", LAYOUTS)
        options.ground = choice("ground", GROUNDS)
        options.middle = choice("middle", MIDDLES)
        options.edge = choice("edge", EDGES)
        options.trees = choice("trees", TREE_AMOUNTS)
        for key in ("chokepoints", "mountains", "river", "lakes", "forests", "rocks", "village", "roads", "center_tech"):
            setattr(options, key, bool(data.get(key, getattr(options, key))))
        options.supplies = _int(data.get("supplies"), 2, 1, 3)
        options.oil = _int(data.get("oil"), 1, 0, 2)
        options.seed = _int(data.get("seed"), 1, 0, 2**31 - 1)
        return options

    def to_dict(self) -> dict:
        return dict(vars(self))


# The words of the name of a map that has no name. English: "<theme> <thing>".
# Portuguese: "<thing> <theme>"; a thing is masculine or feminine and the
# theme follows it. The words have no accents: the game shows the name of
# the map file, and that name holds plain letters only.
_AUTO_THING = {
    "pass": ("Pass", "Desfiladeiro", "m"),
    "island": ("Island", "Ilha", "f"),
    "river": ("River", "Rio", "m"),
    "lake": ("Lake", "Lago", "m"),
    "mountains": ("Mountains", "Serra", "f"),
    "open": ("Plains", "Campina", "f"),
    "hill": ("Hill", "Colina", "f"),
    "plateau": ("Plateau", "Planalto", "m"),
    "valley": ("Valley", "Vale", "m"),
}
_AUTO_TEMA = {
    "grass": ("Verde", "Verde"),
    "desert": ("do Deserto", "do Deserto"),
    "snow": ("Nevado", "Nevada"),
    "sand": ("de Areia", "de Areia"),
    "dirt": ("de Terra", "de Terra"),
    "rock": ("Rochoso", "Rochosa"),
    "mud": ("Lamacento", "Lamacenta"),
    "urban": ("Urbano", "Urbana"),
}


def auto_name(options: MapOptions, language: str = "en") -> str:
    """A map name from the choices, such as "Desert Plateau 4P" or "Planalto do Deserto 4P"."""
    if options.chokepoints:
        kind = "pass"
    elif options.edge == "sea":
        kind = "island"
    elif options.river:
        kind = "river"
    elif options.lakes or options.middle == "lake":
        kind = "lake"
    elif options.mountains or options.middle == "mountain" or options.edge == "mountains":
        kind = "mountains"
    else:
        kind = options.middle if options.middle in _AUTO_THING else "hill"
    english, portuguese, gender = _AUTO_THING[kind]
    if str(language).lower().startswith("pt") and options.theme in _AUTO_TEMA:
        return f"{portuguese} {_AUTO_TEMA[options.theme][0 if gender == 'm' else 1]} {options.players}P"
    return f"{options.theme.capitalize()} {english} {options.players}P"


def spec_from_options(options: MapOptions, language: str = "en") -> MapSpec:
    """The spec for the choices of a person. Needs no AI.

    ``language`` is the language of the name of a map that has no name.
    """
    options = MapOptions.from_dict(options.to_dict())      # bad values become defaults
    spec = MapSpec()
    spec.name = safe_map_name(options.name.strip() or auto_name(options, language))
    spec.players = options.players
    spec.theme = options.theme
    spec.time_of_day = options.time_of_day
    spec.layout = options.layout
    if options.cells:
        side = valid_cells(spec.players, options.cells)
        spec.size = (side, side)
    else:
        spec.size = scaled_size(spec.players, SIZE_WORDS[options.size])
    spec.roughness = GROUNDS[options.ground]
    spec.trees = TREE_AMOUNTS[options.trees]
    spec.supplies_per_player = options.supplies
    spec.oil_per_player = options.oil
    spec.center_tech = options.center_tech
    spec.edge = options.edge
    spec.roads = options.roads
    spec.seed = options.seed

    # A feature is given once and repeated for each player. "Between" is the
    # direction half-way between two bases; "front" is the way to a base.
    players = spec.players
    front = math.radians(start_angles(spec)[0])
    half = math.pi / players
    between = front + half
    # The seed moves the new kinds of feature a little. The first kinds of
    # feature have a fixed place, as they had before.
    pick = random.Random(options.seed * 9973 + 5)
    add = spec.features.append

    def toward(angle: float, reach: float) -> tuple[float, float]:
        return (
            min(max(0.5 + math.cos(angle) * reach, 0.0), 1.0),
            min(max(0.5 + math.sin(angle) * reach, 0.0), 1.0),
        )

    def edge_at(angle: float) -> float:
        """How far the map edge is from the middle in a direction."""
        return 0.5 / max(abs(math.cos(angle)), abs(math.sin(angle)))

    width, height = map_size(spec)
    first = start_positions(spec)[0]
    base = math.hypot(first[0] / width - 0.5, first[1] / height - 0.5)     # the middle to a base
    out = edge_at(between)

    # The middle. ``core`` is how far it reaches: other features start beyond it.
    middle = options.middle
    plateau = middle == "plateau"
    core = 0.0
    if plateau:
        add(Feature("plateau", x=0.5, y=0.5, radius=0.14, height=18.0, ramps=players, rugged=0.6))
        core = 0.17
    elif middle == "hill":
        high = options.ground == "hilly"
        add(Feature("hill", x=0.5, y=0.5, radius=0.2 if high else 0.16, height=16.0 if high else 10.0, rugged=0.5))
        core = 0.1
    elif middle == "valley":
        add(Feature("valley", x=0.5, y=0.5, radius=0.22, height=8.0))
    elif middle == "lake":
        radius = min(pick.uniform(0.1, 0.13), base * 0.36)
        add(Feature("lake", x=0.5, y=0.5, radius=radius, height=9.0))
        core = radius + 0.03
    elif middle == "mountain":
        radius = min(pick.uniform(0.1, 0.13), base * 0.36)
        add(Feature("peak", x=0.5, y=0.5, radius=radius, height=pick.uniform(34.0, 44.0)))
        core = radius + 0.02

    river, mountains, lakes = options.river, options.mountains, options.lakes
    # What a line between two bases holds: a river, a chain of mountains, or a wall.
    on_line = ""
    scale = min(width, height)
    pond_ring = pond = 0.0      # where the ponds of the rivers are, and how large
    if river:
        on_line = "river"
        fords = 1 if options.chokepoints else 2
        river_width = pick.uniform(0.013, 0.019)
        # Half of the rivers come from the middle of the map, if water can be there.
        # With many players, a star of rivers is a wheel: each river comes out of a pond then.
        star = middle in ("open", "valley", "lake") and pick.random() < 0.5 and players <= 4
        if star and players == 2:
            # One river through the middle, between the two bases.
            x, y = toward(between + math.pi, out)
            x2, y2 = toward(between, out)
            add(Feature("river", x=x, y=y, x2=x2, y2=y2, width=river_width, height=7.0,
                        ramps=1 if options.chokepoints else 3))
        elif star:
            x2, y2 = toward(between, out)
            add(Feature("river", x=0.5, y=0.5, x2=x2, y2=y2, width=river_width, height=7.0, ramps=fords))
            if middle != "lake":
                add(Feature("lake", x=0.5, y=0.5, radius=pick.uniform(0.045, 0.06), height=8.0))
        else:
            # The river comes out of a pond. A way around the middle stays open.
            pond = pick.uniform(0.035, 0.05)
            inner = pond_ring = max(core + pond + 0.07, pick.uniform(0.16, 0.21))
            x, y = toward(between, inner)
            x2, y2 = toward(between, out)
            add(Feature("river", x=x, y=y, x2=x2, y2=y2, width=river_width, height=7.0, ramps=fords))
            add(Feature("lake", x=x, y=y, radius=pond, height=7.0))
    form = ""
    if mountains:
        # A river takes the line between two bases: the mountains stand in front of a base then.
        forms = ["arc"] if river else ["chain", "chain", "arc", "peaks"]
        form = "chain" if options.chokepoints and not river else pick.choice(forms)
        top = pick.uniform(30.0, 42.0)
        if form == "chain":
            # A chain between two bases, from near the middle to the edge of the map.
            on_line = "mountains"
            inner = max(core + 0.08, pick.uniform(0.16, 0.21))
            x, y = toward(between, inner)
            x2, y2 = toward(between, out)
            add(Feature("mountains", x=x, y=y, x2=x2, y2=y2, width=pick.uniform(0.028, 0.038), height=top,
                        ramps=1 if options.chokepoints else 2))
        elif form == "arc":
            # A short chain across the way from a base to the middle. Units go
            # around it, or through its pass: it is long enough to have one.
            reach = max(core + 0.09, base * 0.5)
            side = min(0.13, reach * math.tan(half) * (0.4 if river else 0.6))
            side = max(side, 20.0 / min(width, height))
            x0, y0 = 0.5 + math.cos(front) * reach, 0.5 + math.sin(front) * reach
            ax, ay = -math.sin(front) * side, math.cos(front) * side
            add(Feature("mountains", x=x0 - ax, y=y0 - ay, x2=x0 + ax, y2=y0 + ay,
                        width=pick.uniform(0.026, 0.034), height=top, ramps=1))
        else:
            # Two mountains between two bases, with a pass between them.
            on_line = "peaks"
            x, y = toward(between, max(core + 0.07, pick.uniform(0.21, 0.25)))
            add(Feature("peak", x=x, y=y, radius=pick.uniform(0.045, 0.06), height=top))
            if out >= 0.47:
                x, y = toward(between, pick.uniform(0.4, 0.44))
                add(Feature("peak", x=x, y=y, radius=pick.uniform(0.04, 0.05), height=top * 0.9))
    if options.chokepoints and not on_line:
        # A wall from the middle to the map edge between two bases. The gap
        # in the wall and the open middle are the ways through.
        # With a plateau, a lake or a mountain in the middle, the wall starts at its side.
        on_line = "wall"
        inner = core if middle in ("lake", "mountain") else 0.155 if plateau else 0.13
        (x1, y1), (x2, y2) = toward(between, inner), toward(between, out)
        add(Feature("ridge", x=x1, y=y1, x2=x2, y2=y2, height=18.0, width=0.018))
    if lakes:
        if not on_line:
            # A lake between two bases.
            reach = pick.uniform(0.27, 0.33)
            radius = min(pick.uniform(0.06, 0.085), reach * math.sin(half) * 0.6)
            x, y = toward(between, max(reach, core + radius + 0.05))
            add(Feature("lake", x=x, y=y, radius=radius, height=8.0))
        elif players <= 5 and form != "arc":
            # A lake beside the way from a base to the middle.
            reach = base * pick.uniform(0.5, 0.6)
            x, y = toward(front + half * 0.55, max(reach, core + 0.09))
            add(Feature("lake", x=x, y=y, radius=pick.uniform(0.045, 0.06), height=8.0))
        elif form != "arc":
            # A lake in front of each base.
            reach = max(core + 0.08, base * 0.45)
            radius = pick.uniform(0.04, 0.05)
            if pond:
                # The ponds of the rivers are around the middle too. A way
                # into the middle stays open between a pond and a lake.
                apart = math.hypot(
                    reach * math.cos(front) - pond_ring * math.cos(between),
                    reach * math.sin(front) - pond_ring * math.sin(between),
                )
                radius = min(radius, (apart - pond * 1.3 - 18.0 / scale) / 1.3)
            if radius * scale >= 7.0:
                x, y = toward(front, reach)
                add(Feature("lake", x=x, y=y, radius=radius, height=8.0))
    if options.village:
        # In the middle of the map, or beside it on the way to a base.
        if core > 0.1:
            x, y = toward(front + half / 2.0, max(0.27, core + 0.1))
        else:
            x, y = toward(front, 0.12)
        add(Feature("village", x=x, y=y, radius=0.08, count=5))
    if options.rocks:
        x, y = toward(between, 0.26)
        add(Feature("rocks", x=x, y=y, radius=0.07, density=0.7))
    if options.forests:
        x, y = toward(between, 0.3)
        add(Feature("forest", x=x, y=y, radius=0.12, density=0.8))
        x, y = toward(front + half / 2.0, 0.2)
        add(Feature("forest", x=x, y=y, radius=0.08, density=0.7))
    return spec


# ── Choices by chance ──────────────────────────────────────────────────────

def _weighted(rng: random.Random, choices: dict) -> object:
    names = list(choices)
    return rng.choices(names, weights=[choices[name] for name in names])[0]


def random_options(
    players: int = 2, seed: int | None = None, language: str = "en", taken: tuple | list | set = (),
    size: str | None = None, cells: int = 0,
) -> MapOptions:
    """Choices for a map that nobody has to think about: only the number of players.

    Every seed gives another map. Without a seed, every call gives another
    map. ``language`` is the language of the map name: "en" or "pt".
    ``taken`` holds the names of the maps that exist: the new name is not
    one of them. ``size`` ("small", "medium" or "large") fixes the size;
    without it, chance chooses the size. ``cells`` gives a square map of
    that side (see ``cell_range``). The other choices of a seed stay the
    same for each size.
    """
    if seed is None:
        seed = random.SystemRandom().randrange(1, 2**31 - 1)
    rng = random.Random(seed)
    players = _int(players, 2, 2, 8)
    options = MapOptions(players=players, seed=seed)
    options.theme = _weighted(rng, {
        "grass": 22, "desert": 16, "snow": 16, "sand": 10, "dirt": 10, "rock": 8, "mud": 8, "urban": 6,
    })
    options.time_of_day = _weighted(rng, {"afternoon": 45, "morning": 22, "evening": 20, "night": 13})
    if players in (2, 4):
        options.layout = _weighted(rng, {"corners": 45, "sides": 30, "circle": 25})
    options.ground = _weighted(rng, {"rolling": 50, "hilly": 35, "flat": 15})
    options.middle = _weighted(rng, {"open": 16, "hill": 20, "plateau": 20, "valley": 10, "lake": 17, "mountain": 17})
    options.edge = _weighted(rng, {"open": 34, "forest": 24, "mountains": 20, "sea": 22})
    # Water and mountains need room: the more of the map they take, the larger the map.
    large = {2: 65, 3: 40, 4: 40, 5: 20, 6: 20}.get(players, 0)
    if large and options.edge in ("mountains", "sea"):
        large = 100 if players == 2 else large + 20
    options.size = _weighted(rng, {"medium": 100 - large, "large": large})
    if size in SIZES:
        options.size = size
    if cells:
        options.cells = valid_cells(players, cells)
    options.river = rng.random() < 0.38
    options.lakes = rng.random() < 0.36
    options.mountains = rng.random() < 0.42
    options.chokepoints = rng.random() < 0.22

    # A map with nothing on it is dull, and a map with all of it has no room.
    def shapes() -> list[str]:
        return [key for key in ("river", "lakes", "mountains") if getattr(options, key)]

    if not shapes() and options.edge in ("open", "forest") and options.middle in ("open", "hill", "valley"):
        setattr(options, rng.choice(("river", "lakes", "mountains")), True)
    most = 3 if players <= 4 else 2
    while len(shapes()) > most:
        setattr(options, rng.choice(shapes()), False)
    if options.chokepoints and not (options.river or options.mountains):
        # A narrow way is a ford of a river or a pass in the mountains, not a wall.
        setattr(options, rng.choice(("river", "mountains")), True)
        if len(shapes()) > most:
            options.lakes = False

    dry = options.theme in ("desert", "sand", "rock", "dirt")
    options.forests = rng.random() < (0.4 if dry else 0.7)
    options.rocks = rng.random() < 0.6
    options.village = rng.random() < 0.62
    options.roads = rng.random() < 0.9
    options.trees = _weighted(rng, {"few": 40, "some": 45, "many": 15} if dry else {"few": 15, "some": 45, "many": 40})
    options.supplies = _weighted(rng, {2: 70, 3: 20, 1: 10})
    options.oil = _weighted(rng, {1: 60, 2: 25, 0: 15})
    options.center_tech = rng.random() < 0.8
    options.name = random_name(options, rng, language, taken)
    return options


# The words of a map name. English: "<what it is like> <what it is>".
_NAME_LIKE = {
    "grass": ("Green", "Emerald", "Quiet", "Hidden", "Misty", "Wild", "Old", "Peaceful"),
    "desert": ("Scorched", "Golden", "Burning", "Dusty", "Lost", "Red", "Barren", "Sunburnt"),
    "sand": ("Golden", "Sunny", "Coral", "Tropical", "Amber", "Warm", "Salty", "Shining"),
    "snow": ("Frozen", "Winter", "Silent", "White", "Arctic", "Northern", "Icy", "Frosty"),
    "dirt": ("Broken", "Dusty", "Barren", "Rusty", "Dry", "Forgotten", "Grey", "Ashen"),
    "mud": ("Muddy", "Murky", "Sunken", "Rainy", "Dark", "Wet", "Black", "Foggy"),
    "rock": ("Stone", "Iron", "Rocky", "Grey", "High", "Rugged", "Wild", "Hard"),
    "urban": ("Concrete", "Steel", "Grey", "Industrial", "Silent", "Broken", "Central", "Old"),
}
_NAME_NIGHT = ("Midnight", "Moonlit", "Dark", "Starlit")
_NAME_THING = {
    "sea": ("Island", "Isle", "Atoll", "Coast", "Shores", "Bay"),
    "river": ("River", "Crossing", "Ford", "Rapids", "Delta", "Banks"),
    "lake": ("Lake", "Lagoon", "Lakes", "Basin", "Waters", "Pond"),
    "mountains": ("Peaks", "Ridge", "Highlands", "Summit", "Range", "Heights"),
    "pass": ("Pass", "Gate", "Gorge", "Canyon", "Gap", "Narrows"),
    "plateau": ("Mesa", "Plateau", "Heights", "Tableland"),
    "valley": ("Valley", "Hollow", "Basin", "Dale"),
    "plain": ("Plains", "Fields", "Frontier", "Outpost", "Crossroads", "Meadows"),
}
# Portuguese: "<what it is> <what it is like>". A word is masculine or
# feminine, and the second word follows the first. The words have no
# accents: the game shows the name of the map file, and that name holds
# plain letters only ("Baia" for "Baía" does not look right).
_NOME_COISA = {
    "sea": (("Ilha", "f"), ("Costa", "f"), ("Praia", "f"), ("Atol", "m"), ("Enseada", "f"), ("Recife", "m")),
    "river": (("Rio", "m"), ("Travessia", "f"), ("Vau", "m"), ("Delta", "m"), ("Ribeira", "f"), ("Margem", "f")),
    "lake": (("Lago", "m"), ("Lagoa", "f"), ("Albufeira", "f"), ("Bacia", "f"), ("Charco", "m"), ("Barragem", "f")),
    "mountains": (("Serra", "f"), ("Cume", "m"), ("Montanha", "f"), ("Cordilheira", "f"), ("Pico", "m"), ("Monte", "m")),
    "pass": (("Desfiladeiro", "m"), ("Garganta", "f"), ("Passagem", "f"), ("Portela", "f"), ("Estreito", "m")),
    "plateau": (("Planalto", "m"), ("Meseta", "f"), ("Altiplano", "m"), ("Tabuleiro", "m")),
    "valley": (("Vale", "m"), ("Bacia", "f"), ("Veiga", "f"), ("Barranco", "m")),
    "plain": (("Campina", "f"), ("Campo", "m"), ("Fronteira", "f"), ("Posto", "m"), ("Encruzilhada", "f"), ("Prado", "m")),
}
_NOME_COMO = {
    "grass": (("Verde", "Verde"), ("Escondido", "Escondida"), ("Tranquilo", "Tranquila"), ("Selvagem", "Selvagem"),
              ("Velho", "Velha"), ("Sereno", "Serena"), ("Florido", "Florida"), ("Sossegado", "Sossegada")),
    "desert": (("Dourado", "Dourada"), ("Ardente", "Ardente"), ("Perdido", "Perdida"), ("Seco", "Seca"),
               ("Vermelho", "Vermelha"), ("Deserto", "Deserta"), ("Escaldante", "Escaldante"), ("Poeirento", "Poeirenta")),
    "sand": (("Dourado", "Dourada"), ("Soalheiro", "Soalheira"), ("Tropical", "Tropical"), ("Salgado", "Salgada"),
             ("Quente", "Quente"), ("Brilhante", "Brilhante"), ("Calmo", "Calma"), ("Claro", "Clara")),
    "snow": (("Gelado", "Gelada"), ("Branco", "Branca"), ("Silencioso", "Silenciosa"), ("Polar", "Polar"),
             ("Nevado", "Nevada"), ("Frio", "Fria"), ("Invernal", "Invernal"), ("Glacial", "Glacial")),
    "dirt": (("Poeirento", "Poeirenta"), ("Agreste", "Agreste"), ("Esquecido", "Esquecida"), ("Cinzento", "Cinzenta"),
             ("Seco", "Seca"), ("Quebrado", "Quebrada"), ("Ermo", "Erma"), ("Bravo", "Brava")),
    "mud": (("Lamacento", "Lamacenta"), ("Sombrio", "Sombria"), ("Chuvoso", "Chuvosa"), ("Escuro", "Escura"),
            ("Negro", "Negra"), ("Nebuloso", "Nebulosa"), ("Molhado", "Molhada"), ("Fundo", "Funda")),
    "rock": (("Rochoso", "Rochosa"), ("Cinzento", "Cinzenta"), ("Alto", "Alta"), ("Agreste", "Agreste"),
             ("Selvagem", "Selvagem"), ("Duro", "Dura"), ("Bravo", "Brava"), ("Pedregoso", "Pedregosa")),
    "urban": (("Cinzento", "Cinzenta"), ("Industrial", "Industrial"), ("Silencioso", "Silenciosa"),
              ("Central", "Central"), ("Abandonado", "Abandonada"), ("Velho", "Velha"), ("Novo", "Nova")),
}
_NOME_NOITE = (("Sombrio", "Sombria"), ("Escuro", "Escura"), ("Enluarado", "Enluarada"), ("Noturno", "Noturna"))


def _name_kinds(options: MapOptions) -> list[str]:
    """The kinds of thing that a map is, the most striking first."""
    kinds = []
    if options.edge == "sea":
        kinds.append("sea")
    if options.river:
        kinds.append("river")
    if options.lakes or options.middle == "lake":
        kinds.append("lake")
    if options.mountains or options.middle == "mountain" or options.edge == "mountains":
        kinds.append("mountains")
    if options.chokepoints:
        kinds.append("pass")
    if options.middle == "plateau":
        kinds.append("plateau")
    if options.middle == "valley":
        kinds.append("valley")
    return kinds or ["plain"]


def random_name(
    options: MapOptions, rng: random.Random | None = None, language: str = "en", taken: tuple | list | set = (),
) -> str:
    """A name for a map with these choices, such as "Frozen River 4P" or "Rio Gelado 4P"."""
    rng = rng or random.Random(options.seed)
    used = {safe_map_name(str(name)).lower() for name in taken}
    kinds = _name_kinds(options)
    portuguese = str(language).lower().startswith("pt")
    night = options.time_of_day == "night"
    name = ""
    for attempt in range(40):
        kind = kinds[0] if rng.random() < 0.6 else rng.choice(kinds)
        if portuguese:
            thing, gender = rng.choice(_NOME_COISA[kind])
            likes = _NOME_NOITE if night and rng.random() < 0.3 else _NOME_COMO[options.theme]
            like = rng.choice(likes)[0 if gender == "m" else 1]
            name = f"{thing} {like}"
        else:
            likes = _NAME_NIGHT if night and rng.random() < 0.3 else _NAME_LIKE[options.theme]
            name = f"{rng.choice(likes)} {rng.choice(_NAME_THING[kind])}"
        name = safe_map_name(f"{name} {options.players}P")
        if name.lower() not in used:
            return name
    number = 2
    while f"{name} {number}".lower() in used:
        number += 1
    return f"{name} {number}"


# ── Choices from keywords ──────────────────────────────────────────────────

_NAME_STOP_WORDS = {
    "a", "an", "and", "at", "for", "in", "of", "on", "or", "the", "to", "with", "+", "&",
    "as", "com", "da", "das", "de", "do", "dos", "e", "em", "na", "nas", "no", "nos", "o", "os", "ou", "para",
    "por", "sem", "um", "uma",
}
_NUMBER_WORDS = {
    "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "dois": 2, "tres": 3, "quatro": 4, "cinco": 5, "seis": 6, "sete": 7, "oito": 8,
}
# English and Portuguese words. The text is compared without accents.
_THEME_WORDS = [
    ("snow", ("snow", "ice", "winter", "frozen", "arctic", "tundra", "neve", "gelo", "inverno", "gelad")),
    ("desert", ("desert", "dune", "arid", "dry", "oasis", "sahara", "duna")),
    ("sand", ("beach", "sand", "coast", "praia", "areia")),
    ("urban", ("urban", "city", "town", "street", "industrial", "cidade")),
    ("rock", ("rock", "canyon", "mountain", "stone", "volcan", "rocha", "montanh", "pedra", "serra")),
    ("mud", ("mud", "swamp", "marsh", "lama", "pantano")),
    ("dirt", ("dirt", "wasteland", "barren", "terra")),
    ("grass", ("grass", "forest", "green", "jungle", "meadow", "valley", "wood", "relva", "erva", "florest", "verde", "vale")),
]
_TIME_WORDS = {
    "morning": ("morning", "dawn", "manha", "madrugada"),
    "afternoon": ("afternoon",),
    "evening": ("evening", "dusk", "sunset", "entardecer", "por do sol", "fim de tarde"),
    "night": ("night", "dark", "noite"),
}


def _plain(text: str) -> str:
    """Lower case, without accents."""
    return unicodedata.normalize("NFKD", text.lower()).encode("ascii", "ignore").decode("ascii")


def options_from_text(description: str) -> MapOptions:
    """The choices that the keywords of a description name. English and Portuguese words."""
    text = _plain(description)
    options = MapOptions()

    def has(*words: str) -> bool:
        return any(word in text for word in words)

    def word(*words: str) -> bool:
        return any(re.search(r"\b" + re.escape(item) + r"\b", text) for item in words)

    words = description.split()[:4]
    while words and words[-1].lower().strip(",.") in _NAME_STOP_WORDS:
        words.pop()
    # "Deserto com Planalto": a small word inside the name stays small.
    options.name = " ".join(
        word_.lower() if i and word_.lower() in _NAME_STOP_WORDS else word_.capitalize()
        for i, word_ in enumerate(words)
    ) or "Generated Map"

    # "2v2" and "3 vs 3" give the sum. "4p", "4 player" and "four players" give 4.
    versus = re.search(r"\b([1-4])\s*(?:v|vs|x)\.?\s*([1-4])\b", text)
    counted = re.search(r"\b([2-8])\s*-?\s*(?:p|players?|jogador(?:es)?)\b", text)
    worded = re.search(r"\b(" + "|".join(_NUMBER_WORDS) + r")[\s-]*(?:players?|jogador(?:es)?)\b", text)
    if versus:
        options.players = min(8, max(2, int(versus.group(1)) + int(versus.group(2))))
    elif counted:
        options.players = int(counted.group(1))
    elif worded:
        options.players = _NUMBER_WORDS[worded.group(1)]

    for theme, theme_words in _THEME_WORDS:
        if has(*theme_words):
            options.theme = theme
            break
    for name, time_words in _TIME_WORDS.items():
        if has(*time_words):
            options.time_of_day = name
            break

    if has("huge", "large", "big", "grande", "enorme"):
        options.size = "large"
    elif has("tiny", "small", "pequen"):
        options.size = "small"

    if has("flat", "open", "plain", "plano", "planicie", "abert"):
        options.ground = "flat"
    if has("hill", "rolling", "mountain", "rough", "colina", "montanh", "ondulad", "serra"):
        options.ground = "hilly"
    if has("forest", "jungle", "wood", "trees", "florest", "selva", "bosque", "arvores"):
        options.trees = "many"
    elif has("desert", "barren", "open", "abert"):
        options.trees = "few"
    if has("rich", "money", "rico", "dinheiro"):
        options.supplies = 3
    if has("oil", "petroleo"):
        options.oil = 2

    options.chokepoints = has("chokepoint", "choke", "canyon", "pass", "ridge", "wall", "desfiladeiro", "garganta", "muralha")
    options.village = has("village", "town", "city", "urban", "building", "aldeia", "vila", "cidade", "casas")
    options.rocks = has("rock", "boulder", "canyon", "rocha", "pedra")
    options.forests = has("forest", "jungle", "wood", "florest", "selva", "bosque")
    options.river = has("river", "stream", "creek", "ribeir") or word("rio", "rios")
    options.lakes = has("lake", "pond", "lagoon", "lagoa") or word("lago", "lagos")
    options.mountains = has("mountain", "peaks", "montanh", "serra", "cordilheira")
    if has("island", "isle", "ocean", "ilha", "oceano") or word("sea", "mar"):
        options.edge = "sea"
    elif has("mountains around", "ringed", "rodead"):
        options.edge = "mountains"
    if has("no road", "without road", "sem estrada"):
        options.roads = False

    if has("plateau", "mesa", "high ground", "planalto"):
        options.middle = "plateau"
    elif has("hill", "mountain", "ridge", "colina", "montanh"):
        options.middle = "hill"
    elif has("valley", "crater", "basin", "vale", "cratera"):
        options.middle = "valley"
    elif options.chokepoints or options.village or options.rocks or options.forests or options.river or options.lakes:
        options.middle = "open"
    return options


def spec_from_text(description: str) -> MapSpec:
    """A spec from keywords in a description. Used when no AI key is set."""
    return spec_from_options(options_from_text(description))
