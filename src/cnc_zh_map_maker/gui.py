"""Tkinter GUI for C&C Generals Zero Hour Map Maker.

Layout: header / body / action footer. The body has the map form on the left
and the preview on the right. The form has two tabs:

- Options: a person picks players, theme, terrain and objects. No AI.
- Describe in words: keywords set the options; with an API key, Claude
  designs the map.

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
import tkinter as tk
import traceback
from tkinter import ttk, messagebox, filedialog
from pathlib import Path
from typing import Optional

from cnc_zh_map_maker.builder import save_map
from cnc_zh_map_maker.generator import (
    GROUNDS,
    LAYOUTS,
    MIDDLES,
    SIZE_WORDS,
    SIZES,
    TIMES,
    TREE_AMOUNTS,
    GeneratedMap,
    MapOptions,
    auto_name,
    build_map,
    options_from_text,
    scaled_size,
    spec_from_options,
)
from cnc_zh_map_maker.installer import get_zh_maps_folder, install_map
from cnc_zh_map_maker.map_file import MapFile
from cnc_zh_map_maker.preview import render_preview

PREVIEW_PIXELS = 320
INFO_COLUMNS = 40         # the width of the info panel, in characters

# The themes in the order of the form.
THEME_ORDER = ("grass", "desert", "snow", "sand", "dirt", "rock", "mud", "urban")
# The switches of the Features row: fields of MapOptions that are on or off.
# The switch for ``center_tech`` sits in the Middle row.
FEATURE_SWITCHES = ("chokepoints", "forests", "rocks", "village")


CONFIG_FILE = Path.home() / ".cnc-zh-map-maker.json"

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
FONT_HEADING = ("Segoe UI", 11, "bold")
FONT_BODY    = ("Segoe UI", 10)
FONT_SMALL   = ("Segoe UI", 9)
FONT_MONO    = ("Consolas", 10)


def load_config() -> dict:
    if CONFIG_FILE.exists():
        try:
            return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def save_config(config: dict) -> None:
    CONFIG_FILE.write_text(json.dumps(config, indent=2), encoding="utf-8")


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

    def __init__(self, master, values, selected, command=None, labels=None, multiple=False):
        c = COLORS
        super().__init__(master, bg=c["surface"])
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
                font=FONT_SMALL, relief="flat", bd=0, highlightthickness=0,
                padx=8, pady=4, cursor="hand2",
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
        self.root = tk.Tk()
        self.root.title("C&C Zero Hour — Map Maker")
        self.root.configure(bg=COLORS["bg"])
        self._set_geometry(1040, 830, min_width=980, min_height=560)

        self.config = load_config()
        self.current_map: Optional[MapFile] = None
        self.current_map_name: str = ""
        self.generated: Optional[GeneratedMap] = None
        self.temp_dir: Optional[Path] = None
        self.tab = "options"
        self._preview_image = None
        # The worker thread puts its result here. Only the main thread may
        # call Tk, so the main thread polls this queue.
        self._results: queue.Queue = queue.Queue()

        self._setup_styles()
        self._build_ui()
        self._apply_options(MapOptions.from_dict(self.config.get("options")))
        self._show_tab("describe" if self.config.get("tab") == "describe" else "options")
        self._update_maps_folder()
        self._refresh_api_status()

        self.root.bind("<Control-Return>", lambda _: self._generate())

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

        tk.Label(title_row, text="ZH Map Maker", font=FONT_DISPLAY,
                 fg=c["primary"], bg=c["bg"]).pack(side="left")
        tk.Label(title_row,
                 text="Skirmish maps for C&C Generals: Zero Hour",
                 font=FONT_SMALL, fg=c["text_dim"], bg=c["bg"]).pack(
            side="left", padx=(14, 0), pady=(12, 0))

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
        tk.Label(folder_row, text="Zero Hour maps folder:", font=FONT_SMALL,
                 fg=c["text_mute"], bg=c["surface"]).pack(side="left")
        self.folder_label = tk.Label(folder_row, text="Detecting…", anchor="w",
                                     font=FONT_SMALL, fg=c["text_dim"], bg=c["surface"])
        self.folder_label.pack(side="left", padx=(6, 10))
        HoverButton(folder_row, text="Change…", command=self._browse_folder,
                    font=FONT_SMALL, bg=c["surface_2"], hover_bg=c["info"],
                    fg=c["text"], hover_fg="white",
                    relief="flat", bd=0, highlightthickness=0, cursor="hand2",
                    padx=10, pady=2).pack(side="left")

        self.generate_btn = HoverButton(
            footer, text="Generate Map", command=self._generate,
            font=("Segoe UI", 12, "bold"),
            bg=c["primary"], hover_bg=c["primary_h"],
            fg="white", hover_fg="white",
            relief="flat", bd=0, cursor="hand2",
            padx=24, pady=10,
        )
        self.generate_btn.pack(side="left")

        self.install_btn = HoverButton(
            footer, text="Install to Game", command=self._install,
            font=("Segoe UI", 11, "bold"),
            bg=c["surface_2"], hover_bg=c["surface_2"],
            fg=c["text_mute"], hover_fg=c["text_mute"],
            relief="flat", bd=0, cursor="arrow",
            padx=18, pady=10, state="disabled",
        )
        self.install_btn.pack(side="left", padx=(12, 0))

        self.save_btn = HoverButton(
            footer, text="Save As…", command=self._save_as,
            font=("Segoe UI", 11),
            bg=c["surface_2"], hover_bg=c["surface_2"],
            fg=c["text_mute"], hover_fg=c["text_mute"],
            relief="flat", bd=0, cursor="arrow",
            padx=14, pady=10, state="disabled",
        )
        self.save_btn.pack(side="left", padx=(8, 0))

        self.status_label = tk.Label(
            footer, text="Ready", font=FONT_SMALL,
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
        for key, text in (("options", "Options"), ("describe", "Describe in words")):
            holder = tk.Frame(tabs, bg=c["surface"])
            holder.pack(side="left", padx=(0, 20))
            button = tk.Button(
                holder, text=text, command=lambda k=key: self._show_tab(k),
                font=FONT_HEADING, relief="flat", bd=0, highlightthickness=0,
                bg=c["surface"], activebackground=c["surface"],
                activeforeground=c["text"], cursor="hand2", padx=0, pady=2,
            )
            button.pack()
            line = tk.Frame(holder, height=2, bg=c["surface"])
            line.pack(fill="x")
            self._tabs[key] = (button, line)
        tk.Label(tabs, text="Ctrl+Enter to generate", font=FONT_SMALL,
                 fg=c["text_mute"], bg=c["surface"]).pack(side="right")

        self._tab_frames = {
            "options": tk.Frame(card, bg=c["surface"]),
            "describe": tk.Frame(card, bg=c["surface"]),
        }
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

    def _row(self, parent, label: str, gap: int = 0) -> tk.Frame:
        """A line of the form: the name of the option, then its control."""
        c = COLORS
        row = tk.Frame(parent, bg=c["surface"])
        row.pack(fill="x", pady=(4 + gap, 4))
        tk.Label(row, text=label, width=9, anchor="w", font=FONT_SMALL,
                 fg=c["text_dim"], bg=c["surface"]).pack(side="left")
        return row

    def _hint(self, row, text: str = "") -> tk.Label:
        c = COLORS
        label = tk.Label(row, text=text, anchor="w", font=FONT_SMALL, fg=c["text_mute"], bg=c["surface"])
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

    def _build_options(self, frame):
        changed = self._on_options_changed
        defaults = MapOptions()

        row = self._row(frame, "Name")
        self.name_var = tk.StringVar()
        self.name_var.trace_add("write", lambda *_: changed())
        self._entry(row, self.name_var, 24)
        self.name_hint = self._hint(row)

        row = self._row(frame, "Players", gap=6)
        self.players_seg = Segmented(row, list(range(2, 9)), defaults.players, changed)
        self.players_seg.pack(side="left")

        row = self._row(frame, "Theme")
        self.theme_seg = Segmented(row, THEME_ORDER, defaults.theme, changed)
        self.theme_seg.pack(side="left")

        row = self._row(frame, "Time")
        self.time_seg = Segmented(row, list(TIMES), defaults.time_of_day, changed)
        self.time_seg.pack(side="left")

        row = self._row(frame, "Size")
        self.size_seg = Segmented(row, SIZES, defaults.size, changed)
        self.size_seg.pack(side="left")
        self.size_hint = self._hint(row)

        row = self._row(frame, "Bases")
        self.layout_seg = Segmented(row, LAYOUTS, defaults.layout, changed)
        self.layout_seg.pack(side="left")
        self.layout_hint = self._hint(row)

        row = self._row(frame, "Ground", gap=6)
        self.ground_seg = Segmented(row, list(GROUNDS), defaults.ground, changed)
        self.ground_seg.pack(side="left")

        row = self._row(frame, "Middle")
        self.middle_seg = Segmented(row, MIDDLES, defaults.middle, changed)
        self.middle_seg.pack(side="left")
        # A tech building in the middle of the map: something to fight for.
        self.tech_seg = Segmented(
            row, ("center_tech",), ["center_tech"] if defaults.center_tech else [], changed,
            labels={"center_tech": "Tech building"}, multiple=True,
        )
        self.tech_seg.pack(side="left", padx=(10, 0))

        row = self._row(frame, "Features")
        self.feature_seg = Segmented(
            row, FEATURE_SWITCHES, [key for key in FEATURE_SWITCHES if getattr(defaults, key)], changed,
            multiple=True,
        )
        self.feature_seg.pack(side="left")

        row = self._row(frame, "Trees", gap=6)
        self.trees_seg = Segmented(row, list(TREE_AMOUNTS), defaults.trees, changed)
        self.trees_seg.pack(side="left")

        row = self._row(frame, "Supplies")
        self.supplies_seg = Segmented(row, [1, 2, 3], defaults.supplies, changed)
        self.supplies_seg.pack(side="left")
        self._hint(row, "supply docks for each player")

        row = self._row(frame, "Oil")
        self.oil_seg = Segmented(row, [0, 1, 2], defaults.oil, changed)
        self.oil_seg.pack(side="left")
        self._hint(row, "oil derricks for each player")

        row = self._row(frame, "Seed", gap=6)
        self.seed_var = tk.StringVar(value=str(defaults.seed))
        self.seed_var.trace_add("write", lambda *_: changed())
        digits = self.root.register(lambda text: text == "" or (text.isdigit() and len(text) <= 9))
        self._entry(row, self.seed_var, 10, validate="key", validatecommand=(digits, "%P"))
        c = COLORS
        HoverButton(row, text="New", command=self._new_seed,
                    font=FONT_SMALL, bg=c["surface_2"], hover_bg=c["info"],
                    fg=c["text"], hover_fg="white", relief="flat", bd=0,
                    highlightthickness=0, cursor="hand2", padx=10, pady=4).pack(side="left", padx=(8, 0))
        self._hint(row, "changes the small details")

        tk.Label(frame, text="These options need no AI and no network. Every combination gives a map "
                             "that passes the checks of the game rules.",
                 font=FONT_SMALL, fg=c["text_mute"], bg=c["surface"],
                 wraplength=460, justify="left").pack(anchor="w", pady=(14, 0))

    def _build_describe(self, frame):
        c = COLORS
        tk.Label(frame, text="Describe your map", font=FONT_SMALL,
                 fg=c["text_dim"], bg=c["surface"]).pack(anchor="w")
        self.desc_text = tk.Text(frame, height=5, width=40, font=("Segoe UI", 11),
                                 bg=c["input"], fg=c["text"],
                                 insertbackground=c["text"],
                                 relief="flat", bd=0, wrap="word",
                                 padx=12, pady=10,
                                 highlightthickness=1,
                                 highlightbackground=c["border"],
                                 highlightcolor=c["primary"])
        self.desc_text.pack(fill="x", pady=(4, 0))
        self.desc_text.insert("1.0",
                              "4-player desert map with a central plateau and oil derricks")

        tk.Label(frame, text="Try:", font=FONT_SMALL,
                 fg=c["text_mute"], bg=c["surface"]).pack(anchor="w", pady=(10, 2))
        examples = tk.Frame(frame, bg=c["surface"])
        examples.pack(anchor="w")
        for index, ex in enumerate([
            "2p desert plateau with oil",
            "4p snow mountains with chokepoints",
            "8p urban sprawl",
            "2p forest chokepoints",
        ]):
            HoverButton(examples, text=ex,
                        command=lambda e=ex: self._set_example(e),
                        font=FONT_SMALL, bg=c["surface_2"], hover_bg=c["info"],
                        fg=c["text_dim"], hover_fg="white",
                        relief="flat", bd=0, highlightthickness=0, cursor="hand2",
                        padx=10, pady=4).grid(row=index // 2, column=index % 2,
                                              sticky="w", padx=(0, 6), pady=3)

        head = tk.Frame(frame, bg=c["surface"])
        head.pack(fill="x", pady=(18, 0))
        tk.Label(head, text="Anthropic API key (optional)", font=FONT_SMALL,
                 fg=c["text_dim"], bg=c["surface"]).pack(side="left")
        self.api_status = tk.Label(head, text="", font=FONT_SMALL,
                                   fg=c["warn"], bg=c["surface"])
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
        HoverButton(api_row, text="Save", command=self._save_api_key,
                    font=FONT_BODY, bg=c["surface_2"], hover_bg=c["info"],
                    fg=c["text"], hover_fg="white",
                    relief="flat", bd=0, highlightthickness=0, cursor="hand2",
                    padx=18, pady=7).pack(side="left")

        tk.Label(frame,
                 text="Without a key, the app reads keywords in the description and sets the "
                      "options with them: players, theme, size, hills, plateau, chokepoints, valley, "
                      "forest, rocks, village, oil. With a key, Claude designs the map from the "
                      "description.",
                 font=FONT_SMALL, fg=c["text_mute"], bg=c["surface"],
                 wraplength=460, justify="left").pack(anchor="w")

    def _build_preview_card(self, parent):
        c = COLORS
        card = tk.Frame(parent, bg=c["surface"], padx=18, pady=14,
                        highlightthickness=1, highlightbackground=c["border"])
        card.grid(row=0, column=1, sticky="nsew", pady=(4, 10))

        head = tk.Frame(card, bg=c["surface"])
        head.pack(fill="x", pady=(2, 10))
        tk.Label(head, text="Preview", font=FONT_HEADING,
                 fg=c["text"], bg=c["surface"]).pack(side="left")
        # The legend: the marks have the colours of the marks on the map.
        for mark, colour, text in reversed((
            ("●", c["primary"], "start"),
            ("■", "#ffd21f", "supply dock"),
            ("◆", c["info"], "tech"),
        )):
            tk.Label(head, text=text, font=FONT_SMALL, fg=c["text_mute"],
                     bg=c["surface"]).pack(side="right")
            tk.Label(head, text=mark, font=FONT_SMALL, fg=colour,
                     bg=c["surface"]).pack(side="right", padx=(12, 3))

        self.canvas = tk.Canvas(card, width=PREVIEW_PIXELS, height=PREVIEW_PIXELS,
                                bg=c["input"], highlightthickness=1,
                                highlightbackground=c["border"], bd=0)
        self.canvas.pack()
        self.canvas.create_text(PREVIEW_PIXELS // 2, PREVIEW_PIXELS // 2,
            text="The map preview\nappears here\nafter Generate Map",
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
        self._set_info([
            "No map yet.",
            "",
            "Pick the options and press Generate Map.",
            "The app checks each map against the",
            "rules of the game.",
        ], dim=True)

    # ------------------------------------------------------------------
    # Options
    # ------------------------------------------------------------------
    def _read_options(self) -> MapOptions:
        """The choices of the form."""
        features = self.feature_seg.get()
        return MapOptions(
            name=self.name_var.get().strip(),
            players=self.players_seg.get(),
            theme=self.theme_seg.get(),
            time_of_day=self.time_seg.get(),
            size=self.size_seg.get(),
            layout=self.layout_seg.get(),
            ground=self.ground_seg.get(),
            middle=self.middle_seg.get(),
            trees=self.trees_seg.get(),
            supplies=self.supplies_seg.get(),
            oil=self.oil_seg.get(),
            seed=int(self.seed_var.get() or 1),
            center_tech=bool(self.tech_seg.get()),
            **{key: key in features for key in FEATURE_SWITCHES},
        )

    def _apply_options(self, options: MapOptions) -> None:
        """Put choices in the form."""
        self._loading = True
        self.name_var.set(options.name)
        self.players_seg.set(options.players)
        self.theme_seg.set(options.theme)
        self.time_seg.set(options.time_of_day)
        self.size_seg.set(options.size)
        self.layout_seg.set(options.layout)
        self.ground_seg.set(options.ground)
        self.middle_seg.set(options.middle)
        self.feature_seg.set([key for key in FEATURE_SWITCHES if getattr(options, key)])
        self.tech_seg.set(["center_tech"] if options.center_tech else [])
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
        self.layout_hint.config(text="" if boxed else "2 or 4 players only")

        options = self._read_options()
        self.name_hint.config(text="" if options.name else f"empty: {auto_name(options)}")
        width, height = scaled_size(players, SIZE_WORDS[options.size])
        self.size_hint.config(text=f"{width} x {height} cells")
        if by_person and str(self.generate_btn.cget("state")) == "disabled":
            self._edited_while_generating = True
        if by_person and self.current_map is not None and self.tab == "options":
            self._set_status("Options changed. Press Generate Map.", COLORS["warn"])

    def _new_seed(self):
        self.seed_var.set(str(random.randint(1, 99999)))

    # ------------------------------------------------------------------
    # Behavior
    # ------------------------------------------------------------------
    def _set_example(self, text: str):
        self.desc_text.delete("1.0", "end")
        self.desc_text.insert("1.0", text)

    def _save_api_key(self):
        self.config["api_key"] = self.api_key_var.get().strip()
        if self._save_config():
            self._set_status("API key saved", COLORS["success"])
        else:
            self._set_status("Could not save the API key; it is used until you close the program", COLORS["warn"])
        self._refresh_api_status()

    def _save_config(self) -> bool:
        try:
            save_config(self.config)
        except OSError:
            return False    # a home folder that cannot be written must not stop the work
        return True

    def _refresh_api_status(self):
        if (self.api_key_var.get() or "").strip():
            self.api_status.config(text="● AI mode", fg=COLORS["success"])
        else:
            self.api_status.config(text="● keyword mode (no API key)", fg=COLORS["warn"])

    def _browse_folder(self):
        folder = filedialog.askdirectory(title="Select Zero Hour Maps Folder")
        if folder:
            self.config["maps_folder"] = folder
            self._save_config()
            self.folder_label.config(text=_short_path(folder), fg=COLORS["text_dim"])

    def _update_maps_folder(self):
        custom = self.config.get("maps_folder")
        if custom and Path(custom).exists():
            self.folder_label.config(text=_short_path(custom), fg=COLORS["text_dim"])
            return
        detected = get_zh_maps_folder()
        if detected:
            self.folder_label.config(text=_short_path(str(detected)), fg=COLORS["text_dim"])
        else:
            self.folder_label.config(text="not found", fg=COLORS["warn"])

    def _set_status(self, text: str, color: str = None):
        self.status_label.config(text=text, fg=color or COLORS["text_dim"])
        self.root.update_idletasks()

    def _generate(self):
        if str(self.generate_btn["state"]) == "disabled":
            return
        if self.tab == "describe":
            description = self.desc_text.get("1.0", "end").strip()
            if not description:
                messagebox.showwarning("Empty", "Please describe the map you want to create.")
                return
            api_key = self.api_key_var.get().strip()
            if api_key:
                job = ("describe", description, api_key)
            else:
                # Keyword mode: the keywords set the options, and the form shows them.
                self._apply_options(options_from_text(description))
                job = ("options", self._read_options())
        else:
            job = ("options", self._read_options())
        if job[0] == "options":
            self.config["options"] = job[1].to_dict()
        self.config["tab"] = self.tab
        self._save_config()

        self._edited_while_generating = False
        self.generate_btn.config(state="disabled", text="Generating…")
        self._set_status("Creating map…", COLORS["warn"])

        thread = threading.Thread(target=self._generate_worker, args=(job,), daemon=True)
        thread.start()
        self.root.after(100, self._poll_result)

    def _generate_worker(self, job: tuple):
        """Runs in a thread: no Tk calls here."""
        try:
            if job[0] == "options":
                generated = build_map(spec_from_options(job[1]))
            else:
                from cnc_zh_map_maker.ai_generator import DEFAULT_MODEL, generate
                model = self.config.get("model") or DEFAULT_MODEL
                generated = generate(job[1], job[2], model)
            temp_dir = Path(tempfile.mkdtemp(prefix="zhmap_"))
            save_map(generated.map_file, generated.name, temp_dir)
            self._results.put(("ok", (generated, temp_dir)))
        except Exception as e:
            self._results.put(("error", str(e) or type(e).__name__))

    def _poll_result(self):
        try:
            kind, payload = self._results.get_nowait()
        except queue.Empty:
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
            self._on_generate_success()
        else:
            self._on_generate_error(payload)

    def _on_generate_success(self):
        c = COLORS
        self.generate_btn.config(state="normal", text="Generate Map")
        if getattr(self, "_edited_while_generating", False) and self.tab == "options":
            self._set_status("Options changed. Press Generate Map.", c["warn"])
        else:
            self._set_status(f"Created '{self.current_map_name}'", c["success"])

        self.install_btn.config(state="normal", cursor="hand2")
        self.install_btn.set_palette(bg=c["success"], hover_bg=c["success_h"],
                                     fg="white", hover_fg="white")
        self.save_btn.config(state="normal", cursor="hand2")
        self.save_btn.set_palette(bg=c["surface_2"], hover_bg=c["info"],
                                  fg=c["text"], hover_fg="white")

        self._update_preview()

    def _on_generate_error(self, error: str):
        self.generate_btn.config(state="normal", text="Generate Map")
        self._set_status(f"Error: {error}", COLORS["primary"])
        messagebox.showerror("Generation Error", error)

    def _update_preview(self):
        if self.current_map is None:
            return
        c = COLORS
        mf = self.current_map
        hm = mf.height_map
        size = PREVIEW_PIXELS

        self.canvas.delete("all")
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
            if messagebox.askyesno(
                "Maps Folder Not Found",
                "Could not auto-detect the game's maps folder.\n\nBrowse for it?",
            ):
                self._browse_folder()
                folder_str = self.config.get("maps_folder")
                if folder_str:
                    maps_folder = Path(folder_str)

        if maps_folder is None:
            return

        try:
            map_path = self.temp_dir / self.current_map_name / f"{self.current_map_name}.map"
            dest = install_map(map_path, maps_folder)
            self._set_status(f"Installed to {dest.name}", COLORS["success"])
            messagebox.showinfo(
                "Installed!",
                f"Map '{self.current_map_name}' has been installed.\n\n"
                f"Location: {dest}\n\n"
                "Launch the game and look for it in Skirmish!",
            )
        except Exception as e:
            messagebox.showerror("Install Error", str(e))

    def _save_as(self):
        if self.current_map is None:
            return
        folder = filedialog.askdirectory(title="Save Map To…")
        if not folder:
            return

        path = save_map(self.current_map, self.current_map_name, folder)
        self._set_status(f"Saved to {path.parent}", COLORS["success"])

    def run(self):
        self.root.mainloop()


def _short_path(path: str, limit: int = 70) -> str:
    """A path that fits in the label: the start is cut, the end stays."""
    return path if len(path) <= limit else "…" + path[-(limit - 1):]


def _describe(generated: Optional[GeneratedMap], mf: MapFile, name: str) -> list[str]:
    """Lines of the info panel: what the map holds and what the checks found.

    A line that starts with a check mark or a cross gets a colour in the panel.
    """
    hm = mf.height_map
    lines = [name, f"{mf.num_start_positions} players, {hm.playable_width} x {hm.playable_height} cells"]
    if generated is not None:
        lines.append(f"{generated.spec.theme}, {generated.spec.time_of_day}")
    lines.append("")

    issues = generated.issues if generated is not None else []
    errors = [issue for issue in issues if issue.is_error]
    warnings = [issue for issue in issues if not issue.is_error]
    if errors:
        lines.append(f"✗ {len(errors)} errors: the game may reject it")
    elif warnings:
        lines.append(f"✓ valid, with {len(warnings)} warnings")
    else:
        lines.append("✓ valid: the game rule checks pass")
    notes = [issue.message for issue in errors + warnings]
    if generated is not None:
        notes += [f"repair: {repair}" for repair in generated.repairs]
        notes += [f"note: {note}" for note in generated.spec.notes]
    for note in notes[:3]:
        lines.append(f"  • {note[:100]}")
    if len(notes) > 3:
        lines.append(f"  • and {len(notes) - 3} more")
    lines.append(f"✓ computer player: {len(mf.waypoint_links)} links, {len(mf.polygon_triggers)} areas")

    counts: dict[str, int] = {}
    for obj in mf.objects:
        if not obj.is_waypoint:
            category = _categorize_object(obj.name)
            counts[category] = counts.get(category, 0) + 1
    lines += ["", f"Objects ({sum(counts.values())})"]
    for category, count in sorted(counts.items()):
        lines.append(f"  • {category}: {count}")
    return lines


def _categorize_object(type_name: str) -> str:
    t = type_name.lower()
    if t.startswith("tree") or t.startswith("bush"):
        return "Trees and bushes"
    if t.startswith("rock"):
        return "Rocks"
    if t.startswith("tech"):
        return "Tech buildings"
    if t == "supplydock":
        return "Supply docks"
    if t.startswith("supply"):
        return "Supply piles"
    return "Civilian buildings and props"


SELF_TEST_OPTIONS = MapOptions(players=4, theme="desert", middle="plateau", chokepoints=True, village=True)


def self_test(out_dir: Path) -> dict:
    """Check that the program works on this machine. Needs no network.

    The check makes the window without showing it, makes a map with the code
    behind the Generate button, saves the map and reads it back. The result
    goes to ``self-test.json`` in ``out_dir``, because the Windows program has
    no console to print to.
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

        app._apply_options(SELF_TEST_OPTIONS)
        report["form"] = app._read_options() == SELF_TEST_OPTIONS
        app._generate_worker(("options", app._read_options()))
        kind, payload = app._results.get_nowait()
        if kind != "ok":
            raise RuntimeError(payload)
        app._results.put((kind, payload))
        app._poll_result()
        app.root.update()

        saved = save_map(app.current_map, app.current_map_name, out_dir)
        issues = validate_map(MapFile.from_file(saved))
        report["map"] = saved.name
        report["players"] = app.current_map.num_start_positions
        report["errors"] = [str(issue) for issue in issues if issue.is_error]
        report["warnings"] = [str(issue) for issue in issues if not issue.is_error]
        report["repairs"] = list(app.generated.repairs)
        report["preview"] = saved.with_suffix(".tga").is_file()
        report["ok"] = not report["errors"] and report["preview"] and report["form"]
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


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--self-test":
        sys.exit(0 if self_test(Path(sys.argv[2]))["ok"] else 1)
    app = MapMakerApp()
    app.run()


if __name__ == "__main__":
    main()
