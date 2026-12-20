"""Data model of a C&C Generals Zero Hour map.

Every class mirrors a structure the game reads from a .map file. The field
order and the names follow the game source so that the code can be checked
against it (WorldHeightMap.cpp, SidesList.cpp, PolygonTrigger.cpp,
Scripts.cpp, TerrainLogic.cpp).

Units:
    * One height map cell is MAP_XY_FACTOR (10) world units wide.
    * One height step is MAP_HEIGHT_SCALE (0.625) world units.
    * World position (0, 0) is the corner of the playable area. The border
      cells lie at negative coordinates.
"""

from __future__ import annotations

import enum
from array import array
from dataclasses import dataclass, field

from cnc_zh_map_maker.datachunk import PropertyDict

MAP_XY_FACTOR = 10.0
MAP_HEIGHT_SCALE = MAP_XY_FACTOR / 16.0
MAX_PLAYER_COUNT = 16
MAX_SLOTS = 8

# Limits from WorldHeightMap.h
NUM_SOURCE_TILES = 1024
NUM_BLEND_TILES = 16192
NUM_CLIFF_INFO = 32384
NUM_TEXTURE_CLASSES = 256
FLAG_VAL = 0x7ADA0000
MAX_MAP_DIMENSION = 8192
MAX_MAP_AREA = 4096 * 4096

# Name of the object that marks a waypoint.
WAYPOINT_OBJECT_NAME = "*Waypoints/Waypoint"


class Weather(enum.IntEnum):
    NORMAL = 0
    SNOWY = 1


class TimeOfDay(enum.IntEnum):
    MORNING = 1
    AFTERNOON = 2
    EVENING = 3
    NIGHT = 4


class Compression(enum.IntEnum):
    """Values of the ``compression`` key of the world dict."""

    NONE = 0
    REFPACK = 1


class ObjectFlags(enum.IntFlag):
    """MapObject flags (MapObject.h)."""

    DRAWS_IN_MIRROR = 0x001
    ROAD_POINT1 = 0x002
    ROAD_POINT2 = 0x004
    ROAD_CORNER_ANGLED = 0x008
    BRIDGE_POINT1 = 0x010
    BRIDGE_POINT2 = 0x020
    ROAD_CORNER_TIGHT = 0x040
    ROAD_JOIN = 0x080
    DONT_RENDER = 0x100


class Faction(str, enum.Enum):
    """Player templates of Zero Hour (PlayerTemplate.ini)."""

    USA = "FactionAmerica"
    CHINA = "FactionChina"
    GLA = "FactionGLA"
    USA_AIR_FORCE = "FactionAmericaAirForceGeneral"
    USA_LASER = "FactionAmericaLaserGeneral"
    USA_SUPER_WEAPON = "FactionAmericaSuperWeaponGeneral"
    CHINA_NUKE = "FactionChinaNukeGeneral"
    CHINA_TANK = "FactionChinaTankGeneral"
    CHINA_INFANTRY = "FactionChinaInfantryGeneral"
    GLA_TOXIN = "FactionGLAToxinGeneral"
    GLA_STEALTH = "FactionGLAStealthGeneral"
    GLA_DEMOLITION = "FactionGLADemolitionGeneral"
    CIVILIAN = "FactionCivilian"
    OBSERVER = "FactionObserver"


# ── HeightMapData ──────────────────────────────────────────────────────────

@dataclass
class HeightMap:
    """Terrain heights, one byte per cell (chunk "HeightMapData").

    ``width`` and ``height`` include the border on both sides. ``data`` holds
    ``width * height`` bytes, row by row: ``data[y * width + x]``.
    """

    width: int = 0
    height: int = 0
    border_size: int = 0
    # Top-right corner of each playable area, in cells. The first one is the
    # area the game uses. The lower-left corner is always (0, 0).
    boundaries: list[tuple[int, int]] = field(default_factory=list)
    data: bytearray = field(default_factory=bytearray)
    version: int = 4

    def get(self, x: int, y: int) -> int:
        return self.data[y * self.width + x]

    def set(self, x: int, y: int, value: int) -> None:
        self.data[y * self.width + x] = max(0, min(255, int(value)))

    def world_height(self, x: int, y: int) -> float:
        """Height of a cell in world units."""
        return self.data[y * self.width + x] * MAP_HEIGHT_SCALE

    @property
    def playable_width(self) -> int:
        return self.width - 2 * self.border_size

    @property
    def playable_height(self) -> int:
        return self.height - 2 * self.border_size


# ── BlendTileData ──────────────────────────────────────────────────────────

@dataclass
class TextureClass:
    """A terrain texture used by the map (TXTextureClass).

    The texture file is cut in tiles of 64 pixels. ``width`` is the number of tiles on
    one side, so the class owns ``width * width`` tiles starting at
    ``first_tile``.
    """

    first_tile: int = 0
    num_tiles: int = 0
    width: int = 0
    name: str = ""
    legacy: int = 0  # unused GDF flag, kept for byte-exact output


@dataclass
class BlendTileInfo:
    """How one texture fades into a cell (TBlendTileInfo)."""

    blend_ndx: int = 0
    horiz: int = 0
    vert: int = 0
    right_diagonal: int = 0
    left_diagonal: int = 0
    inverted: int = 0
    long_diagonal: int = 0
    custom_blend_edge_class: int = -1


@dataclass
class CliffInfo:
    """Custom texture coordinates of a cliff cell (TCliffInfo)."""

    tile_index: int = 0
    u0: float = 0.0
    v0: float = 0.0
    u1: float = 0.0
    v1: float = 0.0
    u2: float = 0.0
    v2: float = 0.0
    u3: float = 0.0
    v3: float = 0.0
    flip: int = 0
    mutant: int = 0


def _shorts() -> array:
    return array("h")


@dataclass
class BlendTileData:
    """Terrain textures per cell (chunk "BlendTileData").

    All four index arrays hold one signed 16 bit value per height map cell
    (``width * height`` values, the same layout as HeightMap.data).

    ``tile_ndxes``: ``(source_tile << 2) | quadrant``. The source tile is an
    index into the tiles of all texture classes. The quadrant is
    ``(y & 1) << 1 | (x & 1)``.

    ``blend_tile_ndxes`` / ``extra_blend_tile_ndxes``: index into
    ``blended_tiles``. 0 means no blend.

    ``cliff_info_ndxes``: index into ``cliff_infos``. 0 means default mapping.

    ``cell_cliff_state``: one bit per cell, set if the cell is a cliff that
    ground units cannot pass. Each row takes ``cliff_row_bytes`` bytes.
    """

    tile_ndxes: array = field(default_factory=_shorts)
    blend_tile_ndxes: array = field(default_factory=_shorts)
    extra_blend_tile_ndxes: array = field(default_factory=_shorts)
    cliff_info_ndxes: array = field(default_factory=_shorts)
    cell_cliff_state: bytearray = field(default_factory=bytearray)
    num_bitmap_tiles: int = 0
    texture_classes: list[TextureClass] = field(default_factory=list)
    num_edge_tiles: int = 0
    edge_texture_classes: list[TextureClass] = field(default_factory=list)
    # The file stores entries 1..n. Entry 0 is implicit ("no blend").
    blended_tiles: list[BlendTileInfo] = field(default_factory=list)
    # The file stores entries 1..n. Entry 0 is implicit (default mapping).
    cliff_infos: list[CliffInfo] = field(default_factory=list)
    version: int = 8
    # Some maps store a count of 0 where WorldBuilder normally writes 1 for
    # an empty list. Set these to keep such a file byte-exact.
    zero_blended_count: bool = False
    zero_cliff_count: bool = False

    @property
    def num_blended_tiles(self) -> int:
        """The count the file stores: the entries plus the implicit entry 0."""
        if self.zero_blended_count and not self.blended_tiles:
            return 0
        return len(self.blended_tiles) + 1

    @property
    def num_cliff_info(self) -> int:
        """The count the file stores: the entries plus the implicit entry 0."""
        if self.zero_cliff_count and not self.cliff_infos:
            return 0
        return len(self.cliff_infos) + 1

    @staticmethod
    def cliff_row_bytes(width: int, version: int = 8) -> int:
        """Bytes per row of ``cell_cliff_state`` for a map of this width."""
        return (width + 1) // 8 if version == 7 else (width + 7) // 8


# ── Objects ────────────────────────────────────────────────────────────────

@dataclass
class MapObject:
    """A thing placed on the map (chunk "Object").

    Waypoints are objects too: the name is "*Waypoints/Waypoint" and the
    properties hold ``waypointID`` and ``waypointName``.
    """

    x: float = 0.0
    y: float = 0.0
    z: float = 0.0
    angle: float = 0.0  # radians
    flags: int = 0
    name: str = ""
    props: PropertyDict = field(default_factory=PropertyDict)
    version: int = 3

    @property
    def is_waypoint(self) -> bool:
        from cnc_zh_map_maker.datachunk import DictType
        return self.props.get_type("waypointID") == DictType.INT

    @property
    def waypoint_name(self) -> str:
        return str(self.props.get("waypointName", ""))

    @property
    def waypoint_id(self) -> int:
        return int(self.props.get("waypointID", 0))  # type: ignore[arg-type]

    @property
    def is_road_or_bridge(self) -> bool:
        return bool(self.flags & 0x36)


# ── Sides ──────────────────────────────────────────────────────────────────

@dataclass
class BuildListEntry:
    """A structure that an AI player builds (BuildListInfo)."""

    building_name: str = ""
    template_name: str = ""
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0
    angle: float = 0.0
    initially_built: int = 0
    num_rebuilds: int = 0
    script: str = ""
    health: int = 100
    whiner: int = 1
    unsellable: int = 0
    repairable: int = 1


# ── Scripts ────────────────────────────────────────────────────────────────

PARAMETER_COORD3D = 16


@dataclass
class Parameter:
    """One argument of a script condition or action."""

    type: int = 0
    int_value: int = 0
    real_value: float = 0.0
    string_value: str = ""
    coord: tuple[float, float, float] | None = None  # only for COORD3D


@dataclass
class Condition:
    type: int = 0
    name: str = ""  # internal name, e.g. "CONDITION_TRUE" (version 4)
    params: list[Parameter] = field(default_factory=list)
    version: int = 4


@dataclass
class OrCondition:
    """Conditions that must all be true. A script is true if any OR is true."""

    conditions: list[Condition] = field(default_factory=list)
    version: int = 1


@dataclass
class ScriptAction:
    type: int = 0
    name: str = ""  # internal name, e.g. "NO_OP" (version 2)
    params: list[Parameter] = field(default_factory=list)
    version: int = 2


@dataclass
class Script:
    name: str = ""
    comment: str = ""
    condition_comment: str = ""
    action_comment: str = ""
    is_active: int = 1
    is_one_shot: int = 1
    easy: int = 1
    normal: int = 1
    hard: int = 1
    is_subroutine: int = 0
    delay_evaluation_seconds: int = 0
    conditions: list[OrCondition] = field(default_factory=list)
    actions: list[ScriptAction] = field(default_factory=list)
    false_actions: list[ScriptAction] = field(default_factory=list)
    version: int = 2


@dataclass
class ScriptGroup:
    name: str = ""
    is_active: int = 1
    is_subroutine: int = 0
    scripts: list[Script] = field(default_factory=list)
    version: int = 2


@dataclass
class ScriptList:
    """All scripts of one player."""

    scripts: list[Script] = field(default_factory=list)
    groups: list[ScriptGroup] = field(default_factory=list)
    version: int = 1

    @property
    def is_empty(self) -> bool:
        return not self.scripts and not self.groups


@dataclass
class Side:
    """A player defined in the map (SidesInfo)."""

    props: PropertyDict = field(default_factory=PropertyDict)
    build_list: list[BuildListEntry] = field(default_factory=list)

    @property
    def name(self) -> str:
        return str(self.props.get("playerName", ""))

    @property
    def faction(self) -> str:
        return str(self.props.get("playerFaction", ""))


@dataclass
class Team:
    props: PropertyDict = field(default_factory=PropertyDict)

    @property
    def name(self) -> str:
        return str(self.props.get("teamName", ""))

    @property
    def owner(self) -> str:
        return str(self.props.get("teamOwner", ""))


@dataclass
class SidesList:
    """Players, teams and scripts (chunk "SidesList")."""

    sides: list[Side] = field(default_factory=list)
    teams: list[Team] = field(default_factory=list)
    # One script list per side, in the same order as ``sides``.
    script_lists: list[ScriptList] = field(default_factory=list)
    version: int = 3
    scripts_version: int = 5


# ── Polygon triggers ───────────────────────────────────────────────────────

@dataclass
class PolygonTrigger:
    """A named area, or a water area (chunk "PolygonTriggers").

    Points are integer world coordinates. For a water area, ``z`` of the
    points is the water height.
    """

    name: str = ""
    layer_name: str = ""
    id: int = 0
    is_water: int = 0
    is_river: int = 0
    river_start: int = 0
    points: list[tuple[int, int, int]] = field(default_factory=list)


# ── Lighting ───────────────────────────────────────────────────────────────

@dataclass
class Light:
    """One directional light (GlobalData::TerrainLighting)."""

    ambient: tuple[float, float, float] = (0.0, 0.0, 0.0)
    diffuse: tuple[float, float, float] = (0.0, 0.0, 0.0)
    light_pos: tuple[float, float, float] = (0.0, 0.0, -1.0)


def _three_lights() -> list[Light]:
    return [Light(), Light(), Light()]


@dataclass
class TimeOfDayLighting:
    """The lights of one time of day: 3 for terrain and 3 for objects."""

    terrain: list[Light] = field(default_factory=_three_lights)
    objects: list[Light] = field(default_factory=_three_lights)


def _four_times() -> list[TimeOfDayLighting]:
    return [TimeOfDayLighting() for _ in range(4)]


@dataclass
class GlobalLighting:
    """Lighting of the map (chunk "GlobalLighting").

    ``times`` holds morning, afternoon, evening and night, in this order.
    """

    time_of_day: int = TimeOfDay.AFTERNOON
    times: list[TimeOfDayLighting] = field(default_factory=_four_times)
    shadow_color: int | None = 0x7FA0A0A0
    version: int = 3
