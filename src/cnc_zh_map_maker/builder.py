"""High-level API to create C&C Generals Zero Hour skirmish maps.

Usage:
    builder = MapBuilder("Desert Clash", size=MapSize.SMALL_2P)
    builder.set_terrain(TerrainPreset.DESERT)
    builder.add_player_start(1, (30, 30))
    builder.add_player_start(2, (120, 120))
    builder.add_supply_dock(1, (44, 30))
    builder.add_supply_dock(2, (106, 120))
    builder.add_hill(center=(75, 75), radius=30, height=15.0)
    builder.add_trees((50, 50, 100, 100), count=20, seed=42)
    builder.build_and_save("output/")

Coordinates
    All positions are in cells of the playable area. (0, 0) is the lower-left
    corner, x goes east and y goes north. One cell is 10 world units; a
    command center is about 12 cells wide. Heights are in world units.

What the builder adds without a request
    * A border of hidden terrain around the playable area.
    * The players a skirmish game needs: neutral, civilian and one side for
      each army. The game gives its skirmish scripts only to sides with
      these names.
    * For each start position: a flat base area, the attack paths of the
      computer player (Center, Flank, Backdoor) and its two perimeter areas.
    * The cliff flag of every cell: set where the final ground is too steep
      for units, and on the walls made with ``cliff=True``.
    * Blends between the terrain textures.
"""

from __future__ import annotations

import enum
import math
import random
import re
import unicodedata
from array import array
from dataclasses import dataclass, field
from pathlib import Path

from cnc_zh_map_maker import landscape, terrain
from cnc_zh_map_maker.catalog import texture_shape
from cnc_zh_map_maker.datachunk import PropertyDict
from cnc_zh_map_maker.data_model import (
    MAP_HEIGHT_SCALE,
    MAP_XY_FACTOR,
    MAX_SLOTS,
    NUM_SOURCE_TILES,
    WAYPOINT_OBJECT_NAME,
    BlendTileData,
    GlobalLighting,
    HeightMap,
    Light,
    MapObject,
    ObjectFlags,
    PolygonTrigger,
    ScriptList,
    Side,
    SidesList,
    Team,
    TextureClass,
    TimeOfDay,
    TimeOfDayLighting,
    Weather,
)
from cnc_zh_map_maker.landscape import Ground
from cnc_zh_map_maker.landscape import ValueNoise as _ValueNoise
from cnc_zh_map_maker.map_file import MapFile

DEFAULT_BORDER = 30        # cells; the most common value in real maps
DEFAULT_BASE_HEIGHT = 10.0  # world units; WorldBuilder starts a map at 16 steps
MAX_HEIGHT = 255 * MAP_HEIGHT_SCALE
MAX_TEXTURES = 64
# Dry ground is at least this far above the water, in world units.
LAND_ABOVE_WATER = 1.875


class MapSize(enum.Enum):
    """Playable size in cells (width, height). One cell is 10 world units."""

    TINY_2P = (100, 100)
    SMALL_2P = (150, 150)
    MEDIUM_2P = (200, 200)
    MEDIUM_4P = (250, 250)
    LARGE_4P = (300, 300)
    LARGE_8P = (400, 400)
    HUGE_8P = (500, 500)


@dataclass(frozen=True)
class Theme:
    """Textures and plants that fit together. All names come from real maps."""

    base: str
    patch: str
    cliff: str
    trees: tuple[str, ...]
    bushes: tuple[str, ...]
    rocks: tuple[str, ...]


_ROCKS = ("Rocks1", "Rocks2", "Rocks3", "Rocks4", "RockClusterSmall01", "RockClusterMedium01")
_BROWN_ROCKS = ("Rocks1Brown", "Rocks2Brown", "Rocks3Brown", "RockClusterSmall01", "RockClusterMedium01")
_SNOW_ROCKS = ("RockClusterSmallSnow01", "RockClusterMediumSnow01", "RockClusterLargeSnow01")
_PALMS = ("TreePalm1", "TreePalm1short", "TreePalm2", "TreePalm2short", "TreePalm03", "TreePalm04")
_LEAF_TREES = (
    "TreeDogwood1", "TreeDogwood2", "TreeDogwood3", "TreeDogwood4",
    "TreeDogwood5", "TreeDogwood6", "TreeDogwood7", "TreeDogwood8",
)
_SNOW_TREES = ("TreePineSnow", "TreePine3snow", "TreePine5snow", "TreePine5snow2", "TreeSpruceSnow")
_PINES = ("TreePine", "TreePine2", "TreePine3", "TreePine5", "TreeSpruce", "TreeSpruce2")
_BUSHES = ("Bush01", "Bush03", "Bush06", "Bush07", "Bush10", "Bush11")
_SNOW_BUSHES = ("Bush12Snow", "Bush13Snow", "Bush14Snow")


class TerrainPreset(enum.Enum):
    """Ready-made terrain themes."""

    DESERT = Theme("SandMediumType9", "SandType6", "RocksType2", _PALMS, _BUSHES, _BROWN_ROCKS)
    GRASS = Theme("GrassMediumType35", "GrassMediumType30", "RocksType2", _LEAF_TREES, _BUSHES, _ROCKS)
    SNOW = Theme("SnowType6", "SnowType5", "RocksMediumType1Snow", _SNOW_TREES, _SNOW_BUSHES, _SNOW_ROCKS)
    DIRT = Theme("DirtMediumType5", "DirtMediumType12", "RocksType2", _PINES, _BUSHES, _BROWN_ROCKS)
    URBAN = Theme("ConcreteType4", "AsphaltType3", "RocksType1", _LEAF_TREES, _BUSHES, _ROCKS)
    SAND = Theme("SandType6", "SandMediumType11", "RocksType7", _PALMS, _BUSHES, _BROWN_ROCKS)
    ROCK = Theme("RocksType2", "RocksType7", "RocksType1", _PINES, _BUSHES, _ROCKS)
    MUD = Theme("DirtMediumType14", "DirtMediumType13", "RocksType2", _PINES, _BUSHES, _BROWN_ROCKS)


class LightingPreset(enum.Enum):
    """Lighting of the map. Each preset selects one of the four times of day."""

    DEFAULT = TimeOfDay.AFTERNOON
    DESERT_AFTERNOON = TimeOfDay.AFTERNOON
    FOREST_MORNING = TimeOfDay.MORNING
    SNOW_OVERCAST = TimeOfDay.AFTERNOON
    EVENING = TimeOfDay.EVENING
    URBAN_NIGHT = TimeOfDay.NIGHT


# Object names by purpose. Every name is used by real maps.
OBJECTS = {
    "supply": ["SupplyDock", "SupplyPileSmall"],
    "tech": [
        "TechOilDerrick", "TechOilRefinery", "TechArtilleryPlatform",
        "TechRepairbay", "TechReinforcementPad", "TechHospital",
    ],
    "civilian": [
        "CivilianBunker01", "WoodTower", "GuardTower", "QuonsetHut01",
        "GrassHut03", "Tent", "Shack", "BarnShed", "WatchTower03",
    ],
    "trees": list(_LEAF_TREES + _PALMS + _PINES),
    "snow_trees": list(_SNOW_TREES),
    "bushes": list(_BUSHES),
    "rocks": list(_ROCKS),
    "props": ["Barrel", "55GallonDrum", "Crate", "Tire", "Cart", "Dumpster"],
}

# The sides of a skirmish map, in the order real maps hold them. The game
# gives the standard skirmish scripts to the sides with these names.
SKIRMISH_FACTIONS = [
    "America", "China", "GLA",
    "AmericaAirForceGeneral", "AmericaLaserGeneral", "AmericaSuperWeaponGeneral",
    "ChinaTankGeneral", "ChinaNukeGeneral", "ChinaInfantryGeneral",
    "GLADemolitionGeneral", "GLAToxinGeneral", "GLAStealthGeneral",
]
NEUTRAL_TEAM = "team"
CIVILIAN_TEAM = "teamPlyrCivilian"

# Names the computer player looks for (Scripts.h).
PATH_CENTER = "Center"
PATH_FLANK = "Flank"
PATH_BACKDOOR = "Backdoor"
AREA_INNER = "InnerPerimeter"
AREA_OUTER = "OuterPerimeter"
AREA_COMBAT = "CombatZone"
# WorldBuilder puts this water area over the whole map, as a rectangle.
WATER_AREA_NAME = "Default Water"
# Scenery: a plant, a rock or a small thing that the builder leaves out where
# it would stand in water, on a cliff or inside a base.
_SCENERY_START = ("Tree", "Bush", "Rock", "DesertShrub", "Boulders", "Hedge")


def is_scenery(type_name: str) -> bool:
    """True for a plant or a rock: an object that is only there for the look."""
    return type_name.startswith(_SCENERY_START)

_NAME_OK = re.compile(r"[^A-Za-z0-9 _\-\[\]()+.]")


def safe_map_name(name: str) -> str:
    """Make a name the game can use for the map folder and the map file."""
    # A letter with an accent keeps its letter: "Sao" for "São".
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    cleaned = _NAME_OK.sub("", plain).strip(" .")
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned[:48].strip() or "Generated Map"


@dataclass
class _Start:
    number: int
    x: float
    y: float


@dataclass
class _Waypoint:
    id: int
    name: str
    x: float
    y: float
    labels: tuple[str, ...] = ()


@dataclass
class _PendingObject:
    name: str
    x: float
    y: float
    angle: float
    owner: str
    z: float = 0.0
    props: dict[str, object] = field(default_factory=dict)
    scenery: bool = False


class MapBuilder:
    """Fluent builder for Zero Hour skirmish maps."""

    def __init__(
        self,
        name: str,
        size: MapSize | tuple[int, int] = MapSize.SMALL_2P,
        weather: Weather = Weather.NORMAL,
        border: int = DEFAULT_BORDER,
    ):
        self.name = safe_map_name(name)
        self.weather = Weather(weather)
        width, height = size.value if isinstance(size, MapSize) else size
        self.width = int(width)
        self.height = int(height)
        self.border = int(border)
        if self.width < 20 or self.height < 20:
            raise ValueError("a map needs at least 20 x 20 cells")
        if self.border < 0:
            raise ValueError("the border cannot be negative")
        from cnc_zh_map_maker.data_model import MAX_MAP_AREA, MAX_MAP_DIMENSION
        total_w = self.width + 2 * self.border
        total_h = self.height + 2 * self.border
        if total_w > MAX_MAP_DIMENSION or total_h > MAX_MAP_DIMENSION or total_w * total_h > MAX_MAP_AREA:
            raise ValueError(f"{total_w} x {total_h} cells is more than the game allows")
        self._total_w = total_w
        self._total_h = total_h

        self._base_height = DEFAULT_BASE_HEIGHT
        self._theme: Theme = TerrainPreset.GRASS.value
        self._textures: list[str] = [self._theme.base]
        self._height_ops: list[tuple] = []
        self._paint_ops: list[tuple] = []
        self._objects: list[_PendingObject] = []
        self._waypoints: list[_Waypoint] = []
        self._links: list[tuple[int, int]] = []
        self._starts: dict[int, _Start] = {}
        self._triggers: list[PolygonTrigger] = []
        self._time_of_day = TimeOfDay.AFTERNOON
        self._custom_lighting: GlobalLighting | None = None
        self._next_waypoint_id = 1
        self._next_trigger_id = 1
        self._next_unique = 1
        self._water_level: float | None = None
        self._roads: list[tuple] = []
        self._terrain_cache: tuple | None = None

        # Automatic helpers. Switch them off for a map that sets all by hand.
        self.auto_ai = True
        self.auto_flatten_bases = True
        self.auto_blend = True
        self.base_radius = 18.0   # cells kept flat and free around a start

    # ── Terrain textures ───────────────────────────────────────────────

    def set_terrain(self, terrain_name: str | TerrainPreset) -> "MapBuilder":
        """Set the ground texture. A preset also sets the cliff texture and the plants."""
        if isinstance(terrain_name, TerrainPreset):
            self._theme = terrain_name.value
            base = self._theme.base
        else:
            base = terrain_name
            self._theme = Theme(
                base, self._theme.patch, self._theme.cliff,
                self._theme.trees, self._theme.bushes, self._theme.rocks,
            )
        texture_shape(base)  # fail now on an unknown name
        self._textures[0] = base
        return self

    @property
    def theme(self) -> Theme:
        return self._theme

    def _texture_id(self, name: str | TerrainPreset) -> int:
        if isinstance(name, TerrainPreset):
            name = name.value.base
        texture_shape(name)
        if name not in self._textures:
            if len(self._textures) >= MAX_TEXTURES:
                raise ValueError(f"a map can use at most {MAX_TEXTURES} textures here")
            self._textures.append(name)
        return self._textures.index(name)

    def add_terrain(self, terrain_name: str | TerrainPreset) -> "MapBuilder":
        """Make a texture known to the map. Paint it with the paint methods."""
        self._texture_id(terrain_name)
        return self

    def paint_circle(self, texture: str, center: tuple[float, float], radius: float) -> "MapBuilder":
        """Paint a round patch of a texture."""
        self._paint_ops.append(("circle", self._texture_id(texture), float(center[0]), float(center[1]), float(radius)))
        return self

    def paint_rect(self, texture: str, area: tuple[float, float, float, float]) -> "MapBuilder":
        """Paint a rectangle (x1, y1, x2, y2) with a texture."""
        x1, y1, x2, y2 = area
        self._paint_ops.append(("rect", self._texture_id(texture), min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)))
        return self

    def paint_patches(
        self,
        texture: str | None = None,
        coverage: float = 0.3,
        scale: float = 18.0,
        seed: int | None = 0,
        order: int = 1,
    ) -> "MapBuilder":
        """Paint irregular patches over the whole map.

        ``coverage`` is the share of the map the patches take (0..1) and
        ``scale`` is the size of a patch in cells. With ``order`` above 1 the
        patches look the same after a turn of ``1 / order`` around the map
        centre (see ``add_relief``).
        """
        name = texture or self._theme.patch
        coverage = min(max(coverage, 0.0), 1.0)
        self._paint_ops.append((
            "patches", self._texture_id(name), coverage, max(2.0, float(scale)), seed, max(1, int(order)),
        ))
        return self

    def paint_cliffs(self, texture: str | None = None, min_slope: float = 6.0) -> "MapBuilder":
        """Paint steep ground with a rock texture.

        ``min_slope`` is the height difference inside one cell, in world
        units. Ground units cannot pass a cell above 9.8.
        """
        name = texture or self._theme.cliff
        self._paint_ops.append(("cliffs", self._texture_id(name), float(min_slope), None, True))
        return self

    def paint_slopes(self, texture: str, min_slope: float, max_slope: float) -> "MapBuilder":
        """Paint the ground with a slope between two values, in world units inside one cell."""
        self._paint_ops.append(("cliffs", self._texture_id(texture), float(min_slope), float(max_slope), False))
        return self

    def paint_shore(
        self, beach: str, bed: str | None = None, land: int = 2, shallow: int = 2,
    ) -> "MapBuilder":
        """Paint the edge of the water, and the ground under the water.

        The beach is ``land`` cells of dry ground next to the water and
        ``shallow`` cells of the water. ``bed`` is the texture of the ground
        under the rest of the water.
        """
        bed_id = -1 if bed is None else self._texture_id(bed)
        self._paint_ops.append(("shore", self._texture_id(beach), bed_id, max(0, int(land)), max(0, int(shallow))))
        return self

    def paint_heights(self, texture: str, low: float, high: float = MAX_HEIGHT) -> "MapBuilder":
        """Paint the ground between two heights (world units): snow on the peaks."""
        self._paint_ops.append(("heights", self._texture_id(texture), float(low), float(high)))
        return self

    def paint_shape(
        self, texture: str, center: tuple[float, float], radius: float, waves: tuple = (), turn: float = 0.0,
    ) -> "MapBuilder":
        """Paint a round patch with an irregular outline (see ``add_mesa``)."""
        table = tuple(landscape.outline(max(1.0, float(radius)), waves, turn))
        self._paint_ops.append(("shape", self._texture_id(texture), float(center[0]), float(center[1]), table))
        return self

    def paint_line(self, texture: str, points: list[tuple[float, float]], half_width: float = 2.0) -> "MapBuilder":
        """Paint a band along a line of points: a track, the bank of a river."""
        if len(points) >= 2:
            self._paint_ops.append((
                "band", self._texture_id(texture), tuple((float(x), float(y)) for x, y in points),
                max(0.6, float(half_width)),
            ))
        return self

    # ── Heights ────────────────────────────────────────────────────────

    def set_base_elevation(self, world_height: float) -> "MapBuilder":
        """Set the height of flat ground, in world units (0 to 159)."""
        self._base_height = min(max(float(world_height), 0.0), MAX_HEIGHT)
        return self

    def add_hill(
        self,
        center: tuple[float, float],
        radius: float,
        height: float,
        falloff: float = 2.0,
    ) -> "MapBuilder":
        """Add a hill. ``falloff`` 1 is a cone, 2 and more is rounder."""
        self._height_ops.append(("hill", float(center[0]), float(center[1]), float(radius), float(height), float(falloff)))
        return self

    def add_valley(
        self,
        center: tuple[float, float],
        radius: float,
        depth: float,
        falloff: float = 2.0,
    ) -> "MapBuilder":
        """Add a round dip."""
        self._height_ops.append(("hill", float(center[0]), float(center[1]), float(radius), -float(depth), float(falloff)))
        return self

    def add_plateau(
        self,
        center: tuple[float, float],
        radius: float,
        height: float,
        edge_width: float = 6.0,
        cliff: bool = False,
    ) -> "MapBuilder":
        """Add a hill with a flat top.

        The side is ``edge_width`` cells wide. With ``cliff`` the side is a
        wall that no unit can cross: add a ramp after it as the way up.
        Without it, a side that climbs more than about 9 world units per cell
        is a cliff too.
        """
        self._height_ops.append((
            "plateau", float(center[0]), float(center[1]), float(radius), float(height),
            max(0.5, float(edge_width)), bool(cliff),
        ))
        return self

    def add_ridge(
        self,
        start: tuple[float, float],
        end: tuple[float, float],
        height: float,
        width: float = 6.0,
        cliff: bool = False,
    ) -> "MapBuilder":
        """Add a ridge along a line. ``width`` is the half width in cells.

        With ``cliff`` the ridge is a wall with steep sides that no unit can
        cross. Add a ramp across it to make a gap.
        """
        self._height_ops.append((
            "ridge", float(start[0]), float(start[1]), float(end[0]), float(end[1]),
            float(height), max(0.5, float(width)), bool(cliff),
        ))
        return self

    def add_cliff(
        self,
        start: tuple[float, float],
        end: tuple[float, float],
        height: float,
        width: float = 5.0,
    ) -> "MapBuilder":
        """Add a wall of rock along a line that no unit can cross."""
        return self.add_ridge(start, end, height, width, cliff=True)

    def add_ramp(
        self,
        start: tuple[float, float],
        end: tuple[float, float],
        width: float = 5.0,
        max_slope: float | None = None,
        dry: bool = False,
    ) -> "MapBuilder":
        """Cut an even slope from ``start`` to ``end``, ``width`` cells to each side.

        Use it to make a way up a plateau or through a ridge. It also opens
        a wall made with ``cliff=True``, so add it after the wall.

        A ramp between two heights that are far apart is a cliff if it is
        short. With ``max_slope`` (world units for each cell) the ramp is never
        steeper: it digs into the ground at ``start``, or fills it, as much as
        that needs. The ground at ``end`` keeps its height.

        With ``dry`` the ramp stays above the water of the map: it is a
        causeway where it crosses a lake or a river.
        """
        self._height_ops.append((
            "ramp", float(start[0]), float(start[1]), float(end[0]), float(end[1]),
            max(1.0, float(width)), None if max_slope is None else max(0.0, float(max_slope)), bool(dry),
        ))
        return self

    def add_noise(self, amplitude: float = 2.0, scale: float = 24.0, seed: int | None = 0) -> "MapBuilder":
        """Add soft random height changes of at most ``amplitude`` world units."""
        self._height_ops.append(("noise", float(amplitude), max(4.0, float(scale)), seed))
        return self

    def flatten(self, center: tuple[float, float], radius: float, blend: float = 8.0) -> "MapBuilder":
        """Make the ground flat around a point, with a soft edge."""
        self._height_ops.append(("flatten", float(center[0]), float(center[1]), float(radius), max(0.0, float(blend))))
        return self

    def add_relief(
        self, amplitude: float = 4.0, scale: float = 40.0, order: int = 1, seed: int | None = 0,
    ) -> "MapBuilder":
        """Add soft hills over the whole map, at most ``amplitude`` world units high.

        ``scale`` is the size of a hill in cells. With ``order`` above 1, the
        hills look the same after a turn of ``1 / order`` around the map
        centre: give the number of players for a fair map.
        """
        self._height_ops.append(("relief", float(amplitude), max(8.0, float(scale)), max(1, int(order)), seed))
        return self

    def add_mesa(
        self,
        center: tuple[float, float],
        radius: float,
        height: float,
        edge_width: float = 5.0,
        waves: tuple = (),
        turn: float = 0.0,
        cliff: bool = False,
    ) -> "MapBuilder":
        """Add high ground with a flat top and an irregular outline.

        ``waves`` come from ``landscape.lobes``; ``turn`` (radians) turns the
        shape. With ``cliff`` the side is a wall: add a ramp as the way up.
        """
        table = tuple(landscape.outline(max(1.0, float(radius)), waves, turn))
        self._height_ops.append((
            "shape", float(center[0]), float(center[1]), table, max(0.5, float(edge_width)),
            float(height), None, False, (0.02, 0.98) if cliff else None, 0.0, 0,
        ))
        return self

    def add_mound(
        self,
        center: tuple[float, float],
        radius: float,
        height: float,
        waves: tuple = (),
        turn: float = 0.0,
        rough: float = 0.0,
        seed: int | None = 0,
        impassable: bool = False,
    ) -> "MapBuilder":
        """Add a hill with an irregular outline. ``rough`` (0..0.5) makes it rugged.

        With ``impassable`` it is a mountain: no unit can cross its higher part.
        """
        radius = max(1.0, float(radius))
        table = tuple(landscape.outline(radius, waves, turn))
        # The slope goes from the top to the outline in each direction.
        self._height_ops.append((
            "shape", float(center[0]), float(center[1]), table, max(table),
            float(height), None, False, (0.3, 9.9) if impassable else None, float(rough), seed,
        ))
        return self

    def add_mountains(
        self,
        points: list[tuple[float, float]],
        height: float,
        width: float | list[float] = 9.0,
        strengths: list[float] | None = None,
        rough: float = 0.3,
        seed: int | None = 0,
        impassable: bool = True,
    ) -> "MapBuilder":
        """Add a chain of mountains along a line of points.

        ``width`` is the half width in cells; ``strengths`` (about 0..1.2)
        is the height at each point, for peaks and saddles. Both can be one
        value, or one value for each point. The foot of the mountains is a
        slope; with ``impassable`` no unit can cross the higher part. Leave a
        gap between two chains as a pass.
        """
        if len(points) < 2:
            raise ValueError("a chain of mountains needs at least 2 points")
        count = len(points)
        widths = [float(v) for v in width] if isinstance(width, (list, tuple)) else [float(width)] * count
        if len(widths) != count or (strengths is not None and len(strengths) != count):
            raise ValueError("give one width and one strength for each point")
        edge = max(1.0, sum(widths) / count)
        self._height_ops.append((
            "band", tuple((float(x), float(y)) for x, y in points), tuple(widths), edge, float(height), None,
            None if strengths is None else tuple(float(v) for v in strengths),
            (0.3, 9.9) if impassable else None, float(rough), seed,
        ))
        return self

    def add_mountain_rim(
        self,
        radius: float,
        height: float,
        waves: tuple = (),
        edge_width: float = 12.0,
        rough: float = 0.3,
        seed: int | None = 0,
        outline: list[float] | None = None,
    ) -> "MapBuilder":
        """Put mountains around the map: the ground rises beyond ``radius`` cells from the centre.

        ``outline`` is a table from ``landscape.outline`` or
        ``landscape.box_outline``; it takes the place of ``radius`` and ``waves``.
        """
        table = tuple(outline) if outline else tuple(landscape.outline(max(1.0, float(radius)), waves))
        self._height_ops.append((
            "shape", self.width / 2.0, self.height / 2.0, table, max(1.0, float(edge_width)),
            float(height), None, True, (0.3, 9.9), float(rough), seed,
        ))
        return self

    # ── Water ──────────────────────────────────────────────────────────

    def set_water_level(self, world_height: float | None) -> "MapBuilder":
        """Put a water surface over the whole map, at this height.

        Ground below the surface is under water, and ground units cannot
        cross it. The lakes, rivers and seas of this builder dig the ground
        below the surface; all other ground stays dry. The file holds the
        height as a whole number. ``None`` takes the water away.
        """
        self._water_level = None if world_height is None else float(int(round(min(max(world_height, 1.0), MAX_HEIGHT))))
        return self

    @property
    def water_level(self) -> float | None:
        return self._water_level

    def _water_floor(self, depth: float) -> float:
        """The height of the ground under water. Makes the water if there is none."""
        if self._water_level is None:
            self.set_water_level(max(3.0, self._base_height - 4.0))
        if ("floor",) not in self._height_ops:
            # The ground that is there now stays dry.
            self._height_ops.append(("floor",))
        return max(0.0, self._water_level - max(1.0, float(depth)))

    def add_lake(
        self,
        center: tuple[float, float],
        radius: float,
        depth: float = 8.0,
        bank: float = 6.0,
        waves: tuple = (),
        turn: float = 0.0,
    ) -> "MapBuilder":
        """Add a lake with an irregular shore. ``bank`` is the width of its slope in cells."""
        target = self._water_floor(depth)
        table = tuple(landscape.outline(max(2.0, float(radius)), waves, turn))
        self._height_ops.append((
            "shape", float(center[0]), float(center[1]), table, max(1.0, float(bank)),
            0.0, target, False, None, 0.0, 0,
        ))
        return self

    def add_sea(
        self,
        radius: float,
        depth: float = 10.0,
        beach: float = 10.0,
        waves: tuple = (),
        outline: list[float] | None = None,
    ) -> "MapBuilder":
        """Put the sea around the land: the ground beyond ``radius`` cells from the centre goes under water.

        ``outline`` is a table from ``landscape.outline`` or
        ``landscape.box_outline``; it takes the place of ``radius`` and ``waves``.
        """
        target = self._water_floor(depth)
        table = tuple(outline) if outline else tuple(landscape.outline(max(4.0, float(radius)), waves))
        self._height_ops.append((
            "shape", self.width / 2.0, self.height / 2.0, table, max(1.0, float(beach)),
            0.0, target, True, None, 0.0, 0,
        ))
        return self

    def add_river(
        self,
        points: list[tuple[float, float]],
        width: float | list[float] = 5.0,
        depth: float = 7.0,
        bank: float = 4.0,
    ) -> "MapBuilder":
        """Dig a river along a line of points. ``width`` is the half width of the water in cells.

        Ground units cannot cross a river: add a ford with ``add_ford``.
        """
        if len(points) < 2:
            raise ValueError("a river needs at least 2 points")
        target = self._water_floor(depth)
        count = len(points)
        bank = max(1.0, float(bank))
        widths = [float(v) for v in width] if isinstance(width, (list, tuple)) else [float(width)] * count
        if len(widths) != count:
            raise ValueError("give one width for each point")
        self._height_ops.append((
            "band", tuple((float(x), float(y)) for x, y in points), tuple(v + bank for v in widths), bank,
            0.0, target, None, None, 0.0, 0,
        ))
        return self

    def add_ford(
        self, start: tuple[float, float], end: tuple[float, float], width: float = 6.0,
    ) -> "MapBuilder":
        """Make a dry way through water, from one bank to the other.

        ``start`` and ``end`` are on the two banks. The way is ``width`` cells
        wide to each side. Add it after the water.
        """
        return self.add_ramp(start, end, width=width, dry=True)

    def survey(self) -> Ground:
        """The terrain as it is now: where units can go, and the ways between places.

        Ask it before you place buildings. The work is kept for ``build``.
        """
        heights, blocked = self._build_terrain(keep=True)
        hm = self._quantize(heights)
        return self._make_ground(hm, heights, blocked, terrain.cliff_cells(hm), self._water_cells(hm))

    def ground_now(self) -> Ground:
        """Like ``survey``, for a look at the terrain that keeps no work."""
        heights, blocked = self._build_terrain()
        hm = self._quantize(heights)
        return self._make_ground(hm, heights, blocked, terrain.cliff_cells(hm), self._water_cells(hm))

    # ── Objects ────────────────────────────────────────────────────────

    def add_object(
        self,
        type_name: str,
        position: tuple[float, float],
        angle: float = 0.0,
        owner: str | None = None,
        z: float = 0.0,
        scenery: bool | None = None,
    ) -> "MapBuilder":
        """Place an object.

        Args:
            type_name: name of the object in the game, for example "SupplyDock"
            position: (x, y) in cells
            angle: rotation in degrees
            owner: name of the owning team; default is the civilian team
            z: height above the ground in world units
            scenery: leave the object out where it would stand in water, on
                a cliff or inside a base. Default: true for plants and rocks.
        """
        if scenery is None:
            scenery = is_scenery(type_name)
        self._objects.append(
            _PendingObject(
                name=type_name,
                x=float(position[0]),
                y=float(position[1]),
                angle=math.radians(angle),
                owner=CIVILIAN_TEAM if owner is None else owner,
                z=float(z),
                scenery=bool(scenery),
            )
        )
        return self

    def add_road(self, points: list[tuple[float, float]], kind: str = "DirtRoad") -> "MapBuilder":
        """Lay a road along a line of points.

        A road is a picture on the ground: it changes no height and stops no
        unit. ``kind`` is the name of a road of the game, such as "DirtRoad",
        "GravelRoad" or "TwoLaneOld2". Two roads join where they have the
        same point; at most four road ends can meet in one point.
        """
        # The game joins two pieces only at exactly the same place.
        line = [(round(float(x) * 8.0) / 8.0, round(float(y) * 8.0) / 8.0) for x, y in points]
        line = [point for i, point in enumerate(line) if i == 0 or point != line[i - 1]]
        if len(line) >= 2:
            self._roads.append((kind, tuple(line)))
        return self

    def add_supply_dock(self, player_number: int, position: tuple[float, float], angle: float = 0.0) -> "MapBuilder":
        """Add a supply dock. ``player_number`` only documents who it is for."""
        return self.add_object("SupplyDock", position, angle=angle)

    def add_supply_pile(self, position: tuple[float, float], angle: float = 0.0) -> "MapBuilder":
        """Add a small supply pile."""
        return self.add_object("SupplyPileSmall", position, angle=angle)

    def add_tech_building(self, type_name: str, position: tuple[float, float], angle: float = 0.0) -> "MapBuilder":
        """Add a building that players can capture, for example "TechOilDerrick"."""
        return self.add_object(type_name, position, angle=angle)

    def _scatter(
        self,
        area: tuple[float, float, float, float],
        count: int,
        names: list[str] | tuple[str, ...],
        seed: int | None,
        angles: tuple[float, ...] | None = None,
    ) -> None:
        rng = random.Random(seed)
        x1, y1, x2, y2 = area
        x1, x2 = sorted((max(0.0, x1), min(float(self.width), x2)))
        y1, y2 = sorted((max(0.0, y1), min(float(self.height), y2)))
        for _ in range(max(0, int(count))):
            x = rng.uniform(x1, x2)
            y = rng.uniform(y1, y2)
            angle = rng.choice(angles) if angles else rng.uniform(0.0, 360.0)
            self.add_object(rng.choice(list(names)), (x, y), angle=angle)

    def add_trees(
        self,
        area: tuple[float, float, float, float],
        count: int = 20,
        tree_types: list[str] | None = None,
        seed: int | None = None,
    ) -> "MapBuilder":
        """Scatter trees in the rectangle (x1, y1, x2, y2). Base areas stay free."""
        self._scatter(area, count, tree_types or self._theme.trees, seed)
        return self

    def add_bushes(
        self,
        area: tuple[float, float, float, float],
        count: int = 20,
        seed: int | None = None,
    ) -> "MapBuilder":
        """Scatter bushes in a rectangle."""
        self._scatter(area, count, self._theme.bushes, seed)
        return self

    def add_rocks(
        self,
        area: tuple[float, float, float, float],
        count: int = 10,
        seed: int | None = None,
    ) -> "MapBuilder":
        """Scatter rocks in a rectangle."""
        self._scatter(area, count, self._theme.rocks, seed)
        return self

    def add_civilian_buildings(
        self,
        area: tuple[float, float, float, float],
        count: int = 5,
        seed: int | None = None,
    ) -> "MapBuilder":
        """Place civilian buildings in a rectangle."""
        self._scatter(area, count, OBJECTS["civilian"], seed, angles=(0.0, 90.0, 180.0, 270.0))
        return self

    # ── Players ────────────────────────────────────────────────────────

    def add_player_start(
        self,
        player_number: int,
        position: tuple[float, float],
        faction: object = None,
    ) -> "MapBuilder":
        """Add the start position of a player (1 to 8).

        The players of a skirmish choose their army in the game, so
        ``faction`` has no effect. It is kept for old callers.
        """
        if not 1 <= player_number <= MAX_SLOTS:
            raise ValueError(f"player number must be 1 to {MAX_SLOTS}")
        if player_number in self._starts:
            raise ValueError(f"player {player_number} has a start position already")
        x, y = self._clamp(position, margin=6.0)
        self._starts[player_number] = _Start(player_number, x, y)
        self._add_waypoint(f"Player_{player_number}_Start", x, y)
        return self

    def add_skirmish_players(
        self,
        num_players: int,
        positions: list[tuple[float, float]],
        with_ai_waypoints: bool = True,
    ) -> "MapBuilder":
        """Add the start positions of ``num_players`` players."""
        if len(positions) < num_players:
            raise ValueError(f"need {num_players} positions, got {len(positions)}")
        for i in range(num_players):
            self.add_player_start(i + 1, positions[i])
        self.auto_ai = with_ai_waypoints
        return self

    @property
    def start_positions(self) -> dict[int, tuple[float, float]]:
        return {n: (s.x, s.y) for n, s in sorted(self._starts.items())}

    # ── Waypoints and areas ────────────────────────────────────────────

    def _add_waypoint(self, name: str, x: float, y: float, labels: tuple[str, ...] = ()) -> int:
        waypoint = _Waypoint(self._next_waypoint_id, name, x, y, labels)
        self._next_waypoint_id += 1
        self._waypoints.append(waypoint)
        return waypoint.id

    def add_waypoint(self, name: str, position: tuple[float, float], path_label: str = "") -> int:
        """Add a named waypoint. Returns its id."""
        x, y = self._clamp(position)
        return self._add_waypoint(name, x, y, (path_label,) if path_label else ())

    def add_waypoint_path(self, label: str, points: list[tuple[float, float]]) -> list[int]:
        """Add a path: waypoints with a path label, linked in the given order."""
        ids = []
        for point in points:
            x, y = self._clamp(point, margin=2.0)
            ids.append(self._add_waypoint(f"{label} {len(ids) + 1}", x, y, (label,)))
        for first, second in zip(ids, ids[1:]):
            self._links.append((first, second))
        return ids

    def add_area(self, name: str, points: list[tuple[float, float]]) -> "MapBuilder":
        """Add a named area (polygon trigger). Points are in cells."""
        if len(points) < 3:
            raise ValueError("an area needs at least 3 points")
        trigger = PolygonTrigger(
            name=name,
            id=self._next_trigger_id,
            points=[(int(round(x * MAP_XY_FACTOR)), int(round(y * MAP_XY_FACTOR)), 0) for x, y in points],
        )
        self._next_trigger_id += 1
        self._triggers.append(trigger)
        return self

    # ── Lighting ───────────────────────────────────────────────────────

    def set_lighting(self, preset: LightingPreset | TimeOfDay) -> "MapBuilder":
        """Choose the time of day."""
        self._time_of_day = TimeOfDay(preset.value if isinstance(preset, LightingPreset) else preset)
        return self

    def set_custom_lighting(self, lighting: GlobalLighting) -> "MapBuilder":
        self._custom_lighting = lighting
        return self

    # ── Build ──────────────────────────────────────────────────────────

    def build(self, validate: bool = True) -> MapFile:
        """Build the map. Raises MapValidationError if the result is not valid."""
        # The helpers for the computer player add waypoints and areas. Keep
        # them out of the builder, so that build() can run again.
        saved = (
            list(self._waypoints), list(self._links), list(self._triggers),
            self._next_waypoint_id, self._next_trigger_id, self._next_unique,
        )
        try:
            map_file = self._build()
        finally:
            (
                self._waypoints, self._links, self._triggers,
                self._next_waypoint_id, self._next_trigger_id, self._next_unique,
            ) = saved
        if validate:
            from cnc_zh_map_maker.validate import MapValidationError, validate_map
            errors = [issue for issue in validate_map(map_file) if issue.is_error]
            if errors:
                raise MapValidationError(errors)
        return map_file

    def _build(self) -> MapFile:
        map_file = MapFile()
        heights, blocked = self._build_terrain()
        hm = self._quantize(heights)
        map_file.height_map = hm
        ranges = terrain.cell_ranges(hm)
        cliffs = terrain.cliff_cells(hm, ranges)
        water = self._water_cells(hm)
        map_file.blend_tiles = self._build_blend_tiles(hm, blocked, cliffs, water, ranges)
        map_file.world_info = PropertyDict().set_int("weather", int(self.weather))
        map_file.sides = standard_sides()
        map_file.lighting = self._custom_lighting or standard_lighting(self._time_of_day)
        ground = self._make_ground(hm, heights, blocked, cliffs, water)
        if self.auto_ai and len(self._starts) >= 2:
            self._add_ai_helpers(ground)
        map_file.objects = self._build_objects(ground)
        map_file.polygon_triggers = list(self._triggers) + self._water_triggers(water)
        map_file.waypoint_links = list(self._links)
        return map_file

    def _water_cells(self, hm: HeightMap) -> bytearray | None:
        """1 for each cell that is under water, or None for a map without water."""
        if self._water_level is None:
            return None
        return terrain.cells_below(hm, self._water_level)

    def _water_triggers(self, water: bytearray | None) -> list[PolygonTrigger]:
        """The water surface: one area over the whole map, as real maps have it."""
        if self._water_level is None or water is None or not any(water):
            return []
        b = self.border
        x0, y0 = -b * MAP_XY_FACTOR, -b * MAP_XY_FACTOR
        x1, y1 = (self._total_w - b) * MAP_XY_FACTOR, (self._total_h - b) * MAP_XY_FACTOR
        z = int(self._water_level)
        used = {trigger.id for trigger in self._triggers}
        number = max(used, default=0) + 1
        return [PolygonTrigger(
            name=WATER_AREA_NAME,
            id=number,
            is_water=1,
            points=[(int(x0), int(y0), z), (int(x1), int(y0), z), (int(x1), int(y1), z), (int(x0), int(y1), z)],
        )]

    def _make_ground(
        self, hm: HeightMap, heights: array, blocked: bytearray, cliffs: bytearray, water: bytearray | None,
    ) -> Ground:
        """Where units can go: not on a cliff, not in water, not outside the playable area."""
        w, h, b = hm.width, hm.height, self.border
        cells = terrain.merge_cells(cliffs, blocked, water)
        outside = b"\x01" * w
        for gy in range(h):
            if gy < b or gy >= h - b - 1:
                cells[gy * w:(gy + 1) * w] = outside
            else:
                cells[gy * w:gy * w + b] = outside[:b]
                cells[gy * w + w - b - 1:(gy + 1) * w] = outside[:b + 1]
        return Ground(w, h, b, heights, cells, water or bytearray(w * h))

    def build_and_save(
        self,
        output_dir: str | Path | None = None,
        compress: bool = False,
    ) -> Path:
        """Build the map and write ``<output_dir>/<name>/<name>.map``.

        The game only lists a map that sits in a folder with the same name.
        A preview image ``<name>.tga`` goes next to the map.
        """
        map_file = self.build()
        return save_map(map_file, self.name, output_dir, compress=compress)

    # ── Internal: coordinates ──────────────────────────────────────────

    def _clamp(self, position: tuple[float, float], margin: float = 1.0) -> tuple[float, float]:
        x = min(max(float(position[0]), margin), self.width - margin)
        y = min(max(float(position[1]), margin), self.height - margin)
        return x, y

    # ── Internal: heights ──────────────────────────────────────────────

    def _build_terrain(self, keep: bool = False) -> tuple[array, bytearray]:
        """The height of every grid point, and the cells that a wall covers.

        The second value has 1 for each cell that no unit can cross, whatever
        its slope. WorldBuilder has a tool that paints cells impassable, and
        real maps use it a lot. The walls made with ``cliff=True`` and the
        mountains are painted in the same way. A ramp or a flat place made
        later opens them again.

        With ``keep`` the result stays in the builder, and the next call
        starts from it: it only does the work that was added since.
        """
        w, h, b = self._total_w, self._total_h, self.border
        ops = self._height_ops
        key = (w, h, b, self._base_height, self._water_level)
        cache = self._terrain_cache
        done = 0
        if cache is not None and cache[0] == key and cache[1] == ops[:len(cache[1])]:
            done = len(cache[1])
            heights, blocked = array("f", cache[2]), bytearray(cache[3])
        else:
            heights = array("f", [self._base_height]) * (w * h)
            blocked = bytearray(w * h)
        for op in ops[done:]:
            self._apply_height_op(op, heights, blocked)
        if keep:
            self._terrain_cache = (key, list(ops), array("f", heights), bytearray(blocked))

        if self.auto_flatten_bases:
            for start in self._starts.values():
                self._flatten(heights, start.x, start.y, self.base_radius, self.base_radius * 0.6)
                self._block_circle(blocked, start.x, start.y, 0.0, self.base_radius, 0)
        return heights, blocked

    def _block_cells(self, x_lo: float, x_hi: float, y_lo: float, y_hi: float):
        """The cells of a box: (index, x, y) with the middle of each cell."""
        w, h, b = self._total_w, self._total_h, self.border
        x0, x1 = max(0, int(math.floor(x_lo)) + b), min(w - 2, int(math.ceil(x_hi)) + b)
        y0, y1 = max(0, int(math.floor(y_lo)) + b), min(h - 2, int(math.ceil(y_hi)) + b)
        for gy in range(y0, y1 + 1):
            for gx in range(x0, x1 + 1):
                yield gy * w + gx, gx - b + 0.5, gy - b + 0.5

    def _block_circle(self, blocked: bytearray, cx: float, cy: float, inner: float, outer: float, value: int) -> None:
        for i, x, y in self._block_cells(cx - outer, cx + outer, cy - outer, cy + outer):
            if inner <= math.hypot(x - cx, y - cy) <= outer:
                blocked[i] = value

    def _block_line(
        self, blocked: bytearray, sx: float, sy: float, ex: float, ey: float, reach: float, value: int,
    ) -> None:
        for i, x, y in self._block_cells(
            min(sx, ex) - reach, max(sx, ex) + reach, min(sy, ey) - reach, max(sy, ey) + reach,
        ):
            if _segment_distance(x, y, sx, sy, ex, ey)[0] <= reach:
                blocked[i] = value

    def _apply_height_op(self, op: tuple, heights: array, blocked: bytearray) -> None:
        w, h, b = self._total_w, self._total_h, self.border

        def box(cx: float, cy: float, r: float) -> tuple[int, int, int, int]:
            return (
                max(0, int(math.floor(cx - r)) + b),
                min(w - 1, int(math.ceil(cx + r)) + b),
                max(0, int(math.floor(cy - r)) + b),
                min(h - 1, int(math.ceil(cy + r)) + b),
            )

        kind = op[0]
        if kind == "hill":
            _, cx, cy, radius, height, falloff = op
            if radius <= 0:
                return
            x0, x1, y0, y1 = box(cx, cy, radius)
            for gy in range(y0, y1 + 1):
                dy = gy - b - cy
                for gx in range(x0, x1 + 1):
                    dx = gx - b - cx
                    dist = math.sqrt(dx * dx + dy * dy)
                    if dist < radius:
                        heights[gy * w + gx] += height * (1.0 - dist / radius) ** falloff
        elif kind == "plateau":
            _, cx, cy, radius, height, edge, cliff = op
            if radius <= 0:
                return
            x0, x1, y0, y1 = box(cx, cy, radius)
            for gy in range(y0, y1 + 1):
                dy = gy - b - cy
                for gx in range(x0, x1 + 1):
                    dx = gx - b - cx
                    dist = math.sqrt(dx * dx + dy * dy)
                    if dist < radius:
                        heights[gy * w + gx] += height * _smoothstep((radius - dist) / edge)
            if cliff:
                self._block_circle(blocked, cx, cy, max(0.0, radius - edge - 0.5), radius + 0.5, 1)
        elif kind == "ridge":
            _, sx, sy, ex, ey, height, width, cliff = op
            # A wall has a flat top and steep sides. A ridge is round.
            side = _wall_side(width, height) if cliff else width
            x0 = max(0, int(math.floor(min(sx, ex) - width)) + b)
            x1 = min(w - 1, int(math.ceil(max(sx, ex) + width)) + b)
            y0 = max(0, int(math.floor(min(sy, ey) - width)) + b)
            y1 = min(h - 1, int(math.ceil(max(sy, ey) + width)) + b)
            for gy in range(y0, y1 + 1):
                for gx in range(x0, x1 + 1):
                    dist, _t = _segment_distance(gx - b, gy - b, sx, sy, ex, ey)
                    if dist < width:
                        heights[gy * w + gx] += height * _smoothstep((width - dist) / side)
            if cliff:
                self._block_line(blocked, sx, sy, ex, ey, width, 1)
        elif kind == "ramp":
            _, sx, sy, ex, ey, width, max_slope, dry = op
            # The file holds no height out of this range.
            lowest = self._dry_height() if dry else 0.0
            start_h = min(max(heights[self._index(sx, sy)], lowest), MAX_HEIGHT)
            end_h = min(max(heights[self._index(ex, ey)], lowest), MAX_HEIGHT)
            if max_slope is not None:
                limit = max_slope * math.hypot(ex - sx, ey - sy)
                start_h = max(min(max(start_h, end_h - limit), end_h + limit), lowest)
            reach = width * 1.6
            x0 = max(0, int(math.floor(min(sx, ex) - reach)) + b)
            x1 = min(w - 1, int(math.ceil(max(sx, ex) + reach)) + b)
            y0 = max(0, int(math.floor(min(sy, ey) - reach)) + b)
            y1 = min(h - 1, int(math.ceil(max(sy, ey) + reach)) + b)
            for gy in range(y0, y1 + 1):
                for gx in range(x0, x1 + 1):
                    dist, t = _segment_distance(gx - b, gy - b, sx, sy, ex, ey)
                    if dist < reach:
                        target = start_h + (end_h - start_h) * t
                        weight = 1.0 if dist <= width else _smoothstep((reach - dist) / (reach - width))
                        i = gy * w + gx
                        heights[i] += (target - heights[i]) * weight
            self._block_line(blocked, sx, sy, ex, ey, width, 0)
        elif kind == "noise":
            _, amplitude, scale, seed = op
            noise = _ValueNoise(seed)
            for gy in range(h):
                ny = gy / scale
                row = gy * w
                for gx in range(w):
                    heights[row + gx] += amplitude * noise.at(gx / scale, ny)
        elif kind == "relief":
            _, amplitude, scale, order, seed = op
            field = landscape.relief_field(w, h, b, self.width / 2.0, self.height / 2.0, order, scale, seed)
            for i, value in enumerate(field):
                heights[i] += amplitude * value
        elif kind == "flatten":
            _, cx, cy, radius, blend = op
            self._flatten(heights, cx, cy, radius, blend)
            self._block_circle(blocked, cx, cy, 0.0, radius, 0)
        elif kind == "floor":
            # Dry land stays dry: no hollow of the ground is under the water.
            if self._water_level is not None:
                low = self._dry_height()
                for i, value in enumerate(heights):
                    if value < low:
                        heights[i] = low
        elif kind in ("shape", "band"):
            if kind == "shape":
                _, cx, cy, table, edge, amount, target, outside, block, rough, seed = op
                cells, weights = landscape.shape_cells(w, h, b, cx, cy, list(table), edge, outside)
            else:
                _, points, widths, edge, amount, target, strengths, block, rough, seed = op
                cells, weights = landscape.band_cells(
                    w, h, b, list(points), list(widths), edge, None if strengths is None else list(strengths),
                )
            if target is not None:
                for i, weight in zip(cells, weights):
                    heights[i] += (target - heights[i]) * (1.0 if weight > 1.0 else weight)
            elif rough:
                # Rugged ground: the higher, the rougher. Large bumps make
                # peaks and saddles, small ones make the rock.
                noise = _ValueNoise(seed)
                at = noise.at
                for i, weight in zip(cells, weights):
                    x, y = i % w, i // w
                    bump = 1.0 + rough * (1.3 * at(x / 13.0, y / 13.0) + 0.7 * at(x / 4.5, y / 4.5))
                    heights[i] += amount * weight * bump
            else:
                for i, weight in zip(cells, weights):
                    heights[i] += amount * weight
            if block is not None:
                low, high = block
                last_x, last_y = w - 2, h - 2
                for i, weight in zip(cells, weights):
                    if low <= weight <= high and i % w <= last_x and i // w <= last_y:
                        blocked[i] = 1

    def _dry_height(self) -> float:
        """The lowest height of dry land; 0 for a map without water."""
        return 0.0 if self._water_level is None else self._water_level + LAND_ABOVE_WATER

    def _index(self, x: float, y: float) -> int:
        gx = min(max(int(round(x)) + self.border, 0), self._total_w - 1)
        gy = min(max(int(round(y)) + self.border, 0), self._total_h - 1)
        return gy * self._total_w + gx

    def _flatten(self, heights: array, cx: float, cy: float, radius: float, blend: float) -> None:
        w, h, b = self._total_w, self._total_h, self.border
        # The base takes the mean height of the ground it stands on.
        samples = []
        probe = max(2, int(radius / 2))
        for dy in range(-probe, probe + 1, 2):
            for dx in range(-probe, probe + 1, 2):
                samples.append(heights[self._index(cx + dx, cy + dy)])
        # A flat place is for a base or a building: it is dry land.
        target = max(sum(samples) / len(samples), self._dry_height())
        target = round(target / MAP_HEIGHT_SCALE) * MAP_HEIGHT_SCALE
        reach = radius + blend
        x0 = max(0, int(math.floor(cx - reach)) + b)
        x1 = min(w - 1, int(math.ceil(cx + reach)) + b)
        y0 = max(0, int(math.floor(cy - reach)) + b)
        y1 = min(h - 1, int(math.ceil(cy + reach)) + b)
        for gy in range(y0, y1 + 1):
            dy = gy - b - cy
            for gx in range(x0, x1 + 1):
                dx = gx - b - cx
                dist = math.sqrt(dx * dx + dy * dy)
                if dist >= reach:
                    continue
                weight = 1.0 if dist <= radius or blend <= 0 else _smoothstep((reach - dist) / blend)
                i = gy * w + gx
                heights[i] += (target - heights[i]) * weight

    def _quantize(self, heights: array) -> HeightMap:
        data = bytearray(len(heights))
        scale = 1.0 / MAP_HEIGHT_SCALE
        for i, value in enumerate(heights):
            step = int(value * scale + 0.5)
            data[i] = 0 if step < 0 else 255 if step > 255 else step
        return HeightMap(
            width=self._total_w,
            height=self._total_h,
            border_size=self.border,
            boundaries=[(self.width, self.height)],
            data=data,
        )

    # ── Internal: textures ─────────────────────────────────────────────

    def _build_blend_tiles(
        self,
        hm: HeightMap,
        blocked: bytearray | None = None,
        cliffs: bytearray | None = None,
        water: bytearray | None = None,
        ranges: bytearray | None = None,
    ) -> BlendTileData:
        w, h, b = hm.width, hm.height, self.border
        blocked = blocked or bytearray(w * h)
        if ranges is None:
            ranges = terrain.cell_ranges(hm)
        cliffs = cliffs if cliffs is not None else terrain.cliff_cells(hm, ranges)
        grid = bytearray(w * h)  # texture class of each cell, 0 is the base
        data = bytes(hm.data)
        size = w * h

        def paint_where(mask, tex_id: int) -> None:
            """Give the texture to every cell that has 1 in the mask."""
            flags = int.from_bytes(mask, "little")
            if flags:
                # One byte for each cell: all work is done on whole numbers.
                kept = int.from_bytes(grid, "little") & ~(flags * 255)
                grid[:] = (kept | (flags * tex_id)).to_bytes(size, "little")

        for op in self._paint_ops:
            kind, tex_id = op[0], op[1]
            if kind == "circle":
                _, _, cx, cy, radius = op
                x0 = max(0, int(math.floor(cx - radius)) + b)
                x1 = min(w - 1, int(math.ceil(cx + radius)) + b)
                y0 = max(0, int(math.floor(cy - radius)) + b)
                y1 = min(h - 1, int(math.ceil(cy + radius)) + b)
                r2 = radius * radius
                for gy in range(y0, y1 + 1):
                    dy = gy - b + 0.5 - cy
                    for gx in range(x0, x1 + 1):
                        dx = gx - b + 0.5 - cx
                        if dx * dx + dy * dy <= r2:
                            grid[gy * w + gx] = tex_id
            elif kind == "rect":
                _, _, x1f, y1f, x2f, y2f = op
                x0 = max(0, int(round(x1f)) + b)
                x1 = min(w, int(round(x2f)) + b)
                y0 = max(0, int(round(y1f)) + b)
                y1 = min(h, int(round(y2f)) + b)
                if x1 > x0:
                    for gy in range(y0, y1):
                        grid[gy * w + x0:gy * w + x1] = bytes([tex_id]) * (x1 - x0)
            elif kind == "patches":
                _, _, coverage, scale, seed, order = op
                if coverage <= 0.0:
                    continue
                values = landscape.relief_field(
                    w, h, b, self.width / 2.0, self.height / 2.0, order, scale, seed, octaves=2, step=3,
                )
                # The limit that gives the wanted share of the map.
                sample = sorted(values[::7])
                limit = sample[min(len(sample) - 1, int(len(sample) * (1.0 - coverage)))] if coverage < 1.0 else -9.0
                paint_where(bytes(1 if value > limit else 0 for value in values), tex_id)
            elif kind == "cliffs":
                _, _, min_slope, max_slope, walls = op
                low = min_slope / MAP_HEIGHT_SCALE
                high = 1e9 if max_slope is None else max_slope / MAP_HEIGHT_SCALE
                steep = ranges.translate(bytes(1 if low < value <= high else 0 for value in range(256)))
                # A wall shows the cliff texture, so that players see it.
                paint_where(terrain.merge_cells(steep, blocked) if walls else steep, tex_id)
            elif kind == "shore":
                _, _, bed_id, land, shallow = op
                if water is None or not any(water):
                    continue
                deep = terrain.shrink_cells(water, w, h, shallow) if shallow else water
                near = terrain.grow_cells(water, w, h, land) if land else water
                beach = int.from_bytes(near, "little") & ~int.from_bytes(deep, "little")
                paint_where(beach.to_bytes(size, "little"), tex_id)
                if bed_id >= 0:
                    paint_where(deep, bed_id)
            elif kind == "heights":
                _, _, low, high = op
                band = bytes(1 if low <= v * MAP_HEIGHT_SCALE <= high else 0 for v in range(256))
                paint_where(data.translate(band), tex_id)
            elif kind == "shape":
                _, _, cx, cy, table = op
                cells, _weights = landscape.shape_cells(w, h, b, cx, cy, list(table), 0.5)
                for i in cells:
                    grid[i] = tex_id
            elif kind == "band":
                _, _, points, half_width = op
                cells, _weights = landscape.band_cells(w, h, b, list(points), half_width, 0.5)
                for i in cells:
                    grid[i] = tex_id

        classes: list[TextureClass] = []
        first_tile = 0
        for name in self._textures:
            num_tiles, tile_width = texture_shape(name)
            classes.append(TextureClass(first_tile=first_tile, num_tiles=num_tiles, width=tile_width, name=name))
            first_tile += num_tiles
        if first_tile > NUM_SOURCE_TILES:
            raise ValueError(
                f"the textures need {first_tile} tiles, the game allows {NUM_SOURCE_TILES}"
            )

        if len(classes) > 1 and self.auto_blend:
            terrain.smooth_classes(grid, w, h)

        bt = BlendTileData()
        tiles = array("h", bytes(2 * w * h))
        if len(classes) == 1:
            tex = classes[0]
            for gy in range(h):
                row = gy * w
                for gx in range(w):
                    tiles[row + gx] = terrain.tile_index(tex, gx, gy)
        else:
            for gy in range(h):
                row = gy * w
                for gx in range(w):
                    tiles[row + gx] = terrain.tile_index(classes[grid[row + gx]], gx, gy)
        bt.tile_ndxes = tiles
        if len(classes) > 1 and self.auto_blend:
            bt.blend_tile_ndxes, bt.blended_tiles = terrain.build_blends(grid, w, h, classes)
        else:
            bt.blend_tile_ndxes = array("h", bytes(2 * w * h))
        bt.extra_blend_tile_ndxes = array("h", bytes(2 * w * h))
        bt.cliff_info_ndxes = array("h", bytes(2 * w * h))
        # The cliff flag of a cell: too steep, or under a wall.
        flags = terrain.merge_cells(cliffs, blocked)
        for gy in range(h):
            flags[gy * w + w - 1] = 0
        flags[(h - 1) * w:] = bytes(w)
        bt.cell_cliff_state = terrain.pack_cells(flags, w, h, bt.version)
        bt.num_bitmap_tiles = first_tile
        bt.texture_classes = classes
        return bt

    # ── Internal: computer player helpers ──────────────────────────────

    def _add_ai_helpers(self, ground: Ground) -> None:
        """Add what the skirmish computer player needs for each start.

        The computer player attacks player N along the paths "CenterN",
        "FlankN" and "BackdoorN": each path leads into the base of player N.
        It guards the areas "InnerPerimeterN" and "OuterPerimeterN".
        """
        starts = [self._starts[n] for n in sorted(self._starts)]
        existing_labels = {label.lower() for wp in self._waypoints for label in wp.labels}
        existing_areas = {trigger.name for trigger in self._triggers}
        home = (starts[0].x, starts[0].y)

        def on_land(x: float, y: float, margin: float = 3.0) -> tuple[float, float]:
            """The place nearest to (x, y) that units reach from the first base."""
            x, y = self._clamp((x, y), margin=margin)
            return ground.snap(x, y, home) or (x, y)

        for start in starts:
            others = [s for s in starts if s is not start]
            ox = sum(s.x for s in others) / len(others)
            oy = sum(s.y for s in others) / len(others)
            dx, dy = start.x - ox, start.y - oy
            length = math.hypot(dx, dy)
            if length < 1.0:
                # The other starts lie around this one: come from the map centre.
                ox, oy = self.width / 2.0, self.height / 2.0
                dx, dy = start.x - ox, start.y - oy
                length = math.hypot(dx, dy)
            if length < 1.0:
                # The start is the map centre: the attack comes from the north.
                dx, dy = 0.0, -1.0
                length = min(self.width, self.height) / 2.0
            ux, uy = dx / length, dy / length          # towards this base
            px, py = -uy, ux                           # to the left of the attacker
            nearest = min(math.hypot(start.x - s.x, start.y - s.y) for s in others)

            # A path starts outside the base of the attacker and ends at the
            # edge of this base: in front of it, or at one of its sides. Real
            # maps end a path about 400 world units from the start position.
            front = min(self.base_radius + 22.0, length * 0.3)
            beside = min(self.base_radius + 18.0, length * 0.3)
            away = min(self.base_radius + 12.0, length * 0.3)
            swing = min(length * 0.45, min(self.width, self.height) * 0.4)
            edge = min(12.0, min(self.width, self.height) * 0.08)
            routes = {
                PATH_CENTER: (0.0, (start.x - ux * front, start.y - uy * front)),
                PATH_FLANK: (1.0, self._clamp((start.x + px * beside, start.y + py * beside), edge)),
                PATH_BACKDOOR: (-1.0, self._clamp((start.x - px * beside, start.y - py * beside), edge)),
            }
            for label, (side, (end_x, end_y)) in routes.items():
                name = f"{label}{start.number}"
                if name.lower() in existing_labels:
                    continue
                begin_x = ox + ux * away + px * side * 6.0
                begin_y = oy + uy * away + py * side * 6.0
                # The path swings out to one side: its middle is a place there.
                ctrl_x = (begin_x + end_x) / 2.0 + px * side * swing
                ctrl_y = (begin_y + end_y) / 2.0 + py * side * swing
                legs = [on_land(begin_x, begin_y)]
                if side:
                    legs.append(on_land(
                        0.25 * begin_x + 0.5 * ctrl_x + 0.25 * end_x,
                        0.25 * begin_y + 0.5 * ctrl_y + 0.25 * end_y,
                    ))
                legs.append(on_land(end_x, end_y))
                # Units walk from point to point: each piece is a way that
                # exists, around the water and the mountains.
                line = [legs[0]]
                for first, second in zip(legs, legs[1:]):
                    way = ground.route(first, second) or [first, second]
                    line.extend(way[1:])
                total = landscape.line_length(line)
                points = landscape.resample(line, min(24.0, max(6.0, total / 3.0)))
                points = [point for i, point in enumerate(points) if i == 0 or math.hypot(
                    point[0] - points[i - 1][0], point[1] - points[i - 1][1]) > 0.5]
                while len(points) < 3:
                    points.insert(1, ((points[0][0] + points[1][0]) / 2.0, (points[0][1] + points[1][1]) / 2.0)
                                  if len(points) > 1 else points[0])
                ids = [
                    self._add_waypoint(f"{name} {i + 1}", x, y, (name,))
                    for i, (x, y) in enumerate(points)
                ]
                self._links.extend(zip(ids, ids[1:]))

            # Real maps: the inner area is about 50 cells from the start to its
            # side, the outer area about 65. Small maps get smaller areas.
            inner = min(max(nearest * 0.30, self.base_radius + 4.0), 48.0)
            outer = min(max(nearest * 0.46, inner + 8.0), 66.0)
            for label, radius in ((AREA_INNER, inner), (AREA_OUTER, outer)):
                name = f"{label}{start.number}"
                if name in existing_areas:
                    continue
                x0, x1 = max(0.0, start.x - radius), min(float(self.width), start.x + radius)
                y0, y1 = max(0.0, start.y - radius), min(float(self.height), start.y + radius)
                self.add_area(name, [(x0, y0), (x1, y0), (x1, y1), (x0, y1)])

        if AREA_COMBAT not in existing_areas:
            self.add_area(
                AREA_COMBAT,
                [(0, 0), (self.width, 0), (self.width, self.height), (0, self.height)],
            )

    # ── Internal: objects ──────────────────────────────────────────────

    def _build_objects(self, ground: Ground) -> list[MapObject]:
        objects: list[MapObject] = []
        starts = list(self._starts.values())
        keep_free = self.base_radius * 0.8

        for pending in self._objects:
            x, y = pending.x, pending.y
            if pending.scenery:
                # Trees and rocks must not block a base, stand on a cliff or in water.
                if any(math.hypot(x - s.x, y - s.y) < keep_free for s in starts):
                    continue
                if 0.0 <= x <= self.width and 0.0 <= y <= self.height:
                    if not ground.is_free(x, y):
                        continue
                elif ground.is_water(x, y) or ground.slope_at(x, y, 1) > 7.0:
                    # Outside the playable area: the land that players see.
                    continue
            props = _object_props(pending.owner, f"{pending.name} {self._next_unique}")
            self._next_unique += 1
            objects.append(
                MapObject(
                    x=x * MAP_XY_FACTOR,
                    y=y * MAP_XY_FACTOR,
                    z=pending.z,
                    angle=pending.angle,
                    flags=0,
                    name=pending.name,
                    props=props,
                )
            )

        # A road is a pair of objects for each piece: the game reads the
        # second point from the object that follows the first.
        for kind, line in self._roads:
            for first, second in zip(line, line[1:]):
                for flag, (x, y) in ((ObjectFlags.ROAD_POINT1, first), (ObjectFlags.ROAD_POINT2, second)):
                    props = _object_props(NEUTRAL_TEAM, f"{kind} {self._next_unique}")
                    self._next_unique += 1
                    objects.append(MapObject(
                        x=x * MAP_XY_FACTOR, y=y * MAP_XY_FACTOR, z=0.0, angle=0.0,
                        flags=int(flag), name=kind, props=props,
                    ))

        for waypoint in self._waypoints:
            props = _object_props(NEUTRAL_TEAM, waypoint.name)
            props.set_int("waypointID", waypoint.id)
            props.set_ascii("waypointName", waypoint.name)
            if waypoint.labels:
                labels = (list(waypoint.labels) + ["", "", ""])[:3]
                props.set_ascii("waypointPathLabel1", labels[0])
                props.set_ascii("waypointPathLabel2", labels[1])
                props.set_ascii("waypointPathLabel3", labels[2])
            objects.append(
                MapObject(
                    x=waypoint.x * MAP_XY_FACTOR,
                    y=waypoint.y * MAP_XY_FACTOR,
                    z=0.0,
                    angle=0.0,
                    flags=0,
                    name=WAYPOINT_OBJECT_NAME,
                    props=props,
                )
            )
        return objects


# ── Shared pieces of a standard map ────────────────────────────────────────

def _object_props(owner_team: str, unique_id: str) -> PropertyDict:
    """Properties WorldBuilder gives every object, in its order."""
    props = PropertyDict()
    props.set_int("objectInitialHealth", 100)
    props.set_bool("objectEnabled", True)
    props.set_bool("objectIndestructible", False)
    props.set_bool("objectUnsellable", False)
    props.set_bool("objectPowered", True)
    props.set_bool("objectRecruitableAI", True)
    props.set_bool("objectTargetable", False)
    props.set_ascii("originalOwner", owner_team)
    props.set_ascii("uniqueID", unique_id)
    props.set_ascii("objectLayer", "")
    return props


def standard_sides() -> SidesList:
    """The players, teams and (empty) script lists of a skirmish map.

    With no scripts in the map, the game loads its own skirmish scripts and
    gives them to the sides named "Skirmish<Army>".
    """
    sides = SidesList()

    def add(name: str, display: str, faction: str) -> None:
        props = PropertyDict()
        props.set_ascii("playerName", name)
        props.set_bool("playerIsHuman", False)
        props.set_unicode("playerDisplayName", display)
        props.set_ascii("playerFaction", faction)
        props.set_ascii("playerAllies", "")
        props.set_ascii("playerEnemies", "")
        sides.sides.append(Side(props=props))
        team = PropertyDict()
        team.set_ascii("teamName", "team" + name)
        team.set_ascii("teamOwner", name)
        team.set_bool("teamIsSingleton", True)
        sides.teams.append(Team(props=team))
        sides.script_lists.append(ScriptList())

    add("", "Neutral", "")
    add("PlyrCivilian", "PlyrCivilian", "FactionCivilian")
    for army in SKIRMISH_FACTIONS:
        add("Skirmish" + army, "Skirmish" + army, "Faction" + army)
    return sides


def _light(ambient=(0.0, 0.0, 0.0), diffuse=(0.0, 0.0, 0.0), pos=(0.0, 0.0, -1.0)) -> Light:
    return Light(ambient=ambient, diffuse=diffuse, light_pos=pos)


def standard_lighting(time_of_day: TimeOfDay = TimeOfDay.AFTERNOON) -> GlobalLighting:
    """Lighting with the values most real maps hold for each time of day."""
    morning_pos = (-0.96, 0.05, -0.29)
    morning = TimeOfDayLighting(
        terrain=[_light((0.501961, 0.392157, 0.301961), (0.901961, 0.705882, 0.6), morning_pos), _light(), _light()],
        objects=[_light((0.501961, 0.4, 0.301961), (0.901961, 0.701961, 0.6), morning_pos), _light(), _light()],
    )
    sun = ((0.219608, 0.203922, 0.172549), (1.0, 1.0, 1.0), (-0.81, 0.38, -0.45))
    fill_pos = (0.79, 0.62, 0.0)
    back = _light(diffuse=(0.117647, 0.117647, 0.078431), pos=(0.81, -0.48, -0.34))
    afternoon = TimeOfDayLighting(
        terrain=[_light(*sun), _light(diffuse=(0.235294, 0.235294, 0.470588), pos=fill_pos), back],
        objects=[_light(*sun), _light(diffuse=(0.235294, 0.235294, 0.313725), pos=fill_pos), back],
    )
    dusk = ((0.25098, 0.231373, 0.2), (0.6, 0.501961, 0.4), (-1.0, 0.0, -0.2))
    evening = TimeOfDayLighting(
        terrain=[_light(*dusk), _light(), _light()],
        objects=[_light(*dusk), _light(), _light()],
    )
    dark = ((0.1, 0.1, 0.15), (0.2, 0.2, 0.3), (-1.0, 1.0, -2.0))
    night = TimeOfDayLighting(
        terrain=[_light(*dark), _light(), _light()],
        objects=[_light(*dark), _light(), _light()],
    )
    return GlobalLighting(
        time_of_day=int(time_of_day),
        times=[morning, afternoon, evening, night],
        shadow_color=0x7FA0A0A0,
    )


def save_map(
    map_file: MapFile,
    name: str,
    output_dir: str | Path | None = None,
    compress: bool = False,
) -> Path:
    """Write ``<output_dir>/<name>/<name>.map`` and the preview image."""
    from cnc_zh_map_maker.preview import write_preview_tga

    name = safe_map_name(name)
    map_dir = Path(output_dir or ".") / name
    map_dir.mkdir(parents=True, exist_ok=True)
    map_path = map_dir / f"{name}.map"
    map_file.save(map_path, compress=compress)
    write_preview_tga(map_file, map_dir / f"{name}.tga")
    return map_path


# ── Small math helpers ─────────────────────────────────────────────────────

def _smoothstep(t: float) -> float:
    if t <= 0.0:
        return 0.0
    if t >= 1.0:
        return 1.0
    return t * t * (3.0 - 2.0 * t)


def _wall_side(width: float, height: float) -> float:
    """Width of the steep side of a wall, in cells."""
    return max(1.5, min(width * 0.5, abs(height) / 9.0))


def _segment_distance(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> tuple[float, float]:
    """Distance from a point to a segment, and the position along it (0..1)."""
    dx, dy = bx - ax, by - ay
    length2 = dx * dx + dy * dy
    if length2 <= 1e-9:
        return math.hypot(px - ax, py - ay), 0.0
    t = ((px - ax) * dx + (py - ay) * dy) / length2
    t = 0.0 if t < 0.0 else 1.0 if t > 1.0 else t
    return math.hypot(px - (ax + dx * t), py - (ay + dy * t)), t
