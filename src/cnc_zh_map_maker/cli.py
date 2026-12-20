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
import sys
from pathlib import Path

from cnc_zh_map_maker import refpack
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

    create = sub.add_parser("create", help="generate a new skirmish map")
    create.add_argument("name")
    create.add_argument("--describe", metavar="TEXT", help="describe the map in words")
    create.add_argument("--spec", metavar="FILE", help="read a map spec from a JSON file")
    create.add_argument("--api-key", default="", help="Anthropic API key: Claude reads --describe")
    create.add_argument("--players", type=int, help="2 to 8")
    create.add_argument("--theme", "--terrain", dest="theme", help="desert, grass, snow, dirt, urban, sand, rock, mud")
    create.add_argument("--size", help="small, medium, large, WIDTHxHEIGHT in cells, or a preset name")
    create.add_argument("--time", dest="time_of_day", help="morning, afternoon, evening, night")
    create.add_argument("--layout", help="auto, corners, sides, circle")
    create.add_argument("--seed", type=int)
    create.add_argument("--output", "-o", default=".", help="folder that gets <name>/<name>.map")
    create.add_argument("--compress", action="store_true", help="write a RefPack compressed file")
    create.add_argument("--print-spec", action="store_true", help="print the map spec as JSON")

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


def cmd_create(args: argparse.Namespace) -> int:
    from cnc_zh_map_maker.builder import safe_map_name, save_map
    from cnc_zh_map_maker.generator import MapSpec, build_map, spec_from_text

    if args.spec:
        data = json.loads(Path(args.spec).read_text(encoding="utf-8"))
    elif args.describe and args.api_key:
        from cnc_zh_map_maker.ai_generator import MapGenerationError, spec_from_description
        try:
            data = spec_from_description(args.describe, args.api_key).to_dict()
        except MapGenerationError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
    elif args.describe:
        data = spec_from_text(args.describe).to_dict()
    else:
        data = {}

    # Options on the command line win over the description and the spec file.
    data["name"] = args.name
    for key in ("players", "theme", "time_of_day", "layout", "seed"):
        value = getattr(args, key)
        if value is not None:
            data[key] = value
    if args.size:
        if "x" in args.size.lower() and args.size.lower().replace("x", "").isdigit():
            width, height = args.size.lower().split("x")
            data["size"] = [int(width), int(height)]
        else:
            data["size"] = args.size
    elif args.players is not None:
        data.pop("size", None)     # the size follows the number of players

    spec = MapSpec.from_dict(data)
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
