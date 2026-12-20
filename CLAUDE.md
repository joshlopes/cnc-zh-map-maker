# C&C Generals Zero Hour Map Maker

## Project Overview

Python library, CLI and Tkinter GUI that read, write, check and generate skirmish maps (`.map`) for Command & Conquer: Generals Zero Hour. The library uses only the standard library. The GUI ships as a Windows exe.

## Ground truth

Do not guess the format. Two sources decide what is correct:

- The game source: https://github.com/TheSuperHackers/GeneralsGameCode (EA's GPL release). `docs/MAP_FORMAT.md` names the function behind each part of the format.
- 406 real maps: https://github.com/TheSuperHackers/GeneralsRankedMaps. `python tools/fetch_corpus.py` puts them in `maps/corpus/` (not in git). Three of them are in `tests/fixtures/real_maps/`.

How the project proves that a map works:

1. **Round trip.** `MapFile` reads each real map and writes the same bytes back (`zh-map roundtrip`).
2. **Validator.** `validate.py` holds the rules of the engine as code. No real map has an error. `MapBuilder.build()` raises `MapValidationError` if a built map has one.
3. **Options.** `tools/options_sweep.py` builds a map for each of the 1584 combinations of the options. Each map must have no error and no warning, need no repair, and be fair.
4. **Game.** Load the map in Zero Hour. This needs a Windows machine with the game; it is not automated.

## Architecture

```
src/cnc_zh_map_maker/
  datachunk.py     - "CkMp" container: table of contents, chunks, strings, Dict
  refpack.py       - compression container (EAR = RefPack, ZL = zlib)
  data_model.py    - data classes for every chunk, constants of the engine
  map_file.py      - MapFile: parse and serialize, chunk by chunk
  terrain.py       - tile index, texture atlas, blends, cliff flags
  catalog.py       - texture and object names that real maps use (catalog_data.py is generated)
  validate.py      - validate_map(): engine rules, errors and warnings with codes
  builder.py       - MapBuilder: fluent API, positions in cells
  generator.py     - MapOptions -> MapSpec -> playable map: layout, bases, supplies, walls, repair
  ai_generator.py  - description -> MapSpec with Claude; keyword parser without a key
  preview.py       - preview picture (TGA for the game, PNG for people)
  cli.py           - zh-map
  gui.py           - zh-map-gui (Tkinter)
  installer.py     - find the Maps folder of the game and copy a map into it
tools/
  build_catalog.py   - make catalog_data.py from a folder of real maps
  fetch_corpus.py    - download the real maps
  options_sweep.py   - build a map for every combination of the options
  gui_screenshots.py - screenshots of every GUI state (Linux in Docker, or macOS)
  exe_self_test.py   - run the self test of a built program and print its report
```

## Key Concepts

- One cell is 10 world units. The builder and the generator take positions in cells of the playable area, with (0, 0) at the south-west corner. The file holds world units.
- A map has a border of 30 cells around the playable area. Heights are one byte for each sample, 0.625 world units for each step.
- Object z is the height above the ground, not the absolute height.
- Waypoints are objects (`*Waypoints/Waypoint`). `WaypointsList` holds only the links.
- The game skips objects and textures with unknown names. Use names from `catalog.py` (`zh-map names objects Tech`).
- A cliff flag stops ground units. `add_cliff`, `add_ridge(cliff=True)` and `add_plateau(cliff=True)` set flags; `add_ramp` opens them.
- A skirmish map needs the 14 standard sides, start waypoints `Player_N_Start`, paths `CenterN` / `FlankN` / `BackdoorN` into each base and areas `InnerPerimeterN` / `OuterPerimeterN` / `CombatZone`. `MapBuilder` adds all of them.
- A map must sit in a folder with its own name: `save_map` writes `<dir>/<name>/<name>.map` and the preview `<name>.tga`.
- `MapOptions` holds the choices of a person: players, theme, size, ground, middle, features, supplies, seed. It has no coordinates. `spec_from_options` makes the `MapSpec`; this needs no AI. The form of the GUI and the flags of `zh-map create` are these options. `options_from_text` sets them from keywords.
- A `MapSpec` holds the terrain features with their places. A model or a JSON file can give one. The model never writes code or file bytes; `generator.build_map` makes the map and repairs it if a base cannot be reached.
- A generated map is fair. The generator places each building once and copies it for the other players by a turn around the map centre. `unfair_buildings` checks it.

## Running Tests

```bash
python3 -m pytest tests/ -q                     # about 25 s
python tools/fetch_corpus.py                     # once: 406 real maps
python3 -m pytest tests/test_corpus.py -q        # about 70 s, skipped without the corpus
python tools/options_sweep.py                    # about 2 minutes: all 1584 combinations of the options
```

Run the corpus tests after a change to `datachunk.py`, `map_file.py`, `refpack.py` or `validate.py`. Run the options sweep after a change to `generator.py` or `builder.py`.

A pull request runs `.github/workflows/ci.yml`: the tests on Linux and Windows, the 406 real maps, the options sweep, and the build of the exe with its self test.

## Creating a Map (Python API)

```python
from cnc_zh_map_maker import MapBuilder
from cnc_zh_map_maker.builder import MapSize, TerrainPreset

builder = MapBuilder("Desert Clash", size=MapSize.SMALL_2P)
builder.set_terrain(TerrainPreset.DESERT)
builder.add_player_start(1, (30, 30))
builder.add_player_start(2, (120, 120))
builder.add_supply_dock(1, (40, 60))
builder.add_supply_dock(2, (110, 90))
builder.add_hill(center=(75, 75), radius=30, height=15.0)
builder.add_trees((50, 50, 100, 100), count=20, seed=42)
builder.build_and_save("output/")        # output/Desert Clash/Desert Clash.map
```

From options, from a description or from a spec:

```python
from cnc_zh_map_maker.generator import MapOptions, MapSpec, Feature, build_map, spec_from_options, spec_from_text
from cnc_zh_map_maker.builder import save_map

generated = build_map(spec_from_options(MapOptions(players=4, theme="desert", middle="plateau", chokepoints=True)))
generated = build_map(spec_from_text("4p snow mountains with chokepoints"))
generated = build_map(MapSpec(players=2, theme="desert", features=[Feature("plateau", radius=0.14, height=18)]))
save_map(generated.map_file, generated.name, "output/")
```

## CLI Usage

```bash
zh-map create "My Map" --players 4 --theme desert -o output/
zh-map create --players 4 --theme snow --time night --middle plateau --chokepoints --village -o output/
zh-map create --help                                  # all options: size, layout, ground, trees, supplies, oil, seed
zh-map create "Pass" --describe "4p snow chokepoints at night" -o output/
zh-map validate "output/My Map/My Map.map"
zh-map info some.map
zh-map dump some.map --json
zh-map roundtrip maps/corpus
zh-map preview some.map -o some.png
zh-map names textures Sand
```

## GUI and exe

- `zh-map-gui` starts the GUI. The Options tab is a form for `MapOptions`; it needs no AI and no network. The "Describe in words" tab uses Claude with an API key and reads keywords without one.
- Worker threads must not call Tk. They put the result in a queue and the main thread polls it (`_poll_result`).
- `python build_exe.py` builds `dist/ZH-Map-Maker.exe` with PyInstaller. A push to `main` builds and publishes a release (`.github/workflows/release.yml`).
- `ZH-Map-Maker.exe --self-test <folder>` (also `zh-map-gui --self-test <folder>`) makes the window without showing it, makes a map, checks it and writes `self-test.json`. `python tools/exe_self_test.py <program>` runs it and prints the report. The CI and the release run it on the built exe.
- After a change that a user can see, make new screenshots with `tools/gui_screenshots.py` (the command is in its docstring) and put them in `docs/screenshots/ui/gui/`.

## Format Documentation

See `docs/MAP_FORMAT.md` for the binary format and the rules of the engine.
