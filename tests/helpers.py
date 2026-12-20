"""Shared test data and helpers.

Real maps are the ground truth of this project. Three small ones are in
tests/fixtures/real_maps. The full set of 406 maps is used when the folder
maps/corpus exists (see tools/fetch_corpus.py) or ZH_MAP_CORPUS points to it.
"""

from __future__ import annotations

import os
from pathlib import Path

from cnc_zh_map_maker import refpack
from cnc_zh_map_maker.builder import MapBuilder, MapSize, TerrainPreset
from cnc_zh_map_maker.map_file import MapFile

ROOT = Path(__file__).resolve().parent.parent
REAL_MAPS = sorted((ROOT / "tests" / "fixtures" / "real_maps").glob("*.map"))


def corpus_dir() -> Path | None:
    for candidate in (os.environ.get("ZH_MAP_CORPUS"), ROOT / "maps" / "corpus"):
        if candidate and Path(candidate).is_dir():
            return Path(candidate)
    return None


def plain_bytes(path: Path) -> bytes:
    """The bytes of a map file, without the compression."""
    raw = path.read_bytes()
    return refpack.decompress(raw) if refpack.is_compressed(raw) else raw


def make_builder(name: str = "Test Map") -> MapBuilder:
    """A small two player map with a bit of everything."""
    builder = MapBuilder(name, size=MapSize.TINY_2P)
    builder.set_terrain(TerrainPreset.DESERT)
    builder.add_player_start(1, (22, 22))
    builder.add_player_start(2, (78, 78))
    builder.add_supply_dock(1, (22, 50))
    builder.add_supply_dock(2, (78, 50))
    builder.add_hill(center=(50, 50), radius=14, height=10.0)
    builder.add_noise(amplitude=2.0, seed=3)
    builder.paint_patches(seed=3)
    builder.paint_cliffs()
    builder.add_trees((30, 30, 70, 70), count=12, seed=3)
    return builder
