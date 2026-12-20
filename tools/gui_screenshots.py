"""Take screenshots of the GUI in its main states.

    python tools/gui_screenshots.py <output folder>

The script starts the real window with an empty config file, so no API key
and no personal folder shows in a picture. It sets options, makes maps and
saves one PNG for each state.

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

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from cnc_zh_map_maker import gui

WIDTH, HEIGHT = 1040, 830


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


def main() -> int:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "docs/screenshots/ui/gui")
    out.mkdir(parents=True, exist_ok=True)
    gui.CONFIG_FILE = Path(tempfile.mkdtemp(prefix="zhgui_")) / "config.json"
    # The pictures must not show a folder of the person who runs the script.
    gui.get_zh_maps_folder = lambda: None

    app = gui.MapMakerApp()
    root = app.root
    root.geometry(f"{WIDTH}x{HEIGHT}+40+40")
    root.attributes("-topmost", True)
    failures: list[str] = []

    def shoot(name: str):
        def step() -> None:
            path = out / f"{name}.png"
            root.update()            # draw what the last step changed
            capture(root, path)
            print(f"wrote {path}", flush=True)
        return step

    def options(**choices):
        def step() -> None:
            app._show_tab("options")
            app._apply_options(gui.MapOptions(**choices))
        return step

    def describe(description: str):
        def step() -> None:
            app._show_tab("describe")
            app.desc_text.delete("1.0", "end")
            app.desc_text.insert("1.0", description)
        return step

    def generate() -> None:
        app._generate()

    def pick_three_players() -> None:
        app._show_tab("options")
        app.players_seg._click(3)          # what a click of a person does

    def set_key() -> None:
        app.api_key_var.set("sk-ant-example-key-not-real")

    def small_window() -> None:
        app._show_tab("options")
        root.geometry("980x600+40+40")

    steps = [
        shoot("01_start_options"),
        options(players=4, theme="desert", middle="plateau", chokepoints=True, village=True),
        generate,
        shoot("02_options_4p_desert_plateau"),
        options(players=2, theme="snow", time_of_day="night", layout="sides", ground="hilly",
                middle="valley", forests=True, trees="many", seed=7),
        generate,
        shoot("03_options_2p_snow_valley_night"),
        options(name="Big City", players=8, theme="urban", size="large", middle="open",
                rocks=True, village=True, supplies=3, oil=2),
        generate,
        shoot("04_options_8p_urban_large"),
        pick_three_players,
        shoot("05_options_changed"),
        describe("4p snow mountains with chokepoints"),
        generate,
        shoot("06_describe_keyword_mode"),
        set_key,
        shoot("07_describe_ai_mode"),
        small_window,
        shoot("08_small_window"),
    ]

    def run_next() -> None:
        # Wait for a map that is still in the making, then let the window draw.
        if str(app.generate_btn["state"]) == "disabled":
            root.after(100, run_next)
            return
        if not steps:
            root.destroy()
            return
        step = steps.pop(0)
        try:
            step()
        except Exception as exc:  # keep going: one bad shot must not hide the others
            failures.append(f"{getattr(step, '__name__', 'step')}: {exc}")
            print(f"FAILED: {exc}", flush=True)
        root.after(700, run_next)

    root.after(1200, run_next)
    root.mainloop()
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
