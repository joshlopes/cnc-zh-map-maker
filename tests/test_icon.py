"""The icon of the program: the files in assets/ and the way the window finds them.

The test reads the .ico with the standard library, as the tests run with no Pillow.
"""

from __future__ import annotations

import struct
import types
from pathlib import Path

import pytest

pytest.importorskip("tkinter")

from cnc_zh_map_maker import gui  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
ICO_SIZES = {16, 24, 32, 48, 64, 128, 256}


def ico_sizes(path: Path) -> set:
    """The sizes of the pictures in an .ico file (ICONDIR and its entries)."""
    data = path.read_bytes()
    reserved, kind, count = struct.unpack_from("<HHH", data, 0)
    assert reserved == 0 and kind == 1, "not an icon file"
    sizes = set()
    for index in range(count):
        width, height = struct.unpack_from("<BB", data, 6 + 16 * index)
        # 0 stands for 256.
        sizes.add((width or 256, height or 256))
    return sizes


def test_the_icon_files_exist():
    assert (ASSETS / "icon.ico").is_file()
    png = (ASSETS / "icon.png").read_bytes()
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    width, height = struct.unpack(">II", png[16:24])
    assert (width, height) == (256, 256)


def test_the_ico_holds_every_size():
    assert ico_sizes(ASSETS / "icon.ico") == {(size, size) for size in ICO_SIZES}


def test_the_window_finds_the_icon_in_the_source_tree():
    assert gui.find_asset("icon.png") == ASSETS / "icon.png"
    assert gui.find_asset("icon.ico") == ASSETS / "icon.ico"


def test_the_exe_looks_first_in_its_bundle(tmp_path, monkeypatch):
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "icon.png").write_bytes(b"png")
    monkeypatch.setattr(gui.sys, "_MEIPASS", str(tmp_path), raising=False)

    assert gui.asset_folders()[0] == tmp_path / "assets"
    assert gui.find_asset("icon.png") == tmp_path / "assets" / "icon.png"


def test_a_missing_icon_gives_the_default_icon(monkeypatch):
    monkeypatch.setattr(gui, "asset_folders", lambda: [Path("/no/such/folder")])
    assert gui.find_asset("icon.png") is None

    # With no file the window does not touch Tk and starts with the icon of Tk.
    def fail(*args, **kwargs):
        raise AssertionError("no icon to set")

    app = types.SimpleNamespace(root=types.SimpleNamespace(iconphoto=fail, iconbitmap=fail))
    assert gui.MapMakerApp._set_icon(app) is None


def test_the_build_of_the_exe_uses_the_icon():
    build = (ROOT / "build_exe.py").read_text(encoding="utf-8")
    assert '"--icon", "NONE"' not in build
    assert '"--icon", str(icon)' in build
    assert 'f"{icon_png}{sep}assets"' in build


def test_the_splash_shows_while_the_exe_starts():
    png = (ASSETS / "splash.png").read_bytes()
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    build = (ROOT / "build_exe.py").read_text(encoding="utf-8")
    assert '"--splash", str(splash)' in build
    # A run from the source has no splash to close.
    assert gui.close_splash() is False


def test_the_splash_closes_when_the_window_is_ready(monkeypatch):
    closed = []
    module = types.ModuleType("pyi_splash")
    module.close = lambda: closed.append(True)
    monkeypatch.setitem(__import__("sys").modules, "pyi_splash", module)

    assert gui.close_splash() is True
    assert closed == [True]
