"""The window: its self test, its texts in two languages, and the window itself.

A test that needs the real window starts a process of its own: Tk does not
like a second window in one process. tests/gui_probe.py drives the window
in that process and writes down what it shows.
"""

from __future__ import annotations

import dataclasses
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("tkinter")

from cnc_zh_map_maker import generator, gui, i18n  # noqa: E402
from cnc_zh_map_maker.data_model import ObjectFlags  # noqa: E402
from cnc_zh_map_maker.validate import ERROR, WARNING, Issue  # noqa: E402

from tests.gui_probe import OPPONENTS, QUICK_SEED  # noqa: E402

# Tk on Linux needs an X display. Windows and macOS always have a screen.
HAS_DISPLAY = not sys.platform.startswith("linux") or bool(os.environ.get("DISPLAY"))
ROOT = Path(__file__).resolve().parent.parent
PROBE = Path(__file__).with_name("gui_probe.py")


@pytest.fixture(autouse=True)
def english():
    """The language is one value for the whole program: each test starts in English."""
    i18n.set_language("en")
    yield
    i18n.set_language("en")


def text(language: str, key: str, **values) -> str:
    """The text of a key in one language."""
    i18n.set_language(language)
    try:
        return i18n.t(key, **values)
    finally:
        i18n.set_language("en")


# ── The self test ──────────────────────────────────────────────────────────

@pytest.mark.skipif(not HAS_DISPLAY, reason="Tk has no display here")
def test_self_test_makes_a_valid_map(tmp_path):
    pytest.importorskip("anthropic")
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
    name = Path(report["map"]).stem
    assert name and (out / name / f"{name}.map").is_file()
    assert (out / name / f"{name}.tga").is_file()

    # The languages, and the Quick tab with a fixed seed.
    assert report["language"] in i18n.LANGUAGES and report["languages"] == list(i18n.LANGUAGES)
    assert report["quick_tab"] is True
    assert report["language_switch"] is True
    assert report["icon"] == "icon.png"
    quick = report["quick"]
    assert quick["seed"] == gui.SELF_TEST_QUICK_SEED and quick["options"]["seed"] == gui.SELF_TEST_QUICK_SEED
    assert quick["players"] == gui.SELF_TEST_OPPONENTS + 1 == quick["options"]["players"]
    assert quick["form"] is True and quick["preview"] is True
    assert quick["errors"] == []
    name = quick["map"][:-len(".map")]
    assert (out / "quick" / name / f"{name}.map").is_file()

    # The check does not save settings.
    assert not (home / ".cnc-zh-map-maker.json").exists()


def test_self_test_reports_a_failure(tmp_path, monkeypatch):
    pytest.importorskip("anthropic")

    def broken_window():
        raise RuntimeError("no window today")

    monkeypatch.setattr(gui, "MapMakerApp", broken_window)
    report = gui.self_test(tmp_path / "out")

    assert report["ok"] is False
    assert "no window today" in report["error"]
    assert json.loads((tmp_path / "out" / "self-test.json").read_text(encoding="utf-8"))["ok"] is False


def test_main_gives_the_result_of_the_self_test_as_exit_code(tmp_path, monkeypatch):
    monkeypatch.setattr(gui, "self_test", lambda folder: {"ok": False})
    monkeypatch.setattr(gui.sys, "argv", ["zh-map-gui", "--self-test", str(tmp_path)])
    with pytest.raises(SystemExit) as stop:
        gui.main()
    assert stop.value.code == 1


# ── The form and the settings ──────────────────────────────────────────────

def test_the_form_knows_every_choice_of_the_generator():
    assert sorted(gui.THEME_ORDER) == sorted(generator.THEMES)
    switches = {key for key, value in generator.MapOptions().to_dict().items() if isinstance(value, bool)}
    assert switches == set(gui.LANDSCAPE_SWITCHES) | set(gui.FEATURE_SWITCHES)
    assert not set(gui.LANDSCAPE_SWITCHES) & set(gui.FEATURE_SWITCHES)
    assert gui.MAX_SEED == generator.MapOptions.from_dict({"seed": 10**12}).seed


def test_the_quick_tab_is_the_first_tab():
    assert gui.TABS == ("quick", "options", "describe")
    for tab in gui.TABS:
        assert i18n.has_text(f"tab.{tab}")


def test_the_start_language_is_the_saved_one_or_the_language_of_the_system(monkeypatch):
    monkeypatch.setattr(i18n, "default_language", lambda: "pt")
    assert gui.start_language({"language": "en"}) == "en"
    assert gui.start_language({"language": "pt"}) == "pt"
    assert gui.start_language({}) == "pt"
    assert gui.start_language({"language": "xx"}) == "pt"
    assert gui.start_language({"language": None}) == "pt"
    monkeypatch.setattr(i18n, "default_language", lambda: "en")
    assert gui.start_language({}) == "en"


def test_the_opponents_of_the_quick_tab_come_from_the_config():
    assert gui.start_opponents({}) == 1
    assert gui.start_opponents({"opponents": 7}) == 7 == gui.MAX_OPPONENTS
    for bad in (0, 8, -1, "3", 2.0, True, None):
        assert gui.start_opponents({"opponents": bad}) == 1


def test_a_broken_config_file_gives_no_settings(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    monkeypatch.setattr(gui, "CONFIG_FILE", path)
    assert gui.load_config() == {}
    path.write_text("[1, 2]", encoding="utf-8")
    assert gui.load_config() == {}
    path.write_text("{not json", encoding="utf-8")
    assert gui.load_config() == {}
    gui.save_config({"language": "pt", "opponents": 3})
    assert gui.load_config() == {"language": "pt", "opponents": 3}


def test_a_value_has_a_label_in_each_language():
    assert gui.value_label("theme", "snow") == "Snow"
    assert gui.value_label("switch", "center_tech") == "Tech building"
    assert gui.value_label("players", 4) == "4"                 # no text: the value shows
    assert gui.value_label("theme", "moon") == "Moon"
    i18n.set_language("pt")
    assert gui.value_label("theme", "snow") == "Neve"
    assert gui.value_label("edge", "sea") == "Mar"
    assert gui.value_label("switch", "roads") == "Estradas"
    assert gui.value_label("theme", "moon") == "Moon"


# ── The info panel ─────────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def snow_map() -> generator.GeneratedMap:
    options = generator.MapOptions(players=2, theme="snow", village=True)
    return generator.build_map(generator.spec_from_options(options))


def test_the_info_panel_says_what_the_map_holds(snow_map):
    lines = gui._describe(snow_map, snow_map.map_file, snow_map.name)

    assert lines[:3] == ["Snow Hill 2P", "2 players, 160 x 160 cells", "snow, afternoon"]
    assert "✓ valid: the game rule checks pass" in lines
    assert any(line.startswith("✓ computer player: ") for line in lines)
    assert "  • Supply docks: 4" in lines
    assert max(len(line) for line in lines) <= gui.INFO_COLUMNS


def test_the_info_panel_speaks_portuguese(snow_map):
    i18n.set_language("pt")
    lines = gui._describe(snow_map, snow_map.map_file, snow_map.name)

    assert lines[:3] == ["Snow Hill 2P", "2 jogadores, 160 x 160 células", "neve, tarde"]
    assert "✓ válido: cumpre as regras do jogo" in lines
    assert any(line.startswith("✓ computador: ") for line in lines)
    assert "  • Docas de abastecimento: 4" in lines
    assert max(len(line) for line in lines) <= gui.INFO_COLUMNS


def test_the_info_panel_has_the_same_lines_in_each_language(snow_map):
    english = gui._describe(snow_map, snow_map.map_file, snow_map.name)
    i18n.set_language("pt")
    portuguese = gui._describe(snow_map, snow_map.map_file, snow_map.name)

    assert len(english) == len(portuguese)
    # A line gets its colour from a check mark or a cross at its start.
    marks = [[line[:1] if line[:1] in ("✓", "✗") else "" for line in lines] for lines in (english, portuguese)]
    assert marks[0] == marks[1] and "✓" in marks[0]
    # Only the name of the map is the same in the two languages.
    assert [old for old, new in zip(english, portuguese) if old and old == new] == [snow_map.name]


def test_the_info_panel_translates_a_finding_by_its_code(snow_map):
    found = dataclasses.replace(snow_map, issues=[
        Issue(WARNING, "start-water", "start position 1 has water within 4 cells"),
        Issue(WARNING, "start-water", "start position 2 has water within 4 cells"),
        Issue(WARNING, "new-rule", "a rule that has no translation"),
    ], repairs=["made the ramp wider"])

    english = gui._describe(found, found.map_file, found.name)
    assert "✓ valid, with 3 warnings" in english
    assert "  • start position 1 has water within 4 cells" in english
    assert "  • start position 2 has water within 4 cells" in english
    assert "  • a rule that has no translation" in english
    assert "  • and 1 more" in english                      # three findings show, the repair does not fit

    i18n.set_language("pt")
    portuguese = gui._describe(found, found.map_file, found.name)
    assert "✓ válido, com 3 avisos" in portuguese
    # The two findings have one text in Portuguese: it shows one time.
    assert portuguese.count("  • " + i18n.t("issue.start-water")) == 1
    assert "  • a rule that has no translation" in portuguese
    assert "  • reparação: made the ramp wider" in portuguese

    failed = dataclasses.replace(snow_map, issues=[Issue(ERROR, "reach-start", "no way between start 1 and start 2")])
    assert gui._describe(failed, failed.map_file, failed.name)[4] == "✗ 1 erros: o jogo pode rejeitá-lo"


def test_the_info_panel_counts_each_thing_once():
    road, end = int(ObjectFlags.ROAD_POINT1), int(ObjectFlags.ROAD_POINT2)
    bridge, bridge_end = int(ObjectFlags.BRIDGE_POINT1), int(ObjectFlags.BRIDGE_POINT2)
    assert gui._categorize_object("DirtRoad", road) == "category.roads"
    assert gui._categorize_object("DirtRoad", end) == ""              # the second point of the same piece
    assert gui._categorize_object("BridgeStandard", bridge) == "category.roads"
    assert gui._categorize_object("BridgeStandard", bridge_end) == ""
    assert gui._categorize_object("Amb_DesertWind") == ""             # a sound
    assert gui._categorize_object("AmbientLoopCrickets") == ""
    assert gui._categorize_object("TreePine2") == "category.nature"
    assert gui._categorize_object("Bush07") == "category.nature"
    assert gui._categorize_object("RockClusterSmall01") == "category.nature"
    assert gui._categorize_object("SupplyDock") == "category.docks"
    assert gui._categorize_object("SupplyPileSmall") == "category.piles"
    assert gui._categorize_object("TechOilDerrick") == "category.tech"
    assert gui._categorize_object("Shack") == "category.buildings"
    for category in gui.CATEGORIES:
        assert i18n.has_text(category)


def test_an_error_shows_in_the_language_of_the_window():
    from cnc_zh_map_maker.ai_generator import MapGenerationError

    error = MapGenerationError("api-model-unknown", model="claude-x")
    assert gui._error_text(error) == str(error) == "The model claude-x does not exist."
    assert gui._error_text(ValueError("boom")) == "The map could not be made (boom)."
    i18n.set_language("pt")
    assert gui._error_text(error) == "O modelo claude-x não existe."
    assert gui._error_text(MapGenerationError("api-key")) == "A chave da API não é válida."
    # An error with no code, or with a code that has no text, shows in a Portuguese sentence.
    assert gui._error_text(ValueError("boom")) == "Não foi possível criar o mapa (boom)."
    assert gui._error_text(KeyError()) == "Não foi possível criar o mapa (KeyError)."
    assert gui._error_text(MapGenerationError("something new")) == "Não foi possível criar o mapa (something new)."


def test_a_long_path_is_cut_at_the_start():
    assert gui._short_path("C:/Maps") == "C:/Maps"
    short = gui._short_path("C:/Users/someone/Documents/Command & Conquer Generals Zero Hour Data/Maps", 40)
    assert len(short) == 40 and short.startswith("…") and short.endswith("Zero Hour Data/Maps")


# ── The screenshot tool ────────────────────────────────────────────────────

def test_the_screenshot_tool_has_a_picture_for_each_state():
    spec = importlib.util.spec_from_file_location("gui_screenshots", ROOT / "tools" / "gui_screenshots.py")
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)

    # Follow the steps without a window: the language and the tab of each picture.
    language, tab, pictures = "en", gui.TABS[0], {}
    for action, value in tool.STEPS:
        if action == "shoot":
            assert value not in pictures, value
            pictures[value] = (language, tab)
        elif action == "language":
            assert value in i18n.LANGUAGES
            language = value
        elif action == "tab":
            assert value in gui.TABS
            tab = value
        elif action == "quick":
            assert 1 <= value["opponents"] <= gui.MAX_OPPONENTS and isinstance(value["seed"], int)
            tab = "quick"
        elif action == "options":
            options = generator.MapOptions(**value)
            assert generator.MapOptions.from_dict(options.to_dict()) == options, value
            tab = "options"
        elif action == "click_players":
            assert 2 <= value <= 8
            tab = "options"
        elif action == "describe":
            tab = "describe"
        else:
            assert action in ("generate", "api_key", "window"), action

    names = tool.picture_names()
    assert names == list(pictures)
    assert [name[:3] for name in names] == [f"{number:02d}_" for number in range(1, len(names) + 1)]
    # A picture in Portuguese says so in its name.
    for name, (shown_language, _) in pictures.items():
        assert (shown_language == "pt") == name.endswith("_pt"), name
    # The Quick tab before and after a map, and the Options tab that it filled, in the two languages.
    states = {name[3:]: state for name, state in pictures.items()}
    assert states["quick_start"] == ("en", "quick") and states["quick_start_pt"] == ("pt", "quick")
    assert states["quick_generated"] == ("en", "quick") and states["quick_generated_pt"] == ("pt", "quick")
    assert states["quick_options"] == ("en", "options") and states["quick_options_pt"] == ("pt", "options")
    assert states["describe_pt"] == ("pt", "describe")
    assert (tool.WIDTH, tool.HEIGHT) == gui.WINDOW_SIZE


# ── The real window ────────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def window(tmp_path_factory) -> dict:
    """What the real window shows: the reports of the two runs of tests/gui_probe.py."""
    if not HAS_DISPLAY:
        pytest.skip("Tk has no display here")
    home = tmp_path_factory.mktemp("home")
    # The window must not read or change the settings of the person who runs the tests.
    env = dict(os.environ, HOME=str(home), USERPROFILE=str(home))
    reports = {}
    for step in ("first", "second"):
        path = home / f"{step}.json"
        done = subprocess.run(
            [sys.executable, str(PROBE), step, str(home), str(path)],
            env=env, timeout=600, capture_output=True, encoding="utf-8", errors="replace",
        )
        assert done.returncode == 0, done.stderr[-4000:]
        reports[step] = json.loads(path.read_text(encoding="utf-8"))
    return reports


def test_the_window_gets_the_icon_of_the_program(window):
    icon = window["second"]["icon"]

    assert icon["file"] == str(ROOT / "assets" / "icon.png")
    assert icon["size"] == [256, 256]


def test_the_window_starts_on_the_quick_tab(window):
    first = window["first"]
    start = first["start"]

    assert first["tabs"] == list(gui.TABS) and first["tabs"][0] == "quick"
    assert start["tab"] == "quick" and start["language"] == "en" == start["switch"]
    assert start["opponents"] == 1
    assert start["quick_hint"] == text("en", "quick.players", players=2)
    # Two Generate buttons: the large one of the Quick tab and the one of the footer.
    assert start["generate"] == [text("en", "button.generate")] * 2
    assert start["buttons"] == ["normal", "normal", "disabled", "disabled"]
    for key in ("tab.quick", "tab.options", "tab.describe", "quick.title", "quick.intro", "quick.opponents",
                "quick.after", "row.edge", "row.landscape", "value.middle.lake", "value.switch.river"):
        assert text("en", key) in start["texts"], key
    assert start["placeholder"] == text("en", "preview.empty")
    assert start["status"] == text("en", "status.ready")
    assert start["description"] == text("en", "describe.default")
    assert start["map"] == ""


def test_the_generate_buttons_say_that_a_map_is_in_the_making(window):
    busy = window["first"]["busy"]

    assert busy["generate"] == [text("en", "button.generating")] * 2
    assert busy["buttons"][:2] == ["disabled", "disabled"]
    assert busy["status"] == text("en", "status.creating")
    assert busy["quick_hint"] == text("en", "quick.players", players=OPPONENTS + 1)


def test_a_quick_generate_makes_a_map_and_fills_the_options_tab(window):
    first = window["first"]
    quick = first["quick"]

    assert first["asked"][0] == {"players": OPPONENTS + 1, "seed": QUICK_SEED, "language": "en", "taken": [], "size": "random", "cells": 0}
    # The form of the Options tab shows what the program chose: the seed and the name too.
    assert quick["form"] == quick["chosen"]
    assert quick["form"]["players"] == OPPONENTS + 1 == quick["players"]
    assert quick["form"]["seed"] == QUICK_SEED
    assert quick["form"]["name"] == quick["map"] != "" and quick["name_hint"] == ""
    assert quick["tab"] == "quick"
    assert quick["status"] == text("en", "status.created", name=quick["map"])
    assert quick["quick_result"].startswith(text("en", "quick.result", summary=quick["map"]))
    assert quick["generate"] == [text("en", "button.generate")] * 2
    assert quick["buttons"] == ["normal"] * 4                   # Install and Save As work now
    assert quick["placeholder"] is None                         # the preview shows the map
    assert quick["info"].splitlines()[0] == quick["map"]
    assert text("en", "info.valid") in quick["info"]
    # The choices are saved: the next start shows them.
    assert quick["config"]["options"] == quick["form"]
    assert quick["config"]["opponents"] == OPPONENTS


def test_the_form_can_show_each_choice_of_the_quick_tab(window):
    # A choice that the form cannot show would change on the way to the Options tab: the map would not be
    # the map that the generator chose. Each entry is [players, seed].
    assert window["first"]["lost"] == []


def test_a_language_switch_changes_the_texts_and_keeps_the_map(window):
    first = window["first"]
    english, portuguese = first["english"], first["portuguese"]

    assert english["language"] == "en" and portuguese["language"] == "pt" == portuguese["switch"]
    assert first["kept"] == {"map": True, "preview": True, "form": True, "description": True, "tab": True}
    assert portuguese["map"] == english["map"] != ""
    assert portuguese["opponents"] == english["opponents"]
    assert portuguese["buttons"] == english["buttons"] == ["normal"] * 4

    # The status is the same status, in the other language.
    assert english["status"] == text("en", "status.options_changed")
    assert portuguese["status"] == text("pt", "status.options_changed")
    assert portuguese["title"] == text("pt", "app.title") != english["title"]
    assert portuguese["generate"] == ["Gerar mapa", "Gerar mapa"]
    assert portuguese["folder"] == text("pt", "footer.not_found")
    assert portuguese["api_status"] == text("pt", "describe.api_off")
    assert portuguese["quick_hint"] == text("pt", "quick.players", players=OPPONENTS + 1)
    for key in ("tab.quick", "tab.options", "tab.describe", "quick.opponents", "row.players", "row.edge",
                "button.install", "button.save_as", "preview.title", "value.theme.snow", "value.switch.roads",
                "hint.seed", "options.note", "describe.note"):
        assert text("en", key) in english["texts"], key
        assert text("pt", key) in portuguese["texts"], key

    # Each text with letters changed, but the texts that the two languages share.
    assert len(english["texts"]) == len(portuguese["texts"])
    same = {
        old for old, new in zip(english["texts"], portuguese["texts"])
        if old == new and any(character.isalpha() for character in old)
    }
    shared = {value for key, value in i18n.TEXTS["en"].items() if i18n.TEXTS["pt"][key] == value}
    assert sorted(same - shared - {code.upper() for code in i18n.LANGUAGES}) == []

    # The info panel and the Quick tab tell of the same map in Portuguese.
    assert portuguese["info"].splitlines()[0] == english["info"].splitlines()[0] == english["map"]
    assert text("pt", "info.valid") in portuguese["info"] and text("en", "info.valid") in english["info"]
    assert "jogadores" in portuguese["info"] and "players" not in portuguese["info"]
    assert portuguese["quick_result"].startswith(text("pt", "quick.result", summary=portuguese["map"]))


def test_the_language_is_saved_and_loaded(window):
    first, second = window["first"], window["second"]

    assert first["quick"]["config"]["language"] == "en"
    assert first["portuguese"]["config"]["language"] == "pt"        # the switch saves at once
    start = second["start"]
    assert start["language"] == "pt" == start["switch"]
    assert start["title"] == text("pt", "app.title")
    assert start["generate"] == [text("pt", "button.generate")] * 2
    assert start["status"] == text("pt", "status.ready")
    assert start["placeholder"] == text("pt", "preview.empty")
    assert start["info"].splitlines()[0] == text("pt", "info.empty.title")
    assert start["description"] == text("pt", "describe.default")
    assert text("pt", "tab.quick") in start["texts"] and text("en", "tab.quick") not in start["texts"]


def test_the_next_start_shows_the_last_choices(window):
    first, second = window["first"], window["second"]

    assert second["tabs"] == list(gui.TABS)
    # The last map came from the Options tab. The window starts on the Quick tab each time.
    assert first["last"]["tab"] == "options" and second["start"]["tab"] == "quick"
    assert second["start"]["opponents"] == OPPONENTS
    assert first["last"]["form"] == first["last"]["config"]["options"]
    # After it, the Quick tab made two more maps; the last one had a custom side.
    assert second["start"]["form"] == first["custom"]["form"] == first["custom"]["config"]["options"]
    assert second["start"]["map"] == ""


def test_the_quick_tab_makes_a_map_of_the_chosen_size(window):
    first, second = window["first"], window["second"]
    small = first["small"]

    assert first["quick"]["quick_size"] == "random"
    assert first["asked"][-2] == {
        "players": OPPONENTS + 1, "seed": QUICK_SEED + 2, "language": "pt", "taken": [first["quick_pt"]["map"]],
        "size": "small", "cells": 0,
    }
    width, height = gui.scaled_size(OPPONENTS + 1, gui.SIZE_WORDS["small"])
    assert small["cells"] == [width, height] and small["form"]["size"] == "small"
    assert first["small_hint"] == text("pt", "quick.players_cells", players=OPPONENTS + 1, width=width, height=height)
    assert first["random_hint"] == text("pt", "quick.players", players=OPPONENTS + 1)
    assert small["config"]["quick_size"] == "small"
    assert small["quick_cells_shown"] is False and small["cells_shown"] is False


def test_the_quick_tab_makes_a_map_with_the_side_that_a_person_types(window):
    first, second = window["first"], window["second"]
    custom = first["custom"]
    players = OPPONENTS + 1
    low, high = gui.cell_range(players)

    # A side under the range: the hint says the side that the map gets.
    assert first["custom_low_hint"] == text(
        "pt", "quick.players_custom", players=players, width=low, height=low, low=low, high=high)
    assert first["asked"][-1]["size"] == "custom" and first["asked"][-1]["cells"] == 333
    assert custom["cells"] == [333, 333] and custom["form"]["cells"] == 333
    assert custom["quick_cells_shown"] is True
    assert custom["config"]["quick_size"] == "custom" and custom["config"]["quick_cells"] == 333
    # The Options tab shows the side, and a person can type another one.
    assert custom["options_seg"] == "custom" and custom["options_cells"] == "333" and custom["cells_shown"]
    assert custom["typed"]["cells"] == 480
    assert custom["typed_hint"] == text("pt", "hint.size_custom", low=low, high=high)
    assert custom["large"] == [0, False]
    # The next start shows the last choice of the Quick tab.
    assert second["start"]["quick_size"] == "custom" and second["start"]["quick_cells"] == "333"
    assert second["start"]["quick_cells_shown"] is True


def test_a_side_in_cells_comes_from_the_config_and_the_box():
    assert gui.start_quick_cells({}) == gui.DEFAULT_CELLS
    assert gui.start_quick_cells({"quick_cells": 320}) == 320
    for bad in (0, -5, True, "300", 5000):
        assert gui.start_quick_cells({"quick_cells": bad}) == gui.DEFAULT_CELLS
    assert gui.read_cells("320") == 320 and gui.read_cells("") == gui.read_cells("0") == gui.DEFAULT_CELLS


def test_the_quick_size_comes_from_the_config():
    assert gui.QUICK_SIZES == ("random", "small", "medium", "large", "custom")
    assert gui.start_quick_size({}) == "random"
    assert gui.start_quick_size({"quick_size": "large"}) == "large"
    for bad in ("huge", 3, None, ["small"]):
        assert gui.start_quick_size({"quick_size": bad}) == "random"


def test_the_quick_tab_asks_for_a_name_in_the_language_of_the_window(window):
    first = window["first"]
    quick = first["quick_pt"]

    assert first["asked"][:2] == [
        {"players": OPPONENTS + 1, "seed": QUICK_SEED, "language": "en", "taken": [], "size": "random", "cells": 0},
        {"players": OPPONENTS + 1, "seed": QUICK_SEED + 1, "language": "pt", "taken": [], "size": "random", "cells": 0},
    ]
    assert quick["form"]["seed"] == QUICK_SEED + 1 and quick["players"] == OPPONENTS + 1
    assert quick["status"] == text("pt", "status.created", name=quick["map"])


def test_the_quick_tab_does_not_take_the_name_of_an_installed_map(window):
    first = window["first"]
    installed = first["quick_pt"]["map"]

    # The same seed gives the same name, but the map with that name is in the maps folder now.
    assert first["asked"][2] == {
        "players": OPPONENTS + 1, "seed": QUICK_SEED + 1, "language": "pt", "taken": [installed], "size": "random", "cells": 0,
    }
    assert first["next_name"] not in ("", installed)


def test_the_boxes_and_the_footer_speak_the_language(window):
    first = window["first"]
    name = first["quick_pt"]["map"]

    # Install to Game with no maps folder: a question, a folder box, then the box that says where the map is.
    assert [box["kind"] for box in first["dialogs"]] == ["question", "folder", "info", "folder", "warning"]
    question, browse, installed, save, empty = first["dialogs"]
    assert question["title"] == text("pt", "dialog.no_folder.title")
    assert question["message"] == text("pt", "dialog.no_folder.body")
    assert browse["title"] == text("pt", "dialog.folder.title")
    assert installed["title"] == text("pt", "dialog.installed.title")
    first_line = text("pt", "dialog.installed.body", name=name, path="").splitlines()[0]
    assert installed["message"].splitlines()[0] == first_line
    assert save["title"] == text("pt", "dialog.save.title")
    assert empty["title"] == text("pt", "dialog.empty.title")
    assert empty["message"] == text("pt", "dialog.empty.body")

    assert first["installed"]["file"] is True
    assert first["installed"]["status"] == text("pt", "status.installed", folder=name)
    assert first["installed"]["folder"].endswith("Maps")        # the footer shows the chosen folder
    assert first["saved"]["file"] is True
    assert first["saved"]["status"].startswith(text("pt", "status.saved", path=""))


def test_an_error_of_the_ai_mode_shows_in_the_language(window):
    failed = window["first"]["failed"]

    # The key is not valid: a box and the status line say so in Portuguese, and the buttons work again.
    assert failed["dialog"] == {
        "kind": "error", "title": text("pt", "dialog.error.title"), "message": text("pt", "error.api-key"),
    }
    assert failed["status"] == text("pt", "status.error", error=text("pt", "error.api-key"))
    assert failed["generate"] == [text("pt", "button.generate")] * 2
    assert failed["buttons"][:2] == ["normal", "normal"]
    # The status follows a language switch.
    assert failed["status_en"] == text("en", "status.error", error=text("en", "error.api-key"))
    # The work took more than two seconds: the status line counted them.
    assert text("pt", "status.creating") in failed["seen"]
    assert text("pt", "status.creating_time", seconds=2) in failed["seen"]


def test_an_example_follows_the_language_and_typed_words_stay(window):
    first = window["first"]

    assert first["example"] == [
        text("pt", "describe.example.2"), text("en", "describe.example.2"), text("pt", "describe.example.2"),
    ]
    assert first["english"]["description"] == first["portuguese"]["description"] == "my own words"


@pytest.mark.skipif(sys.platform == "darwin", reason="macOS draws its own buttons: wider than the buttons of the app")
def test_each_tab_fits_in_the_default_window(window):
    # No row is cut at the right side, and the body does not scroll, in the two languages.
    for language, tabs in window["first"]["layout"].items():
        for tab, sizes in tabs.items():
            needed, free = sizes["width"]
            assert needed <= free, f"{language}, {tab} tab: the rows need {needed} px, the window gives {free} px"
            needed, free = sizes["height"]
            assert needed <= free, f"{language}, {tab} tab: the body needs {needed} px, the window gives {free} px"
