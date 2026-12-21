"""Drive the real window for tests/test_gui.py and write down what it shows.

    python tests/gui_probe.py first <home folder> <report.json>
    python tests/gui_probe.py second <home folder> <report.json>

Tk allows one window for each process, so each run is a process of its own.
The test gives the runs a home folder of their own (HOME and USERPROFILE):
the settings of a person are not read and not changed. The window is not
shown, and message boxes are written down instead of shown.

"first" starts in English. It makes a map with the Quick tab, changes the
form, changes the language to Portuguese with the switch of the header, and
uses the buttons of the footer. "second" starts the program again with the
config file that "first" left.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from cnc_zh_map_maker import ai_generator, gui, i18n

QUICK_SEED = 4242
OPPONENTS = 3


class Dialogs:
    """Stands in for tkinter.messagebox and tkinter.filedialog: no window, a record.

    A question gets the answer yes. Each folder box gives the next folder of ``folders``.
    """

    def __init__(self, folders: list):
        self.shown: list = []
        self.folders = list(folders)

    def _record(self, kind: str, title: str = "", message: str = "", **options) -> None:
        self.shown.append({"kind": kind, "title": title or options.get("title", ""), "message": message})

    def showwarning(self, title=None, message=None, **options):
        self._record("warning", title, message)

    def showerror(self, title=None, message=None, **options):
        self._record("error", title, message)

    def showinfo(self, title=None, message=None, **options):
        self._record("info", title, message)

    def askyesno(self, title=None, message=None, **options) -> bool:
        self._record("question", title, message)
        return True

    def askdirectory(self, **options) -> str:
        self._record("folder", **options)
        return str(self.folders.pop(0))


def texts(app) -> list:
    """Every text on a label or a button, in a fixed order, then the title of the window."""
    found = []

    def walk(widget) -> None:
        if widget.winfo_class() in ("Label", "Button"):
            found.append(str(widget.cget("text")))
        for child in widget.winfo_children():
            walk(child)

    walk(app.root)
    found.append(app.root.title())
    return found


def state(app) -> dict:
    """What a person sees and what the program holds."""
    return {
        "language": i18n.get_language(),
        "switch": app.language_seg.get(),
        "tab": app.tab,
        "title": app.root.title(),
        "texts": texts(app),
        "status": str(app.status_label["text"]),
        "info": app.info_text.get("1.0", "end").strip(),
        "placeholder": app.canvas.itemcget(app._placeholder, "text") if app._placeholder is not None else None,
        "quick_hint": str(app.quick_hint["text"]),
        "quick_result": str(app.quick_result["text"]),
        "folder": str(app.folder_label["text"]),
        "api_status": str(app.api_status["text"]),
        "generate": [str(app.generate_btn["text"]), str(app.quick_btn["text"])],
        "buttons": [
            str(button["state"]) for button in (app.generate_btn, app.quick_btn, app.install_btn, app.save_btn)
        ],
        "opponents": app.opponents_seg.get(),
        "quick_size": app.quick_size_seg.get(),
        "quick_cells": app.quick_cells_var.get(),
        "quick_cells_shown": bool(app.quick_cells_box.winfo_manager()),
        "cells_shown": bool(app.cells_box.winfo_manager()),
        "form": app._read_options().to_dict(),
        "description": app.desc_text.get("1.0", "end").strip(),
        "map": app.current_map_name,
        "players": app.current_map.num_start_positions if app.current_map is not None else 0,
    }


def wait_for_map(app, seconds: float = 240.0) -> None:
    """Let the window work until the map that is in the making shows."""
    end = time.monotonic() + seconds
    while app._generating:
        if time.monotonic() > end:
            raise TimeoutError("the map did not come")
        app.root.update()
        time.sleep(0.02)
    app.root.update()


def read_config() -> dict:
    return json.loads(gui.CONFIG_FILE.read_text(encoding="utf-8"))


def _pixels(value, both_sides: bool = True) -> int:
    """The sum of a padding: Tk gives one number for the two sides, or two numbers."""
    parts = [int(float(part)) for part in str(value).replace("(", " ").replace(")", " ").replace(",", " ").split()]
    return parts[0] * (2 if both_sides else 1) if len(parts) == 1 else sum(parts)


def layout(app) -> dict:
    """For each language and tab: the pixels that the tab asks for and that the default window gives.

    The numbers come from the sizes that the widgets ask for. So they are the
    same for a hidden window and on a small screen.
    """
    root = app.root
    card = app._tab_frames["options"].master          # the card with the tabs
    preview = app.canvas.master                         # the card with the preview
    body = card.master
    width, height = gui.WINDOW_SIZE
    start_language, start_tab = i18n.get_language(), app.tab
    result: dict = {}
    for language in gui.LANGUAGES:
        i18n.set_language(language)
        app._refresh_texts()
        result[language] = {}
        for tab in gui.TABS:
            app._show_tab(tab)
            root.update_idletasks()
            inset = 2 * (_pixels(card.cget("padx"), False) + _pixels(card.cget("highlightthickness"), False))
            free_width = (
                width - _pixels(app.body_canvas.master.grid_info()["padx"]) - preview.winfo_reqwidth()
                - _pixels(preview.grid_info()["padx"]) - _pixels(card.grid_info()["padx"]) - inset
            )
            free_height = height - sum(root.grid_slaves(row=row)[0].winfo_reqheight() for row in (0, 2, 3))
            result[language][tab] = {
                "width": [app._tab_frames[tab].winfo_reqwidth(), free_width],
                "height": [body.winfo_reqheight(), free_height],
            }
    i18n.set_language(start_language)
    app._refresh_texts()
    app._show_tab(start_tab)
    root.update_idletasks()
    return result


def first(home: Path) -> dict:
    gui.CONFIG_FILE.write_text(json.dumps({"language": "en"}), encoding="utf-8")
    dialogs = Dialogs([home / "Maps", home / "saved"])
    gui.messagebox = gui.filedialog = dialogs
    gui.get_zh_maps_folder = lambda: None             # no folder of the game on this machine
    asked: list = []
    random_options = gui.random_options

    def recording_options(players, seed=None, language="en", taken=(), size=None, cells=0):
        asked.append({"players": players, "seed": seed, "language": language, "taken": list(taken), "size": size,
                      "cells": cells})
        return random_options(players, seed=seed, language=language, taken=taken, size=size, cells=cells)

    gui.random_options = recording_options

    app = gui.MapMakerApp()
    app.root.withdraw()
    report: dict = {"tabs": list(app._tabs), "start": state(app)}

    # The Quick tab: 3 opponents, one click.
    app.opponents_seg._click(OPPONENTS)
    app._generate(quick_seed=QUICK_SEED)
    report["busy"] = state(app)
    wait_for_map(app)
    report["quick"] = state(app)
    report["quick"]["chosen"] = random_options(OPPONENTS + 1, seed=QUICK_SEED, language="en").to_dict()
    report["quick"]["name_hint"] = str(app.name_hint["text"])
    report["quick"]["config"] = read_config()

    # A person changes the form and types a description.
    app._show_tab("options")
    app.trees_seg._click("few" if app.trees_seg.get() != "few" else "many")
    app.desc_text.delete("1.0", "end")
    app.desc_text.insert("1.0", "my own words")
    the_map, the_picture = app.current_map, app._preview_image
    report["english"] = state(app)

    # The switch of the header.
    app.language_seg._click("pt")
    app.root.update()
    report["portuguese"] = state(app)
    report["portuguese"]["config"] = read_config()
    report["kept"] = {
        "map": app.current_map is the_map and the_map is not None,
        "preview": app._preview_image is the_picture and the_picture is not None,
        "form": report["portuguese"]["form"] == report["english"]["form"],
        "description": report["portuguese"]["description"] == "my own words",
        "tab": report["portuguese"]["tab"] == "options",
    }

    # The Quick tab again, now in Portuguese.
    app._show_tab("quick")
    app._generate(quick_seed=QUICK_SEED + 1)
    wait_for_map(app)
    report["quick_pt"] = state(app)

    # The buttons of the footer. The game has no maps folder here: the
    # program asks for one, and then it installs the map.
    app._install()
    report["installed"] = {
        "status": str(app.status_label["text"]),
        "folder": str(app.folder_label["text"]),
        "file": (home / "Maps" / app.current_map_name / f"{app.current_map_name}.map").is_file(),
    }
    app._save_as()
    report["saved"] = {
        "status": str(app.status_label["text"]),
        "file": (home / "saved" / app.current_map_name / f"{app.current_map_name}.map").is_file(),
    }
    # The same seed again: the name must not be the name of the installed map.
    report["next_name"] = app._quick_options(QUICK_SEED + 1).name

    # The Describe tab: no words give a warning. An example follows the
    # language; the switch saves the language each time.
    app._show_tab("describe")
    app.desc_text.delete("1.0", "end")
    app._generate()
    report["dialogs"] = list(dialogs.shown)
    app._set_example(i18n.t("describe.example.2"))
    report["example"] = [app.desc_text.get("1.0", "end").strip()]
    for language in ("en", "pt"):
        app.language_seg._click(language)
        app.root.update()
        report["example"].append(app.desc_text.get("1.0", "end").strip())

    # The AI mode with a key that the API does not take. The answer comes
    # after two seconds: the status line counts them, then the error shows.
    def refuse(description, api_key="", model=""):
        time.sleep(2.4)
        raise ai_generator.MapGenerationError("api-key")

    generate, ai_generator.generate = ai_generator.generate, refuse
    app.api_key_var.set("a key that is not valid")
    app._generate()
    seen = set()
    while app._generating:
        app.root.update()
        seen.add(str(app.status_label["text"]))
        time.sleep(0.02)
    report["failed"] = {
        "dialog": dialogs.shown[-1],
        "status": str(app.status_label["text"]),
        "generate": [str(app.generate_btn["text"]), str(app.quick_btn["text"])],
        "buttons": [str(button["state"]) for button in (app.generate_btn, app.quick_btn)],
        "seen": sorted(seen),
    }
    app.language_seg._click("en")
    app.root.update()
    report["failed"]["status_en"] = str(app.status_label["text"])
    app.language_seg._click("pt")
    app.root.update()
    ai_generator.generate = generate
    app.api_key_var.set("")

    # The Options tab makes the last map. The next start shows its choices in the form.
    app._show_tab("options")
    app._generate()
    wait_for_map(app)
    report["last"] = state(app)
    report["last"]["config"] = read_config()

    # The Quick tab with a size: the map has that size, and the next start shows the choice.
    app._show_tab("quick")
    app.quick_size_seg._click("small")
    report["small_hint"] = str(app.quick_hint["text"])
    app._generate(quick_seed=QUICK_SEED + 2)
    wait_for_map(app)
    report["small"] = state(app)
    report["small"]["config"] = read_config()
    hm = app.current_map.height_map
    report["small"]["cells"] = [hm.playable_width, hm.playable_height]
    app.quick_size_seg._click("random")
    report["random_hint"] = str(app.quick_hint["text"])

    # A custom size: the side that a person types, moved into the range of the players.
    app.quick_size_seg._click("custom")
    app.quick_cells_var.set("90")
    report["custom_low_hint"] = str(app.quick_hint["text"])
    app.quick_cells_var.set("333")
    app._generate(quick_seed=QUICK_SEED + 3)
    wait_for_map(app)
    report["custom"] = state(app)
    report["custom"]["config"] = read_config()
    hm = app.current_map.height_map
    report["custom"]["cells"] = [hm.playable_width, hm.playable_height]
    report["custom"]["size_hint"] = str(app.size_hint["text"])
    # The Options tab with a custom side.
    app._show_tab("options")
    report["custom"]["options_seg"] = app.size_seg.get()
    report["custom"]["options_cells"] = app.cells_var.get()
    app.cells_var.set("480")
    report["custom"]["typed"] = app._read_options().to_dict()
    report["custom"]["typed_hint"] = str(app.size_hint["text"])
    app.size_seg._click("large")
    report["custom"]["large"] = [app._read_options().cells, bool(app.cells_box.winfo_manager())]

    # The form can show each choice of the Quick tab: no choice changes on the way to the Options tab.
    report["lost"] = []
    for players in range(2, 9):
        for seed in range(1, 41):
            chosen = random_options(players, seed=seed, language="pt" if seed % 2 else "en")
            app._apply_options(chosen)
            if app._read_options() != chosen:
                report["lost"].append([players, seed])

    report["asked"] = asked
    report["layout"] = layout(app)
    app.root.destroy()
    return report


def second(home: Path) -> dict:
    gui.get_zh_maps_folder = lambda: None
    app = gui.MapMakerApp()
    app.root.withdraw()
    report = {"tabs": list(app._tabs), "start": state(app), "config": read_config()}
    # The icon of the window: the file it came from and the picture that Tk holds.
    image = getattr(app, "_icon_image", None)
    report["icon"] = {
        "file": str(app.icon_file) if app.icon_file else None,
        "size": [image.width(), image.height()] if image is not None else None,
    }
    app.root.destroy()
    return report


def main() -> int:
    step, home, report_path = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3])
    if Path.home().resolve() != home.resolve() or gui.CONFIG_FILE.parent.resolve() != home.resolve():
        print("the home folder of this process is not the folder of the test", file=sys.stderr)
        return 2
    report = {"first": first, "second": second}[step](home)
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
