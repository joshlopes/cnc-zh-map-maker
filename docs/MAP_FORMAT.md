# The .map file format of C&C Generals Zero Hour

This document describes what `src/cnc_zh_map_maker` reads and writes. Every statement comes from two sources of truth:

- The game source that EA released under the GPL, in the community fork [TheSuperHackers/GeneralsGameCode](https://github.com/TheSuperHackers/GeneralsGameCode). Each section names the function that reads the data.
- 406 real maps from [TheSuperHackers/GeneralsRankedMaps](https://github.com/TheSuperHackers/GeneralsRankedMaps). The reader and the writer give the same bytes back for all of them (`zh-map roundtrip`, `tests/test_corpus.py`).

All numbers are little-endian. `i32` is a signed 32 bit integer, `u16` an unsigned 16 bit integer, `f32` a 32 bit float.

## Units

| Thing | Unit |
|---|---|
| Cell | The height map is a grid of height samples. A cell is the square between four samples. |
| World unit | One cell is 10 world units wide (`MAP_XY_FACTOR`). Objects, waypoints and areas use world units. |
| Height | One byte for each sample. One step is 0.625 world units (`MAP_HEIGHT_SCALE`). |
| Border | Cells around the playable area that the player sees but cannot enter. |

World position (0, 0) is the south-west corner of the playable area, not of the height map. The height sample for a world position is at index `x / 10 + border`, `y / 10 + border`. The y axis points north.

## Compression

A file can be plain or compressed (`CompressionManager`). A compressed file starts with a 4 byte tag and the `i32` size of the plain data.

| Tag | Method | Support here |
|---|---|---|
| `EAR\0` | RefPack | read and write |
| `ZL1\0` … `ZL9\0` | zlib | read |
| `NOX\0`, `EAB\0`, `EAH\0` | other methods | not supported |

The 406 real maps use plain data or RefPack only.

## Container

Port of `DataChunkInput` and `DataChunkOutput` (`Common/System/DataChunk.cpp`).

```
"CkMp"                         4 bytes
count                          i32, number of names
count × { length u8, name, id u32 }
chunks…
```

The names are the labels of chunks and the keys of properties. Ids start at 1. The writer lists the newest name first.

A chunk is:

```
id        u32   id of its name
version   u16
size      i32   number of payload bytes
payload         values, or chunks, or values and then chunks
```

The game skips a chunk with a name it does not know.

### Values

| Type | Layout |
|---|---|
| AsciiString | `u16` length, then one byte for each character |
| UnicodeString | `u16` length in characters, then UTF-16LE |
| Dict | `u16` number of pairs, then the pairs |
| Dict pair | `i32` = `(name id << 8) \| type`, then the value |

Dict types: 0 = bool (1 byte), 1 = int (`i32`), 2 = real (`f32`), 3 = AsciiString, 4 = UnicodeString.

## Chunks

WorldBuilder for Zero Hour writes these chunks, in this order and with these versions (`WorldHeightMapEdit::saveToFile`, `CWorldBuilderDoc::Serialize`):

| Chunk | Version | Holds |
|---|---|---|
| `HeightMapData` | 4 | size, border, heights |
| `BlendTileData` | 8 | textures, blends, cliff flags |
| `WorldInfo` | 1 | properties of the map |
| `SidesList` | 3 | players, teams, scripts |
| `ObjectsList` | 3 | objects and waypoints |
| `PolygonTriggers` | 4 | areas and water |
| `GlobalLighting` | 3 | lights for four times of day |
| `WaypointsList` | 1 | links between waypoints |

### HeightMapData

`WorldHeightMap::ParseHeightMapData`

```
width          i32   samples, border included
height         i32
border         i32
boundaries     i32 count, then count × { x i32, y i32 }      (version 4)
size           i32   = width × height
data           size bytes, row by row from the south
```

The playable area is `width - 2 × border` by `height - 2 × border`. WorldBuilder writes one boundary with the size of the playable area.

### BlendTileData

`WorldHeightMap::ParseBlendTileData`

```
size                     i32 = width × height
tile index               i16 × size
blend tile index         i16 × size     0 = no blend
extra blend tile index   i16 × size     0 = no blend
cliff info index         i16 × size     0 = none
cliff flags              height × row bytes               (version 7 and 8)
bitmap tiles             i32
blended tiles            i32   count, entry 0 included
cliff infos              i32   count, entry 0 included
texture classes          i32 count, then count × { first tile i32, tiles i32, width i32, legacy i32, name AsciiString }
edge tiles               i32
edge texture classes     i32 count, then count × { first tile i32, tiles i32, width i32, name AsciiString }
blend tiles              (blended tiles - 1) × blend tile
cliff infos              (cliff infos - 1) × cliff info
```

A row of cliff flags has `(width + 7) / 8` bytes in version 8 and `(width + 1) / 8` bytes in version 7.

Blend tile: `blend index i32`, six flag bytes (`horiz`, `vert`, `right diagonal`, `left diagonal`, `inverted`, `long diagonal`), `custom edge class i32` (-1 = none), then the marker `0x7ADA0000`.

Cliff info: `tile index i32`, eight `f32` (u and v for four corners), `flip u8`, `mutant u8`.

**Texture classes.** A class is a terrain texture, for example `SandMediumType9`. The game cuts each texture into tiles of 64 pixels; `width` is the number of tiles along one side and `tiles` is `width × width`. `first tile` is the sum of the tiles of the classes before it. A class with a wrong width or tile count shows the wrong part of the texture, so `catalog.py` holds the shape of each of the 236 textures that real maps use.

**Tile index.** For the cell (x, y) and a class (`WorldHeightMapEdit::getTileNdxForClass`):

```
source     = first tile + (x / 2) % width + width × ((y / 2) % width)
tile index = source × 4 + 2 × (y & 1) + (x & 1)
```

**Cliff flags.** One bit for each cell: byte `y × row bytes + x / 8`, bit `x & 7`. A set bit stops all ground units. The game takes the flags from the file as they are. WorldBuilder sets a flag when the four corners of the cell differ by more than 9.8 world units (`WorldHeightMap::setCellCliffFlagFromHeights`), and its "impassable" brush sets more of them: real maps hold millions of flags on gentle ground. A map with no flags lets units climb any slope.

### WorldInfo

`WorldHeightMap::ParseWorldDictDataChunk`. One Dict. Common keys: `weather` (int, 0 = normal, 1 = snowy), `mapName` (AsciiString), `compression` (int).

A `mapName` that is not empty is a label of the text file `map.str` that sits beside the map (`MapCache::addMap`). A map without that file must leave it out or empty, or the game shows a "missing text" marker as the name. Most real maps hold an empty `mapName`; the game then shows the folder name.

### SidesList

`SidesList::ParseSidesDataChunk`

```
players   i32 count, then count × { Dict, build list }
teams     i32 count, then count × Dict                    (version 2 and up)
PlayerScriptsList chunk (version 5)
  one ScriptList chunk (version 1) for each player, in the order of the players
```

Build list: `i32` count, then for each entry `building name`, `template name` (AsciiStrings), `x`, `y`, `z`, `angle` (`f32`), `initially built u8`, `rebuilds i32`, and in version 3 `script AsciiString`, `health i32`, `whiner u8`, `unsellable u8`, `repairable u8`.

Player keys: `playerName`, `playerIsHuman`, `playerDisplayName` (UnicodeString), `playerFaction`, `playerAllies`, `playerEnemies`. Team keys: `teamName`, `teamOwner`, `teamIsSingleton`.

A ScriptList holds `Script` and `ScriptGroup` chunks. A script holds `OrCondition` chunks (with `Condition` chunks), `ScriptAction` and `ScriptActionFalse` chunks. `map_file.py` reads and writes all of them.

**What a skirmish map needs.** The first player has the empty name (the neutral player). Then come `PlyrCivilian` and one player `Skirmish<Army>` for each of the 12 armies (`SkirmishAmerica`, `SkirmishChinaTankGeneral`, …), each with a team `team<player name>` and a script list. When a skirmish game starts, the game loads its own scripts from `Data\Scripts\SkirmishScripts.scb` and gives them to the sides with these names (`SidesList::prepareForMP_or_Skirmish`). Without these sides the computer player does nothing.

### ObjectsList

`WorldHeightMap::ParseObjectsDataChunk`. The chunk holds one `Object` chunk (version 3) for each object:

```
x, y, z    f32   world units; z is the height above the ground
angle      f32   radians
flags      i32
name       AsciiString   name of the object in the game data
props      Dict
```

Keys WorldBuilder writes for every object: `objectInitialHealth`, `objectEnabled`, `objectIndestructible`, `objectUnsellable`, `objectPowered`, `objectRecruitableAI`, `objectTargetable`, `originalOwner` (a team name), `uniqueID` (AsciiString, "name number"), `objectLayer`.

The game skips an object with a name it does not know. `catalog.py` lists the 935 names that real maps use.

**Waypoints are objects** with the name `*Waypoints/Waypoint` and the keys `waypointID` (int), `waypointName` and `waypointPathLabel1` to `3`. The start of player N is the waypoint `Player_N_Start`. The number of players of a map is the number of these waypoints, counted from 1 (`MapCache`).

**Roads are objects.** The flags of an object (`MapObject.h`): `0x002` road point 1, `0x004` road point 2, `0x008` angled corner, `0x010` bridge point 1, `0x020` bridge point 2, `0x040` tight corner, `0x080` join. One road piece is two objects in a row: an object with the flag road point 1, and the next object with the flag road point 2 (`W3DRoadBuffer::addMapObjects`). The game skips a point 1 that has no point 2 after it. The name of the two objects is the name of a road in the game data, for example `TwoLaneDarkDirt`; `catalog.py` lists the road names that real maps use. Two pieces join in a curve or in a crossing where a point of one piece has the same x and y as a point of the other piece. A road is a picture on the ground: it does not change where units can go. The game stops at `MaxRoadSegments` pieces (a value of the game data); the real map with the most roads has 1330 pieces.

A bridge is two objects in a row with the flags bridge point 1 and bridge point 2 (`W3DBridgeBuffer`). Ground units cross water on a bridge. The generator does not make bridges: a river gets fords.

**Limits.** The game draws 4000 trees at most and skips each tree after that (`W3DTreeBuffer::addTree`, `MAX_TREES`). The limit for props is the same (`W3DPropBuffer::addProp`, `MAX_PROPS`). Of the 406 real maps, half have 400 trees or fewer, one in ten has more than 1100 and the largest has 3852. The generator puts 2400 trees and bushes at most on a map.

### PolygonTriggers

`PolygonTrigger::ParsePolygonTriggersDataChunk`

```
count   i32
count × {
  name          AsciiString
  layer name    AsciiString      (version 4)
  id            i32
  is water      u8               (version 2 and up)
  is river      u8, river start i32   (version 3 and up)
  points        i32 count, then count × { x i32, y i32, z i32 }   world units
}
```

**Water.** A trigger with `is water` is a water area. The water surface is flat at the z of the first point (`TerrainLogic::getWaterHeight`). A place is under water when it lies inside a water area and the ground there is lower than the water surface (`TerrainLogic::isUnderwater`). Ground units cannot enter a cell that has a corner under water (`Pathfinder::classifyMapCell`). So one rectangle over the whole map at one height is enough: the height map decides where the lakes, the rivers and the sea are. `MapBuilder.set_water_level` adds that rectangle, and `add_lake`, `add_river` and `add_sea` lower the ground below it. `add_ford` raises a strip of a river above the water, so that units can cross.

### GlobalLighting

`WorldHeightMap::ParseLightingDataChunk`

```
time of day   i32   1 = morning, 2 = afternoon, 3 = evening, 4 = night
4 × {               one block for each time of day
  terrain light 0, object light 0
  object light 1, object light 2      (version 2 and up)
  terrain light 1, terrain light 2    (version 3)
}
shadow color  u32   (optional)
```

A light is nine `f32`: ambient r g b, diffuse r g b, direction x y z.

### WaypointsList

`TerrainLogic::parseWaypointData`: `i32` count, then count × `{ from id i32, to id i32 }`. A link joins two waypoint objects into a path.

## What the skirmish computer player needs

The names come from `Scripts.h`; `ScriptActions.cpp`, `ScriptEngine.cpp` and `AISkirmishPlayer.cpp` use them. The directions and sizes are measured on the real maps.

- Waypoint paths with the labels `CenterN`, `FlankN` and `BackdoorN` for each start N. A path leads **into** the base of player N: the computer player follows it to attack that player.
- Areas `InnerPerimeterN` and `OuterPerimeterN` around each start, and `CombatZone`.
- The skirmish sides described above.

## Files of a map

```
Maps/
  My Map/
    My Map.map
    My Map.tga      preview, optional
    map.str         texts, optional
```

The game only lists a map that sits in a folder with the same name. The preview is an uncompressed 32 bit TGA (type 2), 128 × 128 pixels, with the south row first.

## Checks

`validate.py` holds these rules as code. `zh-map validate <map>` reports each broken rule with a code. An error means the game rejects the map or shows it wrong; a warning means a part of the map will not work as its maker expects. None of the 406 real maps has an error.
