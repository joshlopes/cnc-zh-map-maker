"""Check a map against the rules of the game engine.

Each rule comes from the game source (the GPL release of Generals Zero Hour)
and names the place it comes from. There are two kinds of findings:

* error: the game cannot load the map, or shows broken terrain;
* warning: the map loads, but a part of a skirmish game does not work
  (the map is not listed, a computer player does nothing, an object is
  missing).

The rules were run on 406 real community maps: no real map has an error.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass

from cnc_zh_map_maker import terrain
from cnc_zh_map_maker.catalog import is_known_object, is_known_texture, texture_shape
from cnc_zh_map_maker.datachunk import DictType
from cnc_zh_map_maker.data_model import (
    MAP_XY_FACTOR,
    MAX_MAP_AREA,
    MAX_MAP_DIMENSION,
    MAX_PLAYER_COUNT,
    MAX_SLOTS,
    NUM_BLEND_TILES,
    NUM_CLIFF_INFO,
    NUM_SOURCE_TILES,
    NUM_TEXTURE_CLASSES,
    BlendTileData,
    ObjectFlags,
)
from cnc_zh_map_maker.map_file import MapFile

ERROR = "error"
WARNING = "warning"

# Sides the standard skirmish scripts belong to (SidesList::prepareForMP_or_Skirmish).
SKIRMISH_SIDES = [
    "SkirmishAmerica", "SkirmishChina", "SkirmishGLA",
    "SkirmishAmericaAirForceGeneral", "SkirmishAmericaLaserGeneral",
    "SkirmishAmericaSuperWeaponGeneral", "SkirmishChinaTankGeneral",
    "SkirmishChinaNukeGeneral", "SkirmishChinaInfantryGeneral",
    "SkirmishGLADemolitionGeneral", "SkirmishGLAToxinGeneral",
    "SkirmishGLAStealthGeneral",
]
SUPPLY_OBJECTS = {"SupplyDock", "SupplyPileSmall", "SupplyWarehouse"}


@dataclass(frozen=True)
class Issue:
    severity: str
    code: str
    message: str

    @property
    def is_error(self) -> bool:
        return self.severity == ERROR

    def __str__(self) -> str:
        return f"{self.severity}: [{self.code}] {self.message}"


class MapValidationError(ValueError):
    """The map breaks a rule of the game engine."""

    def __init__(self, issues: list[Issue]):
        self.issues = issues
        super().__init__("; ".join(str(issue) for issue in issues[:5]))


def validate_map(map_file: MapFile, skirmish: bool = True) -> list[Issue]:
    """Return all findings for a map. ``skirmish`` adds the skirmish rules."""
    issues: list[Issue] = []

    def error(code: str, message: str) -> None:
        issues.append(Issue(ERROR, code, message))

    def warning(code: str, message: str) -> None:
        issues.append(Issue(WARNING, code, message))

    sizes_ok = _check_height_map(map_file, error, warning)
    if sizes_ok:
        _check_blend_tiles(map_file, error, warning)
    _check_sides(map_file, error, warning, skirmish)
    _check_objects(map_file, error, warning, sizes_ok)
    _check_triggers(map_file, error, warning)
    if skirmish and sizes_ok:
        _check_skirmish(map_file, error, warning)
    return issues


def errors_of(issues: list[Issue]) -> list[Issue]:
    return [issue for issue in issues if issue.is_error]


def warnings_of(issues: list[Issue]) -> list[Issue]:
    return [issue for issue in issues if not issue.is_error]


# ── Height map ─────────────────────────────────────────────────────────────

def _check_height_map(map_file: MapFile, error, warning) -> bool:
    hm = map_file.height_map
    w, h, b = hm.width, hm.height, hm.border_size
    # WorldHeightMap::isValidTotalMapSize
    if w <= 0 or h <= 0 or w > MAX_MAP_DIMENSION or h > MAX_MAP_DIMENSION:
        error("height-map-size", f"height map is {w} x {h} cells, the game allows 1 to {MAX_MAP_DIMENSION}")
        return False
    if w * h > MAX_MAP_AREA:
        error("height-map-size", f"height map has {w * h} cells, the game allows {MAX_MAP_AREA}")
        return False
    if b < 0 or b > (w - 1) // 2 or b > (h - 1) // 2:
        error("height-map-border", f"border of {b} cells does not fit in a {w} x {h} map")
        return False
    if len(hm.data) != w * h:
        error("height-map-data", f"height map holds {len(hm.data)} values, expected {w * h}")
        return False
    if hm.version >= 4:
        # W3DTerrainLogic::getExtent: the first boundary is the playable area.
        if not hm.boundaries:
            warning("boundary", "the map has no boundary; the playable area is empty")
        else:
            bx, by = hm.boundaries[0]
            if bx <= 0 or by <= 0:
                warning("boundary", f"boundary ({bx}, {by}) gives an empty playable area")
            elif bx > w - b or by > h - b:
                warning("boundary", f"boundary ({bx}, {by}) reaches past the {w} x {h} height map")
            elif (bx, by) != (hm.playable_width, hm.playable_height):
                warning(
                    "boundary",
                    f"boundary ({bx}, {by}) differs from the playable area "
                    f"({hm.playable_width}, {hm.playable_height})",
                )
    return True


# ── Terrain textures ───────────────────────────────────────────────────────

def _check_blend_tiles(map_file: MapFile, error, warning) -> None:
    hm = map_file.height_map
    bt = map_file.blend_tiles
    size = hm.width * hm.height
    for label, values in (
        ("tile", bt.tile_ndxes),
        ("blend", bt.blend_tile_ndxes),
        ("extra blend", bt.extra_blend_tile_ndxes),
        ("cliff info", bt.cliff_info_ndxes),
    ):
        if len(values) != size:
            error("tile-arrays", f"the {label} array holds {len(values)} values, expected {size}")
            return
    if bt.version >= 7:
        expected = hm.height * BlendTileData.cliff_row_bytes(hm.width, bt.version)
        if len(bt.cell_cliff_state) != expected:
            error("cliff-state", f"cliff flags hold {len(bt.cell_cliff_state)} bytes, expected {expected}")

    classes = bt.texture_classes
    if not classes:
        error("texture-count", "the map has no terrain texture")
        return
    if len(classes) >= NUM_TEXTURE_CLASSES:
        error("texture-count", f"{len(classes)} terrain textures, the game allows {NUM_TEXTURE_CLASSES - 1}")
    total = 0
    for tex in classes:
        if tex.width <= 0 or tex.num_tiles != tex.width * tex.width:
            error("texture-shape", f"texture {tex.name!r} has {tex.num_tiles} tiles and width {tex.width}")
        if tex.first_tile != total:
            error("texture-tiles", f"texture {tex.name!r} starts at tile {tex.first_tile}, expected {total}")
        total = max(total, tex.first_tile) + max(0, tex.num_tiles)
        if not is_known_texture(tex.name):
            warning("texture-unknown", f"texture {tex.name!r} is not known from real maps; the game may show no terrain there")
        else:
            real_tiles, _ = texture_shape(tex.name)
            if tex.num_tiles > real_tiles:
                # WorldHeightMap::readTexClass loads nothing in this case.
                error(
                    "texture-shape",
                    f"texture {tex.name!r} states {tex.num_tiles} tiles, the texture file has {real_tiles}",
                )
    if bt.num_bitmap_tiles != total:
        error("texture-tiles", f"the map states {bt.num_bitmap_tiles} tiles, the textures hold {total}")
    if total > NUM_SOURCE_TILES:
        error("texture-tiles", f"the textures need {total} tiles, the game allows {NUM_SOURCE_TILES}")
    if not terrain.atlas_fits(classes):
        error("texture-atlas", "the textures do not fit in the terrain texture of the game")

    # Every cell must show a tile of one of the textures.
    limit = total << 2
    low, high = min(bt.tile_ndxes), max(bt.tile_ndxes)
    if low < 0 or high >= limit:
        error("tile-index", f"tile indexes go from {low} to {high}, valid are 0 to {limit - 1}")

    if bt.num_blended_tiles > NUM_BLEND_TILES:
        error("blend-count", f"{bt.num_blended_tiles} blend tiles, the game allows {NUM_BLEND_TILES}")
    blend_limit = max(1, bt.num_blended_tiles)
    for label, values in (("blend", bt.blend_tile_ndxes), ("extra blend", bt.extra_blend_tile_ndxes)):
        low, high = min(values), max(values)
        if low < 0 or high >= blend_limit:
            error("blend-index", f"{label} indexes go from {low} to {high}, valid are 0 to {blend_limit - 1}")
    for i, blend in enumerate(bt.blended_tiles, start=1):
        if blend.blend_ndx < 0 or blend.blend_ndx >= limit:
            error("blend-tile", f"blend tile {i} uses tile index {blend.blend_ndx}, valid are 0 to {limit - 1}")
            break
        if blend.custom_blend_edge_class >= len(bt.edge_texture_classes):
            error("blend-tile", f"blend tile {i} uses edge texture {blend.custom_blend_edge_class}, the map has {len(bt.edge_texture_classes)}")
            break

    if bt.num_cliff_info > NUM_CLIFF_INFO:
        error("cliff-info-count", f"{bt.num_cliff_info} cliff infos, the game allows {NUM_CLIFF_INFO}")
    cliff_limit = max(1, bt.num_cliff_info)
    low, high = min(bt.cliff_info_ndxes), max(bt.cliff_info_ndxes)
    if low < 0 or high >= cliff_limit:
        error("cliff-index", f"cliff info indexes go from {low} to {high}, valid are 0 to {cliff_limit - 1}")


# ── Players ────────────────────────────────────────────────────────────────

def _check_sides(map_file: MapFile, error, warning, skirmish: bool) -> None:
    sides = map_file.sides
    names = [side.name for side in sides.sides]
    if len(names) > MAX_PLAYER_COUNT:
        error("sides-count", f"{len(names)} players, the game allows {MAX_PLAYER_COUNT}")
    seen = set()
    for name in names:
        if name in seen:
            error("sides-duplicate", f"player name {name!r} is used twice")
        seen.add(name)
    for side in sides.sides:
        for key, kind in (
            ("playerName", DictType.ASCII),
            ("playerFaction", DictType.ASCII),
            ("playerDisplayName", DictType.UNICODE),
            ("playerIsHuman", DictType.BOOL),
        ):
            found = side.props.get_type(key)
            if found is not None and found != kind:
                error("sides-type", f"player {side.name!r}: property {key} has type {found.name}, the game reads {kind.name}")

    # SidesList::validateSides repairs the next three in memory. A map from
    # WorldBuilder never needs the repair.
    if "" not in seen:
        warning("sides-neutral", "the map has no neutral player (a player with an empty name)")
    teams = {team.name: team for team in sides.teams}
    for name in names:
        team = teams.get("team" + name)
        if team is None:
            warning("sides-team", f"player {name!r} has no default team 'team{name}'")
        elif team.owner != name:
            warning("sides-team", f"team 'team{name}' belongs to {team.owner!r}, not to {name!r}")
    for team in sides.teams:
        if team.owner not in seen:
            warning("sides-team", f"team {team.name!r} belongs to unknown player {team.owner!r}")
        if team.name in seen and team.name:
            warning("sides-team", f"team name {team.name!r} is also a player name")

    # SidesList::ParseSidesDataChunk gives script list i to player i.
    if len(sides.script_lists) > len(names):
        warning("sides-scripts", f"{len(sides.script_lists)} script lists for {len(names)} players")
    if not skirmish:
        return

    # Player::initFromDict: a computer player needs a side of its army in
    # the map, and reads the script list of that side without a check.
    if not any(side.faction == "FactionCivilian" for side in sides.sides):
        warning("skirmish-civilian", "no player with faction FactionCivilian; neutral buildings and human player scripts need it")
    # SidesList::prepareForMP_or_Skirmish loads the standard skirmish scripts
    # when no side holds a script. Only then a side without a list is fine.
    any_scripts = any(
        not entry.is_empty for entry in sides.script_lists
    )
    for index, name in enumerate(names):
        if name.startswith("Skirmish") and index >= len(sides.script_lists):
            if any_scripts:
                error("skirmish-scripts", f"player {name!r} has no script list; the game reads it without a check")
            else:
                warning("skirmish-scripts", f"player {name!r} has no script list; the game fills it with the standard skirmish scripts")
    missing = [name for name in SKIRMISH_SIDES if name not in seen]
    if missing:
        factions = {side.faction for side in sides.sides}
        still_missing = [name for name in missing if "Faction" + name[len("Skirmish"):] not in factions]
        if still_missing:
            warning(
                "skirmish-sides",
                "computer players of these armies will not work, the map has no side for them: "
                + ", ".join(name[len("Skirmish"):] for name in still_missing),
            )


# ── Objects ────────────────────────────────────────────────────────────────

def _check_objects(map_file: MapFile, error, warning, sizes_ok: bool) -> None:
    hm = map_file.height_map
    teams = {team.name for team in map_file.sides.teams}
    waypoint_ids: dict[int, str] = {}
    unknown: dict[str, int] = {}
    unknown_roads: dict[str, int] = {}
    outside = 0
    bad_owner: dict[str, int] = {}
    lo_x = -hm.border_size * MAP_XY_FACTOR
    lo_y = lo_x
    hi_x = (hm.width - hm.border_size) * MAP_XY_FACTOR
    hi_y = (hm.height - hm.border_size) * MAP_XY_FACTOR

    lone_roads = 0
    lone_bridges = 0
    objects = map_file.objects
    for index, obj in enumerate(objects):
        following = objects[index + 1].flags if index + 1 < len(objects) else 0
        before = objects[index - 1].flags if index else 0
        # W3DRoadBuffer::addMapObjects and W3DBridgeBuffer::loadBridges: the
        # second point is the object that follows the first point.
        if (obj.flags & ObjectFlags.ROAD_POINT1 and not following & ObjectFlags.ROAD_POINT2) or (
            obj.flags & ObjectFlags.ROAD_POINT2 and not before & ObjectFlags.ROAD_POINT1
        ):
            lone_roads += 1
        if (obj.flags & ObjectFlags.BRIDGE_POINT1 and not following & ObjectFlags.BRIDGE_POINT2) or (
            obj.flags & ObjectFlags.BRIDGE_POINT2 and not before & ObjectFlags.BRIDGE_POINT1
        ):
            lone_bridges += 1
        if not all(math.isfinite(v) for v in (obj.x, obj.y, obj.z, obj.angle)):
            error("object-position", f"object {obj.name!r} has a position or angle that is not a number")
            continue
        if sizes_ok and not (lo_x <= obj.x <= hi_x and lo_y <= obj.y <= hi_y):
            outside += 1
        owner_type = obj.props.get_type("originalOwner")
        if owner_type is not None and owner_type != DictType.ASCII:
            error("object-owner", f"object {obj.name!r}: originalOwner has type {owner_type.name}, the game reads ASCII")
        if obj.is_waypoint:
            if obj.props.get_type("waypointName") not in (DictType.ASCII, None):
                error("waypoint-name", "a waypoint name is not an ASCII string")
            wid = obj.waypoint_id
            if wid in waypoint_ids:
                error("waypoint-id", f"waypoints {waypoint_ids[wid]!r} and {obj.waypoint_name!r} share the id {wid}")
            waypoint_ids[wid] = obj.waypoint_name
            continue
        if obj.is_road_or_bridge:
            if not is_known_object(obj.name):
                unknown_roads[obj.name] = unknown_roads.get(obj.name, 0) + 1
            continue
        if not is_known_object(obj.name):
            unknown[obj.name] = unknown.get(obj.name, 0) + 1
        if owner_type is None:
            # GameLogic::startNewGame asserts on this ("obsolete map file").
            bad_owner["(none)"] = bad_owner.get("(none)", 0) + 1
        else:
            owner = str(obj.props.get("originalOwner"))
            if owner not in teams:
                bad_owner[owner] = bad_owner.get(owner, 0) + 1

    if unknown:
        names = ", ".join(f"{name} ({count})" for name, count in sorted(unknown.items())[:12])
        more = "" if len(unknown) <= 12 else f" and {len(unknown) - 12} more"
        warning("object-unknown", f"object names not known from real maps, the game may skip them: {names}{more}")
    if unknown_roads:
        names = ", ".join(f"{name} ({count})" for name, count in sorted(unknown_roads.items())[:12])
        warning("road-unknown", f"road or bridge names not known from real maps, the game may not show them: {names}")
    if lone_roads:
        warning("road-pair", f"{lone_roads} road points have no partner; the game skips them")
    if lone_bridges:
        warning("bridge-pair", f"{lone_bridges} bridge points have no partner; the game makes no bridge there")
    if outside:
        warning("object-outside", f"{outside} objects lie outside the height map")
    if bad_owner:
        names = ", ".join(f"{name!r} ({count})" for name, count in sorted(bad_owner.items())[:8])
        warning("object-owner", f"objects with an owner team the map does not define: {names}")

    for first, second in map_file.waypoint_links:
        if first not in waypoint_ids or second not in waypoint_ids:
            # TerrainLogic::addWaypointLink ignores such a link.
            warning("waypoint-link", f"waypoint link {first} -> {second} names a waypoint that does not exist")
            break


def _check_triggers(map_file: MapFile, error, warning) -> None:
    ids: set[int] = set()
    for trigger in map_file.polygon_triggers:
        if trigger.id in ids:
            warning("trigger-id", f"area {trigger.name!r} repeats the id {trigger.id}")
        ids.add(trigger.id)
        if len(trigger.points) < 3 and not trigger.is_river:
            warning("trigger-points", f"area {trigger.name!r} has {len(trigger.points)} points, an area needs 3")


# ── Skirmish ───────────────────────────────────────────────────────────────

def _check_skirmish(map_file: MapFile, error, warning) -> None:
    hm = map_file.height_map
    bt = map_file.blend_tiles
    border = hm.border_size
    # An object without a real position has its own error. Leave it out here.
    placed = [obj for obj in map_file.objects if math.isfinite(obj.x) and math.isfinite(obj.y)]
    waypoints = {obj.waypoint_name: obj for obj in placed if obj.is_waypoint}

    # MapCache counts Player_1_Start, Player_2_Start, ... until one is missing.
    count = map_file.num_start_positions
    if count < 2:
        warning("start-count", f"{count} start positions; the game lists a map for skirmish only with 2 or more")
    for n in range(count + 1, MAX_SLOTS + 1):
        if f"Player_{n}_Start" in waypoints:
            warning("start-gap", f"Player_{n}_Start exists but Player_{count + 1}_Start does not; the game stops counting there")
            break
    if "mapName" in map_file.world_info and map_file.world_info.get("mapName"):
        # MapCache::addMap reads this key as a label of map.str.
        warning(
            "map-name",
            f"world info holds mapName {map_file.world_info.get('mapName')!r}: the game shows this label "
            "from map.str, and a missing-text marker if map.str does not define it",
        )

    # The cells under the water of a water area. No ground unit crosses them.
    water = terrain.underwater_cells(hm, map_file.polygon_triggers)

    starts = []
    for n in range(1, count + 1):
        obj = waypoints.get(f"Player_{n}_Start")
        if obj is None:
            continue
        cx = obj.x / MAP_XY_FACTOR
        cy = obj.y / MAP_XY_FACTOR
        if not (0 <= cx <= hm.playable_width and 0 <= cy <= hm.playable_height):
            warning("start-outside", f"Player_{n}_Start lies outside the playable area")
            continue
        gx, gy = int(cx) + border, int(cy) + border
        starts.append((n, gx, gy))
        # The command center needs flat ground that units can reach.
        radius = 4
        cliff_cells = 0
        water_cells = 0
        low, high = 255, 0
        for y in range(max(0, gy - radius), min(hm.height - 1, gy + radius + 1)):
            for x in range(max(0, gx - radius), min(hm.width - 1, gx + radius + 1)):
                value = hm.data[y * hm.width + x]
                low, high = min(low, value), max(high, value)
                if terrain.get_cliff_bit(bt, hm.width, x, y):
                    cliff_cells += 1
                elif water is not None and water[y * hm.width + x]:
                    water_cells += 1
        if cliff_cells:
            warning("start-cliff", f"Player_{n}_Start has {cliff_cells} blocked cells next to it")
        elif water_cells:
            # BuildAssistant refuses a building on a water cell.
            warning("start-water", f"Player_{n}_Start has {water_cells} cells under water next to it")
        elif high - low > 16:
            warning("start-slope", f"the ground at Player_{n}_Start is not flat ({(high - low) * 0.625:.1f} world units of slope)")

    labels: set[str] = set()
    for obj in placed:
        if obj.is_waypoint:
            for key in ("waypointPathLabel1", "waypointPathLabel2", "waypointPathLabel3"):
                value = obj.props.get(key)
                if value:
                    labels.add(str(value).lower())   # the game ignores case here
    areas = {trigger.name for trigger in map_file.polygon_triggers}
    for n, _, _ in starts:
        missing_paths = [name for name in ("Center", "Flank", "Backdoor") if f"{name}{n}".lower() not in labels]
        if missing_paths:
            # ScriptActions::doTeamFollowSkirmishApproachPath does nothing without the path.
            warning(
                "ai-path",
                f"no waypoint path {', '.join(name + str(n) for name in missing_paths)}: "
                f"computer players cannot use it to attack player {n}",
            )
        missing_areas = [name for name in ("InnerPerimeter", "OuterPerimeter") if f"{name}{n}" not in areas]
        if missing_areas:
            warning(
                "ai-area",
                f"no area {', '.join(name + str(n) for name in missing_areas)}: "
                f"a computer player at start {n} does not defend its base well",
            )

    supplies = [
        (int(obj.x / MAP_XY_FACTOR) + border, int(obj.y / MAP_XY_FACTOR) + border)
        for obj in placed
        if obj.name in SUPPLY_OBJECTS
    ]
    if count >= 2 and not supplies:
        warning("supply", "the map has no supply dock and no supply pile; players cannot earn money")

    if len(starts) >= 2:
        region = _reachable_region(map_file, starts[0][1], starts[0][2], water)
        for n, gx, gy in starts[1:]:
            if not _near_region(region, hm.width, gx, gy):
                warning(
                    "reach-start",
                    f"ground units have no way over land from Player_{starts[0][0]}_Start to Player_{n}_Start: "
                    "cliff cells or water block it (a bridge counts as a way)",
                )
        lost = sum(1 for gx, gy in supplies if not _near_region(region, hm.width, gx, gy, reach=6))
        if supplies and lost == len(supplies):
            warning("reach-supply", "ground units cannot reach any supply source over land from the start positions")
        elif lost:
            # Some real maps do this on purpose: only aircraft collect there.
            warning(
                "reach-supply",
                f"ground units cannot reach {lost} of the {len(supplies)} supply sources over land from the start positions",
            )


def _reachable_region(
    map_file: MapFile, start_x: int, start_y: int, water: bytearray | None = None,
) -> bytearray:
    """Flood fill over the cells of the playable area that a vehicle can use.

    A vehicle is wider than one cell. So a cell counts only if no cell next
    to it is a cliff or under water: a way through must be 3 cells (30 world
    units) wide. ``water`` has 1 for each cell under water. The deck of a
    bridge is a way.
    """
    hm = map_file.height_map
    bt = map_file.blend_tiles
    w = hm.width
    border = hm.border_size
    x_lo, x_hi = border, hm.width - border - 1
    y_lo, y_hi = border, hm.height - border - 1
    row_bytes = BlendTileData.cliff_row_bytes(w, bt.version)
    state = bytes(bt.cell_cliff_state)

    # One integer for each row: bit x is set if cell x is a cliff.
    rows = [int.from_bytes(state[y * row_bytes:(y + 1) * row_bytes], "little") for y in range(hm.height)]
    if water is not None and any(water):
        wet = bytes(terrain.pack_cells(water, w, hm.height, bt.version))
        rows = [
            row | int.from_bytes(wet[y * row_bytes:(y + 1) * row_bytes], "little")
            for y, row in enumerate(rows)
        ]
    wide = [row | (row << 1) | (row >> 1) for row in rows]
    tight = [
        wide[y] | (wide[y - 1] if y > 0 else 0) | (wide[y + 1] if y + 1 < hm.height else 0)
        for y in range(hm.height)
    ]
    for (ax, ay), (bx, by) in _bridges(map_file):
        # The cells under the deck, two cells to each side of its middle line.
        clipped = terrain.clip_segment(
            ax + border, ay + border, bx + border, by + border, -3.0, -3.0, w + 2.0, hm.height + 2.0,
        )
        if clipped is None:
            continue
        ax2, ay2, bx2, by2 = clipped
        steps = max(1, int(math.hypot(bx2 - ax2, by2 - ay2) * 2.0))
        for i in range(steps + 1):
            cx = ax2 + (bx2 - ax2) * i / steps
            cy = ay2 + (by2 - ay2) * i / steps
            for y in range(max(0, int(cy) - 2), min(hm.height - 1, int(cy) + 2) + 1):
                low, high = max(0, int(cx) - 2), min(w - 1, int(cx) + 2)
                if high < low:
                    continue
                tight[y] &= ~(((1 << (high - low + 1)) - 1) << low)

    def blocked(x: int, y: int) -> bool:
        return bool((tight[y] >> x) & 1)

    region = bytearray(w * hm.height)
    start = _nearest_open(blocked, start_x, start_y, x_lo, x_hi, y_lo, y_hi)
    if start is None:
        return region
    queue = deque([start])
    region[start[1] * w + start[0]] = 1
    while queue:
        x, y = queue.popleft()
        for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if x_lo <= nx <= x_hi and y_lo <= ny <= y_hi:
                i = ny * w + nx
                if not region[i] and not ((tight[ny] >> nx) & 1):
                    region[i] = 1
                    queue.append((nx, ny))
    return region


def _bridges(map_file: MapFile) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    """The two ends of each bridge, in cells of the playable area.

    W3DBridgeBuffer::loadBridges: a bridge is an object with the flag of the
    first point, and the next object with the flag of the second point.
    """
    bridges = []
    objects = map_file.objects
    for first, second in zip(objects, objects[1:]):
        if first.flags & ObjectFlags.BRIDGE_POINT1 and second.flags & ObjectFlags.BRIDGE_POINT2:
            ends = (first.x, first.y, second.x, second.y)
            if all(math.isfinite(value) for value in ends):
                bridges.append((
                    (first.x / MAP_XY_FACTOR, first.y / MAP_XY_FACTOR),
                    (second.x / MAP_XY_FACTOR, second.y / MAP_XY_FACTOR),
                ))
    return bridges


def _nearest_open(blocked, x: int, y: int, x_lo: int, x_hi: int, y_lo: int, y_hi: int):
    for radius in range(0, 6):
        for dy in range(-radius, radius + 1):
            for dx in range(-radius, radius + 1):
                nx, ny = x + dx, y + dy
                if x_lo <= nx <= x_hi and y_lo <= ny <= y_hi and not blocked(nx, ny):
                    return nx, ny
    return None


def _near_region(region: bytearray, width: int, x: int, y: int, reach: int = 3) -> bool:
    height = len(region) // width if width else 0
    for dy in range(-reach, reach + 1):
        for dx in range(-reach, reach + 1):
            nx, ny = x + dx, y + dy
            if 0 <= nx < width and 0 <= ny < height and region[ny * width + nx]:
                return True
    return False
