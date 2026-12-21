"""Tkinter GUI for C&C Generals Zero Hour Map Maker.

Layout: header / body / action footer. The body has the map form on the left
and the preview on the right. The form has three tabs:

- Quick: a person gives the number of opponents and, if they want, the size.
  The program chooses all other things at random. No AI.
- Options: a person picks players, theme, terrain and objects. No AI.
- Describe in words: keywords set the options; with an API key, Claude
  designs the map.

The texts are in cnc_zh_map_maker.i18n, in English and in Portuguese. The
switch in the header changes the language while the window is open. Code in
this file gives a key to ``t()``; it holds no text for a person.

The window needs only the standard library: the build of the Windows program
leaves out numpy and Pillow.

``--self-test <folder>`` checks the program without showing the window. The
build of the Windows program runs it (tools/exe_self_test.py).
"""

from __future__ import annotations

import json
import queue
import random
import shutil
import sys
import tempfile
import threading
import time
import tkinter as tk
import traceback
from tkinter import ttk, messagebox, filedialog
from pathlib import Path
from typing import Optional

from cnc_zh_map_maker import i18n
from cnc_zh_map_maker.builder import save_map
from cnc_zh_map_maker.data_model import ObjectFlags
from cnc_zh_map_maker.generator import (
    EDGES,
    GROUNDS,
    LAYOUTS,
    MIDDLES,
    REPAIRS,
    SIZE_WORDS,
    SIZES,
    cell_range,
    valid_cells,
    TIMES,
    TREE_AMOUNTS,
    GeneratedMap,
    MapOptions,
    auto_name,
    build_map,
    options_from_text,
    random_options,
    scaled_size,
    spec_from_options,
)
from cnc_zh_map_maker.i18n import LANGUAGES, get_language, has_text, t
from cnc_zh_map_maker.installer import get_installed_maps, get_zh_maps_folder, install_map
from cnc_zh_map_maker.map_file import MapFile
from cnc_zh_map_maker.preview import render_preview

# The window on a screen that has room for it. The Options tab shows all its
# rows at this size; a smaller window scrolls.
WINDOW_SIZE = (1040, 865)
PREVIEW_PIXELS = 320
INFO_COLUMNS = 40         # the width of the info panel, in characters

# The tabs of the form, in their order. The window starts on the first one.
TABS = ("quick", "options", "describe")
# The themes in the order of the form.
THEME_ORDER = ("grass", "desert", "snow", "sand", "dirt", "rock", "mud", "urban")
# The switches of the form: fields of MapOptions that are on or off. They
# fill two rows: the shape of the land, and the things that stand on it.
LANDSCAPE_SWITCHES = ("mountains", "river", "lakes", "chokepoints")
FEATURE_SWITCHES = ("forests", "rocks", "village", "roads", "center_tech")
MAX_OPPONENTS = 7
MAX_SEED = 2**31 - 1
# The first and the second point of a road piece or of a bridge.
_PIECE_START = int(ObjectFlags.ROAD_POINT1 | ObjectFlags.BRIDGE_POINT1)
_PIECE_END = int(ObjectFlags.ROAD_POINT2 | ObjectFlags.BRIDGE_POINT2)
# The texts that the program puts in the description field: the text at the
# start and the examples of the Describe tab.
DESCRIPTION_KEYS = ("describe.default",) + tuple(f"describe.example.{number}" for number in range(1, 5))
# The kinds of objects in the info panel, in the order of the panel.
CATEGORIES = (
    "category.buildings", "category.roads", "category.docks",
    "category.piles", "category.tech", "category.nature",
)


CONFIG_FILE = Path.home() / ".cnc-zh-map-maker.json"


def asset_folders() -> list[Path]:
    """The folders that can hold the files of the icon (tools/make_icon.py).

    The Windows program unpacks them to ``sys._MEIPASS/assets``. A run from
    the source tree finds them in ``assets/`` at the top of the repository.
    """
    folders = []
    bundle = getattr(sys, "_MEIPASS", None)
    if bundle:
        folders.append(Path(bundle) / "assets")
    folders.append(Path(__file__).resolve().parents[2] / "assets")
    return folders


def find_asset(name: str) -> Optional[Path]:
    """The path of an asset file, or None if no folder holds it."""
    for folder in asset_folders():
        path = folder / name
        if path.is_file():
            return path
    return None

# ---------------------------------------------------------------------------
# Theme
# ---------------------------------------------------------------------------
COLORS = {
    "bg":        "#0f1419",
    "surface":   "#1a1f29",
    "surface_2": "#252b38",
    "input":     "#161a23",
    "border":    "#2a3142",
    "text":      "#e6e9ee",
    "text_dim":  "#8b94a3",
    "text_mute": "#5b6478",
    "primary":   "#ff4d6d",
    "primary_h": "#ff6b85",
    "success":   "#10b981",
    "success_h": "#34d399",
    "warn":      "#f59e0b",
    "info":      "#60a5fa",
    "select":    "#2f5fa8",
    "select_h":  "#3a70c2",
}

FONT_DISPLAY = ("Segoe UI", 22, "bold")
FONT_TITLE   = ("Segoe UI", 16, "bold")
FONT_CHOICE  = ("Segoe UI", 13, "bold")
FONT_HEADING = ("Segoe UI", 11, "bold")
FONT_BODY    = ("Segoe UI", 10)
FONT_SMALL   = ("Segoe UI", 9)
FONT_MONO    = ("Consolas", 10)


def load_config() -> dict:
    if CONFIG_FILE.exists():
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except Exception:
            return {}
        if isinstance(data, dict):
            return data
    return {}


def save_config(config: dict) -> None:
    CONFIG_FILE.write_text(json.dumps(config, indent=2), encoding="utf-8")


def start_language(config: dict) -> str:
    """The language at the start: the saved one, else the language of the system."""
    saved = config.get("language")
    return saved if isinstance(saved, str) and saved in LANGUAGES else i18n.default_language()


def start_opponents(config: dict) -> int:
    """The number of opponents of the Quick tab at the start."""
    saved = config.get("opponents")
    return saved if isinstance(saved, int) and not isinstance(saved, bool) and 1 <= saved <= MAX_OPPONENTS else 1


# The sizes of the form: "custom" gives a square map with a side in cells.
FORM_SIZES = tuple(SIZES) + ("custom",)
# The sizes of the Quick tab: "random" lets chance choose the size.
QUICK_SIZES = ("random",) + FORM_SIZES
# The side of a custom map before a person types one.
DEFAULT_CELLS = 250


def start_quick_size(config: dict) -> str:
    """The size of the Quick tab at the start."""
    saved = config.get("quick_size")
    return saved if isinstance(saved, str) and saved in QUICK_SIZES else "random"


def start_quick_cells(config: dict) -> int:
    """The side of a custom map of the Quick tab at the start."""
    saved = config.get("quick_cells")
    return saved if isinstance(saved, int) and not isinstance(saved, bool) and 1 <= saved <= 999 else DEFAULT_CELLS


def read_cells(text: str) -> int:
    """The side that a person typed. Empty gives the default side."""
    return int(text) if text.isdecimal() and int(text) > 0 else DEFAULT_CELLS


def value_label(group: str, value: object) -> str:
    """The text of one value of a choice, in the current language.

    The values themselves stay English: ``value_label("theme", "snow")``
    gives "Snow" or "Neve". A value with no text shows as it is.
    """
    key = f"value.{group}.{value}"
    return t(key) if has_text(key) else str(value).capitalize()


def _labels(group: str, values) -> dict:
    return {value: value_label(group, value) for value in values}


class HoverButton(tk.Button):
    """tk.Button with a reliable hover background.

    ttk.Button doesn't honor custom backgrounds on Windows with most themes,
    so the whole UI uses tk.Button styled by hand for consistency.
    """

    def __init__(self, master, *, hover_bg=None, hover_fg=None, **kwargs):
        super().__init__(master, **kwargs)
        self._normal_bg = kwargs.get("bg")
        self._normal_fg = kwargs.get("fg")
        self._hover_bg = hover_bg or self._normal_bg
        self._hover_fg = hover_fg or self._normal_fg
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)

    def _on_enter(self, _):
        if str(self["state"]) != "disabled":
            self.config(bg=self._hover_bg, fg=self._hover_fg)

    def _on_leave(self, _):
        if str(self["state"]) != "disabled":
            self.config(bg=self._normal_bg, fg=self._normal_fg)

    def set_palette(self, *, bg=None, hover_bg=None, fg=None, hover_fg=None):
        if bg is not None:
            self._normal_bg = bg
            self.config(bg=bg)
        if hover_bg is not None:
            self._hover_bg = hover_bg
        if fg is not None:
            self._normal_fg = fg
            self.config(fg=fg)
        if hover_fg is not None:
            self._hover_fg = hover_fg


class Segmented(tk.Frame):
    """A row of buttons for one choice. With ``multiple``, each button is a switch.

    The frame has the colour of the border and the buttons sit one pixel
    apart, so the border looks the same on Windows, Linux and macOS.
    """

    def __init__(self, master, values, selected, command=None, labels=None, multiple=False,
                 bg=None, font=FONT_SMALL, padx=8, pady=4):
        c = COLORS
        super().__init__(master, bg=bg or c["surface"])
        self._multiple = multiple
        self._command = command
        self._selected = set(selected) if multiple else {selected}
        self._disabled: set = set()
        self._hover = None
        self._buttons: dict = {}
        # Switches have a border each. The buttons of one choice share a border.
        shared = None if multiple else tk.Frame(self, bg=c["border"], padx=1, pady=1)
        if shared is not None:
            shared.pack(side="left")
        for index, value in enumerate(values):
            if shared is None:
                holder = tk.Frame(self, bg=c["border"], padx=1, pady=1)
                holder.pack(side="left", padx=(0, 6))
            else:
                holder = shared
            button = tk.Button(
                holder, text=(labels or {}).get(value, str(value).capitalize()),
                command=lambda v=value: self._click(v),
                font=font, relief="flat", bd=0, highlightthickness=0,
                padx=padx, pady=pady, cursor="hand2",
                disabledforeground=c["text_mute"],
            )
            button.pack(side="left", padx=(1 if shared is not None and index else 0, 0))
            button.bind("<Enter>", lambda _, v=value: self._set_hover(v))
            button.bind("<Leave>", lambda _: self._set_hover(None))
            self._buttons[value] = button
        self._paint()

    def get(self):
        """The selected value, or the set of the switches that are on."""
        if self._multiple:
            return set(self._selected)
        return next(iter(self._selected))

    def set(self, selected) -> None:
        self._selected = set(selected) if self._multiple else {selected}
        self._paint()

    def set_labels(self, labels: dict) -> None:
        """Give the buttons new texts: the same values in another language."""
        for value, button in self._buttons.items():
            button.config(text=labels.get(value, str(value).capitalize()))

    def set_enabled(self, value, enabled: bool) -> None:
        (self._disabled.discard if enabled else self._disabled.add)(value)
        self._paint()

    def _click(self, value) -> None:
        if value in self._disabled:
            return
        if self._multiple:
            self._selected ^= {value}
        else:
            self._selected = {value}
        self._paint()
        if self._command:
            self._command()

    def _set_hover(self, value) -> None:
        self._hover = value
        self._paint()

    def _paint(self) -> None:
        c = COLORS
        for value, button in self._buttons.items():
            hover = value == self._hover
            if value in self._disabled:
                button.config(state="disabled", bg=c["input"], cursor="arrow")
            elif value in self._selected:
                colour = c["select_h"] if hover else c["select"]
                button.config(state="normal", bg=colour, fg="white", cursor="hand2",
                              activebackground=c["select_h"], activeforeground="white")
            else:
                button.config(state="normal", bg=c["surface_2"] if hover else c["input"],
                              fg=c["text"] if hover else c["text_dim"], cursor="hand2",
                              activebackground=c["surface_2"], activeforeground=c["text"])


class MapMakerApp:
    def __init__(self):
        self.config = load_config()
        i18n.set_language(start_language(self.config))

        self.root = tk.Tk()
        self.root.title(t("app.title"))
        self.root.configure(bg=COLORS["bg"])
        self.icon_file: Optional[Path] = self._set_icon()
        self._set_geometry(*WINDOW_SIZE, min_width=980, min_height=560)

        self.current_map: Optional[MapFile] = None
        self.current_map_name: str = ""
        self.generated: Optional[GeneratedMap] = None
        self.temp_dir: Optional[Path] = None
        self.tab = TABS[0]
        self._preview_image = None
        self._placeholder = None        # the text on the empty preview
        self._folder: Optional[str] = None
        self._generating = False
        self._edited_while_generating = False
        self._started = 0.0             # when the map in the making was started
        self._shown_seconds = 0         # the seconds that the status line shows
        self._error: Optional[BaseException] = None     # why the last map was not made
        # The choices of the map in the making, and of the map on the screen.
        # None for a map that Claude designed.
        self._pending_options: Optional[MapOptions] = None
        self._map_options: Optional[MapOptions] = None
        # What a language switch must write again: the texts with a fixed
        # key, the labels of the choices and the last status.
        self._translated: list = []     # (widget, option, key)
        self._choices: list = []        # (Segmented, group of values, values)
        self._status: tuple = ("status.ready", {}, None)
        # The worker thread puts its result here. Only the main thread may
        # call Tk, so the main thread polls this queue.
        self._results: queue.Queue = queue.Queue()

        self._setup_styles()
        self._build_ui()
        self._apply_options(MapOptions.from_dict(self.config.get("options")))
        self._on_opponents_changed()
        self._show_tab(TABS[0])
        self._update_maps_folder()
        self._refresh_api_status()

        self.root.bind("<Control-Return>", lambda _: self._generate())

    def _set_icon(self) -> Optional[Path]:
        """Give the window the icon of the program. Return the PNG that it uses.

        A missing or broken file gives the default icon of Tk; the window
        still starts.
        """
        png = find_asset("icon.png")
        if png is None:
            return None
        try:
            self._icon_image = tk.PhotoImage(file=str(png))
            self.root.iconphoto(True, self._icon_image)
        except tk.TclError:
            return None
        ico = find_asset("icon.ico")
        if sys.platform == "win32" and ico is not None:
            # The .ico has a small picture for the title bar and the taskbar.
            # It is optional: the PNG stays if the .ico fails.
            try:
                self.root.iconbitmap(default=str(ico))
            except tk.TclError:
                pass
        return png

    def _set_geometry(self, w, h, *, min_width, min_height):
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        # A small screen gets a smaller window; the body scrolls then.
        w, h = min(w, sw - 40), min(h, sh - 90)
        self.root.minsize(min(min_width, w), min(min_height, h))
        x = max(0, (sw - w) // 2)
        y = max(0, (sh - h) // 2 - 30)
        self.root.geometry(f"{w}x{h}+{x}+{y}")

    def _setup_styles(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")
        c = COLORS
        style.configure("Modern.Vertical.TScrollbar",
                        background=c["surface_2"], troughcolor=c["bg"],
                        bordercolor=c["bg"], arrowcolor=c["text_dim"],
                        lightcolor=c["surface_2"], darkcolor=c["surface_2"])
        style.map("Modern.Vertical.TScrollbar",
                  background=[("active", c["border"])])

    # ------------------------------------------------------------------
    # Layout
    # ------------------------------------------------------------------
    def _build_ui(self):
        self.root.rowconfigure(1, weight=1)
        self.root.columnconfigure(0, weight=1)

        self._build_header()
        self._build_body()
        self._build_footer()

    def _build_header(self):
        c = COLORS
        header = tk.Frame(self.root, bg=c["bg"], padx=16, pady=12)
        header.grid(row=0, column=0, sticky="ew")

        title_row = tk.Frame(header, bg=c["bg"])
        title_row.pack(fill="x")

        self._tr(tk.Label(title_row, font=FONT_DISPLAY, fg=c["primary"], bg=c["bg"]),
                 "app.name").pack(side="left")
        self._tr(tk.Label(title_row, font=FONT_SMALL, fg=c["text_dim"], bg=c["bg"]),
                 "app.subtitle").pack(side="left", padx=(14, 0), pady=(12, 0))

        # The language of the window. The buttons show the codes: EN, PT.
        self.language_seg = Segmented(
            title_row, tuple(LANGUAGES), get_language(), self._on_language,
            labels={code: code.upper() for code in LANGUAGES}, bg=c["bg"],
        )
        self.language_seg.pack(side="right", pady=(8, 0))

    def _build_body(self):
        c = COLORS
        body_outer = tk.Frame(self.root, bg=c["bg"])
        body_outer.grid(row=1, column=0, sticky="nsew", padx=16)
        body_outer.rowconfigure(0, weight=1)
        body_outer.columnconfigure(0, weight=1)

        canvas = tk.Canvas(body_outer, bg=c["bg"], bd=0, highlightthickness=0)
        scrollbar = ttk.Scrollbar(body_outer, orient="vertical",
                                  style="Modern.Vertical.TScrollbar",
                                  command=canvas.yview)
        canvas.grid(row=0, column=0, sticky="nsew")
        self.body_canvas = canvas

        body = tk.Frame(canvas, bg=c["bg"])
        body_window = canvas.create_window((0, 0), window=body, anchor="nw")

        def _set_scroll(first, last):
            # The scrollbar shows only when the window is too small for the body.
            if float(first) <= 0.0 and float(last) >= 1.0:
                scrollbar.grid_remove()
            else:
                scrollbar.grid(row=0, column=1, sticky="ns")
            scrollbar.set(first, last)

        canvas.configure(yscrollcommand=_set_scroll)

        def _on_body_configure(_=None):
            canvas.configure(scrollregion=canvas.bbox("all"))

        def _on_canvas_configure(event):
            canvas.itemconfig(body_window, width=event.width)

        body.bind("<Configure>", _on_body_configure)
        canvas.bind("<Configure>", _on_canvas_configure)

        def _can_scroll() -> bool:
            first, last = canvas.yview()
            return first > 0.0 or last < 1.0

        # Mouse-wheel scroll only when pointer is inside the body
        def _on_enter(_):
            canvas.bind_all("<MouseWheel>", _on_mousewheel)
            canvas.bind_all("<Button-4>",   lambda e: _can_scroll() and canvas.yview_scroll(-1, "units"))
            canvas.bind_all("<Button-5>",   lambda e: _can_scroll() and canvas.yview_scroll( 1, "units"))

        def _on_leave(_):
            canvas.unbind_all("<MouseWheel>")
            canvas.unbind_all("<Button-4>")
            canvas.unbind_all("<Button-5>")

        def _on_mousewheel(event):
            if _can_scroll():
                canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

        canvas.bind("<Enter>", _on_enter)
        canvas.bind("<Leave>", _on_leave)

        body.columnconfigure(0, weight=1)
        self._build_map_card(body)
        self._build_preview_card(body)

    def _build_footer(self):
        c = COLORS

        # 1px divider
        divider = tk.Frame(self.root, bg=c["border"], height=1)
        divider.grid(row=2, column=0, sticky="ew")

        footer_outer = tk.Frame(self.root, bg=c["surface"], padx=16, pady=12)
        footer_outer.grid(row=3, column=0, sticky="ew")
        footer = tk.Frame(footer_outer, bg=c["surface"])
        footer.pack(fill="x")

        # Where "Install to Game" puts the map.
        folder_row = tk.Frame(footer_outer, bg=c["surface"])
        folder_row.pack(fill="x", pady=(10, 0))
        self._tr(tk.Label(folder_row, font=FONT_SMALL, fg=c["text_mute"], bg=c["surface"]),
                 "footer.folder").pack(side="left")
        self.folder_label = tk.Label(folder_row, text=t("footer.detecting"), anchor="w",
                                     font=FONT_SMALL, fg=c["text_dim"], bg=c["surface"])
        self.folder_label.pack(side="left", padx=(6, 10))
        self._tr(HoverButton(folder_row, command=self._browse_folder,
                             font=FONT_SMALL, bg=c["surface_2"], hover_bg=c["info"],
                             fg=c["text"], hover_fg="white",
                             relief="flat", bd=0, highlightthickness=0, cursor="hand2",
                             padx=10, pady=2), "button.change").pack(side="left")

        # The text of this button changes while a map is in the making:
        # see _set_generating.
        self.generate_btn = HoverButton(
            footer, text=t("button.generate"), command=self._generate,
            font=("Segoe UI", 12, "bold"),
            bg=c["primary"], hover_bg=c["primary_h"],
            fg="white", hover_fg="white",
            relief="flat", bd=0, cursor="hand2",
            padx=24, pady=10,
        )
        self.generate_btn.pack(side="left")

        self.install_btn = self._tr(HoverButton(
            footer, command=self._install,
            font=("Segoe UI", 11, "bold"),
            bg=c["surface_2"], hover_bg=c["surface_2"],
            fg=c["text_mute"], hover_fg=c["text_mute"],
            relief="flat", bd=0, cursor="arrow",
            padx=18, pady=10, state="disabled",
        ), "button.install")
        self.install_btn.pack(side="left", padx=(12, 0))

        self.save_btn = self._tr(HoverButton(
            footer, command=self._save_as,
            font=("Segoe UI", 11),
            bg=c["surface_2"], hover_bg=c["surface_2"],
            fg=c["text_mute"], hover_fg=c["text_mute"],
            relief="flat", bd=0, cursor="arrow",
            padx=14, pady=10, state="disabled",
        ), "button.save_as")
        self.save_btn.pack(side="left", padx=(8, 0))

        self.status_label = tk.Label(
            footer, text=t("status.ready"), font=FONT_SMALL,
            fg=c["text_dim"], bg=c["surface"], anchor="e",
        )
        self.status_label.pack(side="right")

    # ------------------------------------------------------------------
    # Cards
    # ------------------------------------------------------------------
    def _build_map_card(self, parent):
        c = COLORS
        card = tk.Frame(parent, bg=c["surface"], padx=18, pady=14,
                        highlightthickness=1, highlightbackground=c["border"])
        card.grid(row=0, column=0, sticky="nsew", pady=(4, 10), padx=(0, 12))

        tabs = tk.Frame(card, bg=c["surface"])
        tabs.pack(fill="x", pady=(0, 12))
        self._tabs: dict = {}
        for key in TABS:
            holder = tk.Frame(tabs, bg=c["surface"])
            holder.pack(side="left", padx=(0, 20))
            button = self._tr(tk.Button(
                holder, command=lambda k=key: self._show_tab(k),
                font=FONT_HEADING, relief="flat", bd=0, highlightthickness=0,
                bg=c["surface"], activebackground=c["surface"],
                activeforeground=c["text"], cursor="hand2", padx=0, pady=2,
            ), f"tab.{key}")
            button.pack()
            line = tk.Frame(holder, height=2, bg=c["surface"])
            line.pack(fill="x")
            self._tabs[key] = (button, line)
        self._tr(tk.Label(tabs, font=FONT_SMALL, fg=c["text_mute"], bg=c["surface"]),
                 "tab.shortcut").pack(side="right")

        self._tab_frames = {key: tk.Frame(card, bg=c["surface"]) for key in TABS}
        self._build_quick(self._tab_frames["quick"])
        self._build_options(self._tab_frames["options"])
        self._build_describe(self._tab_frames["describe"])

    def _show_tab(self, key: str):
        c = COLORS
        self.tab = key
        for name, frame in self._tab_frames.items():
            button, line = self._tabs[name]
            if name == key:
                frame.pack(fill="both", expand=True)
                button.config(fg=c["text"])
                line.config(bg=c["primary"])
            else:
                frame.pack_forget()
                button.config(fg=c["text_dim"])
                line.config(bg=c["surface"])

    def _tr(self, widget, key: str, option: str = "text"):
        """Give a widget the text of a key. A language switch gives it the new text."""
        widget.config(**{option: t(key)})
        self._translated.append((widget, option, key))
        return widget

    def _choice(self, parent, group: str, values, selected, command=None, multiple=False) -> Segmented:
        """Buttons for one choice. Their labels follow the language."""
        values = tuple(values)
        segmented = Segmented(parent, values, selected, command, labels=_labels(group, values), multiple=multiple)
        self._choices.append((segmented, group, values))
        return segmented

    def _row(self, parent, key: str, gap: int = 0) -> tk.Frame:
        """A line of the form: the name of the option, then its control."""
        c = COLORS
        row = tk.Frame(parent, bg=c["surface"])
        row.pack(fill="x", pady=(4 + gap, 4))
        self._tr(tk.Label(row, width=9, anchor="w", font=FONT_SMALL, fg=c["text_dim"], bg=c["surface"]),
                 key).pack(side="left")
        return row

    def _hint(self, row, key: str = "") -> tk.Label:
        """A dim text beside a control. Without a key, the caller sets the text."""
        c = COLORS
        label = tk.Label(row, anchor="w", font=FONT_SMALL, fg=c["text_mute"], bg=c["surface"])
        if key:
            self._tr(label, key)
        label.pack(side="left", padx=(10, 0))
        return label

    def _entry(self, row, variable, width: int, **kwargs) -> tk.Entry:
        """A text field. The frame around it gives the text room and a border."""
        c = COLORS
        holder = tk.Frame(row, bg=c["input"], padx=8, pady=5,
                          highlightthickness=1, highlightbackground=c["border"])
        holder.pack(side="left")
        entry = tk.Entry(
            holder, textvariable=variable, width=width, font=FONT_BODY,
            bg=c["input"], fg=c["text"], insertbackground=c["text"],
            relief="flat", bd=0, highlightthickness=0, **kwargs,
        )
        entry.pack()
        entry.bind("<FocusIn>", lambda _: holder.config(highlightbackground=c["primary"]))
        entry.bind("<FocusOut>", lambda _: holder.config(highlightbackground=c["border"]))
        return entry

    def _cells_check(self) -> str:
        """A check for a box that takes a side in cells: up to three digits."""
        return self.root.register(lambda text: text == "" or (text.isdecimal() and len(text) <= 3))

    def _build_quick(self, frame):
        """The Quick tab: the number of opponents, the size and one button."""
        c = COLORS
        # The note about the next step sits at the bottom of the card.
        self._tr(tk.Label(frame, font=FONT_SMALL, fg=c["text_mute"], bg=c["surface"],
                          wraplength=540, justify="left"), "quick.after").pack(side="bottom", anchor="w", pady=(0, 2))

        self._tr(tk.Label(frame, anchor="w", font=FONT_TITLE, fg=c["text"], bg=c["surface"]),
                 "quick.title").pack(anchor="w", pady=(20, 8))
        self._tr(tk.Label(frame, font=FONT_BODY, fg=c["text_dim"], bg=c["surface"],
                          wraplength=540, justify="left"), "quick.intro").pack(anchor="w")

        self._tr(tk.Label(frame, anchor="w", font=FONT_HEADING, fg=c["text"], bg=c["surface"]),
                 "quick.opponents").pack(anchor="w", pady=(34, 10))
        self.opponents_seg = Segmented(
            frame, list(range(1, MAX_OPPONENTS + 1)), start_opponents(self.config),
            self._on_opponents_changed, font=FONT_CHOICE, padx=18, pady=9,
        )
        self.opponents_seg.pack(anchor="w")
        self.quick_hint = tk.Label(frame, anchor="w", font=FONT_SMALL, fg=c["text_mute"], bg=c["surface"])
        self.quick_hint.pack(anchor="w", pady=(8, 0))

        self._tr(tk.Label(frame, anchor="w", font=FONT_HEADING, fg=c["text"], bg=c["surface"]),
                 "quick.size").pack(anchor="w", pady=(24, 10))
        # Five sizes: less room on each side of a text than for the opponents.
        self.quick_size_seg = Segmented(
            frame, QUICK_SIZES, start_quick_size(self.config), self._on_opponents_changed,
            labels=_labels("size", QUICK_SIZES), font=FONT_CHOICE, padx=11, pady=9,
        )
        self._choices.append((self.quick_size_seg, "size", QUICK_SIZES))
        self.quick_size_seg.pack(anchor="w")
        self.quick_cells_var = tk.StringVar(value=str(start_quick_cells(self.config)))
        self.quick_cells_var.trace_add("write", lambda *_: self._on_opponents_changed())
        # The box for the side shows only for a custom size, on a line of its own.
        self.quick_cells_box = tk.Frame(frame, bg=c["surface"])
        self._entry(self.quick_cells_box, self.quick_cells_var, 5,
                    validate="key", validatecommand=(self._cells_check(), "%P"))
        self._tr(tk.Label(self.quick_cells_box, font=FONT_BODY, fg=c["text_dim"], bg=c["surface"]),
                 "unit.cells").pack(side="left", padx=(6, 0))

        # The same work as the Generate button of the footer, where a person
        # looks first. _set_generating gives both buttons their text.
        self.quick_btn = HoverButton(
            frame, text=t("button.generate"), command=self._generate,
            font=("Segoe UI", 15, "bold"),
            bg=c["primary"], hover_bg=c["primary_h"],
            fg="white", hover_fg="white",
            activebackground=c["primary_h"], activeforeground="white",
            relief="flat", bd=0, highlightthickness=0, cursor="hand2",
            padx=52, pady=16,
        )
        self.quick_btn.pack(anchor="w", pady=(34, 0))

        # What the map on the screen holds. Empty until there is a map.
        self.quick_result = tk.Label(frame, anchor="w", font=FONT_SMALL, fg=c["success"], bg=c["surface"],
                                     wraplength=540, justify="left")
        self.quick_result.pack(anchor="w", pady=(22, 0))

    def _build_options(self, frame):
        c = COLORS
        changed = self._on_options_changed
        defaults = MapOptions()

        row = self._row(frame, "row.name")
        self.name_var = tk.StringVar()
        self.name_var.trace_add("write", lambda *_: changed())
        self._entry(row, self.name_var, 28)
        self.name_hint = self._hint(row)

        row = self._row(frame, "row.players", gap=6)
        self.players_seg = Segmented(row, list(range(2, 9)), defaults.players, changed)
        self.players_seg.pack(side="left")

        row = self._row(frame, "row.theme")
        self.theme_seg = self._choice(row, "theme", THEME_ORDER, defaults.theme, changed)
        self.theme_seg.pack(side="left")

        row = self._row(frame, "row.time")
        self.time_seg = self._choice(row, "time", TIMES, defaults.time_of_day, changed)
        self.time_seg.pack(side="left")

        row = self._row(frame, "row.size")
        self.size_seg = self._choice(row, "size", FORM_SIZES, defaults.size, changed)
        self.size_seg.pack(side="left")
        self.cells_var = tk.StringVar(value=str(DEFAULT_CELLS))
        self.cells_var.trace_add("write", lambda *_: changed())
        # The box for the side shows only for a custom size.
        self.cells_box = tk.Frame(row, bg=c["surface"])
        self._entry(self.cells_box, self.cells_var, 3, validate="key", validatecommand=(self._cells_check(), "%P"))
        self.size_hint = self._hint(row)

        row = self._row(frame, "row.layout")
        self.layout_seg = self._choice(row, "layout", LAYOUTS, defaults.layout, changed)
        self.layout_seg.pack(side="left")
        self.layout_hint = self._hint(row)

        row = self._row(frame, "row.ground", gap=6)
        self.ground_seg = self._choice(row, "ground", GROUNDS, defaults.ground, changed)
        self.ground_seg.pack(side="left")

        row = self._row(frame, "row.middle")
        self.middle_seg = self._choice(row, "middle", MIDDLES, defaults.middle, changed)
        self.middle_seg.pack(side="left")

        row = self._row(frame, "row.edge")
        self.edge_seg = self._choice(row, "edge", EDGES, defaults.edge, changed)
        self.edge_seg.pack(side="left")

        # Two rows of switches: the shape of the land, and what stands on it.
        row = self._row(frame, "row.landscape")
        self.landscape_seg = self._choice(
            row, "switch", LANDSCAPE_SWITCHES,
            [key for key in LANDSCAPE_SWITCHES if getattr(defaults, key)], changed, multiple=True,
        )
        self.landscape_seg.pack(side="left")

        row = self._row(frame, "row.features")
        self.feature_seg = self._choice(
            row, "switch", FEATURE_SWITCHES,
            [key for key in FEATURE_SWITCHES if getattr(defaults, key)], changed, multiple=True,
        )
        self.feature_seg.pack(side="left")

        row = self._row(frame, "row.trees", gap=6)
        self.trees_seg = self._choice(row, "trees", TREE_AMOUNTS, defaults.trees, changed)
        self.trees_seg.pack(side="left")

        # Supply docks and oil derricks for each player, in one row.
        row = self._row(frame, "row.supplies")
        self.supplies_seg = Segmented(row, [1, 2, 3], defaults.supplies, changed)
        self.supplies_seg.pack(side="left")
        self._tr(tk.Label(row, anchor="w", font=FONT_SMALL, fg=c["text_dim"], bg=c["surface"]),
                 "row.oil").pack(side="left", padx=(16, 8))
        self.oil_seg = Segmented(row, [0, 1, 2], defaults.oil, changed)
        self.oil_seg.pack(side="left")
        self._hint(row, "hint.supplies")

        row = self._row(frame, "row.seed", gap=6)
        self.seed_var = tk.StringVar(value=str(defaults.seed))
        self.seed_var.trace_add("write", lambda *_: changed())
        digits = self.root.register(lambda text: text == "" or (text.isdigit() and len(text) <= 10))
        self._entry(row, self.seed_var, 10, validate="key", validatecommand=(digits, "%P"))
        self._tr(HoverButton(row, command=self._new_seed,
                             font=FONT_SMALL, bg=c["surface_2"], hover_bg=c["info"],
                             fg=c["text"], hover_fg="white", relief="flat", bd=0,
                             highlightthickness=0, cursor="hand2", padx=10, pady=4),
                 "button.new_seed").pack(side="left", padx=(8, 0))
        self._hint(row, "hint.seed")

        self._tr(tk.Label(frame, font=FONT_SMALL, fg=c["text_mute"], bg=c["surface"],
                          wraplength=460, justify="left"), "options.note").pack(anchor="w", pady=(14, 0))

    def _build_describe(self, frame):
        c = COLORS
        self._tr(tk.Label(frame, font=FONT_SMALL, fg=c["text_dim"], bg=c["surface"]),
                 "describe.label").pack(anchor="w")
        self.desc_text = tk.Text(frame, height=5, width=40, font=("Segoe UI", 11),
                                 bg=c["input"], fg=c["text"],
                                 insertbackground=c["text"],
                                 relief="flat", bd=0, wrap="word",
                                 padx=12, pady=10,
                                 highlightthickness=1,
                                 highlightbackground=c["border"],
                                 highlightcolor=c["primary"])
        self.desc_text.pack(fill="x", pady=(4, 0))
        # This text follows the language until a person types other words:
        # see _translate_description.
        self.desc_text.insert("1.0", t("describe.default"))

        self._tr(tk.Label(frame, font=FONT_SMALL, fg=c["text_mute"], bg=c["surface"]),
                 "describe.try").pack(anchor="w", pady=(10, 2))
        examples = tk.Frame(frame, bg=c["surface"])
        examples.pack(anchor="w")
        for index, key in enumerate(DESCRIPTION_KEYS[1:]):
            self._tr(HoverButton(examples,
                                 command=lambda k=key: self._set_example(t(k)),
                                 font=FONT_SMALL, bg=c["surface_2"], hover_bg=c["info"],
                                 fg=c["text_dim"], hover_fg="white",
                                 relief="flat", bd=0, highlightthickness=0, cursor="hand2",
                                 padx=10, pady=4), key).grid(row=index // 2, column=index % 2,
                                                             sticky="w", padx=(0, 6), pady=3)

        head = tk.Frame(frame, bg=c["surface"])
        head.pack(fill="x", pady=(18, 0))
        self._tr(tk.Label(head, font=FONT_SMALL, fg=c["text_dim"], bg=c["surface"]),
                 "describe.api_key").pack(side="left")
        self.api_status = tk.Label(head, font=FONT_SMALL, fg=c["warn"], bg=c["surface"])
        self.api_status.pack(side="right")

        api_row = tk.Frame(frame, bg=c["surface"])
        api_row.pack(fill="x", pady=(4, 6))
        self.api_key_var = tk.StringVar(value=self.config.get("api_key", ""))
        self.api_key_var.trace_add("write", lambda *_: self._refresh_api_status())
        self.api_entry = tk.Entry(
            api_row, textvariable=self.api_key_var, show="•",
            font=FONT_MONO, bg=c["input"], fg=c["text"],
            insertbackground=c["text"], relief="flat", bd=0,
            highlightthickness=1, highlightbackground=c["border"],
            highlightcolor=c["primary"],
        )
        self.api_entry.pack(side="left", fill="x", expand=True,
                            ipady=8, padx=(0, 8))
        self._tr(HoverButton(api_row, command=self._save_api_key,
                             font=FONT_BODY, bg=c["surface_2"], hover_bg=c["info"],
                             fg=c["text"], hover_fg="white",
                             relief="flat", bd=0, highlightthickness=0, cursor="hand2",
                             padx=18, pady=7), "button.save").pack(side="left")

        self._tr(tk.Label(frame, font=FONT_SMALL, fg=c["text_mute"], bg=c["surface"],
                          wraplength=460, justify="left"), "describe.note").pack(anchor="w")

    def _build_preview_card(self, parent):
        c = COLORS
        card = tk.Frame(parent, bg=c["surface"], padx=18, pady=14,
                        highlightthickness=1, highlightbackground=c["border"])
        card.grid(row=0, column=1, sticky="nsew", pady=(4, 10))

        head = tk.Frame(card, bg=c["surface"])
        head.pack(fill="x", pady=(2, 10))
        self._tr(tk.Label(head, font=FONT_HEADING, fg=c["text"], bg=c["surface"]),
                 "preview.title").pack(side="left")
        # The legend: the marks have the colours of the marks on the map.
        for mark, colour, key in reversed((
            ("●", c["primary"], "legend.start"),
            ("■", "#ffd21f", "legend.supply"),
            ("◆", c["info"], "legend.tech"),
        )):
            self._tr(tk.Label(head, font=FONT_SMALL, fg=c["text_mute"], bg=c["surface"]),
                     key).pack(side="right")
            tk.Label(head, text=mark, font=FONT_SMALL, fg=colour,
                     bg=c["surface"]).pack(side="right", padx=(12, 3))

        self.canvas = tk.Canvas(card, width=PREVIEW_PIXELS, height=PREVIEW_PIXELS,
                                bg=c["input"], highlightthickness=1,
                                highlightbackground=c["border"], bd=0)
        self.canvas.pack()
        self._placeholder = self.canvas.create_text(
            PREVIEW_PIXELS // 2, PREVIEW_PIXELS // 2, text=t("preview.empty"),
            fill=c["text_mute"], font=FONT_SMALL, justify="center")

        info_wrap = tk.Frame(card, bg=c["input"], padx=12, pady=10,
                             highlightthickness=1,
                             highlightbackground=c["border"])
        info_wrap.pack(fill="both", expand=True, pady=(10, 0))
        self.info_text = tk.Text(info_wrap, font=("Consolas", 9),
                                 bg=c["input"], fg=c["text"], relief="flat",
                                 wrap="word", bd=0, state="disabled",
                                 height=14, width=INFO_COLUMNS, highlightthickness=0)
        self.info_text.pack(fill="both", expand=True)
        self.info_text.tag_configure("good", foreground=c["success"])
        self.info_text.tag_configure("bad", foreground=c["primary"])
        self.info_text.tag_configure("dim", foreground=c["text_mute"])
        self._show_empty_info()

    def _show_empty_info(self) -> None:
        """The info panel before the first map."""
        self._set_info([t("info.empty.title"), "", t("info.empty.body")], dim=True)

    # ------------------------------------------------------------------
    # Options
    # ------------------------------------------------------------------
    def _read_options(self) -> MapOptions:
        """The choices of the form."""
        switches = self.landscape_seg.get() | self.feature_seg.get()
        size = self.size_seg.get()
        return MapOptions(
            name=self.name_var.get().strip(),
            players=self.players_seg.get(),
            theme=self.theme_seg.get(),
            time_of_day=self.time_seg.get(),
            size=size if size in SIZES else "medium",
            cells=read_cells(self.cells_var.get()) if size == "custom" else 0,
            layout=self.layout_seg.get(),
            ground=self.ground_seg.get(),
            middle=self.middle_seg.get(),
            edge=self.edge_seg.get(),
            trees=self.trees_seg.get(),
            supplies=self.supplies_seg.get(),
            oil=self.oil_seg.get(),
            seed=min(int(self.seed_var.get() or 1), MAX_SEED),
            **{key: key in switches for key in LANDSCAPE_SWITCHES + FEATURE_SWITCHES},
        )

    def _apply_options(self, options: MapOptions) -> None:
        """Put choices in the form."""
        self._loading = True
        self.name_var.set(options.name)
        self.players_seg.set(options.players)
        self.theme_seg.set(options.theme)
        self.time_seg.set(options.time_of_day)
        self.size_seg.set("custom" if options.cells else options.size)
        if options.cells:
            self.cells_var.set(str(options.cells))
        self.layout_seg.set(options.layout)
        self.ground_seg.set(options.ground)
        self.middle_seg.set(options.middle)
        self.edge_seg.set(options.edge)
        self.landscape_seg.set([key for key in LANDSCAPE_SWITCHES if getattr(options, key)])
        self.feature_seg.set([key for key in FEATURE_SWITCHES if getattr(options, key)])
        self.trees_seg.set(options.trees)
        self.supplies_seg.set(options.supplies)
        self.oil_seg.set(options.oil)
        self.seed_var.set(str(options.seed))
        self._loading = False
        self._on_options_changed(by_person=False)

    def _on_options_changed(self, by_person: bool = True) -> None:
        if getattr(self, "_loading", True):
            return
        players = self.players_seg.get()
        # Corners and sides need 2 or 4 players. Other numbers go on a circle.
        boxed = players in (2, 4)
        for value in ("corners", "sides"):
            self.layout_seg.set_enabled(value, boxed)
        if not boxed and self.layout_seg.get() in ("corners", "sides"):
            self.layout_seg.set("auto")
        self.layout_hint.config(text="" if boxed else t("hint.layout_players"))

        options = self._read_options()
        self.name_hint.config(
            text="" if options.name else t("hint.name_empty", name=auto_name(options, get_language())))
        custom = self.size_seg.get() == "custom"
        self._show_box(self.cells_box, custom, side="left", padx=(10, 0), before=self.size_hint)
        if custom:
            low, high = cell_range(players)
            side = valid_cells(players, options.cells)
            self.size_hint.config(text=t("hint.size_custom", low=low, high=high))
        else:
            width, height = scaled_size(players, SIZE_WORDS[options.size])
            self.size_hint.config(text=t("hint.size_cells", width=width, height=height))
        if by_person and self._generating:
            self._edited_while_generating = True
        if by_person and self.current_map is not None and self.tab == "options":
            self._set_status("status.options_changed", COLORS["warn"])

    def _new_seed(self):
        self.seed_var.set(str(random.randint(1, 99999)))

    @staticmethod
    def _show_box(box: tk.Frame, show: bool, **place) -> None:
        """Show or hide the box for the side of a custom map. ``place`` holds the options of pack."""
        if show and not box.winfo_manager():
            box.pack(**place)
        elif not show and box.winfo_manager():
            box.pack_forget()

    def _on_opponents_changed(self) -> None:
        """The hint of the Quick tab: the number of players and the size."""
        players = self.opponents_seg.get() + 1
        size = self.quick_size_seg.get()
        if hasattr(self, "quick_btn"):
            self._show_box(self.quick_cells_box, size == "custom", anchor="w", pady=(10, 0), before=self.quick_btn)
        if size == "custom":
            low, high = cell_range(players)
            side = valid_cells(players, read_cells(self.quick_cells_var.get()))
            self.quick_hint.config(text=t(
                "quick.players_custom", players=players, width=side, height=side, low=low, high=high))
        elif size in SIZE_WORDS:
            width, height = scaled_size(players, SIZE_WORDS[size])
            self.quick_hint.config(text=t("quick.players_cells", players=players, width=width, height=height))
        else:
            self.quick_hint.config(text=t("quick.players", players=players))

    def _quick_options(self, seed: Optional[int] = None) -> MapOptions:
        """Random choices for the number of opponents of the Quick tab.

        Without a seed, each call gives other choices. The map gets a name in
        the language of the window. The name is not the name of a map in the
        maps folder of the game, so Install to Game does not replace a map.
        """
        return random_options(
            self.opponents_seg.get() + 1, seed=seed, language=get_language(), taken=self._installed_names(),
            size=self.quick_size_seg.get(),
            cells=read_cells(self.quick_cells_var.get()) if self.quick_size_seg.get() == "custom" else 0,
        )

    def _installed_names(self) -> list:
        """The names of the maps in the maps folder of the game. Empty if there is no folder."""
        if not self._folder:
            return []
        try:
            return get_installed_maps(Path(self._folder))
        except OSError:
            return []

    # ------------------------------------------------------------------
    # Language
    # ------------------------------------------------------------------
    def _on_language(self) -> None:
        """The person chose a language with the switch in the header."""
        code = self.language_seg.get()
        if code == get_language():
            return
        i18n.set_language(code)
        self.config["language"] = code
        self._save_config()
        self._refresh_texts()

    def _refresh_texts(self) -> None:
        """Write every text of the window again, in the current language.

        Only the texts change. The choices, the description, the map, the
        preview and the status stay.
        """
        self.root.title(t("app.title"))
        for widget, option, key in self._translated:
            widget.config(**{option: t(key)})
        for segmented, group, values in self._choices:
            segmented.set_labels(_labels(group, values))
        self._set_generating(self._generating)
        self._on_opponents_changed()
        self._on_options_changed(by_person=False)       # the hints of the form
        self._refresh_api_status()
        self._show_folder(self._folder)
        self._translate_description()
        key, values, color = self._status
        if key == "status.error" and self._error is not None:
            values = {"error": _error_text(self._error)}
        self._set_status(key, color, **values)
        if self.current_map is None:
            if self._placeholder is not None:
                self.canvas.itemconfigure(self._placeholder, text=t("preview.empty"))
            self._show_empty_info()
        else:
            self._set_info(_describe(self.generated, self.current_map, self.current_map_name))
        self._show_quick_result()

    def _translate_description(self) -> None:
        """Put the description in the current language, if it is a text of the program.

        The text at the start and the examples exist in each language. Words
        that a person typed stay as they are.
        """
        current = self.desc_text.get("1.0", "end").strip()
        for key in DESCRIPTION_KEYS:
            if any(texts.get(key) == current for texts in i18n.TEXTS.values()):
                if current != t(key):
                    self._set_example(t(key))
                return

    # ------------------------------------------------------------------
    # Behavior
    # ------------------------------------------------------------------
    def _set_example(self, text: str):
        self.desc_text.delete("1.0", "end")
        self.desc_text.insert("1.0", text)

    def _save_api_key(self):
        self.config["api_key"] = self.api_key_var.get().strip()
        if self._save_config():
            self._set_status("status.api_saved", COLORS["success"])
        else:
            self._set_status("status.api_not_saved", COLORS["warn"])
        self._refresh_api_status()

    def _save_config(self) -> bool:
        try:
            save_config(self.config)
        except OSError:
            return False    # a home folder that cannot be written must not stop the work
        return True

    def _refresh_api_status(self):
        if (self.api_key_var.get() or "").strip():
            self.api_status.config(text=t("describe.api_on"), fg=COLORS["success"])
        else:
            self.api_status.config(text=t("describe.api_off"), fg=COLORS["warn"])

    def _browse_folder(self):
        folder = filedialog.askdirectory(title=t("dialog.folder.title"))
        if folder:
            self.config["maps_folder"] = folder
            self._save_config()
            self._show_folder(folder)

    def _update_maps_folder(self):
        custom = self.config.get("maps_folder")
        if custom and Path(custom).exists():
            self._show_folder(custom)
            return
        detected = get_zh_maps_folder()
        self._show_folder(str(detected) if detected else None)

    def _show_folder(self, folder: Optional[str]) -> None:
        """Show the maps folder of the game, or that there is none."""
        self._folder = folder
        if folder:
            self.folder_label.config(text=_short_path(folder), fg=COLORS["text_dim"])
        else:
            self.folder_label.config(text=t("footer.not_found"), fg=COLORS["warn"])

    def _set_status(self, key: str, color: str = None, **values):
        """Show a status text. ``key`` is a key of i18n, ``values`` fill its places."""
        self._status = (key, values, color)
        self.status_label.config(text=t(key, **values), fg=color or COLORS["text_dim"])
        self.root.update_idletasks()

    def _set_generating(self, busy: bool) -> None:
        """Both Generate buttons say whether a map is in the making."""
        self._generating = busy
        for button in (self.generate_btn, self.quick_btn):
            button.config(state="disabled" if busy else "normal",
                          text=t("button.generating" if busy else "button.generate"))

    def _make_job(self, quick_seed: Optional[int] = None) -> Optional[tuple]:
        """The work for the tab that shows. None if there is nothing to make.

        The result is ("options", MapOptions) or ("describe", text, API key).
        The Quick tab and the keyword mode put their choices in the form of
        the Options tab first. So the form always shows what the map is made
        of, and a person can change one choice there and generate again.
        ``quick_seed`` fixes the choices of the Quick tab (tests, screenshots).
        """
        if self.tab == "describe":
            description = self.desc_text.get("1.0", "end").strip()
            if not description:
                messagebox.showwarning(t("dialog.empty.title"), t("dialog.empty.body"))
                return None
            api_key = self.api_key_var.get().strip()
            if api_key:
                return ("describe", description, api_key)
            self._apply_options(options_from_text(description))
        elif self.tab == "quick":
            self._apply_options(self._quick_options(quick_seed))
        return ("options", self._read_options())

    def _generate(self, quick_seed: Optional[int] = None):
        """The Generate buttons: start a map for the tab that shows."""
        if self._generating:
            return
        job = self._make_job(quick_seed)
        if job is None:
            return
        if job[0] == "options":
            self.config["options"] = job[1].to_dict()
        self.config["opponents"] = self.opponents_seg.get()
        self.config["quick_size"] = self.quick_size_seg.get()
        self.config["quick_cells"] = read_cells(self.quick_cells_var.get())
        self._save_config()

        self._pending_options = job[1] if job[0] == "options" else None
        self._edited_while_generating = False
        self._started = time.monotonic()
        self._shown_seconds = 0
        self._set_generating(True)
        self._set_status("status.creating", COLORS["warn"])

        thread = threading.Thread(target=self._generate_worker, args=(job, get_language()), daemon=True)
        thread.start()
        self.root.after(100, self._poll_result)

    def _generate_worker(self, job: tuple, language: str = "en"):
        """Runs in a thread: no Tk calls here.

        ``language`` is the language of the name of a map that has no name.
        """
        try:
            if job[0] == "options":
                generated = build_map(spec_from_options(job[1], language))
            else:
                from cnc_zh_map_maker.ai_generator import DEFAULT_MODEL, generate
                model = self.config.get("model") or DEFAULT_MODEL
                generated = generate(job[1], job[2], model)
            temp_dir = Path(tempfile.mkdtemp(prefix="zhmap_"))
            save_map(generated.map_file, generated.name, temp_dir)
            self._results.put(("ok", (generated, temp_dir)))
        except Exception as e:
            self._results.put(("error", e))

    def _poll_result(self):
        try:
            kind, payload = self._results.get_nowait()
        except queue.Empty:
            # A large map takes some seconds: the status line counts them.
            seconds = int(time.monotonic() - self._started)
            if seconds >= 2 and seconds != self._shown_seconds:
                self._shown_seconds = seconds
                self._set_status("status.creating_time", COLORS["warn"], seconds=seconds)
            self.root.after(100, self._poll_result)
            return
        if kind == "ok":
            generated, temp_dir = payload
            if self.temp_dir is not None:
                shutil.rmtree(self.temp_dir, ignore_errors=True)    # the map before this one
            self.generated = generated
            self.current_map = generated.map_file
            self.current_map_name = generated.name
            self.temp_dir = temp_dir
            self._map_options = self._pending_options
            self._on_generate_success()
        else:
            self._on_generate_error(payload)

    def _on_generate_success(self):
        c = COLORS
        self._set_generating(False)
        if self._edited_while_generating and self.tab == "options":
            self._set_status("status.options_changed", c["warn"])
        else:
            self._set_status("status.created", c["success"], name=self.current_map_name)

        self.install_btn.config(state="normal", cursor="hand2")
        self.install_btn.set_palette(bg=c["success"], hover_bg=c["success_h"],
                                     fg="white", hover_fg="white")
        self.save_btn.config(state="normal", cursor="hand2")
        self.save_btn.set_palette(bg=c["surface_2"], hover_bg=c["info"],
                                  fg=c["text"], hover_fg="white")

        self._update_preview()
        self._show_quick_result()

    def _on_generate_error(self, error: BaseException):
        self._error = error
        self._set_generating(False)
        text = _error_text(error)
        self._set_status("status.error", COLORS["primary"], error=text)
        messagebox.showerror(t("dialog.error.title"), text)

    def _show_quick_result(self) -> None:
        """The Quick tab says what the map on the screen holds."""
        if self.current_map is None:
            self.quick_result.config(text="")
            return
        self.quick_result.config(text=t("quick.result", summary=self._map_summary()))

    def _map_summary(self) -> str:
        """The name of the map and its main choices, in one sentence."""
        options = self._map_options
        if options is None:
            return self.current_map_name
        parts = [
            f"{self.current_map_name}: {value_label('theme', options.theme)}, "
            f"{value_label('time', options.time_of_day)}.",
            f"{t('row.middle')}: {value_label('middle', options.middle)}.",
            f"{t('row.edge')}: {value_label('edge', options.edge)}.",
        ]
        switches = [
            value_label("switch", key)
            for key in LANDSCAPE_SWITCHES + FEATURE_SWITCHES if getattr(options, key)
        ]
        if switches:
            parts.append(", ".join(switches) + ".")
        return " ".join(parts)

    def _update_preview(self):
        if self.current_map is None:
            return
        c = COLORS
        mf = self.current_map
        hm = mf.height_map
        size = PREVIEW_PIXELS

        self.canvas.delete("all")
        self._placeholder = None
        img = tk.PhotoImage(width=size, height=size)
        for y, row in enumerate(render_preview(mf, size)):
            img.put("{" + " ".join(f"#{r:02x}{g:02x}{b:02x}" for r, g, b in row) + "}", to=(0, y))
        self.canvas.create_image(0, 0, anchor="nw", image=img)
        self._preview_image = img

        def to_canvas(obj):
            # World units to pixels. North is at the top of the picture.
            px = obj.x / 10.0 / max(1, hm.playable_width) * size
            py = size - obj.y / 10.0 / max(1, hm.playable_height) * size
            return px, py

        for obj in mf.objects:
            if obj.is_waypoint:
                continue
            px, py = to_canvas(obj)
            if obj.name == "SupplyDock":
                self.canvas.create_rectangle(px - 4, py - 3, px + 4, py + 3,
                                             fill="#ffd21f", outline="#1a1f29")
            elif obj.name.startswith("Tech"):
                self.canvas.create_polygon(px, py - 5, px + 5, py, px, py + 5, px - 5, py,
                                           fill="#60a5fa", outline="#1a1f29")
        for obj in mf.waypoints:
            name = obj.waypoint_name
            if name.startswith("Player_") and name.endswith("_Start"):
                px, py = to_canvas(obj)
                self.canvas.create_oval(px - 8, py - 8, px + 8, py + 8,
                                        fill=c["primary"], outline="white", width=2)
                self.canvas.create_text(px, py, text=name[7:-6], fill="white",
                                        font=("Segoe UI", 8, "bold"))

        self._set_info(_describe(self.generated, mf, self.current_map_name))

    def _set_info(self, lines: list[str], dim: bool = False) -> None:
        """Show lines in the info panel. A check mark is green, a cross is red."""
        self.info_text.config(state="normal")
        self.info_text.delete("1.0", "end")
        for line in lines:
            tag = "dim" if dim else "good" if line.startswith("✓") else "bad" if line.startswith("✗") else ()
            self.info_text.insert("end", line + "\n", tag)
        self.info_text.config(state="disabled")

    def _install(self):
        if self.current_map is None or self.temp_dir is None:
            return

        maps_folder = None
        custom = self.config.get("maps_folder")
        if custom:
            maps_folder = Path(custom)
        else:
            maps_folder = get_zh_maps_folder()

        if maps_folder is None:
            if messagebox.askyesno(t("dialog.no_folder.title"), t("dialog.no_folder.body")):
                self._browse_folder()
                folder_str = self.config.get("maps_folder")
                if folder_str:
                    maps_folder = Path(folder_str)

        if maps_folder is None:
            return

        try:
            if (maps_folder / self.current_map_name).exists() and not messagebox.askyesno(
                t("dialog.replace.title"), t("dialog.replace.body", name=self.current_map_name),
            ):
                return
            map_path = self.temp_dir / self.current_map_name / f"{self.current_map_name}.map"
            dest = install_map(map_path, maps_folder)
            self._set_status("status.installed", COLORS["success"], folder=dest.name)
            messagebox.showinfo(
                t("dialog.installed.title"),
                t("dialog.installed.body", name=self.current_map_name, path=dest),
            )
        except Exception as e:
            messagebox.showerror(t("dialog.install_error.title"), str(e))

    def _save_as(self):
        if self.current_map is None:
            return
        folder = filedialog.askdirectory(title=t("dialog.save.title"))
        if not folder:
            return

        path = save_map(self.current_map, self.current_map_name, folder)
        self._set_status("status.saved", COLORS["success"], path=path.parent)

    def run(self):
        self.root.mainloop()


def _short_path(path: str, limit: int = 70) -> str:
    """A path that fits in the label: the start is cut, the end stays."""
    return path if len(path) <= limit else "…" + path[-(limit - 1):]


def _issue_text(issue) -> str:
    """The text of one finding of the checks, in the current language.

    The English window shows the full message of the validator. Another
    language shows the text for the code of the finding, if i18n has one.
    """
    key = f"issue.{issue.code}"
    if get_language() != "en" and has_text(key):
        return t(key)
    return issue.message


def _error_text(error: BaseException) -> str:
    """Why a map was not made, in the current language.

    An error of the AI mode has a code, and i18n has a text for each code.
    Another error shows its own words in a sentence of the current language.
    """
    code = getattr(error, "code", "")
    key = f"error.{code}"
    if isinstance(code, str) and code and has_text(key):
        return t(key, **getattr(error, "values", {}))
    return t("error.unknown", error=str(error) or type(error).__name__)


def _repair_text(repair: str) -> str:
    """The text of one repair of the generator, in the current language."""
    return t(f"repair.{REPAIRS.index(repair)}") if repair in REPAIRS else repair


def _describe(generated: Optional[GeneratedMap], mf: MapFile, name: str) -> list[str]:
    """Lines of the info panel: what the map holds and what the checks found.

    A line that starts with a check mark or a cross gets a colour in the panel.
    """
    hm = mf.height_map
    lines = [name, t("info.players", players=mf.num_start_positions,
                     width=hm.playable_width, height=hm.playable_height)]
    if generated is not None:
        theme = value_label("theme", generated.spec.theme).lower()
        lines.append(f"{theme}, {value_label('time', generated.spec.time_of_day).lower()}")
    lines.append("")

    issues = generated.issues if generated is not None else []
    errors = [issue for issue in issues if issue.is_error]
    warnings = [issue for issue in issues if not issue.is_error]
    if errors:
        lines.append(t("info.errors", count=len(errors)))
    elif warnings:
        lines.append(t("info.warnings", count=len(warnings)))
    else:
        lines.append(t("info.valid"))
    notes = [_issue_text(issue) for issue in errors + warnings]
    if generated is not None:
        notes += [t("info.repair", text=_repair_text(repair)) for repair in generated.repairs]
        notes += [t("info.note", text=note) for note in generated.spec.notes]
    notes = list(dict.fromkeys(notes))      # a text that comes twice shows one time
    for note in notes[:3]:
        lines.append(f"  • {note[:100]}")
    if len(notes) > 3:
        lines.append(f"  • {t('info.more', count=len(notes) - 3)}")
    # Water areas are not areas for the computer player.
    areas = sum(1 for trigger in mf.polygon_triggers if not (trigger.is_water or trigger.is_river))
    lines.append(t("info.computer", links=len(mf.waypoint_links), areas=areas))

    counts: dict[str, int] = {}
    for obj in mf.objects:
        category = "" if obj.is_waypoint else _categorize_object(obj.name, obj.flags)
        if category:
            counts[category] = counts.get(category, 0) + 1
    lines += ["", t("info.objects", count=sum(counts.values()))]
    for category in CATEGORIES:
        if counts.get(category):
            lines.append(f"  • {t(category)}: {counts[category]}")
    return lines


def _categorize_object(type_name: str, flags: int = 0) -> str:
    """The kind of an object for the info panel: a key of CATEGORIES.

    Empty for an object that the panel does not count: a sound, and the
    second point of a road piece or of a bridge (the first point counts).
    """
    if flags & _PIECE_END:
        return ""
    if flags & _PIECE_START:
        return "category.roads"
    name = type_name.lower()
    if name.startswith(("amb_", "ambient")):
        return ""
    if name.startswith(("tree", "bush", "rock", "boulder")):
        return "category.nature"
    if name.startswith("tech"):
        return "category.tech"
    if name == "supplydock":
        return "category.docks"
    if name.startswith("supply"):
        return "category.piles"
    return "category.buildings"


SELF_TEST_OPTIONS = MapOptions(players=4, theme="desert", middle="plateau", chokepoints=True, village=True)
# The Quick tab in the self test: 3 opponents and a fixed seed, so each run
# makes the same map.
SELF_TEST_OPPONENTS = 3
SELF_TEST_QUICK_SEED = 2026


def _make_map_now(app: MapMakerApp, job: tuple) -> None:
    """Do the work of the Generate button in this thread, and show the map."""
    app._pending_options = job[1] if job[0] == "options" else None
    app._generate_worker(job, get_language())
    kind, payload = app._results.get_nowait()
    if kind != "ok":
        raise RuntimeError(_error_text(payload))
    app._results.put((kind, payload))
    app._poll_result()
    app.root.update()


def _visible_texts(app: MapMakerApp) -> list[str]:
    """Texts of the window that a language switch must change."""
    return [
        app.root.title(),
        str(app.generate_btn["text"]),
        str(app.quick_btn["text"]),
        str(app.install_btn["text"]),
        str(app.status_label["text"]),
        str(app.quick_hint["text"]),
        app.info_text.get("1.0", "end"),
    ] + [str(button["text"]) for button, _ in app._tabs.values()]


def _language_switch_works(app: MapMakerApp) -> bool:
    """Change the language and change it back: the texts follow and the map stays.

    This check does not use the switch of the header, because that switch
    saves the choice. The self test must not change the settings of a person.
    """
    start = get_language()
    other = next(code for code in LANGUAGES if code != start)
    current_map, before = app.current_map, _visible_texts(app)
    try:
        i18n.set_language(other)
        app._refresh_texts()
        app.root.update()
        changed = all(old != new for old, new in zip(before, _visible_texts(app)))
        kept = app.current_map is current_map and current_map is not None
    finally:
        i18n.set_language(start)
        app._refresh_texts()
        app.root.update()
    return changed and kept and _visible_texts(app) == before


def self_test(out_dir: Path) -> dict:
    """Check that the program works on this machine. Needs no network.

    The check makes the window without showing it, makes a map with the code
    behind the Generate button, saves the map and reads it back. Then it
    changes the language and makes a map with the Quick tab. The result goes
    to ``self-test.json`` in ``out_dir``, because the Windows program has no
    console to print to. The check does not save settings.
    """
    report: dict = {"ok": False, "python": sys.version.split()[0]}
    app = None
    try:
        import anthropic  # AI mode needs the SDK inside the program

        from cnc_zh_map_maker.validate import validate_map

        report["anthropic"] = anthropic.__version__
        app = MapMakerApp()
        app.root.withdraw()
        report["tk"] = str(app.root.tk.call("info", "patchlevel"))
        report["language"] = get_language()
        report["languages"] = list(LANGUAGES)
        report["icon"] = app.icon_file.name if app.icon_file else None
        report["quick_tab"] = TABS[0] == "quick" and next(iter(app._tabs)) == "quick"

        app._show_tab("options")
        app._apply_options(SELF_TEST_OPTIONS)
        report["form"] = app._read_options() == SELF_TEST_OPTIONS
        _make_map_now(app, app._make_job())

        saved = save_map(app.current_map, app.current_map_name, out_dir)
        issues = validate_map(MapFile.from_file(saved))
        report["map"] = saved.name
        report["players"] = app.current_map.num_start_positions
        report["errors"] = [str(issue) for issue in issues if issue.is_error]
        report["warnings"] = [str(issue) for issue in issues if not issue.is_error]
        report["repairs"] = list(app.generated.repairs)
        report["preview"] = saved.with_suffix(".tga").is_file()

        report["language_switch"] = _language_switch_works(app)

        # The Quick tab: the program chooses, and the Options tab shows the choices.
        app._show_tab("quick")
        app.opponents_seg.set(SELF_TEST_OPPONENTS)
        app.quick_size_seg.set("random")
        chosen = app._quick_options(SELF_TEST_QUICK_SEED)
        job = app._make_job(quick_seed=SELF_TEST_QUICK_SEED)
        _make_map_now(app, job)
        saved = save_map(app.current_map, app.current_map_name, out_dir / "quick")
        issues = validate_map(MapFile.from_file(saved))
        quick = {
            "seed": SELF_TEST_QUICK_SEED,
            "options": job[1].to_dict(),
            "form": job[1] == chosen == app._read_options(),
            "map": saved.name,
            "players": app.current_map.num_start_positions,
            "errors": [str(issue) for issue in issues if issue.is_error],
            "warnings": [str(issue) for issue in issues if not issue.is_error],
            "repairs": list(app.generated.repairs),
            "preview": saved.with_suffix(".tga").is_file(),
        }
        report["quick"] = quick

        report["ok"] = bool(
            not report["errors"] and report["preview"] and report["form"]
            and report["quick_tab"] and report["language_switch"]
            and not quick["errors"] and quick["preview"] and quick["form"]
            and quick["players"] == SELF_TEST_OPPONENTS + 1
            # The Windows program must carry its icon.
            and (report["icon"] is not None or not getattr(sys, "frozen", False))
        )
    except Exception:
        report["error"] = traceback.format_exc()
    finally:
        if app is not None:
            if app.temp_dir is not None:
                shutil.rmtree(app.temp_dir, ignore_errors=True)
            try:
                app.root.destroy()
            except tk.TclError:
                pass
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "self-test.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def close_splash() -> bool:
    """Close the start picture of the Windows program (build_exe.py --splash).

    The picture shows from the click until the window is ready. A run from
    the source has no picture. Return True if a picture was closed.
    """
    try:
        import pyi_splash  # only inside a PyInstaller build with --splash
    except ImportError:
        return False
    try:
        pyi_splash.close()
    except Exception:
        return False
    return True


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--self-test":
        close_splash()
        sys.exit(0 if self_test(Path(sys.argv[2]))["ok"] else 1)
    app = MapMakerApp()
    # The window shows when the main loop starts: close the picture then.
    app.root.after(0, close_splash)
    app.run()


if __name__ == "__main__":
    main()
