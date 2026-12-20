"""Texture and object names that the game knows.

The game files are not free, so the names come from real maps: 406 community
maps were read, and a name is listed when at least 3 of them use it (see
tools/build_catalog.py). A map that uses a name outside this list can still
work, for example with a mod. The lists exist so that a generated map never
uses an invented name.
"""

from __future__ import annotations

from cnc_zh_map_maker.catalog_data import MIN_MAPS, OBJECTS, SOURCE_MAPS, TEXTURES

__all__ = [
    "MIN_MAPS",
    "SOURCE_MAPS",
    "UnknownTextureError",
    "is_known_object",
    "is_known_texture",
    "known_objects",
    "known_textures",
    "texture_shape",
]


class UnknownTextureError(ValueError):
    """The texture name is not in the catalog."""


def is_known_texture(name: str) -> bool:
    return name in TEXTURES


def is_known_object(name: str) -> bool:
    return name in OBJECTS


def texture_shape(name: str) -> tuple[int, int]:
    """(number of tiles, tiles per side) of a terrain texture.

    The game cuts each texture file in tiles of 64 pixels. A map must state
    the same shape, or a smaller one: with a larger shape the game loads no
    tiles for the texture.
    """
    try:
        num_tiles, width, _maps = TEXTURES[name]
    except KeyError:
        close = ", ".join(known_textures(name[:4])[:8])
        hint = f" Similar names: {close}." if close else ""
        raise UnknownTextureError(f"unknown terrain texture {name!r}.{hint}") from None
    return num_tiles, width


def known_textures(prefix: str = "") -> list[str]:
    """Texture names, most used first."""
    names = [name for name in TEXTURES if name.startswith(prefix)]
    return sorted(names, key=lambda name: (-TEXTURES[name][2], name))


def known_objects(prefix: str = "") -> list[str]:
    """Object names, most used first."""
    names = [name for name in OBJECTS if name.startswith(prefix)]
    return sorted(names, key=lambda name: (-OBJECTS[name], name))
