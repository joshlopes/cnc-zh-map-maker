"""Take screenshots of the GUI in its main states.

    python tools/gui_screenshots.py <output folder>

The script starts the real window with an empty config file, so no API key
and no personal folder shows in a picture. It makes maps in keyword mode and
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

WIDTH, HEIGHT = 960, 900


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

    def generate(description: str):
        def step() -> None:
            app.desc_text.delete("1.0", "end")
            app.desc_text.insert("1.0", description)
            app._generate()
        return step

    def scroll_to_preview() -> None:
        app.body_canvas.yview_moveto(1.0)

    def scroll_to_top() -> None:
        app.body_canvas.yview_moveto(0.0)

    def set_key() -> None:
        app.api_key_var.set("sk-ant-example-key-not-real")

    steps = [
        shoot("01_start"),
        generate("4 player desert map with a central plateau and oil derricks"),
        shoot("02_generated_4p_desert_top"),
        scroll_to_preview,
        shoot("03_generated_4p_desert_preview"),
        generate("2p forest chokepoints"),
        shoot("04_generated_2p_forest_preview"),
        generate("8p urban sprawl at night"),
        shoot("05_generated_8p_urban_preview"),
        set_key,
        scroll_to_top,
        shoot("06_ai_mode_badge"),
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
