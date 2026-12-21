"""Command line tool for Zero Hour maps.

    zh-map info <map>               Show what a map contains
    zh-map dump <map> [--json]      List the chunks of a map file
    zh-map validate <map>...        Check maps against the rules of the game
    zh-map roundtrip <map or dir>   Read, write and compare byte for byte
    zh-map create <name> [options]  Generate a new skirmish map
    zh-map preview <map> [-o file]  Write a picture of a map (.png or .tga)
    zh-map names textures|objects   List the names known from real maps
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

from cnc_zh_map_maker import generator, refpack
from cnc_zh_map_maker.datachunk import ChunkReader, MapFormatError
from cnc_zh_map_maker.map_file import MapFile
from cnc_zh_map_maker.refpack import CompressionError


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="zh-map", description="C&C Generals Zero Hour map tool")
    sub = parser.add_subparsers(dest="command", required=True)

    info = sub.add_parser("info", help="show what a map contains")
    info.add_argument("map_file")

    dump = sub.add_parser("dump", help="list the chunks of a map file")
    dump.add_argument("map_file")
    dump.add_argument("--json", action="store_true", help="print JSON")

    validate = sub.add_parser("validate", help="check maps against the rules of the game")
    validate.add_argument("map_files", nargs="+")
    validate.add_argument("--strict", action="store_true", help="fail on warnings too")

    roundtrip = sub.add_parser("roundtrip", help="read, write and compare byte for byte")
    roundtrip.add_argument("paths", nargs="+", help="map files or folders")

    create = sub.add_parser(
        "create",
        help="generate a new skirmish map",
        description="Generate a skirmish map from options. The options need no AI. "
        "Without an option, a map has 2 players, grass, rolling ground and a hill in the middle. "
        "With --random, chance makes the choices: mountains, rivers, lakes, sea, roads, villages.",
    )
    create.add_argument("name", nargs="?", default="", help='without a name, the options give one, such as "Desert Plateau 4P"')
    basics = create.add_argument_group("the map")
    basics.add_argument("--players", type=int, choices=range(2, 9), metavar="2..8")
    basics.add_argument("--theme", "--terrain", dest="theme", type=str.lower, choices=sorted(generator.THEMES))
    basics.add_argument("--size", help="small, medium, large, a side in cells (a square map), WIDTHxHEIGHT in cells, or a preset name")
    basics.add_argument("--time", dest="time_of_day", type=str.lower, choices=list(generator.TIMES))
    basics.add_argument("--layout", type=str.lower, choices=generator.LAYOUTS, help="where the bases are")
    basics.add_argument("--seed", type=int, help="another seed changes the small details; with --random, the whole map")
    basics.add_argument(
        "--random", action="store_true",
        help="choose all options by chance; give --players, and other options if you want to fix them",
    )
    basics.add_argument("--language", type=str.lower, choices=("en", "pt"), default="en", help="the language of the name of a map that gets no name")
    features = create.add_argument_group("terrain and objects")
    features.add_argument("--ground", type=str.lower, choices=list(generator.GROUNDS))
    features.add_argument("--middle", type=str.lower, choices=generator.MIDDLES, help="the centre of the map")
    features.add_argument("--edge", type=str.lower, choices=generator.EDGES, help="what lies around the land")
    features.add_argument("--mountains", action="store_true", help="mountains that units go around, with passes")
    features.add_argument("--river", action="store_true", help="a river between the bases, with fords")
    features.add_argument("--lakes", action="store_true", help="lakes between the bases")
    features.add_argument("--no-roads", action="store_true", help="no roads between the bases")
    features.add_argument("--chokepoints", action="store_true", help="one narrow way between each two bases")
    features.add_argument("--forests", action="store_true", help="woods between the bases")
    features.add_argument("--rocks", action="store_true", help="rock fields between the bases")
    features.add_argument("--village", action="store_true", help="civilian buildings that infantry can enter")
    features.add_argument("--trees", type=str.lower, choices=list(generator.TREE_AMOUNTS), help="loose trees")
    features.add_argument("--supplies", type=int, choices=(1, 2, 3), help="supply docks for each player")
    features.add_argument("--oil", type=int, choices=(0, 1, 2), help="oil derricks for each player")
    features.add_argument("--no-center-tech", action="store_true", help="no tech building in the middle")
    sources = create.add_argument_group("other ways to say what the map is")
    sources.add_argument("--describe", metavar="TEXT", help="keywords in a text set the options; other options win")
    sources.add_argument("--api-key", default="", help="Anthropic API key: Claude reads --describe")
    sources.add_argument("--spec", metavar="FILE", help="read a full map spec from a JSON file")
    output = create.add_argument_group("output")
    output.add_argument("--output", "-o", default=".", help="folder that gets <name>/<name>.map")
    output.add_argument("--compress", action="store_true", help="write a RefPack compressed file")
    output.add_argument("--print-spec", action="store_true", help="print the map spec as JSON")

    preview = sub.add_parser("preview", help="write a picture of a map")
    preview.add_argument("map_file")
    preview.add_argument("--output", "-o", help="output file, .png (default) or .tga")
    preview.add_argument("--size", type=int, default=512, help="pixels, for .png")

    names = sub.add_parser("names", help="list the names known from real maps")
    names.add_argument("kind", choices=["textures", "objects"])
    names.add_argument("prefix", nargs="?", default="")

    args = parser.parse_args(argv)
    handler = {
        "info": cmd_info,
        "dump": cmd_dump,
        "validate": cmd_validate,
        "roundtrip": cmd_roundtrip,
        "create": cmd_create,
        "preview": cmd_preview,
        "names": cmd_names,
    }[args.command]
    try:
        return handler(args)
    except (MapFormatError, CompressionError) as exc:
        print(f"error: not a valid map file: {exc}", file=sys.stderr)
        return 2
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


def cmd_info(args: argparse.Namespace) -> int:
    map_file = MapFile.from_file(args.map_file)
    print(map_file.summary())
    return 0


def cmd_dump(args: argparse.Namespace) -> int:
    raw = Path(args.map_file).read_bytes()
    tag = refpack.compression_tag(raw)
    data = refpack.decompress(raw) if tag else raw
    reader = ChunkReader(data)
    chunks = []
    while not reader.at_end_of_file():
        info = reader.open_chunk()
        chunks.append({"name": info.name, "version": info.version, "size": info.size, "offset": info.start})
        reader.skip_chunk()
    report = {
        "file": str(args.map_file),
        "file_bytes": len(raw),
        "compression": tag.rstrip(b"\x00").decode("latin-1") if tag else None,
        "data_bytes": len(data),
        "names": [reader.names[ident] for ident in reader.toc_ids],
        "chunks": chunks,
    }
    if args.json:
        print(json.dumps(report, indent=2))
        return 0
    print(f"File: {report['file']} ({report['file_bytes']} bytes)")
    print(f"Compression: {report['compression'] or 'none'} ({report['data_bytes']} bytes of data)")
    print(f"Names in the table of contents: {len(report['names'])}")
    print("Chunks:")
    for chunk in chunks:
        print(f"  {chunk['name']:18s} v{chunk['version']:<2d} {chunk['size']:9d} bytes  @{chunk['offset']}")
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    from cnc_zh_map_maker.validate import validate_map

    failed = False
    for path in args.map_files:
        try:
            issues = validate_map(MapFile.from_file(path))
        except (MapFormatError, CompressionError) as exc:
            print(f"{path}: FAIL (cannot read: {exc})")
            failed = True
            continue
        errors = [issue for issue in issues if issue.is_error]
        warnings = [issue for issue in issues if not issue.is_error]
        bad = bool(errors) or (args.strict and bool(warnings))
        failed = failed or bad
        print(f"{path}: {'FAIL' if bad else 'OK'} ({len(errors)} errors, {len(warnings)} warnings)")
        for issue in issues:
            print(f"  {issue}")
    return 1 if failed else 0


def cmd_roundtrip(args: argparse.Namespace) -> int:
    files: list[Path] = []
    for raw_path in args.paths:
        path = Path(raw_path)
        files.extend(sorted(path.rglob("*.map")) if path.is_dir() else [path])
    different = 0
    for path in files:
        raw = path.read_bytes()
        try:
            data = refpack.decompress(raw) if refpack.is_compressed(raw) else raw
            same = MapFile.from_bytes(data).to_bytes() == data
        except (MapFormatError, CompressionError) as exc:
            print(f"{path}: cannot read: {exc}")
            different += 1
            continue
        if not same:
            print(f"{path}: the written file differs")
            different += 1
    print(f"{len(files) - different} of {len(files)} maps are the same byte for byte after read and write")
    return 1 if different else 0


# Options of "create" that place features. They need the options path.
_FEATURE_FLAGS = (
    "random", "ground", "middle", "edge", "mountains", "river", "lakes", "no_roads", "chokepoints", "forests",
    "rocks", "village", "trees", "supplies", "oil", "no_center_tech",
)


def cmd_create(args: argparse.Namespace) -> int:
    from cnc_zh_map_maker.builder import safe_map_name, save_map
    from cnc_zh_map_maker.generator import (
        MapOptions, MapSpec, build_map, options_from_text, random_name, random_options, spec_from_options,
    )

    size_word, size_value, size_cells = None, None, None
    if args.size:
        text = args.size.lower()
        if text in generator.SIZE_WORDS:
            size_word = "medium" if text == "auto" else text
        elif text.isdigit():
            size_cells = int(text)
            size_value = [size_cells, size_cells]
        elif "x" in text and text.replace("x", "").isdigit():
            width, height = text.split("x")
            size_value = [int(width), int(height)]
        else:
            size_value = args.size          # a preset name

    if args.spec or (args.describe and args.api_key):
        # A full spec from a file or from the model. It has its own features.
        used = ["--" + flag.replace("_", "-") for flag in _FEATURE_FLAGS if getattr(args, flag) is not None and getattr(args, flag) is not False]
        if used:
            source = "--spec" if args.spec else "--api-key"
            print(f"error: {', '.join(used)} cannot change a spec from {source}", file=sys.stderr)
            return 2
        if args.spec:
            data = json.loads(Path(args.spec).read_text(encoding="utf-8"))
        else:
            from cnc_zh_map_maker.ai_generator import MapGenerationError, spec_from_description
            try:
                data = spec_from_description(args.describe, args.api_key).to_dict()
            except MapGenerationError as exc:
                print(f"error: {exc}", file=sys.stderr)
                return 2
        # Options on the command line win over the spec.
        for key in ("players", "theme", "time_of_day", "layout", "seed"):
            value = getattr(args, key)
            if value is not None:
                data[key] = value
        if size_cells is not None:
            # A side in cells follows the number of players, as without a spec.
            try:
                players = int(data.get("players") or 2)
            except (TypeError, ValueError):
                players = 2
            data["size"] = [generator.valid_cells(players, size_cells)] * 2
        elif size_word or size_value:
            data["size"] = size_word or size_value
        elif args.players is not None:
            data.pop("size", None)     # the size follows the number of players
        spec = MapSpec.from_dict(data)
    else:
        # Options, with the keywords of a description as their first values.
        if args.random and args.describe:
            print("error: --random and --describe cannot be used together", file=sys.stderr)
            return 2
        if args.random:
            options = random_options(args.players or 2, seed=args.seed, language=args.language)
        else:
            options = options_from_text(args.describe) if args.describe else MapOptions()
        for key in ("players", "theme", "time_of_day", "layout", "seed", "ground", "middle", "edge", "trees", "supplies", "oil"):
            value = getattr(args, key)
            if value is not None:
                setattr(options, key, value)
        for key in ("chokepoints", "mountains", "river", "lakes", "forests", "rocks", "village"):
            if getattr(args, key):
                setattr(options, key, True)
        if args.no_center_tech:
            options.center_tech = False
        if args.no_roads:
            options.roads = False
        if args.random:
            # The name fits the options as they are now.
            out_dir = Path(args.output)
            taken = [p.name for p in out_dir.iterdir() if p.is_dir()] if out_dir.is_dir() else []
            options.name = random_name(options, random.Random(options.seed), args.language, taken=taken)
        if size_word:
            options.size = size_word
        if size_cells is not None:
            options.cells = size_cells
            size_value = None           # the options keep the side in the range of the players
        spec = spec_from_options(options, args.language)
        if size_value:
            spec.size = MapSpec.from_dict({"players": spec.players, "size": size_value}).size or spec.size

    if args.name:
        spec.name = safe_map_name(args.name)
    generated = build_map(spec)
    if args.print_spec:
        print(json.dumps(spec.to_dict(), indent=2))
    for note in spec.notes:
        print(f"note: {note}")
    for repair in generated.repairs:
        print(f"repair: {repair}")
    for issue in generated.issues:
        print(f"  {issue}")
    path = save_map(generated.map_file, generated.name, args.output, compress=args.compress)
    hm = generated.map_file.height_map
    print(
        f"Wrote {path} ({path.stat().st_size} bytes): {spec.players} players, "
        f"{hm.playable_width}x{hm.playable_height} cells, theme {spec.theme}"
    )
    print(f"Copy the folder {path.parent} to the Maps folder of Zero Hour to play it.")
    return 1 if any(issue.is_error for issue in generated.issues) else 0


def cmd_preview(args: argparse.Namespace) -> int:
    from cnc_zh_map_maker.preview import preview_png_bytes, preview_tga_bytes

    map_file = MapFile.from_file(args.map_file)
    out = Path(args.output) if args.output else Path(args.map_file).with_suffix(".png")
    if out.suffix.lower() == ".tga":
        out.write_bytes(preview_tga_bytes(map_file))
    else:
        out.write_bytes(preview_png_bytes(map_file, max(16, min(args.size, 2048))))
    print(f"Wrote {out}")
    return 0


def cmd_names(args: argparse.Namespace) -> int:
    from cnc_zh_map_maker import catalog

    names = catalog.known_textures(args.prefix) if args.kind == "textures" else catalog.known_objects(args.prefix)
    for name in names:
        print(name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
