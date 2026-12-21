"""Build script to create a standalone Windows .exe using PyInstaller.

Run this on a Windows machine (or cross-compile environment):
    pip install pyinstaller anthropic
    python build_exe.py            # dist/ZH-Map-Maker.exe: one file
    python build_exe.py --onedir   # dist/ZH-Map-Maker/ZH-Map-Maker.exe: a folder

The one-file exe unpacks about 4800 files to a Temp folder at each start.
With Windows Defender on a slow laptop this takes about 2 minutes before the
window shows. The folder build holds the files already unpacked, so the window
shows in a few seconds. Install the folder and point the Desktop shortcut at
the exe in it.
"""

import subprocess
import sys
from pathlib import Path


def build(onedir: bool = False):
    # Ensure PyInstaller is available
    try:
        import PyInstaller
    except ImportError:
        print("Installing PyInstaller...")
        subprocess.check_call([sys.executable, "-m", "pip", "install", "pyinstaller"])

    # Ensure anthropic SDK is available
    try:
        import anthropic
    except ImportError:
        print("Installing anthropic SDK...")
        subprocess.check_call([sys.executable, "-m", "pip", "install", "anthropic"])

    root = Path(__file__).parent
    src_dir = root / "src" / "cnc_zh_map_maker"
    # The icon (tools/make_icon.py): the .ico for the exe and its shortcuts,
    # the PNG for the window. The GUI finds them in sys._MEIPASS/assets.
    icon = root / "assets" / "icon.ico"
    icon_png = root / "assets" / "icon.png"
    # The start picture shows at once, before the exe unpacks. gui.main closes it.
    splash = root / "assets" / "splash.png"
    main_script = src_dir / "gui.py"

    # Path-separator for --add-data is OS-dependent (Windows uses ';', POSIX ':')
    sep = ";" if sys.platform == "win32" else ":"

    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--onedir" if onedir else "--onefile",
        "--windowed",  # No console window
        "--name", "ZH-Map-Maker",
        "--icon", str(icon),
        "--splash", str(splash),
        "--add-data", f"{src_dir}{sep}cnc_zh_map_maker",
        "--add-data", f"{icon}{sep}assets",
        "--add-data", f"{icon_png}{sep}assets",
        # Hidden imports that PyInstaller might miss
        "--hidden-import", "cnc_zh_map_maker",
        "--hidden-import", "cnc_zh_map_maker.ai_generator",
        "--hidden-import", "cnc_zh_map_maker.builder",
        "--hidden-import", "cnc_zh_map_maker.catalog",
        "--hidden-import", "cnc_zh_map_maker.catalog_data",
        "--hidden-import", "cnc_zh_map_maker.data_model",
        "--hidden-import", "cnc_zh_map_maker.datachunk",
        "--hidden-import", "cnc_zh_map_maker.generator",
        "--hidden-import", "cnc_zh_map_maker.gui",
        "--hidden-import", "cnc_zh_map_maker.i18n",
        "--hidden-import", "cnc_zh_map_maker.installer",
        "--hidden-import", "cnc_zh_map_maker.landscape",
        "--hidden-import", "cnc_zh_map_maker.map_file",
        "--hidden-import", "cnc_zh_map_maker.preview",
        "--hidden-import", "cnc_zh_map_maker.refpack",
        "--hidden-import", "cnc_zh_map_maker.terrain",
        "--hidden-import", "cnc_zh_map_maker.themes",
        "--hidden-import", "cnc_zh_map_maker.validate",
        "--hidden-import", "anthropic",
        "--collect-all", "anthropic",
        # Force-bundle Tcl/Tk runtime so the GUI actually launches on Windows.
        # Without this, _tkinter.pyd loads but the tcl86t.dll / tk86t.dll plus
        # the tcl/ and tk/ library folders are missing and import crashes at startup.
        "--collect-all", "tkinter",
        # Drop heavy packages that PyInstaller can pull in. The app only uses
        # the standard library and the anthropic SDK.
        "--exclude-module", "numpy",
        "--exclude-module", "PIL",
        "--exclude-module", "Pillow",
        "--exclude-module", "matplotlib",
        "--exclude-module", "scipy",
        "--exclude-module", "pandas",
        str(main_script),
    ]

    print(f"Building: {' '.join(cmd)}")
    subprocess.check_call(cmd)

    print()
    print("=" * 60)
    print("Build complete!")
    print("Executable: " + ("dist/ZH-Map-Maker/ZH-Map-Maker.exe" if onedir else "dist/ZH-Map-Maker.exe"))
    print("=" * 60)


if __name__ == "__main__":
    build(onedir="--onedir" in sys.argv[1:])
