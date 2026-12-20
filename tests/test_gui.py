"""The self test of the window: the check that the build of the exe runs."""

from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

pytest.importorskip("tkinter")
pytest.importorskip("anthropic")

# Tk on Linux needs an X display. Windows and macOS always have a screen.
HAS_DISPLAY = not sys.platform.startswith("linux") or bool(os.environ.get("DISPLAY"))


@pytest.mark.skipif(not HAS_DISPLAY, reason="Tk has no display here")
def test_self_test_makes_a_valid_map(tmp_path):
    # A process of its own: Tk does not like a second window in one process,
    # and this is the way the build of the exe starts the check.
    out = tmp_path / "out"
    home = tmp_path / "home"
    home.mkdir()
    # The check must not read the settings of the person who runs the tests.
    env = dict(os.environ, HOME=str(home), USERPROFILE=str(home))
    done = subprocess.run(
        [sys.executable, "-m", "cnc_zh_map_maker.gui", "--self-test", str(out)],
        env=env, timeout=300,
    )
    report = json.loads((out / "self-test.json").read_text(encoding="utf-8"))

    assert report["ok"], report.get("error")
    assert done.returncode == 0
    assert report["players"] == 4
    assert report["errors"] == [] and report["warnings"] == [] and report["repairs"] == []
    assert report["form"] is True
    assert (out / "Desert Pass 4P" / "Desert Pass 4P.map").is_file()
    assert (out / "Desert Pass 4P" / "Desert Pass 4P.tga").is_file()
    assert not (home / ".cnc-zh-map-maker.json").exists()


def test_self_test_reports_a_failure(tmp_path, monkeypatch):
    from cnc_zh_map_maker import gui

    def broken_window():
        raise RuntimeError("no window today")

    monkeypatch.setattr(gui, "MapMakerApp", broken_window)
    report = gui.self_test(tmp_path / "out")

    assert report["ok"] is False
    assert "no window today" in report["error"]
    assert json.loads((tmp_path / "out" / "self-test.json").read_text(encoding="utf-8"))["ok"] is False


def test_main_gives_the_result_of_the_self_test_as_exit_code(tmp_path, monkeypatch):
    from cnc_zh_map_maker import gui

    monkeypatch.setattr(gui, "self_test", lambda folder: {"ok": False})
    monkeypatch.setattr(gui.sys, "argv", ["zh-map-gui", "--self-test", str(tmp_path)])
    with pytest.raises(SystemExit) as stop:
        gui.main()
    assert stop.value.code == 1


def test_the_form_knows_every_choice_of_the_generator():
    from cnc_zh_map_maker import generator, gui

    assert sorted(gui.THEME_ORDER) == sorted(generator.THEMES)
    switches = {key for key, value in generator.MapOptions().to_dict().items() if isinstance(value, bool)}
    assert switches == set(gui.FEATURE_SWITCHES) | {"center_tech"}


def test_the_info_panel_says_what_the_map_holds():
    from cnc_zh_map_maker import generator, gui

    options = generator.MapOptions(players=2, theme="snow", village=True)
    generated = generator.build_map(generator.spec_from_options(options))
    lines = gui._describe(generated, generated.map_file, generated.name)

    assert lines[:3] == ["Snow Hill 2P", "2 players, 160 x 160 cells", "snow, afternoon"]
    assert "✓ valid: the game rule checks pass" in lines
    assert any(line.startswith("✓ computer player: ") for line in lines)
    assert "  • Supply docks: 4" in lines
    assert max(len(line) for line in lines) <= gui.INFO_COLUMNS


def test_a_long_path_is_cut_at_the_start():
    from cnc_zh_map_maker import gui

    assert gui._short_path("C:/Maps") == "C:/Maps"
    short = gui._short_path("C:/Users/someone/Documents/Command & Conquer Generals Zero Hour Data/Maps", 40)
    assert len(short) == 40 and short.startswith("…") and short.endswith("Zero Hour Data/Maps")
