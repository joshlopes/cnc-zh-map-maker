"""The command line tool, from end to end."""

from __future__ import annotations

import json

import pytest

from cnc_zh_map_maker import MapFile
from cnc_zh_map_maker.cli import main

from tests.helpers import REAL_MAPS


@pytest.fixture(scope="module")
def created(tmp_path_factory):
    out = tmp_path_factory.mktemp("cli")
    assert main(["create", "Cli Map", "--players", "2", "--theme", "desert", "--seed", "5", "-o", str(out)]) == 0
    return out / "Cli Map" / "Cli Map.map"


def test_create_writes_a_map_folder_with_a_preview(created):
    assert created.is_file() and created.with_suffix(".tga").is_file()
    map_file = MapFile.from_file(created)
    assert map_file.num_start_positions == 2
    assert (map_file.height_map.playable_width, map_file.height_map.playable_height) == (160, 160)


def test_create_from_a_description(tmp_path, capsys):
    assert main(["create", "Pass", "--describe", "4p snow chokepoints at night", "-o", str(tmp_path), "--compress"]) == 0
    out = capsys.readouterr().out
    assert "4 players" in out and "theme snow" in out
    path = tmp_path / "Pass" / "Pass.map"
    assert path.read_bytes()[:4] == b"EAR\x00"
    assert MapFile.from_file(path).num_start_positions == 4


def test_options_win_over_the_description(tmp_path, capsys):
    arguments = ["create", "Mixed", "--describe", "4p snow map", "--players", "2", "--theme", "grass"]
    assert main([*arguments, "--size", "120x140", "--print-spec", "-o", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    spec = json.loads(out[out.index("{"):out.rindex("}") + 1])
    assert (spec["players"], spec["theme"], spec["size"]) == (2, "grass", [120, 140])


def test_create_from_a_spec_file(tmp_path):
    spec = {"players": 3, "theme": "rock", "features": [{"type": "plateau", "x": 0.5, "y": 0.5, "radius": 0.12}]}
    (tmp_path / "spec.json").write_text(json.dumps(spec))
    assert main(["create", "From Spec", "--spec", str(tmp_path / "spec.json"), "-o", str(tmp_path)]) == 0
    assert MapFile.from_file(tmp_path / "From Spec" / "From Spec.map").num_start_positions == 3


def test_info_and_dump(created, capsys):
    assert main(["info", str(created)]) == 0
    assert "160" in capsys.readouterr().out
    assert main(["dump", str(created), "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert [chunk["name"] for chunk in report["chunks"]] == [
        "HeightMapData", "BlendTileData", "WorldInfo", "SidesList",
        "ObjectsList", "PolygonTriggers", "GlobalLighting", "WaypointsList",
    ]
    assert report["compression"] is None
    assert main(["dump", str(created)]) == 0
    assert "HeightMapData" in capsys.readouterr().out


def test_validate(created, tmp_path, capsys):
    assert main(["validate", str(created), "--strict"]) == 0
    assert "OK (0 errors, 0 warnings)" in capsys.readouterr().out
    # A real map with warnings passes, and fails in strict mode.
    target = next(path for path in REAL_MAPS if "Target Tournament" in path.name)
    assert main(["validate", str(target)]) == 0
    assert main(["validate", str(target), "--strict"]) == 1
    capsys.readouterr()
    broken = tmp_path / "broken.map"
    broken.write_bytes(created.read_bytes()[:2000])
    assert main(["validate", str(broken)]) == 1
    assert "FAIL" in capsys.readouterr().out


def test_roundtrip(created, capsys):
    assert main(["roundtrip", str(created), str(REAL_MAPS[0].parent)]) == 0
    assert f"{len(REAL_MAPS) + 1} of {len(REAL_MAPS) + 1} maps" in capsys.readouterr().out


def test_preview(created, tmp_path):
    assert main(["preview", str(created), "-o", str(tmp_path / "map.png"), "--size", "64"]) == 0
    assert (tmp_path / "map.png").read_bytes()[:4] == b"\x89PNG"
    assert main(["preview", str(created), "-o", str(tmp_path / "map.tga")]) == 0
    assert len((tmp_path / "map.tga").read_bytes()) == 18 + 128 * 128 * 4


def test_names(capsys):
    assert main(["names", "objects", "Supply"]) == 0
    assert "SupplyDock" in capsys.readouterr().out.split()
    assert main(["names", "textures", "Snow"]) == 0
    names = capsys.readouterr().out.split()
    assert names and all(name.startswith("Snow") for name in names)


def test_a_file_that_is_not_a_map_gives_an_error(tmp_path, capsys):
    path = tmp_path / "notes.map"
    path.write_text("this is not a map")
    assert main(["info", str(path)]) == 2
    assert "not a valid map file" in capsys.readouterr().err
    assert main(["info", str(tmp_path / "missing.map")]) == 2
