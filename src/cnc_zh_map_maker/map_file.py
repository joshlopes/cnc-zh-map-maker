"""MapFile: read and write C&C Generals Zero Hour .map files.

The reader and the writer follow the game source chunk by chunk:

    HeightMapData    WorldHeightMap::ParseHeightMapData
    BlendTileData    WorldHeightMap::ParseBlendTileData
    WorldInfo        WorldHeightMap::ParseWorldDictDataChunk
    SidesList        SidesList::ParseSidesDataChunk (holds PlayerScriptsList)
    ObjectsList      WorldHeightMap::ParseObjectsDataChunk
    PolygonTriggers  PolygonTrigger::ParsePolygonTriggersDataChunk
    GlobalLighting   WorldHeightMap::ParseLightingDataChunk
    WaypointsList    TerrainLogic::parseWaypointData

The writer emits the chunks in the order WorldBuilder uses
(WorldHeightMapEdit::saveToFile, CWorldBuilderDoc::Serialize). A map that
WorldBuilder saved is written back byte for byte.
"""

from __future__ import annotations

import sys
from array import array
from dataclasses import dataclass, field
from pathlib import Path

from cnc_zh_map_maker import refpack
from cnc_zh_map_maker.datachunk import (
    ChunkInfo,
    ChunkReader,
    ChunkWriter,
    MapFormatError,
    PropertyDict,
)
from cnc_zh_map_maker.data_model import (
    FLAG_VAL,
    MAX_PLAYER_COUNT,
    PARAMETER_COORD3D,
    BlendTileData,
    BlendTileInfo,
    BuildListEntry,
    CliffInfo,
    Condition,
    GlobalLighting,
    HeightMap,
    Light,
    MapObject,
    OrCondition,
    Parameter,
    PolygonTrigger,
    Script,
    ScriptAction,
    ScriptGroup,
    ScriptList,
    Side,
    SidesList,
    Team,
    TextureClass,
    TimeOfDayLighting,
)

MAX_PARMS = 12

# Chunk versions WorldBuilder for Zero Hour writes.
HEIGHT_MAP_VERSION = 4
BLEND_TILE_VERSION = 8
WORLD_DICT_VERSION = 1
SIDES_VERSION = 3
SCRIPTS_VERSION = 5
OBJECTS_VERSION = 3
TRIGGERS_VERSION = 4
LIGHTING_VERSION = 3
WAYPOINTS_VERSION = 1


@dataclass
class MapFile:
    """A complete map."""

    height_map: HeightMap = field(default_factory=HeightMap)
    blend_tiles: BlendTileData = field(default_factory=BlendTileData)
    world_info: PropertyDict = field(default_factory=PropertyDict)
    sides: SidesList = field(default_factory=SidesList)
    objects: list[MapObject] = field(default_factory=list)
    polygon_triggers: list[PolygonTrigger] = field(default_factory=list)
    lighting: GlobalLighting = field(default_factory=GlobalLighting)
    # Pairs of waypoint ids: a path leads from the first to the second.
    waypoint_links: list[tuple[int, int]] = field(default_factory=list)

    # Versions of chunks that hold no version of their own in the model.
    objects_version: int = OBJECTS_VERSION
    triggers_version: int = TRIGGERS_VERSION
    world_info_version: int = WORLD_DICT_VERSION
    waypoints_version: int = WAYPOINTS_VERSION
    # Top-level chunks the reader found but does not know. The game skips
    # unknown chunks, and so does the writer.
    skipped_chunks: list[str] = field(default_factory=list)
    # True if the source file was compressed.
    was_compressed: bool = False

    # -- reading -----------------------------------------------------------
    @classmethod
    def from_file(cls, path: str | Path) -> "MapFile":
        return cls.from_bytes(Path(path).read_bytes())

    @classmethod
    def from_bytes(cls, data: bytes) -> "MapFile":
        compressed = refpack.is_compressed(data)
        if compressed:
            data = refpack.decompress(data)
        map_file = _read_map(ChunkReader(data))
        map_file.was_compressed = compressed
        return map_file

    # -- writing -----------------------------------------------------------
    def to_bytes(self, compress: bool = False) -> bytes:
        """Serialize the map. The game reads both plain and compressed files."""
        data = _write_map(self)
        if compress:
            data = refpack.compress(data)
        return data

    def save(self, path: str | Path, compress: bool = False) -> None:
        Path(path).write_bytes(self.to_bytes(compress=compress))

    # -- convenience -------------------------------------------------------
    @property
    def waypoints(self) -> list[MapObject]:
        return [obj for obj in self.objects if obj.is_waypoint]

    def waypoint(self, name: str) -> MapObject | None:
        for obj in self.objects:
            if obj.is_waypoint and obj.waypoint_name == name:
                return obj
        return None

    @property
    def num_start_positions(self) -> int:
        """Number of players, as MapCache counts it (Player_1_Start, ...)."""
        names = {obj.waypoint_name for obj in self.objects if obj.is_waypoint}
        count = 0
        for i in range(1, 9):
            if f"Player_{i}_Start" not in names:
                break
            count += 1
        return count

    def summary(self) -> str:
        hm = self.height_map
        lines = [
            f"Height map: {hm.width}x{hm.height} cells, border {hm.border_size}",
            f"Playable area: {hm.playable_width}x{hm.playable_height} cells "
            f"({hm.playable_width * 10}x{hm.playable_height * 10} world units)",
            f"Textures: {len(self.blend_tiles.texture_classes)}",
            f"Blend tiles: {len(self.blend_tiles.blended_tiles)}",
            f"Objects: {sum(1 for o in self.objects if not o.is_waypoint)}",
            f"Waypoints: {len(self.waypoints)}",
            f"Waypoint links: {len(self.waypoint_links)}",
            f"Players: {len(self.sides.sides)}",
            f"Teams: {len(self.sides.teams)}",
            f"Polygon triggers: {len(self.polygon_triggers)}",
            f"Start positions: {self.num_start_positions}",
        ]
        for key, _, value in self.world_info.items():
            lines.append(f"World info {key}: {value!r}")
        for side in self.sides.sides:
            lines.append(f"  player {side.name!r}: {side.faction or '(no faction)'}")
        return "\n".join(lines)


# ── Reader ─────────────────────────────────────────────────────────────────

def _read_map(reader: ChunkReader) -> MapFile:
    map_file = MapFile()
    seen: set[str] = set()
    while not reader.at_end_of_file():
        if reader.chunk_left() < 10:
            raise MapFormatError(
                f"{reader.chunk_left()} stray bytes after the last chunk"
            )
        info = reader.open_chunk()
        name = info.name
        if name in seen and name in _TOP_LEVEL:
            raise MapFormatError(f"chunk {name!r} appears twice")
        seen.add(name)
        if name == "HeightMapData":
            map_file.height_map = _read_height_map(reader, info)
        elif name == "BlendTileData":
            if "HeightMapData" not in seen:
                raise MapFormatError("BlendTileData comes before HeightMapData")
            map_file.blend_tiles = _read_blend_tiles(reader, info, map_file.height_map)
        elif name == "WorldInfo":
            map_file.world_info = reader.read_dict()
            map_file.world_info_version = info.version
        elif name == "SidesList":
            map_file.sides = _read_sides(reader, info)
        elif name == "ObjectsList":
            map_file.objects = _read_objects(reader, info)
            map_file.objects_version = info.version
        elif name == "PolygonTriggers":
            map_file.polygon_triggers = _read_triggers(reader, info)
            map_file.triggers_version = info.version
        elif name == "GlobalLighting":
            map_file.lighting = _read_lighting(reader, info)
        elif name == "WaypointsList":
            map_file.waypoint_links = _read_waypoint_links(reader)
            map_file.waypoints_version = info.version
        else:
            map_file.skipped_chunks.append(name)
            reader.skip_chunk()
            continue
        reader.close_chunk()
    return map_file


_TOP_LEVEL = {
    "HeightMapData", "BlendTileData", "WorldInfo", "SidesList", "ObjectsList",
    "PolygonTriggers", "GlobalLighting", "WaypointsList",
}


def _read_height_map(reader: ChunkReader, info: ChunkInfo) -> HeightMap:
    if info.version < 3:
        raise MapFormatError(
            f"HeightMapData version {info.version} is an obsolete format"
        )
    hm = HeightMap(version=info.version)
    hm.width = reader.read_int()
    hm.height = reader.read_int()
    hm.border_size = reader.read_int()
    if info.version >= 4:
        count = reader.read_int()
        if count < 0 or count > 1024:
            raise MapFormatError(f"HeightMapData has {count} boundaries")
        hm.boundaries = [(reader.read_int(), reader.read_int()) for _ in range(count)]
    data_size = reader.read_int()
    if data_size <= 0 or data_size != hm.width * hm.height:
        raise MapFormatError(
            f"HeightMapData size {data_size} does not match "
            f"{hm.width}x{hm.height}"
        )
    hm.data = bytearray(reader.read_bytes(data_size))
    return hm


def _read_shorts(reader: ChunkReader, count: int) -> array:
    values = array("h")
    values.frombytes(reader.read_bytes(count * 2))
    if sys.byteorder != "little":
        values.byteswap()
    return values


def _read_texture_class(reader: ChunkReader, with_legacy: bool) -> TextureClass:
    tex = TextureClass()
    tex.first_tile = reader.read_int()
    tex.num_tiles = reader.read_int()
    tex.width = reader.read_int()
    if with_legacy:
        tex.legacy = reader.read_int()
    tex.name = reader.read_ascii_string()
    return tex


def _read_blend_tiles(reader: ChunkReader, info: ChunkInfo, hm: HeightMap) -> BlendTileData:
    version = info.version
    if version < 6:
        raise MapFormatError(f"BlendTileData version {version} is an obsolete format")
    bt = BlendTileData(version=version)
    size = reader.read_int()
    if size != hm.width * hm.height:
        raise MapFormatError(
            f"BlendTileData size {size} does not match the height map "
            f"({hm.width * hm.height})"
        )
    bt.tile_ndxes = _read_shorts(reader, size)
    bt.blend_tile_ndxes = _read_shorts(reader, size)
    bt.extra_blend_tile_ndxes = _read_shorts(reader, size)
    bt.cliff_info_ndxes = _read_shorts(reader, size)
    if version >= 7:
        row = BlendTileData.cliff_row_bytes(hm.width, version)
        bt.cell_cliff_state = bytearray(reader.read_bytes(hm.height * row))
    bt.num_bitmap_tiles = reader.read_int()
    num_blended = reader.read_int()
    num_cliff = reader.read_int()
    if num_blended < 0 or num_cliff < 0:
        raise MapFormatError("BlendTileData has a negative blend or cliff count")
    bt.zero_blended_count = num_blended == 0
    bt.zero_cliff_count = num_cliff == 0
    num_classes = reader.read_int()
    if num_classes < 0 or num_classes > 4096:
        raise MapFormatError(f"BlendTileData has {num_classes} texture classes")
    bt.texture_classes = [_read_texture_class(reader, True) for _ in range(num_classes)]
    bt.num_edge_tiles = reader.read_int()
    num_edge_classes = reader.read_int()
    if num_edge_classes < 0 or num_edge_classes > 4096:
        raise MapFormatError(f"BlendTileData has {num_edge_classes} edge texture classes")
    bt.edge_texture_classes = [
        _read_texture_class(reader, False) for _ in range(num_edge_classes)
    ]
    for _ in range(1, num_blended):
        blend = BlendTileInfo()
        blend.blend_ndx = reader.read_int()
        blend.horiz = reader.read_byte()
        blend.vert = reader.read_byte()
        blend.right_diagonal = reader.read_byte()
        blend.left_diagonal = reader.read_byte()
        blend.inverted = reader.read_byte()
        blend.long_diagonal = reader.read_byte()
        blend.custom_blend_edge_class = reader.read_int()
        flag = reader.read_int()
        if flag != FLAG_VAL:
            raise MapFormatError(
                f"blend tile is not followed by the marker 0x{FLAG_VAL:08X} "
                f"(found 0x{flag & 0xFFFFFFFF:08X})"
            )
        bt.blended_tiles.append(blend)
    for _ in range(1, num_cliff):
        cliff = CliffInfo()
        cliff.tile_index = reader.read_int()
        cliff.u0 = reader.read_real()
        cliff.v0 = reader.read_real()
        cliff.u1 = reader.read_real()
        cliff.v1 = reader.read_real()
        cliff.u2 = reader.read_real()
        cliff.v2 = reader.read_real()
        cliff.u3 = reader.read_real()
        cliff.v3 = reader.read_real()
        cliff.flip = reader.read_byte()
        cliff.mutant = reader.read_byte()
        bt.cliff_infos.append(cliff)
    return bt


def _read_sides(reader: ChunkReader, info: ChunkInfo) -> SidesList:
    version = info.version
    sides = SidesList(version=version)
    count = reader.read_int()
    if count < 0 or count > MAX_PLAYER_COUNT:
        raise MapFormatError(f"SidesList has {count} players (maximum {MAX_PLAYER_COUNT})")
    for _ in range(count):
        side = Side(props=reader.read_dict())
        build_count = reader.read_int()
        if build_count < 0:
            raise MapFormatError("negative build list count")
        for _ in range(build_count):
            entry = BuildListEntry()
            entry.building_name = reader.read_ascii_string()
            entry.template_name = reader.read_ascii_string()
            entry.x = reader.read_real()
            entry.y = reader.read_real()
            entry.z = reader.read_real()
            entry.angle = reader.read_real()
            entry.initially_built = reader.read_byte()
            entry.num_rebuilds = reader.read_int()
            if version >= 3:
                entry.script = reader.read_ascii_string()
                entry.health = reader.read_int()
                entry.whiner = reader.read_byte()
                entry.unsellable = reader.read_byte()
                entry.repairable = reader.read_byte()
            side.build_list.append(entry)
        sides.sides.append(side)
    if version >= 2:
        team_count = reader.read_int()
        if team_count < 0:
            raise MapFormatError("negative team count")
        sides.teams = [Team(props=reader.read_dict()) for _ in range(team_count)]
    found_scripts = False
    while reader.has_child_chunk():
        child = reader.open_chunk()
        if child.name == "PlayerScriptsList":
            if found_scripts:
                raise MapFormatError("SidesList holds two PlayerScriptsList chunks")
            found_scripts = True
            sides.scripts_version = child.version
            sides.script_lists = _read_script_lists(reader)
            reader.close_chunk()
        else:
            raise MapFormatError(f"unexpected chunk {child.name!r} in SidesList")
    return sides


def _read_script_lists(reader: ChunkReader) -> list[ScriptList]:
    lists: list[ScriptList] = []
    while reader.has_child_chunk():
        child = reader.open_chunk()
        if child.name != "ScriptList":
            raise MapFormatError(f"unexpected chunk {child.name!r} in PlayerScriptsList")
        script_list = ScriptList(version=child.version)
        while reader.has_child_chunk():
            item = reader.open_chunk()
            if item.name == "Script":
                script_list.scripts.append(_read_script(reader, item))
            elif item.name == "ScriptGroup":
                script_list.groups.append(_read_script_group(reader, item))
            else:
                raise MapFormatError(f"unexpected chunk {item.name!r} in ScriptList")
            reader.close_chunk()
        reader.close_chunk()
        lists.append(script_list)
    return lists


def _read_script_group(reader: ChunkReader, info: ChunkInfo) -> ScriptGroup:
    group = ScriptGroup(version=info.version)
    group.name = reader.read_ascii_string()
    group.is_active = reader.read_byte()
    if info.version == 2:
        group.is_subroutine = reader.read_byte()
    while reader.has_child_chunk():
        item = reader.open_chunk()
        if item.name != "Script":
            raise MapFormatError(f"unexpected chunk {item.name!r} in ScriptGroup")
        group.scripts.append(_read_script(reader, item))
        reader.close_chunk()
    return group


def _read_script(reader: ChunkReader, info: ChunkInfo) -> Script:
    script = Script(version=info.version)
    script.name = reader.read_ascii_string()
    script.comment = reader.read_ascii_string()
    script.condition_comment = reader.read_ascii_string()
    script.action_comment = reader.read_ascii_string()
    script.is_active = reader.read_byte()
    script.is_one_shot = reader.read_byte()
    script.easy = reader.read_byte()
    script.normal = reader.read_byte()
    script.hard = reader.read_byte()
    script.is_subroutine = reader.read_byte()
    if info.version >= 2:
        script.delay_evaluation_seconds = reader.read_int()
    while reader.has_child_chunk():
        item = reader.open_chunk()
        if item.name == "OrCondition":
            or_condition = OrCondition(version=item.version)
            while reader.has_child_chunk():
                cond = reader.open_chunk()
                if cond.name != "Condition":
                    raise MapFormatError(f"unexpected chunk {cond.name!r} in OrCondition")
                or_condition.conditions.append(_read_condition(reader, cond))
                reader.close_chunk()
            script.conditions.append(or_condition)
        elif item.name == "ScriptAction":
            script.actions.append(_read_action(reader, item))
        elif item.name == "ScriptActionFalse":
            script.false_actions.append(_read_action(reader, item))
        else:
            raise MapFormatError(f"unexpected chunk {item.name!r} in Script")
        reader.close_chunk()
    return script


def _read_params(reader: ChunkReader) -> list[Parameter]:
    count = reader.read_int()
    if count < 0 or count > MAX_PARMS:
        raise MapFormatError(f"script item has {count} parameters (maximum {MAX_PARMS})")
    params = []
    for _ in range(count):
        param = Parameter(type=reader.read_int())
        if param.type == PARAMETER_COORD3D:
            param.coord = (reader.read_real(), reader.read_real(), reader.read_real())
        else:
            param.int_value = reader.read_int()
            param.real_value = reader.read_real()
            param.string_value = reader.read_ascii_string()
        params.append(param)
    return params


def _read_condition(reader: ChunkReader, info: ChunkInfo) -> Condition:
    condition = Condition(version=info.version)
    condition.type = reader.read_int()
    if info.version >= 4:
        condition.name = reader.read_name_key()
    condition.params = _read_params(reader)
    return condition


def _read_action(reader: ChunkReader, info: ChunkInfo) -> ScriptAction:
    action = ScriptAction(version=info.version)
    action.type = reader.read_int()
    if info.version >= 2:
        action.name = reader.read_name_key()
    action.params = _read_params(reader)
    return action


def _read_objects(reader: ChunkReader, info: ChunkInfo) -> list[MapObject]:
    objects: list[MapObject] = []
    while reader.has_child_chunk():
        child = reader.open_chunk()
        if child.name != "Object":
            raise MapFormatError(f"unexpected chunk {child.name!r} in ObjectsList")
        obj = MapObject(version=child.version)
        obj.x = reader.read_real()
        obj.y = reader.read_real()
        obj.z = reader.read_real()
        obj.angle = reader.read_real()
        obj.flags = reader.read_int()
        obj.name = reader.read_ascii_string()
        if child.version >= 2:
            obj.props = reader.read_dict()
        reader.close_chunk()
        objects.append(obj)
    return objects


def _read_triggers(reader: ChunkReader, info: ChunkInfo) -> list[PolygonTrigger]:
    version = info.version
    triggers: list[PolygonTrigger] = []
    count = reader.read_int()
    if count < 0:
        raise MapFormatError("negative polygon trigger count")
    for _ in range(count):
        trigger = PolygonTrigger()
        trigger.name = reader.read_ascii_string()
        if version >= 4:
            trigger.layer_name = reader.read_ascii_string()
        trigger.id = reader.read_int()
        if version >= 2:
            trigger.is_water = reader.read_byte()
        if version >= 3:
            trigger.is_river = reader.read_byte()
            trigger.river_start = reader.read_int()
        num_points = reader.read_int()
        if num_points < 0:
            raise MapFormatError(f"polygon trigger {trigger.name!r} has {num_points} points")
        trigger.points = [
            (reader.read_int(), reader.read_int(), reader.read_int())
            for _ in range(num_points)
        ]
        triggers.append(trigger)
    return triggers


def _read_light(reader: ChunkReader) -> Light:
    values = [reader.read_real() for _ in range(9)]
    return Light(
        ambient=(values[0], values[1], values[2]),
        diffuse=(values[3], values[4], values[5]),
        light_pos=(values[6], values[7], values[8]),
    )


def _read_lighting(reader: ChunkReader, info: ChunkInfo) -> GlobalLighting:
    version = info.version
    lighting = GlobalLighting(version=version, shadow_color=None)
    lighting.time_of_day = reader.read_int()
    lighting.times = []
    for _ in range(4):
        tod = TimeOfDayLighting()
        tod.terrain[0] = _read_light(reader)
        tod.objects[0] = _read_light(reader)
        if version >= 2:
            tod.objects[1] = _read_light(reader)
            tod.objects[2] = _read_light(reader)
        if version >= 3:
            tod.terrain[1] = _read_light(reader)
            tod.terrain[2] = _read_light(reader)
        lighting.times.append(tod)
    if not reader.at_end_of_chunk():
        lighting.shadow_color = reader.read_int() & 0xFFFFFFFF
    return lighting


def _read_waypoint_links(reader: ChunkReader) -> list[tuple[int, int]]:
    count = reader.read_int()
    if count < 0:
        raise MapFormatError("negative waypoint link count")
    return [(reader.read_int(), reader.read_int()) for _ in range(count)]


# ── Writer ─────────────────────────────────────────────────────────────────

def _write_map(map_file: MapFile) -> bytes:
    writer = ChunkWriter()
    _write_height_map(writer, map_file.height_map)
    _write_blend_tiles(writer, map_file.blend_tiles, map_file.height_map)

    writer.open_chunk("WorldInfo", map_file.world_info_version)
    writer.write_dict(map_file.world_info)
    writer.close_chunk()

    _write_sides(writer, map_file.sides)
    _write_objects(writer, map_file)
    _write_triggers(writer, map_file)
    _write_lighting(writer, map_file.lighting)

    writer.open_chunk("WaypointsList", map_file.waypoints_version)
    writer.write_int(len(map_file.waypoint_links))
    for first, second in map_file.waypoint_links:
        writer.write_int(first)
        writer.write_int(second)
    writer.close_chunk()
    return writer.get_bytes()


def _write_height_map(writer: ChunkWriter, hm: HeightMap) -> None:
    if hm.version not in (3, 4):
        raise MapFormatError(f"cannot write HeightMapData version {hm.version}")
    if len(hm.data) != hm.width * hm.height:
        raise MapFormatError(
            f"height map holds {len(hm.data)} bytes, expected {hm.width * hm.height}"
        )
    writer.open_chunk("HeightMapData", hm.version)
    writer.write_int(hm.width)
    writer.write_int(hm.height)
    writer.write_int(hm.border_size)
    if hm.version >= 4:
        writer.write_int(len(hm.boundaries))
        for x, y in hm.boundaries:
            writer.write_int(x)
            writer.write_int(y)
    writer.write_int(len(hm.data))
    writer.write_bytes(bytes(hm.data))
    writer.close_chunk()


def _shorts_bytes(values: array) -> bytes:
    if values.typecode != "h":
        values = array("h", values)
    if sys.byteorder != "little":
        values = array("h", values)
        values.byteswap()
    return values.tobytes()


def _write_texture_class(writer: ChunkWriter, tex: TextureClass, with_legacy: bool) -> None:
    writer.write_int(tex.first_tile)
    writer.write_int(tex.num_tiles)
    writer.write_int(tex.width)
    if with_legacy:
        writer.write_int(tex.legacy)
    writer.write_ascii_string(tex.name)


def _write_blend_tiles(writer: ChunkWriter, bt: BlendTileData, hm: HeightMap) -> None:
    version = bt.version
    if version not in (6, 7, 8):
        raise MapFormatError(f"cannot write BlendTileData version {version}")
    size = hm.width * hm.height
    for label, values in (
        ("tile_ndxes", bt.tile_ndxes),
        ("blend_tile_ndxes", bt.blend_tile_ndxes),
        ("extra_blend_tile_ndxes", bt.extra_blend_tile_ndxes),
        ("cliff_info_ndxes", bt.cliff_info_ndxes),
    ):
        if len(values) != size:
            raise MapFormatError(f"{label} holds {len(values)} values, expected {size}")
    writer.open_chunk("BlendTileData", version)
    writer.write_int(size)
    writer.write_bytes(_shorts_bytes(bt.tile_ndxes))
    writer.write_bytes(_shorts_bytes(bt.blend_tile_ndxes))
    writer.write_bytes(_shorts_bytes(bt.extra_blend_tile_ndxes))
    writer.write_bytes(_shorts_bytes(bt.cliff_info_ndxes))
    if version >= 7:
        expected = hm.height * BlendTileData.cliff_row_bytes(hm.width, version)
        if len(bt.cell_cliff_state) != expected:
            raise MapFormatError(
                f"cell_cliff_state holds {len(bt.cell_cliff_state)} bytes, "
                f"expected {expected}"
            )
        writer.write_bytes(bytes(bt.cell_cliff_state))
    writer.write_int(bt.num_bitmap_tiles)
    writer.write_int(bt.num_blended_tiles)
    writer.write_int(bt.num_cliff_info)
    writer.write_int(len(bt.texture_classes))
    for tex in bt.texture_classes:
        _write_texture_class(writer, tex, True)
    writer.write_int(bt.num_edge_tiles)
    writer.write_int(len(bt.edge_texture_classes))
    for tex in bt.edge_texture_classes:
        _write_texture_class(writer, tex, False)
    for blend in bt.blended_tiles:
        writer.write_int(blend.blend_ndx)
        writer.write_byte(blend.horiz)
        writer.write_byte(blend.vert)
        writer.write_byte(blend.right_diagonal)
        writer.write_byte(blend.left_diagonal)
        writer.write_byte(blend.inverted)
        writer.write_byte(blend.long_diagonal)
        writer.write_int(blend.custom_blend_edge_class)
        writer.write_int(FLAG_VAL)
    for cliff in bt.cliff_infos:
        writer.write_int(cliff.tile_index)
        writer.write_real(cliff.u0)
        writer.write_real(cliff.v0)
        writer.write_real(cliff.u1)
        writer.write_real(cliff.v1)
        writer.write_real(cliff.u2)
        writer.write_real(cliff.v2)
        writer.write_real(cliff.u3)
        writer.write_real(cliff.v3)
        writer.write_byte(cliff.flip)
        writer.write_byte(cliff.mutant)
    writer.close_chunk()


def _write_sides(writer: ChunkWriter, sides: SidesList) -> None:
    version = sides.version
    if version not in (1, 2, 3):
        raise MapFormatError(f"cannot write SidesList version {version}")
    if len(sides.sides) > MAX_PLAYER_COUNT:
        raise MapFormatError(
            f"{len(sides.sides)} players, the game allows {MAX_PLAYER_COUNT}"
        )
    writer.open_chunk("SidesList", version)
    writer.write_int(len(sides.sides))
    for side in sides.sides:
        writer.write_dict(side.props)
        writer.write_int(len(side.build_list))
        for entry in side.build_list:
            writer.write_ascii_string(entry.building_name)
            writer.write_ascii_string(entry.template_name)
            writer.write_real(entry.x)
            writer.write_real(entry.y)
            writer.write_real(entry.z)
            writer.write_real(entry.angle)
            writer.write_byte(entry.initially_built)
            writer.write_int(entry.num_rebuilds)
            if version >= 3:
                writer.write_ascii_string(entry.script)
                writer.write_int(entry.health)
                writer.write_byte(entry.whiner)
                writer.write_byte(entry.unsellable)
                writer.write_byte(entry.repairable)
    if version >= 2:
        writer.write_int(len(sides.teams))
        for team in sides.teams:
            writer.write_dict(team.props)
    writer.open_chunk("PlayerScriptsList", sides.scripts_version)
    for script_list in sides.script_lists:
        writer.open_chunk("ScriptList", script_list.version)
        for script in script_list.scripts:
            _write_script(writer, script)
        for group in script_list.groups:
            writer.open_chunk("ScriptGroup", group.version)
            writer.write_ascii_string(group.name)
            writer.write_byte(group.is_active)
            if group.version == 2:
                writer.write_byte(group.is_subroutine)
            for script in group.scripts:
                _write_script(writer, script)
            writer.close_chunk()
        writer.close_chunk()
    writer.close_chunk()
    writer.close_chunk()


def _write_script(writer: ChunkWriter, script: Script) -> None:
    writer.open_chunk("Script", script.version)
    writer.write_ascii_string(script.name)
    writer.write_ascii_string(script.comment)
    writer.write_ascii_string(script.condition_comment)
    writer.write_ascii_string(script.action_comment)
    writer.write_byte(script.is_active)
    writer.write_byte(script.is_one_shot)
    writer.write_byte(script.easy)
    writer.write_byte(script.normal)
    writer.write_byte(script.hard)
    writer.write_byte(script.is_subroutine)
    if script.version >= 2:
        writer.write_int(script.delay_evaluation_seconds)
    for or_condition in script.conditions:
        writer.open_chunk("OrCondition", or_condition.version)
        for condition in or_condition.conditions:
            writer.open_chunk("Condition", condition.version)
            writer.write_int(condition.type)
            if condition.version >= 4:
                writer.write_name_key(condition.name)
            _write_params(writer, condition.params)
            writer.close_chunk()
        writer.close_chunk()
    for label, actions in (
        ("ScriptAction", script.actions),
        ("ScriptActionFalse", script.false_actions),
    ):
        for action in actions:
            writer.open_chunk(label, action.version)
            writer.write_int(action.type)
            if action.version >= 2:
                writer.write_name_key(action.name)
            _write_params(writer, action.params)
            writer.close_chunk()
    writer.close_chunk()


def _write_params(writer: ChunkWriter, params: list[Parameter]) -> None:
    if len(params) > MAX_PARMS:
        raise MapFormatError(f"{len(params)} parameters, the game allows {MAX_PARMS}")
    writer.write_int(len(params))
    for param in params:
        writer.write_int(param.type)
        if param.type == PARAMETER_COORD3D:
            x, y, z = param.coord or (0.0, 0.0, 0.0)
            writer.write_real(x)
            writer.write_real(y)
            writer.write_real(z)
        else:
            writer.write_int(param.int_value)
            writer.write_real(param.real_value)
            writer.write_ascii_string(param.string_value)


def _write_objects(writer: ChunkWriter, map_file: MapFile) -> None:
    writer.open_chunk("ObjectsList", map_file.objects_version)
    for obj in map_file.objects:
        writer.open_chunk("Object", obj.version)
        writer.write_real(obj.x)
        writer.write_real(obj.y)
        writer.write_real(obj.z)
        writer.write_real(obj.angle)
        writer.write_int(obj.flags)
        writer.write_ascii_string(obj.name)
        if obj.version >= 2:
            writer.write_dict(obj.props)
        writer.close_chunk()
    writer.close_chunk()


def _write_triggers(writer: ChunkWriter, map_file: MapFile) -> None:
    version = map_file.triggers_version
    if version not in (1, 2, 3, 4):
        raise MapFormatError(f"cannot write PolygonTriggers version {version}")
    writer.open_chunk("PolygonTriggers", version)
    writer.write_int(len(map_file.polygon_triggers))
    for trigger in map_file.polygon_triggers:
        writer.write_ascii_string(trigger.name)
        if version >= 4:
            writer.write_ascii_string(trigger.layer_name)
        writer.write_int(trigger.id)
        if version >= 2:
            writer.write_byte(trigger.is_water)
        if version >= 3:
            writer.write_byte(trigger.is_river)
            writer.write_int(trigger.river_start)
        writer.write_int(len(trigger.points))
        for x, y, z in trigger.points:
            writer.write_int(x)
            writer.write_int(y)
            writer.write_int(z)
    writer.close_chunk()


def _write_light(writer: ChunkWriter, light: Light) -> None:
    for value in (*light.ambient, *light.diffuse, *light.light_pos):
        writer.write_real(value)


def _write_lighting(writer: ChunkWriter, lighting: GlobalLighting) -> None:
    version = lighting.version
    if version not in (1, 2, 3):
        raise MapFormatError(f"cannot write GlobalLighting version {version}")
    if len(lighting.times) != 4:
        raise MapFormatError("GlobalLighting needs the 4 times of day")
    writer.open_chunk("GlobalLighting", version)
    writer.write_int(lighting.time_of_day)
    for tod in lighting.times:
        _write_light(writer, tod.terrain[0])
        _write_light(writer, tod.objects[0])
        if version >= 2:
            _write_light(writer, tod.objects[1])
            _write_light(writer, tod.objects[2])
        if version >= 3:
            _write_light(writer, tod.terrain[1])
            _write_light(writer, tod.terrain[2])
    if lighting.shadow_color is not None:
        writer.write_int(lighting.shadow_color)
    writer.close_chunk()
