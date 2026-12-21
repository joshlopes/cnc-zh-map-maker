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


def test_create_from_options(tmp_path, capsys):
    arguments = [
        "create", "From Options", "--players", "4", "--theme", "Snow", "--middle", "plateau", "--chokepoints",
        "--village", "--ground", "flat", "--trees", "none", "--supplies", "3", "--oil", "0", "--no-center-tech",
        "--size", "large", "--print-spec", "-o", str(tmp_path),
    ]
    assert main(arguments) == 0
    out = capsys.readouterr().out
    spec = json.loads(out[: out.rindex("}") + 1])
    assert (spec["players"], spec["theme"], spec["supplies_per_player"], spec["oil_per_player"]) == (4, "snow", 3, 0)
    assert spec["center_tech"] is False and spec["roughness"] == 0.1 and spec["trees"] == 0.0
    assert [feature["type"] for feature in spec["features"]] == ["plateau", "ridge", "village"]
    map_file = MapFile.from_file(tmp_path / "From Options" / "From Options.map")
    assert map_file.num_start_positions == 4
    assert sum(obj.name == "SupplyDock" for obj in map_file.objects) == 12
    assert not any(obj.name == "TechOilDerrick" for obj in map_file.objects)
    assert "repair:" not in out


def test_create_without_a_name_takes_the_name_from_the_options(tmp_path, capsys):
    assert main(["create", "--players", "3", "--theme", "desert", "--middle", "plateau", "-o", str(tmp_path)]) == 0
    assert (tmp_path / "Desert Plateau 3P" / "Desert Plateau 3P.map").is_file()
    assert "Desert Plateau 3P.map" in capsys.readouterr().out


def test_feature_options_cannot_change_a_spec_file(tmp_path, capsys):
    (tmp_path / "spec.json").write_text("{}", encoding="utf-8")
    arguments = ["create", "Mix", "--spec", str(tmp_path / "spec.json"), "--middle", "plateau", "--village"]
    assert main(arguments + ["-o", str(tmp_path)]) == 2
    assert "--middle, --village cannot change a spec from --spec" in capsys.readouterr().err
    assert not (tmp_path / "Mix").exists()


def test_an_unknown_choice_stops_the_command(capsys):
    with pytest.raises(SystemExit) as stop:
        main(["create", "Lava", "--theme", "lava"])
    assert stop.value.code == 2
    assert "invalid choice: 'lava'" in capsys.readouterr().err


def test_create_with_the_landscape_options(tmp_path, capsys):
    arguments = [
        "create", "Island", "--players", "4", "--edge", "sea", "--middle", "lake", "--river", "--lakes",
        "--mountains", "--no-roads", "--print-spec", "-o", str(tmp_path),
    ]
    assert main(arguments) == 0
    out = capsys.readouterr().out
    spec = json.loads(out[: out.rindex("}") + 1])
    assert (spec["edge"], spec["roads"]) == ("sea", False)
    kinds = {feature["type"] for feature in spec["features"]}
    assert {"lake", "river"} <= kinds and kinds & {"mountains", "peak"}
    map_file = MapFile.from_file(tmp_path / "Island" / "Island.map")
    assert any(trigger.is_water for trigger in map_file.polygon_triggers)
    assert not any(obj.is_road_or_bridge for obj in map_file.objects)
    assert "repair:" not in out


def test_create_a_map_by_chance(tmp_path, capsys):
    """Only the number of players is given: chance makes the other choices."""
    assert main(["create", "--random", "--players", "4", "--seed", "7", "-o", str(tmp_path / "en")]) == 0
    assert main(["create", "--random", "--players", "4", "--seed", "7", "-o", str(tmp_path / "again")]) == 0
    assert main(["create", "--random", "--players", "4", "--seed", "7", "--language", "pt", "-o", str(tmp_path / "pt")]) == 0
    out = capsys.readouterr().out
    assert "repair:" not in out and "warning" not in out and "error" not in out
    english, again, portuguese = (
        next((tmp_path / folder).iterdir()).name for folder in ("en", "again", "pt")
    )
    assert english == again and english.endswith("4P") and portuguese.endswith("4P") and english != portuguese
    first = (tmp_path / "en" / english / f"{english}.map").read_bytes()
    assert first == (tmp_path / "again" / english / f"{english}.map").read_bytes()
    assert MapFile.from_bytes(first).num_start_positions == 4


def test_an_option_wins_over_chance(tmp_path, capsys):
    arguments = ["create", "--random", "--players", "3", "--seed", "8", "--theme", "snow", "--edge", "sea", "--print-spec"]
    assert main(arguments + ["-o", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    spec = json.loads(out[: out.rindex("}") + 1])
    assert (spec["players"], spec["theme"], spec["edge"], spec["seed"]) == (3, "snow", "sea", 8)


def test_chance_cannot_change_a_spec_file(tmp_path, capsys):
    (tmp_path / "spec.json").write_text("{}", encoding="utf-8")
    assert main(["create", "Mix", "--spec", str(tmp_path / "spec.json"), "--random", "--river", "-o", str(tmp_path)]) == 2
    assert "--random, --river cannot change a spec from --spec" in capsys.readouterr().err


def test_create_with_a_side_in_cells(tmp_path, capsys):
    # One number gives a square map. A side out of the range of the players moves into it.
    assert main(["create", "--random", "--players", "4", "--seed", "3", "--size", "280", "-o", str(tmp_path)]) == 0
    assert "280x280 cells" in capsys.readouterr().out
    assert main(["create", "Tight", "--players", "8", "--size", "120", "-o", str(tmp_path)]) == 0
    assert "200x200 cells" in capsys.readouterr().out
