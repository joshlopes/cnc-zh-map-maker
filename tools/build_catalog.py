#!/usr/bin/env python3
"""Build src/cnc_zh_map_maker/catalog_data.py from a folder of real maps.

The catalog lists the terrain textures and the object names that real maps
use. The game assets are not free, so real maps are the best public source
for names that the game knows.

Usage:
    python tools/fetch_corpus.py                 # get the maps (about 60 MB)
    python tools/build_catalog.py <corpus dir>

A name goes in the catalog only if at least MIN_MAPS maps use it. This keeps
out names that come from a mod or from a map.ini file.
"""

from __future__ import annotations

import sys
from collections import Counter, defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "src"))

from cnc_zh_map_maker.map_file import MapFile  # noqa: E402

MIN_MAPS = 3
OUTPUT = REPO / "src" / "cnc_zh_map_maker" / "catalog_data.py"


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    paths = sorted(Path(sys.argv[1]).rglob("*.map"))
    if not paths:
        print(f"no .map files under {sys.argv[1]}")
        return 1

    shapes: dict[str, Counter] = defaultdict(Counter)
    texture_maps: Counter = Counter()
    object_maps: Counter = Counter()
    for path in paths:
        map_file = MapFile.from_file(path)
        seen_textures = set()
        for tex in map_file.blend_tiles.texture_classes:
            shapes[tex.name][(tex.num_tiles, tex.width)] += 1
            seen_textures.add(tex.name)
        texture_maps.update(seen_textures)
        object_maps.update({obj.name for obj in map_file.objects if not obj.is_waypoint})

    lines = [
        '"""Names that real Zero Hour maps use. Generated file, do not edit.',
        "",
        "Build it again with tools/build_catalog.py.",
        '"""',
        "",
        f"SOURCE_MAPS = {len(paths)}",
        f"MIN_MAPS = {MIN_MAPS}",
        "",
        "# Terrain texture name -> (number of tiles, tiles per side, maps that use it).",
        "# The shape comes from the size of the texture file. A map that states a",
        "# larger shape than the real file gets no tiles for that texture.",
        "TEXTURES = {",
    ]
    for name in sorted(shapes):
        if texture_maps[name] < MIN_MAPS:
            continue
        if len(shapes[name]) != 1:
            print(f"skip texture {name}: more than one shape {dict(shapes[name])}")
            continue
        (num_tiles, width), = shapes[name]
        lines.append(f"    {name!r}: ({num_tiles}, {width}, {texture_maps[name]}),")
    lines += [
        "}",
        "",
        "# Object template name -> maps that use it.",
        "OBJECTS = {",
    ]
    for name in sorted(object_maps):
        if object_maps[name] >= MIN_MAPS:
            lines.append(f"    {name!r}: {object_maps[name]},")
    lines += ["}", ""]
    OUTPUT.write_text("\n".join(lines), encoding="utf-8")
    print(f"wrote {OUTPUT} from {len(paths)} maps")
    return 0


if __name__ == "__main__":
    sys.exit(main())
