"""The step "Install to Game": the game lists a map only in a folder of its name."""

from __future__ import annotations

from cnc_zh_map_maker import MapFile
from cnc_zh_map_maker.builder import save_map
from cnc_zh_map_maker.generator import MapSpec, build_map
from cnc_zh_map_maker.installer import get_installed_maps, install_map


def test_install_copies_the_map_folder_into_the_maps_folder(tmp_path):
    generated = build_map(MapSpec(name="Install Me"))
    path = save_map(generated.map_file, generated.name, tmp_path / "work")
    maps = tmp_path / "Maps"
    maps.mkdir()

    dest = install_map(path, maps)

    assert dest == maps / "Install Me"
    assert (dest / "Install Me.map").read_bytes() == path.read_bytes()
    assert (dest / "Install Me.tga").is_file()
    assert get_installed_maps(maps) == ["Install Me"]
    assert MapFile.from_file(dest / "Install Me.map").num_start_positions == 2


def test_install_replaces_an_older_copy(tmp_path):
    maps = tmp_path / "Maps"
    maps.mkdir()
    first = save_map(build_map(MapSpec(name="Twice", players=2)).map_file, "Twice", tmp_path / "a")
    second = save_map(build_map(MapSpec(name="Twice", players=4)).map_file, "Twice", tmp_path / "b")
    install_map(first, maps)
    dest = install_map(second, maps)
    assert MapFile.from_file(dest / "Twice.map").num_start_positions == 4
    assert get_installed_maps(maps) == ["Twice"]
