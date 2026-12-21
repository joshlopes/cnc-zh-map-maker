"""Take screenshots of the GUI in its main states.

    python tools/gui_screenshots.py <output folder>
    python tools/gui_screenshots.py --list        # the names of the pictures; opens no window

The script starts the real window with a config file of its own, so no API
key and no personal folder shows in a picture. It sets options, makes maps,
changes the language and saves one PNG for each state. ``STEPS`` is the list
of the states; add a step there for a new state.

Linux (the look is close to Windows, where the program is used). This is how
the pictures in docs/screenshots/ui/gui are made:

    mkdir -p /tmp/zh-shots
    docker run --rm --init -v "$PWD":/app:ro -v /tmp/zh-shots:/out -w /app \
      -e PYTHONPATH=/app/src python:3.12-slim bash -c \
      "apt-get update -qq && apt-get install -y -qq --no-install-recommends \
         tk xvfb xauth imagemagick fonts-dejavu-core >/dev/null \
       && xvfb-run -a -s '-screen 0 1280x1024x24' python tools/gui_screenshots.py /out"
    cp /tmp/zh-shots/*.png docs/screenshots/ui/gui/

macOS (buttons get the native look, which ignores the colours of the app):
``pip install pyobjc-framework-Quartz`` first. The script reads the picture of
its own window from Quartz, which needs no screen recording permission.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from cnc_zh_map_maker import gui

WIDTH, HEIGHT = gui.WINDOW_SIZE

# The Quick tab chooses at random. A seed makes the pictures the same each time.
QUICK_SEED = 11
QUICK_SEED_PT = 23

# What the script does, in order: (action, value). The window starts in
# English on the Quick tab, with no map. The actions:
#   shoot          save a picture with this name
#   language       click a language in the header: "en" or "pt"
#   tab            show a tab: "quick", "options" or "describe"
#   quick          on the Quick tab, choose the opponents (and a size, a side) and generate with a seed
#   options        put these choices in the form of the Options tab
#   generate       press Generate Map on the tab that shows
#   click_players  click a number of players on the Options tab
#   describe       type this text on the Describe tab
#   api_key        put this text in the field of the API key
#   window         give the window this size
STEPS = (
    ("shoot", "01_quick_start"),
    ("language", "pt"),
    ("shoot", "02_quick_start_pt"),
    ("language", "en"),
    ("tab", "options"),
    ("shoot", "03_start_options"),
    ("quick", {"opponents": 3, "seed": QUICK_SEED}),
    ("shoot", "04_quick_generated"),
    ("tab", "options"),
    ("shoot", "05_quick_options"),
    ("options", {"players": 4, "theme": "desert", "middle": "plateau", "chokepoints": True, "village": True}),
    ("generate", None),
    ("shoot", "06_options_4p_desert_plateau"),
    ("options", {"players": 2, "theme": "snow", "time_of_day": "night", "layout": "sides", "ground": "hilly",
                 "middle": "valley", "forests": True, "trees": "many", "seed": 7}),
    ("generate", None),
    ("shoot", "07_options_2p_snow_valley_night"),
    ("options", {"name": "Big City", "players": 8, "theme": "urban", "size": "large", "middle": "open",
                 "rocks": True, "village": True, "supplies": 3, "oil": 2}),
    ("generate", None),
    ("shoot", "08_options_8p_urban_large"),
    ("click_players", 3),
    ("shoot", "09_options_changed"),
    ("describe", "4p snow mountains with chokepoints"),
    ("generate", None),
    ("shoot", "10_describe_keyword_mode"),
    ("api_key", "sk-ant-example-key-not-real"),
    ("shoot", "11_describe_ai_mode"),
    ("api_key", ""),
    ("tab", "options"),
    ("window", (980, 600)),
    ("shoot", "12_small_window"),
    ("window", (WIDTH, HEIGHT)),
    ("language", "pt"),
    ("quick", {"opponents": 5, "seed": QUICK_SEED_PT}),
    ("shoot", "13_quick_generated_pt"),
    ("tab", "options"),
    ("shoot", "14_quick_options_pt"),
    ("tab", "describe"),
    ("shoot", "15_describe_pt"),
    ("quick", {"opponents": 3, "size": "custom", "cells": 300, "seed": QUICK_SEED}),
    ("shoot", "16_quick_custom_size_pt"),
    ("tab", "options"),
    ("shoot", "17_options_custom_size_pt"),
    ("language", "en"),
    ("quick", {"opponents": 1, "size": "large", "seed": QUICK_SEED}),
    ("shoot", "18_quick_large"),
)


def picture_names() -> list[str]:
    """The names of the pictures, in the order in which the script makes them."""
    return [value for action, value in STEPS if action == "shoot"]


def capture(root, path: Path) -> None:
    if sys.platform == "darwin":
        _capture_quartz(path)
    else:
        # X11: take the whole screen and cut the window out of it.
        x, y = root.winfo_rootx(), root.winfo_rooty()
        w, h = root.winfo_width(), root.winfo_height()
        tool = ["import"] if shutil.which("import") else ["magick", "import"]
        subprocess.run(
            tool + ["-window", "root", "-crop", f"{w}x{h}+{x}+{y}", "+repage", str(path)],
            check=True,
        )


def _capture_quartz(path: Path) -> None:
    """Save the largest window of this process as a PNG file."""
    import Quartz

    windows = [
        info for info in Quartz.CGWindowListCopyWindowInfo(
            Quartz.kCGWindowListOptionOnScreenOnly, Quartz.kCGNullWindowID
        )
        if info.get("kCGWindowOwnerPID") == os.getpid()
    ]
    if not windows:
        raise RuntimeError("the window is not on the screen")
    window = max(windows, key=lambda info: info["kCGWindowBounds"]["Width"] * info["kCGWindowBounds"]["Height"])
    image = Quartz.CGWindowListCreateImage(
        Quartz.CGRectNull,
        Quartz.kCGWindowListOptionIncludingWindow,
        window["kCGWindowNumber"],
        Quartz.kCGWindowImageBoundsIgnoreFraming | Quartz.kCGWindowImageNominalResolution,
    )
    if image is None:
        raise RuntimeError("Quartz gave no picture of the window")
    url = Quartz.CFURLCreateWithFileSystemPath(None, str(path), Quartz.kCFURLPOSIXPathStyle, False)
    destination = Quartz.CGImageDestinationCreateWithURL(url, "public.png", 1, None)
    Quartz.CGImageDestinationAddImage(destination, image, None)
    if not Quartz.CGImageDestinationFinalize(destination):
        raise RuntimeError(f"cannot write {path}")


def do_step(app, out: Path, action: str, value) -> None:
    """Do one step of STEPS in the window."""
    root = app.root
    if action == "shoot":
        path = out / f"{value}.png"
        root.update()            # draw what the last step changed
        capture(root, path)
        print(f"wrote {path}", flush=True)
    elif action == "language":
        app.language_seg._click(value)                 # what a click of a person does
    elif action == "tab":
        app._show_tab(value)
    elif action == "quick":
        app._show_tab("quick")
        app.opponents_seg._click(value["opponents"])
        app.quick_size_seg._click(value.get("size", "random"))
        if "cells" in value:
            app.quick_cells_var.set(str(value["cells"]))
        app._generate(quick_seed=value["seed"])
    elif action == "options":
        app._show_tab("options")
        app._apply_options(gui.MapOptions(**value))
    elif action == "generate":
        app._generate()
    elif action == "click_players":
        app._show_tab("options")
        app.players_seg._click(value)
    elif action == "describe":
        app._show_tab("describe")
        app.desc_text.delete("1.0", "end")
        app.desc_text.insert("1.0", value)
    elif action == "api_key":
        app.api_key_var.set(value)
    elif action == "window":
        root.geometry(f"{value[0]}x{value[1]}+40+40")
    else:
        raise ValueError(f"unknown step: {action}")


def main() -> int:
    if sys.argv[1:] == ["--list"]:
        print("\n".join(picture_names()))
        return 0
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "docs/screenshots/ui/gui")
    out.mkdir(parents=True, exist_ok=True)
    # A config file of this run: the window starts in English, whatever the
    # language of this machine is, and nothing of a person is read or changed.
    gui.CONFIG_FILE = Path(tempfile.mkdtemp(prefix="zhgui_")) / "config.json"
    gui.CONFIG_FILE.write_text(json.dumps({"language": "en"}), encoding="utf-8")
    # The pictures must not show a folder of the person who runs the script.
    gui.get_zh_maps_folder = lambda: None

    app = gui.MapMakerApp()
    root = app.root
    root.geometry(f"{WIDTH}x{HEIGHT}+40+40")
    root.attributes("-topmost", True)
    failures: list[str] = []
    steps = list(STEPS)

    def run_next() -> None:
        # Wait for a map that is still in the making, then let the window draw.
        if app._generating:
            root.after(100, run_next)
            return
        if not steps:
            root.destroy()
            return
        action, value = steps.pop(0)
        try:
            do_step(app, out, action, value)
        except Exception as exc:  # keep going: one bad shot must not hide the others
            failures.append(f"{action} {value}: {exc}")
            print(f"FAILED: {action} {value}: {exc}", flush=True)
        root.after(700, run_next)

    root.after(1200, run_next)
    root.mainloop()
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
