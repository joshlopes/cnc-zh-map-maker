"""Tkinter GUI for C&C Generals Zero Hour Map Maker.

Modern dark-themed interface for generating maps from text descriptions.
Layout: header / scrollable body / sticky action footer — so the primary
actions (Generate / Install / Save) are always reachable regardless of
window size.

The window needs only the standard library: the build of the Windows program
leaves out numpy and Pillow.

``--self-test <folder>`` checks the program without showing the window. The
build of the Windows program runs it (tools/exe_self_test.py).
"""

from __future__ import annotations

import json
import queue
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
from cnc_zh_map_maker.generator import GeneratedMap
from cnc_zh_map_maker.installer import get_zh_maps_folder, install_map
from cnc_zh_map_maker.map_file import MapFile
from cnc_zh_map_maker.preview import render_preview

PREVIEW_PIXELS = 260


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


class MapMakerApp:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("C&C Zero Hour — Map Maker")
        self.root.configure(bg=COLORS["bg"])
        self._set_geometry(960, 820, min_width=720, min_height=600)

        self.config = load_config()
        self.current_map: Optional[MapFile] = None
        self.current_map_name: str = ""
        self.generated: Optional[GeneratedMap] = None
        self.temp_dir: Optional[Path] = None
        self._preview_image = None
        # The worker thread puts its result here. Only the main thread may
        # call Tk, so the main thread polls this queue.
        self._results: queue.Queue = queue.Queue()

        self._setup_styles()
        self._build_ui()
        self._update_maps_folder()
        self._refresh_api_status()

        self.root.bind("<Control-Return>", lambda _: self._generate())

    def _set_geometry(self, w, h, *, min_width, min_height):
        self.root.minsize(min_width, min_height)
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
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
        c = COLORS

        self.root.rowconfigure(1, weight=1)
        self.root.columnconfigure(0, weight=1)

        self._build_header()
        self._build_body()
        self._build_footer()

    def _build_header(self):
        c = COLORS
        header = tk.Frame(self.root, bg=c["bg"], padx=24, pady=18)
        header.grid(row=0, column=0, sticky="ew")

        title_row = tk.Frame(header, bg=c["bg"])
        title_row.pack(fill="x")

        tk.Label(title_row, text="ZH Map Maker", font=FONT_DISPLAY,
                 fg=c["primary"], bg=c["bg"]).pack(side="left")
        tk.Label(title_row,
                 text="AI-generated maps for C&C Generals: Zero Hour",
                 font=FONT_SMALL, fg=c["text_dim"], bg=c["bg"]).pack(
            side="left", padx=(14, 0), pady=(12, 0))

    def _build_body(self):
        c = COLORS
        body_outer = tk.Frame(self.root, bg=c["bg"])
        body_outer.grid(row=1, column=0, sticky="nsew", padx=24)
        body_outer.rowconfigure(0, weight=1)
        body_outer.columnconfigure(0, weight=1)

        canvas = tk.Canvas(body_outer, bg=c["bg"], bd=0, highlightthickness=0)
        scrollbar = ttk.Scrollbar(body_outer, orient="vertical",
                                  style="Modern.Vertical.TScrollbar",
                                  command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.grid(row=0, column=0, sticky="nsew")
        self.body_canvas = canvas
        scrollbar.grid(row=0, column=1, sticky="ns")

        body = tk.Frame(canvas, bg=c["bg"])
        body_window = canvas.create_window((0, 0), window=body, anchor="nw")

        def _on_body_configure(_=None):
            canvas.configure(scrollregion=canvas.bbox("all"))

        def _on_canvas_configure(event):
            canvas.itemconfig(body_window, width=event.width)

        body.bind("<Configure>", _on_body_configure)
        canvas.bind("<Configure>", _on_canvas_configure)

        # Mouse-wheel scroll only when pointer is inside the body
        def _on_enter(_):
            canvas.bind_all("<MouseWheel>", _on_mousewheel)
            canvas.bind_all("<Button-4>",   lambda e: canvas.yview_scroll(-1, "units"))
            canvas.bind_all("<Button-5>",   lambda e: canvas.yview_scroll( 1, "units"))

        def _on_leave(_):
            canvas.unbind_all("<MouseWheel>")
            canvas.unbind_all("<Button-4>")
            canvas.unbind_all("<Button-5>")

        def _on_mousewheel(event):
            canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

        canvas.bind("<Enter>", _on_enter)
        canvas.bind("<Leave>", _on_leave)

        self._build_settings_card(body)
        self._build_description_card(body)
        self._build_preview_card(body)

    def _build_footer(self):
        c = COLORS

        # 1px divider
        divider = tk.Frame(self.root, bg=c["border"], height=1)
        divider.grid(row=2, column=0, sticky="ew")

        footer = tk.Frame(self.root, bg=c["surface"], padx=24, pady=14)
        footer.grid(row=3, column=0, sticky="ew")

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
    def _build_settings_card(self, parent):
        c = COLORS
        card = tk.Frame(parent, bg=c["surface"], padx=18, pady=16,
                        highlightthickness=1, highlightbackground=c["border"])
        card.pack(fill="x", pady=(8, 12))

        head = tk.Frame(card, bg=c["surface"])
        head.pack(fill="x", pady=(0, 12))
        tk.Label(head, text="Settings", font=FONT_HEADING,
                 fg=c["text"], bg=c["surface"]).pack(side="left")
        self.api_status = tk.Label(head, text="• no API key",
                                   font=FONT_SMALL, fg=c["warn"], bg=c["surface"])
        self.api_status.pack(side="right")

        tk.Label(card, text="Anthropic API Key", font=FONT_SMALL,
                 fg=c["text_dim"], bg=c["surface"]).pack(anchor="w")
        api_row = tk.Frame(card, bg=c["surface"])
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
                    relief="flat", bd=0, cursor="hand2",
                    padx=18, pady=7).pack(side="left")

        tk.Label(card,
                 text="Without a key, the app reads keywords in the description: players, theme, "
                      "size, hills, plateau, chokepoints, valley, forest, rocks, village, oil.",
                 font=FONT_SMALL, fg=c["text_mute"], bg=c["surface"],
                 wraplength=820, justify="left").pack(anchor="w", pady=(0, 14))

        tk.Label(card, text="Zero Hour Maps Folder", font=FONT_SMALL,
                 fg=c["text_dim"], bg=c["surface"]).pack(anchor="w")
        folder_row = tk.Frame(card, bg=c["surface"])
        folder_row.pack(fill="x", pady=(4, 0))

        self.folder_label = tk.Label(folder_row, text="Detecting…", anchor="w",
                                     font=("Consolas", 9), fg=c["text_dim"],
                                     bg=c["input"], padx=12, pady=8)
        self.folder_label.pack(side="left", fill="x", expand=True,
                               padx=(0, 8), ipady=0)

        HoverButton(folder_row, text="Browse", command=self._browse_folder,
                    font=FONT_BODY, bg=c["surface_2"], hover_bg=c["info"],
                    fg=c["text"], hover_fg="white",
                    relief="flat", bd=0, cursor="hand2",
                    padx=18, pady=7).pack(side="left")

    def _build_description_card(self, parent):
        c = COLORS
        card = tk.Frame(parent, bg=c["surface"], padx=18, pady=16,
                        highlightthickness=1, highlightbackground=c["border"])
        card.pack(fill="x", pady=(0, 12))

        head = tk.Frame(card, bg=c["surface"])
        head.pack(fill="x", pady=(0, 8))
        tk.Label(head, text="Describe your map", font=FONT_HEADING,
                 fg=c["text"], bg=c["surface"]).pack(side="left")
        tk.Label(head, text="Ctrl+Enter to generate", font=FONT_SMALL,
                 fg=c["text_mute"], bg=c["surface"]).pack(side="right")

        self.desc_text = tk.Text(card, height=4, font=("Segoe UI", 11),
                                 bg=c["input"], fg=c["text"],
                                 insertbackground=c["text"],
                                 relief="flat", bd=0, wrap="word",
                                 padx=12, pady=10,
                                 highlightthickness=1,
                                 highlightbackground=c["border"],
                                 highlightcolor=c["primary"])
        self.desc_text.pack(fill="x")
        self.desc_text.insert("1.0",
                              "4-player desert map with a central plateau and oil derricks")

        ex_row = tk.Frame(card, bg=c["surface"])
        ex_row.pack(fill="x", pady=(10, 0))
        tk.Label(ex_row, text="Try:", font=FONT_SMALL,
                 fg=c["text_mute"], bg=c["surface"]).pack(side="left",
                                                          padx=(0, 8))
        for ex in [
            "2p desert plateau with oil",
            "4p snow mountains with chokepoints",
            "8p urban sprawl",
            "2p forest chokepoints",
        ]:
            HoverButton(ex_row, text=ex,
                        command=lambda e=ex: self._set_example(e),
                        font=FONT_SMALL, bg=c["surface_2"], hover_bg=c["info"],
                        fg=c["text_dim"], hover_fg="white",
                        relief="flat", bd=0, cursor="hand2",
                        padx=10, pady=4).pack(side="left", padx=3)

    def _build_preview_card(self, parent):
        c = COLORS
        card = tk.Frame(parent, bg=c["surface"], padx=18, pady=16,
                        highlightthickness=1, highlightbackground=c["border"])
        card.pack(fill="both", expand=True, pady=(0, 18))

        tk.Label(card, text="Preview", font=FONT_HEADING,
                 fg=c["text"], bg=c["surface"]).pack(anchor="w", pady=(0, 12))

        inner = tk.Frame(card, bg=c["surface"])
        inner.pack(fill="both", expand=True)

        left = tk.Frame(inner, bg=c["surface"])
        left.pack(side="left", anchor="n", padx=(0, 16))
        self.canvas = tk.Canvas(left, width=PREVIEW_PIXELS, height=PREVIEW_PIXELS,
                                bg=c["input"], highlightthickness=1,
                                highlightbackground=c["border"], bd=0)
        self.canvas.pack()
        tk.Label(left, text="●  start     ■  supply dock     ◆  tech building",
                 font=FONT_SMALL, fg=c["text_mute"], bg=c["surface"]).pack(pady=(8, 0))
        self.canvas.create_text(130, 130,
            text="Map preview\nappears here\nafter generating",
            fill=c["text_mute"], font=FONT_SMALL, justify="center")

        info_wrap = tk.Frame(inner, bg=c["input"], padx=14, pady=12,
                             highlightthickness=1,
                             highlightbackground=c["border"])
        info_wrap.pack(side="left", fill="both", expand=True)

        self.info_text = tk.Text(info_wrap, font=FONT_MONO,
                                 bg=c["input"], fg=c["text"], relief="flat",
                                 wrap="word", bd=0, state="disabled",
                                 height=16, highlightthickness=0)
        self.info_text.pack(fill="both", expand=True)

    # ------------------------------------------------------------------
    # Behavior
    # ------------------------------------------------------------------
    def _set_example(self, text: str):
        self.desc_text.delete("1.0", "end")
        self.desc_text.insert("1.0", text)

    def _save_api_key(self):
        self.config["api_key"] = self.api_key_var.get().strip()
        save_config(self.config)
        self._set_status("API key saved", COLORS["success"])
        self._refresh_api_status()

    def _refresh_api_status(self):
        if (self.api_key_var.get() or "").strip():
            self.api_status.config(text="● AI mode", fg=COLORS["success"])
        else:
            self.api_status.config(text="● keyword mode (no API key)", fg=COLORS["warn"])

    def _browse_folder(self):
        folder = filedialog.askdirectory(title="Select Zero Hour Maps Folder")
        if folder:
            self.config["maps_folder"] = folder
            save_config(self.config)
            self.folder_label.config(text=folder, fg=COLORS["success"])

    def _update_maps_folder(self):
        custom = self.config.get("maps_folder")
        if custom and Path(custom).exists():
            self.folder_label.config(text=custom, fg=COLORS["success"])
            return
        detected = get_zh_maps_folder()
        if detected:
            self.folder_label.config(text=str(detected), fg=COLORS["success"])
        else:
            self.folder_label.config(
                text="Not found — click Browse to set",
                fg=COLORS["warn"])

    def _set_status(self, text: str, color: str = None):
        self.status_label.config(text=text, fg=color or COLORS["text_dim"])
        self.root.update_idletasks()

    def _generate(self):
        if str(self.generate_btn["state"]) == "disabled":
            return
        description = self.desc_text.get("1.0", "end").strip()
        if not description:
            messagebox.showwarning("Empty", "Please describe the map you want to create.")
            return

        api_key = self.api_key_var.get().strip()
        self.generate_btn.config(state="disabled", text="Generating…")
        self._set_status("Creating map…", COLORS["warn"])

        thread = threading.Thread(
            target=self._generate_worker,
            args=(description, api_key),
            daemon=True,
        )
        thread.start()
        self.root.after(100, self._poll_result)

    def _generate_worker(self, description: str, api_key: str):
        """Runs in a thread: no Tk calls here."""
        try:
            from cnc_zh_map_maker.ai_generator import DEFAULT_MODEL, generate
            model = self.config.get("model") or DEFAULT_MODEL
            generated = generate(description, api_key, model)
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

        self.info_text.config(state="normal")
        self.info_text.delete("1.0", "end")
        self.info_text.insert("1.0", "\n".join(_describe(self.generated, mf, self.current_map_name)))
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


def _describe(generated: Optional[GeneratedMap], mf: MapFile, name: str) -> list[str]:
    """Lines of the info panel: what the map holds and what the checks found."""
    hm = mf.height_map
    size = f"{mf.num_start_positions} players, {hm.playable_width} x {hm.playable_height} cells"
    if generated is not None:
        size += f", {generated.spec.theme}, {generated.spec.time_of_day}"
    lines = [f"  {name}", f"  {size}", "", "  Checks (rules of the game)"]

    issues = generated.issues if generated is not None else []
    errors = [issue for issue in issues if issue.is_error]
    warnings = [issue for issue in issues if not issue.is_error]
    if errors:
        lines.append(f"    ✗ {len(errors)} errors: the game may reject this map")
    elif warnings:
        lines.append(f"    ✓ valid, with {len(warnings)} warnings")
    else:
        lines.append("    ✓ valid, no warnings")
    notes = [issue.message for issue in errors + warnings]
    if generated is not None:
        notes += [f"repair: {repair}" for repair in generated.repairs]
        notes += [f"note: {note}" for note in generated.spec.notes]
    for note in notes[:4]:
        lines.append(f"    • {note[:100]}")
    if len(notes) > 4:
        lines.append(f"    • and {len(notes) - 4} more")

    counts: dict[str, int] = {}
    for obj in mf.objects:
        if not obj.is_waypoint:
            category = _categorize_object(obj.name)
            counts[category] = counts.get(category, 0) + 1
    lines += ["", f"  Objects ({sum(counts.values())})"]
    for category, count in sorted(counts.items()):
        lines.append(f"    • {category}: {count}")

    textures = [tex.name for tex in mf.blend_tiles.texture_classes]
    lines += [
        "",
        f"  Textures: {', '.join(textures[:4])}",
        f"  Computer player: {len(mf.waypoint_links)} path links, {len(mf.polygon_triggers)} areas",
    ]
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


SELF_TEST_DESCRIPTION = "4 players desert with a plateau and chokepoints"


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

        app._generate_worker(SELF_TEST_DESCRIPTION, "")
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
        report["ok"] = not report["errors"] and report["preview"]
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
