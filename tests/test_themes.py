"""The palettes: every name is one that real maps use."""

import pytest

from cnc_zh_map_maker import catalog, themes
from cnc_zh_map_maker.builder import is_scenery
from cnc_zh_map_maker.data_model import NUM_SOURCE_TILES
from cnc_zh_map_maker.generator import THEMES

PALETTES = sorted(themes.PALETTES)


def test_every_theme_has_a_palette():
    assert set(themes.PALETTES) == set(THEMES)
    assert themes.palette("grass") is themes.PALETTES["grass"]
    # An unknown theme gets the palette of grass, not an error.
    assert themes.palette("lava") is themes.PALETTES["grass"]


@pytest.mark.parametrize("theme", PALETTES)
def test_every_texture_is_in_the_catalog(theme):
    palette = themes.PALETTES[theme]
    names = {name for ground in palette.grounds for name in ground}
    names |= {palette.dirt, palette.stone, palette.shore, palette.bed, palette.peak, *palette.cliffs}
    unknown = sorted(name for name in names if not catalog.is_known_texture(name))
    assert unknown == []


@pytest.mark.parametrize("theme", PALETTES)
def test_every_object_is_in_the_catalog(theme):
    palette = themes.PALETTES[theme]
    names = {name for group in palette.trees for name in group}
    names |= {*palette.woods, *palette.bushes, *palette.rocks, *palette.props, *palette.sounds}
    names |= {*palette.roads, *palette.tracks, palette.bridge, *themes.LAKE_SOUNDS, *themes.SEA_SOUNDS}
    names |= {name for name, _room in palette.houses}
    unknown = sorted(name for name in names if not catalog.is_known_object(name))
    assert unknown == []


@pytest.mark.parametrize("theme", PALETTES)
def test_the_textures_of_a_map_fit_in_the_atlas(theme):
    """One map uses one set of ground textures and all the other textures of the palette."""
    palette = themes.PALETTES[theme]
    for ground in palette.grounds:
        for cliff in palette.cliffs:
            names = {*ground, cliff, palette.dirt, palette.stone, palette.shore, palette.bed, palette.peak}
            tiles = sum(catalog.texture_shape(name)[0] for name in names)
            assert tiles <= NUM_SOURCE_TILES, f"{sorted(names)} need {tiles} tiles"


@pytest.mark.parametrize("theme", PALETTES)
def test_plants_and_rocks_are_scenery(theme):
    """The builder leaves scenery out of the water, off the cliffs and out of the bases."""
    palette = themes.PALETTES[theme]
    plants = {name for group in palette.trees for name in group} | {*palette.woods, *palette.bushes}
    assert all(is_scenery(name) for name in plants | set(palette.rocks))
    assert all(name.startswith(("Rock", "Boulder")) for name in palette.rocks)
    assert not any(name.startswith(("Rock", "Boulder")) for name in plants)
    # A house, a prop and a sound are placed with care: they are not scenery.
    others = {name for name, _room in palette.houses} | {*palette.props, *palette.sounds}
    assert not any(is_scenery(name) for name in others)


@pytest.mark.parametrize("theme", PALETTES)
def test_a_palette_has_a_choice(theme):
    palette = themes.PALETTES[theme]
    assert len(palette.grounds) >= 2 and len(palette.cliffs) >= 2 and len(palette.trees) >= 2
    assert len(palette.houses) >= 3 and len(palette.props) >= 4 and len(palette.sounds) >= 3
    assert palette.roads and palette.tracks
    assert all(2.0 <= room <= 10.0 for _name, room in palette.houses)
