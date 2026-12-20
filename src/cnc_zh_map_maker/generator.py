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
"""

from __future__ import annotations

import math
import random
import re
from dataclasses import dataclass, field

from cnc_zh_map_maker.builder import (
    MapBuilder,
    MapSize,
    TerrainPreset,
    safe_map_name,
)
from cnc_zh_map_maker.data_model import MAP_XY_FACTOR, TimeOfDay, Weather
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
FEATURE_TYPES = ("hill", "valley", "plateau", "ridge", "forest", "rocks", "village", "tech", "supply")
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
_REPAIR_CODES = {"reach-start", "reach-supply", "start-cliff"}
# The steepest ramp of a repair, in world units for each cell. A cell is a
# cliff from 9.8 units between its corners: that is 6.5 for a diagonal ramp.
# The soft edge of the flat ground of a base makes a ramp up to 1.3 times
# as steep where they meet.
_REPAIR_SLOPE = 4.0


@dataclass
class Feature:
    """One terrain feature. Positions and sizes are fractions of the map (0..1)."""

    type: str
    x: float = 0.5
    y: float = 0.5
    radius: float = 0.1
    height: float = 12.0          # world units; depth for a valley
    x2: float = 0.5               # end point of a ridge
    y2: float = 0.5
    width: float = 0.03           # half width of a ridge
    density: float = 0.5          # forest, rocks: 0..1
    count: int = 4                # village: number of buildings
    kind: str = "TechOilDerrick"  # tech: object name
    ramps: int = 2                # plateau: number of ways up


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
    # Each repair level changes the terrain more. Level 0 is the spec as given.
    for level in range(4):
        builder = _make_builder(spec, level)
        map_file = builder.build()
        issues = validate_map(map_file)
        blocked = [issue for issue in issues if issue.code in _REPAIR_CODES]
        if not blocked:
            return GeneratedMap(map_file, builder.name, spec, issues, repairs)
        repairs.append(
            {
                0: "cut ramps from each base to the map centre and to the supply docks",
                1: "made the walls and hills into low slopes that units can cross",
                2: "removed the terrain features that block the bases",
            }.get(level, "used flat terrain")
        )
    return GeneratedMap(map_file, builder.name, spec, issues, repairs)


def _make_builder(spec: MapSpec, repair_level: int = 0) -> MapBuilder:
    width, height = map_size(spec)
    preset = THEMES[spec.theme]
    weather = Weather.SNOWY if spec.theme == "snow" else Weather.NORMAL
    builder = MapBuilder(spec.name, size=(width, height), weather=weather)
    builder.set_terrain(preset)
    builder.set_lighting(TIMES[spec.time_of_day])
    builder.set_base_elevation(spec.base_height)
    rng = random.Random(spec.seed)
    cx, cy = width / 2.0, height / 2.0
    scale = min(width, height)
    starts = start_positions(spec)

    height_factor = {0: 1.0, 1: 1.0, 2: 0.5}.get(repair_level, 0.0)
    # Repair level 2 keeps the shape of the land, but every slope is gentle
    # and no wall stops a unit.
    walls = repair_level < 2
    if spec.roughness > 0 and repair_level < 3:
        builder.add_noise(amplitude=1.0 + 3.0 * spec.roughness, scale=26.0, seed=spec.seed)

    forests: list[tuple[float, float, float, float]] = []
    rock_fields: list[tuple[float, float, float, float]] = []
    # Buildings are given once, for the first player. ``place`` repeats them
    # for the other players. A village is its centre and its buildings as
    # (direction, distance, name, facing).
    villages: list[tuple[float, float, list[tuple[float, float, str, float]]]] = []
    tech: list[tuple[str, float, float]] = []
    extra_supplies: list[tuple[float, float]] = []
    # Where no building may stand: the walls, and the ways through them.
    rims: list[tuple[float, float, float, float]] = []            # centre, inner and outer radius
    lines: list[tuple[float, float, float, float, float]] = []    # start, end, half width

    for index, feature in enumerate(spec.features):
        fx, fy = feature.x * width, feature.y * height
        radius = feature.radius * scale
        if feature.type == "village":
            plan = random.Random(spec.seed * 1009 + index)
            count = feature.count
            if math.hypot(fx - cx, fy - cy) < 1.0:
                # A village in the middle is one village for all players.
                count = max(1, round(count / symmetry_order(spec)))
            villages.append((fx, fy, [
                (
                    2.0 * math.pi * i / count + plan.uniform(-0.3, 0.3),
                    plan.uniform(0.3, 0.9) * radius,
                    plan.choice(_VILLAGE),
                    plan.choice((0.0, 90.0, 180.0, 270.0)),
                )
                for i in range(count)
            ]))
            continue
        if feature.type == "tech":
            tech.append((feature.kind, fx, fy))
            continue
        if feature.type == "supply":
            extra_supplies.append((fx, fy))
            continue
        for px, py in _rotations(spec, fx, fy):
            if feature.type == "hill" and height_factor:
                top = feature.height * height_factor
                builder.add_hill((px, py), radius, top if walls else min(top, radius * 3.0))
            elif feature.type == "valley" and height_factor:
                depth = min(feature.height * height_factor, spec.base_height - 2.0)
                if depth > 0:
                    builder.add_valley((px, py), radius, depth)
            elif feature.type == "plateau" and height_factor:
                top = feature.height * height_factor
                if not walls:
                    builder.add_plateau((px, py), radius, top, edge_width=max(4.0, top / 4.0))
                    continue
                # The side is a cliff: only the ramps lead up.
                edge = max(2.0, top / 9.0)
                builder.add_plateau((px, py), radius, top, edge_width=edge, cliff=True)
                rims.append((px, py, radius - edge, radius))
                # Ways up. A plateau in the middle has one for each base; another
                # plateau has its first way up on the side of the map centre.
                if math.hypot(px - cx, py - cy) < 2.0:
                    first = math.atan2(starts[0][1] - py, starts[0][0] - px)
                else:
                    first = math.atan2(cy - py, cx - px)
                # A ramp climbs 4 world units for each cell at most.
                foot = radius + max(6.0, top / 4.0 - radius * 0.55)
                for i in range(feature.ramps):
                    angle = first + 2.0 * math.pi * i / feature.ramps
                    ex, ey = px + math.cos(angle) * foot, py + math.sin(angle) * foot
                    sx, sy = px + math.cos(angle) * radius * 0.45, py + math.sin(angle) * radius * 0.45
                    builder.add_ramp((sx, sy), (ex, ey), width=4.0)
                    # Keep the part of the ramp that goes through the side free.
                    top_end = max(radius * 0.45, radius - edge - 4.0)
                    lines.append((px + math.cos(angle) * top_end, py + math.sin(angle) * top_end, ex, ey, 4.0))
            elif feature.type == "forest":
                forests.append((px, py, radius, feature.density))
            elif feature.type == "rocks":
                rock_fields.append((px, py, radius, feature.density))
        if feature.type == "ridge" and height_factor:
            x2, y2 = feature.x2 * width, feature.y2 * height
            for px, py, qx, qy in _line_rotations(spec, fx, fy, x2, y2):
                top = feature.height * height_factor
                half = max(3.0, feature.width * scale)
                if not walls:
                    builder.add_ridge((px, py), (qx, qy), min(top, half * 4.5), width=half)
                    continue
                # A wall of rock: no unit can cross it.
                builder.add_ridge((px, py), (qx, qy), top, width=half, cliff=True)
                lines.append((px, py, qx, qy, half))
                # A gap in the middle keeps both sides connected.
                mx, my = (px + qx) / 2.0, (py + qy) / 2.0
                nx, ny = -(qy - py), qx - px
                length = math.hypot(nx, ny)
                if length < 1.0:
                    continue
                reach = half + 8.0
                gap = (
                    mx - nx / length * reach, my - ny / length * reach,
                    mx + nx / length * reach, my + ny / length * reach,
                )
                builder.add_ramp(gap[:2], gap[2:], width=5.0)
                lines.append((*gap, 5.0))

    # Bases: start, money and oil. The first supply dock sits beside the
    # command center, the others further out as places to expand to.
    builder.add_skirmish_players(spec.players, starts)
    used: list[tuple[float, float, float]] = [(x, y, builder.base_radius) for x, y in starts]
    docks: list[tuple[float, float]] = []
    # A fair map: a building for one player has a copy for every other player,
    # at the same place of their part of the map. A turn around the map centre
    # by one step takes each player to the next one that is a copy.
    order = symmetry_order(spec)

    def copies(x: float, y: float) -> list[tuple[float, float, float]]:
        """A place and its copies for the other players, each with its turn in degrees."""
        points: list[tuple[float, float, float]] = []
        for i in range(order):
            angle = 2.0 * math.pi * i / order
            dx, dy = x - cx, y - cy
            px = cx + dx * math.cos(angle) - dy * math.sin(angle)
            py = cy + dx * math.sin(angle) + dy * math.cos(angle)
            if not any(math.hypot(px - qx, py - qy) < 1.0 for qx, qy, _ in points):
                points.append((px, py, math.degrees(angle)))
        return points

    def inside(x: float, y: float, margin: float) -> bool:
        return margin <= x <= width - margin and margin <= y <= height - margin

    def off_the_walls(x: float, y: float, room: float) -> bool:
        if any(inner - room - 2.0 < math.hypot(x - ox, y - oy) < outer + room + 2.0 for ox, oy, inner, outer in rims):
            return False
        return all(_line_distance(x, y, ax, ay, bx, by) >= half + room + 1.0 for ax, ay, bx, by, half in lines)

    def is_free(x: float, y: float, room: float) -> bool:
        """Is the place free for every player? The copies must not touch each other."""
        points = copies(x, y)
        for i, (px, py, _) in enumerate(points):
            if not inside(px, py, room + 4.0) or not off_the_walls(px, py, room):
                return False
            if any(math.hypot(px - ox, py - oy) < room + other + 3.0 for ox, oy, other in used):
                return False
            if any(math.hypot(px - qx, py - qy) < 2.0 * room + 3.0 for qx, qy, _ in points[i + 1:]):
                return False
        return True

    def place(
        name: str, x: float, y: float, angle: float, room: float, turn: float = 0.0, needed: bool = True,
    ) -> tuple[float, float] | None:
        """Put a building on flat ground, with a copy for every other player.

        If something is in the way, the building moves; ``turn`` is the
        direction of the first try. A building that is not ``needed`` is left
        out when no place is free. Returns the place of the first building.
        """
        x, y = _keep_inside(x, y, width, height, room + 4.0)
        if not is_free(x, y, room):
            for ring in range(1, 9):
                tries = [
                    _keep_inside(
                        x + math.cos(turn + math.pi * k / 4.0) * ring * 5.0,
                        y + math.sin(turn + math.pi * k / 4.0) * ring * 5.0,
                        width, height, room + 4.0,
                    )
                    for k in range(8)
                ]
                free = [point for point in tries if is_free(point[0], point[1], room)]
                if free:
                    x, y = free[0]
                    break
            else:
                if not needed:
                    return None
        for px, py, spin in copies(x, y):
            px, py = _keep_inside(px, py, width, height, room + 4.0)
            builder.flatten((px, py), room, blend=5.0)
            builder.add_object(name, (px, py), angle=angle + spin)
            used.append((px, py, room))
            if name == "SupplyDock":
                docks.append((px, py))
        return x, y

    # Distances come from real maps: the first supply dock is about 400 world
    # units from the start, the second one about 900, an oil derrick 500 to 750.
    nearest = min(
        math.hypot(ax - bx, ay - by)
        for i, (ax, ay) in enumerate(starts) for bx, by in starts[i + 1:]
    )
    # The first players are placed; the others are their copies.
    for sx, sy in starts[:max(1, spec.players // order)]:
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

        dock_x, dock_y = place("SupplyDock", *at(15.0, 33.0), facing, 9.0, to_centre) or at(15.0, 33.0)

        def by_dock(along: float, across: float) -> tuple[float, float]:
            x = dock_x + ux * along + px * side * across
            y = dock_y + uy * along + py * side * across
            return _keep_inside(x, y, width, height, 5.0)

        for k in range(3):
            # Supply piles behind the dock, away from the command center. If
            # the map edge or a wall is there, they go in front of the dock.
            for pile_x, pile_y in (by_dock((k - 1) * 9.0, 12.0 + 2.0 * (k % 2)), by_dock((k - 1) * 12.0, -12.0)):
                piles = copies(pile_x, pile_y)
                if math.hypot(pile_x - dock_x, pile_y - dock_y) >= 9.0 and all(
                    inside(x, y, 5.0) and off_the_walls(x, y, 2.0) for x, y, _ in piles
                ):
                    for x, y, _ in piles:
                        builder.add_supply_pile((x, y), angle=rng.uniform(0, 360))
                        used.append((x, y, 2.0))
                    break
        for k in range(spec.oil_per_player):
            place("TechOilDerrick", *(at(28.0, -30.0) if k == 0 else at(50.0, -12.0)), -45.0, 5.0, to_centre)
        if spec.supplies_per_player >= 2:
            # A place to expand to, on the other side of the base.
            reach = min(max(nearest * 0.42, 56.0), 80.0)
            turn = math.radians(-40.0)
            place("SupplyDock", *at(reach * math.cos(turn), reach * math.sin(turn)), facing + 90, 9.0, to_centre)
        if spec.supplies_per_player >= 3:
            reach = math.hypot(cx - sx, cy - sy) * 0.6
            place("SupplyDock", *at(reach, 18.0), facing, 9.0, to_centre)

    for name, x, y in tech:
        place(name, x, y, 0.0, 6.0)
    for x, y in extra_supplies:
        place("SupplyDock", x, y, 0.0, 8.0)
    if spec.center_tech and not any(math.hypot(x - cx, y - cy) < 12 for _, x, y in tech):
        place("TechOilDerrick" if spec.players == 2 else "TechArtilleryPlatform", cx, cy, 0.0, 6.0)

    # One building of each village in turn: when room is short, each village
    # loses the same building.
    for number in range(max((len(plan) for _, _, plan in villages), default=0)):
        for x, y, plan in villages:
            if number < len(plan):
                angle, dist, name, facing = plan[number]
                place(name, x + math.cos(angle) * dist, y + math.sin(angle) * dist, facing, 4.0, needed=False)

    # Plants and rocks. The builder keeps them out of the bases.
    def clear_of_buildings(x: float, y: float) -> bool:
        return all(math.hypot(x - ux, y - uy) > room + 3 for ux, uy, room in used)

    def clump(x: float, y: float, radius: float, count: int, names: tuple[str, ...]) -> None:
        for _ in range(count):
            angle = rng.uniform(0, 2 * math.pi)
            dist = radius * math.sqrt(rng.random())
            tx, ty = x + math.cos(angle) * dist, y + math.sin(angle) * dist
            if 2 < tx < width - 2 and 2 < ty < height - 2 and clear_of_buildings(tx, ty):
                builder.add_object(rng.choice(names), (tx, ty), angle=rng.uniform(0, 360))

    theme = preset.value
    for x, y, radius, density in forests:
        clump(x, y, radius, int(8 + density * radius * radius * 0.4), theme.trees)
        clump(x, y, radius * 1.2, int(4 + density * radius), theme.bushes)
    for x, y, radius, density in rock_fields:
        clump(x, y, radius, int(3 + density * radius * 0.8), theme.rocks)
    if spec.trees > 0:
        # Small groups of trees over the whole map, the same for every player.
        groups = int(spec.trees * width * height / 1300.0 / symmetry_order(spec)) + 1
        for _ in range(groups):
            gx, gy = rng.uniform(8, width - 8), rng.uniform(8, height - 8)
            size = rng.uniform(4.0, 10.0)
            trees = rng.randint(5, 12)
            bushes = rng.randint(2, 6)
            for px, py in _rotations(spec, gx, gy):
                clump(px, py, size, trees, theme.trees)
                clump(px, py, size * 1.3, bushes, theme.bushes)

    builder.paint_patches(coverage=0.32, scale=20.0, seed=spec.seed)
    builder.paint_cliffs()

    if repair_level >= 1:
        # Cut a way from every base to the centre, and from every supply dock
        # to the base next to it, through whatever is there. The bases get
        # their flat ground first: a ramp must end at the height of the base.
        # A ramp that is too steep is a cliff too, so each one has a limit:
        # the ground at its far end moves up or down to the ramp.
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
                builder.add_ramp((cx, cy), edge, width=7.0, max_slope=_REPAIR_SLOPE)
        for x, y in docks:
            sx, sy = min(starts, key=lambda start: math.hypot(start[0] - x, start[1] - y))
            edge = base_edge(sx, sy, x, y)
            if edge:
                builder.add_ramp((x, y), edge, width=6.0, max_slope=_REPAIR_SLOPE)
    return builder


_VILLAGE = ("GrassHut03", "Tent", "QuonsetHut01", "Shack", "BarnShed", "CivilianBunker01")


def unfair_buildings(generated: GeneratedMap) -> list[str]:
    """The buildings that the next player does not have at the same place.

    A fair map gives an empty list: a turn around the map centre, from one
    player to the next, puts every building on a building of the same kind.
    Plants and rocks do not count. A map that is not mirrored has no copies
    to compare, so its list is empty too.
    """
    spec = generated.spec
    order = symmetry_order(spec)
    if order < 2:
        return []
    width, height = map_size(spec)
    cx, cy = width * MAP_XY_FACTOR / 2.0, height * MAP_XY_FACTOR / 2.0
    theme = THEMES[spec.theme].value
    plants = {*theme.trees, *theme.bushes, *theme.rocks}
    buildings = [
        (obj.name, obj.x, obj.y)
        for obj in generated.map_file.objects
        if not obj.is_waypoint and obj.name not in plants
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
MIDDLES = ("open", "hill", "plateau", "valley")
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
    layout: str = "auto"            # where the bases are: auto, corners, sides, circle
    ground: str = "rolling"         # flat, rolling, hilly
    middle: str = "hill"            # the centre of the map: open, hill, plateau, valley
    chokepoints: bool = False       # a wall with a gap between each two bases
    forests: bool = False           # woods between the bases
    rocks: bool = False             # rock fields between the bases
    village: bool = False           # civilian buildings that infantry can enter
    trees: str = "some"             # loose trees: none, few, some, many
    supplies: int = 2               # supply docks for each player: 1..3
    oil: int = 1                    # oil derricks for each player: 0..2
    center_tech: bool = True        # a tech building in the middle
    seed: int = 1                   # other seed: other small details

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
        options.layout = choice("layout", LAYOUTS)
        options.ground = choice("ground", GROUNDS)
        options.middle = choice("middle", MIDDLES)
        options.trees = choice("trees", TREE_AMOUNTS)
        for key in ("chokepoints", "forests", "rocks", "village", "center_tech"):
            setattr(options, key, bool(data.get(key, getattr(options, key))))
        options.supplies = _int(data.get("supplies"), 2, 1, 3)
        options.oil = _int(data.get("oil"), 1, 0, 2)
        options.seed = _int(data.get("seed"), 1, 0, 2**31 - 1)
        return options

    def to_dict(self) -> dict:
        return dict(vars(self))


def auto_name(options: MapOptions) -> str:
    """A map name from the choices, such as "Desert Plateau 4P"."""
    feature = "Pass" if options.chokepoints else {
        "open": "Plains", "hill": "Hill", "plateau": "Plateau", "valley": "Valley",
    }.get(options.middle, "Hill")
    return f"{options.theme.capitalize()} {feature} {options.players}P"


def spec_from_options(options: MapOptions) -> MapSpec:
    """The spec for the choices of a person. Needs no AI."""
    options = MapOptions.from_dict(options.to_dict())      # bad values become defaults
    spec = MapSpec()
    spec.name = safe_map_name(options.name.strip() or auto_name(options))
    spec.players = options.players
    spec.theme = options.theme
    spec.time_of_day = options.time_of_day
    spec.layout = options.layout
    spec.size = scaled_size(spec.players, SIZE_WORDS[options.size])
    spec.roughness = GROUNDS[options.ground]
    spec.trees = TREE_AMOUNTS[options.trees]
    spec.supplies_per_player = options.supplies
    spec.oil_per_player = options.oil
    spec.center_tech = options.center_tech
    spec.seed = options.seed

    # A feature is given once and repeated for each player. "Between" is the
    # direction half-way between two bases; "front" is the way to a base.
    front = math.radians(start_angles(spec)[0])
    between = front + math.pi / spec.players

    def toward(angle: float, reach: float) -> tuple[float, float]:
        return 0.5 + math.cos(angle) * reach, 0.5 + math.sin(angle) * reach

    plateau = options.middle == "plateau"
    if plateau:
        spec.features.append(Feature("plateau", x=0.5, y=0.5, radius=0.14, height=18.0, ramps=spec.players))
    elif options.middle == "hill":
        high = options.ground == "hilly"
        spec.features.append(
            Feature("hill", x=0.5, y=0.5, radius=0.2 if high else 0.16, height=16.0 if high else 10.0)
        )
    elif options.middle == "valley":
        spec.features.append(Feature("valley", x=0.5, y=0.5, radius=0.22, height=8.0))
    if options.chokepoints:
        # A wall from the middle to the map edge between two bases. The gap
        # in the wall and the open middle are the ways through.
        # With a plateau, the wall starts at its side.
        edge = 0.5 / max(abs(math.cos(between)), abs(math.sin(between)))
        (x1, y1), (x2, y2) = toward(between, 0.155 if plateau else 0.13), toward(between, edge)
        x2, y2 = min(max(x2, 0.0), 1.0), min(max(y2, 0.0), 1.0)
        spec.features.append(Feature("ridge", x=x1, y=y1, x2=x2, y2=y2, height=18.0, width=0.018))
    if options.village:
        # In the middle of the map, or below the plateau on the way to a base.
        x, y = toward(front + math.pi / spec.players / 2.0, 0.27) if plateau else toward(front, 0.12)
        spec.features.append(Feature("village", x=x, y=y, radius=0.08, count=5))
    if options.rocks:
        x, y = toward(between, 0.26)
        spec.features.append(Feature("rocks", x=x, y=y, radius=0.07, density=0.7))
    if options.forests:
        x, y = toward(between, 0.3)
        spec.features.append(Feature("forest", x=x, y=y, radius=0.12, density=0.8))
        x, y = toward(front + math.pi / spec.players / 2.0, 0.2)
        spec.features.append(Feature("forest", x=x, y=y, radius=0.08, density=0.7))
    return spec


# ── Choices from keywords ──────────────────────────────────────────────────

_NAME_STOP_WORDS = {"a", "an", "and", "at", "for", "in", "of", "on", "or", "the", "to", "with", "+", "&"}
_NUMBER_WORDS = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8}
_THEME_WORDS = [
    ("snow", ("snow", "ice", "winter", "frozen", "arctic", "tundra")),
    ("desert", ("desert", "dune", "arid", "dry", "oasis", "sahara")),
    ("sand", ("beach", "sand", "coast")),
    ("urban", ("urban", "city", "town", "street", "industrial")),
    ("rock", ("rock", "canyon", "mountain", "stone", "volcan")),
    ("mud", ("mud", "swamp", "marsh")),
    ("dirt", ("dirt", "wasteland", "barren")),
    ("grass", ("grass", "forest", "green", "jungle", "meadow", "valley", "wood")),
]


def options_from_text(description: str) -> MapOptions:
    """The choices that the keywords of a description name."""
    text = description.lower()
    options = MapOptions()

    def has(*words: str) -> bool:
        return any(word in text for word in words)

    words = description.split()[:4]
    while words and words[-1].lower().strip(",.") in _NAME_STOP_WORDS:
        words.pop()
    options.name = " ".join(word.capitalize() for word in words) or "Generated Map"

    # "2v2" and "3 vs 3" give the sum. "4p", "4 player" and "four players" give 4.
    versus = re.search(r"\b([1-4])\s*(?:v|vs|x)\.?\s*([1-4])\b", text)
    counted = re.search(r"\b([2-8])\s*-?\s*(?:p|players?)\b", text)
    worded = re.search(r"\b(" + "|".join(_NUMBER_WORDS) + r")[\s-]*players?\b", text)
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
    for name in TIMES:
        if name in text or (name == "night" and "dark" in text) or (name == "evening" and has("dusk", "sunset")):
            options.time_of_day = name
            break

    if has("huge", "large", "big"):
        options.size = "large"
    elif has("tiny", "small"):
        options.size = "small"

    if has("flat", "open", "plain"):
        options.ground = "flat"
    if has("hill", "rolling", "mountain", "rough"):
        options.ground = "hilly"
    if has("forest", "jungle", "wood", "trees"):
        options.trees = "many"
    elif has("desert", "barren", "open"):
        options.trees = "few"
    if has("rich", "money"):
        options.supplies = 3
    if has("oil"):
        options.oil = 2

    options.chokepoints = has("chokepoint", "choke", "canyon", "pass", "ridge", "wall")
    options.village = has("village", "town", "city", "urban", "building")
    options.rocks = has("rock", "boulder", "canyon")
    options.forests = has("forest", "jungle", "wood")
    if has("plateau", "mesa", "high ground"):
        options.middle = "plateau"
    elif has("hill", "mountain", "ridge"):
        options.middle = "hill"
    elif has("valley", "crater", "basin"):
        options.middle = "valley"
    elif options.chokepoints or options.village or options.rocks or options.forests:
        options.middle = "open"
    return options


def spec_from_text(description: str) -> MapSpec:
    """A spec from keywords in a description. Used when no AI key is set."""
    return spec_from_options(options_from_text(description))
