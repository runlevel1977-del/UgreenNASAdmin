# -*- coding: utf-8 -*-
"""Tab Netzwerkkarte: Geräte, Symbole und Kabel ohne Zugangsdaten."""

from __future__ import annotations

import math
import tkinter as tk
from tkinter import messagebox
from typing import Any

from PIL import Image, ImageDraw, ImageFont, ImageTk

from ugreen_app.network_map_cable_dialog import NetworkMapCableDialog
from ugreen_app.network_map_dialog import NetworkMapDeviceDialog
from ugreen_app.network_map_draw import render_cable
from ugreen_app.network_map_images import delete_device_image, load_device_symbol, map_font
from ugreen_app.network_map_paths import set_data_root
from ugreen_app.network_map_store import (
    KIND_LABELS,
    add_cable,
    cable_ip,
    empty_network,
    find_cable,
    find_device,
    load_network_state,
    network_fingerprint,
    remove_cable,
    remove_device,
    save_network,
    set_cable_ip,
)

BG = "#0f172a"
SURFACE = "#111827"
SURFACE_ALT = "#1f2937"
TEXT = "#e5e7eb"
MUTED = "#9ca3af"
BORDER = "#334155"
ACCENT = "#3498db"
KIND_ACCENT = {
    "nas": "#10b981",
    "router": "#38bdf8",
    "switch": "#fbbf24",
    "pc": "#a78bfa",
}
CARD_W = 156
CARD_H = 188
CANVAS_W = 3200
CANVAS_H = 2200
VIEW_PAD = 48


def _font(size: int) -> ImageFont.ImageFont:
    return map_font(size)


def render_card(device: dict[str, Any], selected: bool) -> Image.Image:
    """Zeichnet eine Gerätekarte mit Symbol, Name und Typ.

    Args:
        device: Gerätedaten.
        selected: True zeichnet einen Auswahlrahmen.

    Returns:
        RGBA-Karte.
    """
    kind = str(device.get("kind") or "pc")
    accent = KIND_ACCENT.get(kind, ACCENT)
    image = Image.new("RGBA", (CARD_W, CARD_H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    border = ACCENT if selected else BORDER
    draw.rounded_rectangle(
        (1, 1, CARD_W - 2, CARD_H - 2),
        radius=18,
        fill=(17, 24, 39, 255),
        outline=border,
        width=3 if selected else 1,
    )
    draw.rounded_rectangle((18, 10, 54, 16), radius=3, fill=accent)
    symbol = load_device_symbol(
        str(device.get("image") or ""),
        kind,
        str(device.get("model") or device.get("name") or kind),
    )
    symbol = symbol.resize((104, 104), Image.Resampling.LANCZOS)
    image.paste(symbol, ((CARD_W - 104) // 2, 18), symbol)
    name = str(device.get("name") or KIND_LABELS.get(kind, kind))
    model = str(device.get("model") or KIND_LABELS.get(kind, kind))
    ip_addr = str(device.get("ip") or "")
    draw.text((12, 124), name[:18], font=_font(14), fill=(248, 250, 252, 255))
    draw.text((12, 144), model[:20], font=_font(11), fill=(156, 163, 175, 255))
    draw.text(
        (12, 162),
        ip_addr[:20] if ip_addr else KIND_LABELS.get(kind, kind),
        font=_font(11),
        fill=accent,
    )
    return image


def next_device_position(devices: list[dict[str, Any]]) -> tuple[float, float]:
    """Sucht einen freien Rasterplatz für ein neues Gerät.

    Args:
        devices: Bereits vorhandene Geräte mit ``x`` und ``y``.

    Returns:
        Freie Position ``(x, y)``.
    """
    occupied = [(float(item.get("x") or 0.0), float(item.get("y") or 0.0)) for item in devices]
    for index in range(0, 240):
        x = 80.0 + (index % 4) * 200.0
        y = 80.0 + (index // 4) * 220.0
        if all(abs(x - ox) > 40.0 or abs(y - oy) > 40.0 for ox, oy in occupied):
            return x, y
    return 80.0 + len(devices) * 24.0, 80.0 + len(devices) * 24.0


def cluster_center_offset(
    devices: list[dict[str, Any]], view_w: float, view_h: float
) -> tuple[float, float]:
    """Verschiebung, damit die Gerätegruppe in der sichtbaren Fläche mittig liegt.

    Args:
        devices: Geräte mit gespeicherten ``x``/``y``.
        view_w: Sichtbare Kartenbreite.
        view_h: Sichtbare Kartenhöhe.

    Returns:
        Offset ``(x, y)`` für die Anzeige.
    """
    if not devices or view_w <= 1 or view_h <= 1:
        return 0.0, 0.0
    min_x = min(float(item["x"]) for item in devices)
    min_y = min(float(item["y"]) for item in devices)
    max_x = max(float(item["x"]) + CARD_W for item in devices)
    max_y = max(float(item["y"]) + CARD_H for item in devices)
    center_x = (min_x + max_x) / 2.0
    center_y = (min_y + max_y) / 2.0
    offset_x = view_w / 2.0 - center_x
    offset_y = view_h / 2.0 - center_y
    if min_x + offset_x < VIEW_PAD:
        offset_x = VIEW_PAD - min_x
    if min_y + offset_y < VIEW_PAD:
        offset_y = VIEW_PAD - min_y
    return offset_x, offset_y


def card_center(device: dict[str, Any]) -> tuple[float, float]:
    """Mittelpunkt einer Gerätekarte.

    Args:
        device: Gerät mit ``x`` und ``y``.

    Returns:
        Mittelpunkt als ``(x, y)``.
    """
    return float(device["x"]) + CARD_W / 2.0, float(device["y"]) + CARD_H / 2.0


def edge_point(
    device: dict[str, Any], target_x: float, target_y: float
) -> tuple[float, float]:
    """Punkt am Kartenrand in Richtung des anderen Geräts.

    Args:
        device: Startgerät.
        target_x: Ziel-X.
        target_y: Ziel-Y.

    Returns:
        Randpunkt für die Kabellinie.
    """
    cx, cy = card_center(device)
    dx = target_x - cx
    dy = target_y - cy
    if dx == 0 and dy == 0:
        return cx, cy
    half_w = CARD_W / 2.0 - 2.0
    half_h = CARD_H / 2.0 - 2.0
    scale_x = abs(half_w / dx) if dx else math.inf
    scale_y = abs(half_h / dy) if dy else math.inf
    scale = min(scale_x, scale_y)
    return cx + dx * scale, cy + dy * scale


def point_line_distance(
    px: float, py: float, x1: float, y1: float, x2: float, y2: float
) -> float:
    """Abstand eines Punkts zu einer Strecke.

    Args:
        px: Punkt-X.
        py: Punkt-Y.
        x1: Start-X.
        y1: Start-Y.
        x2: Ende-X.
        y2: Ende-Y.

    Returns:
        Abstand in Pixeln.
    """
    dx = x2 - x1
    dy = y2 - y1
    length = dx * dx + dy * dy
    if length == 0:
        return math.hypot(px - x1, py - y1)
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / length))
    return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))


class MixinNetworkMap:
    """Netzwerkkarte als erster Tab von Ugreen NAS Admin."""

    def setup_network_map_tab(self) -> None:
        """Baut die Netzwerkkarte im ersten Notebook-Tab."""
        set_data_root(self._app_data_dir())
        self._nmap_unbind_root()
        try:
            fingerprint = network_fingerprint()
            loaded, load_ok = load_network_state()
        except Exception:
            loaded, load_ok = empty_network(), False
            fingerprint = None
        self._nmap_data = loaded
        self._nmap_load_ok = load_ok
        self._nmap_fingerprint = fingerprint
        self._nmap_dirty = False
        self._nmap_photos: dict[str, ImageTk.PhotoImage] = {}
        self._nmap_cable_photos: dict[str, ImageTk.PhotoImage] = {}
        self._nmap_card_cache: dict[str, Image.Image] = {}
        self._nmap_card_items: dict[str, int] = {}
        self._nmap_cable_items: dict[str, int] = {}
        self._nmap_menu: tk.Menu | None = None
        self._nmap_selected_device = ""
        self._nmap_selected_cable = ""
        self._nmap_connect_mode = False
        self._nmap_connect_from = ""
        self._nmap_drag_id = ""
        self._nmap_drag_dx = 0.0
        self._nmap_drag_dy = 0.0
        self._nmap_drag_moved = False
        self._nmap_flow_phase = 0.0
        self._nmap_flow_job: str | None = None
        self._nmap_fit_job: str | None = None
        self._nmap_hover_cable = ""
        self._nmap_last_canvas_size = (0, 0)
        self._nmap_last_root_size = (0, 0)
        self._nmap_offset_x = 0.0
        self._nmap_offset_y = 0.0
        self._nmap_center_pending = True
        self._nmap_status = tk.StringVar(value="")
        self._nmap_list_ids: list[str] = []

        parent = self.tab_network_map
        parent.configure(bg=BG)
        body = tk.Frame(parent, bg=BG)
        body.pack(fill=tk.BOTH, expand=True)

        side = tk.Frame(body, bg=SURFACE, width=220)
        side.pack(side=tk.LEFT, fill=tk.Y)
        side.pack_propagate(False)
        tk.Label(
            side,
            text=self.t("network_map.devices"),
            bg=SURFACE,
            fg=TEXT,
            font=("Segoe UI", 11, "bold"),
        ).pack(anchor="w", padx=12, pady=(12, 6))
        self._nmap_device_list = tk.Listbox(
            side,
            bg=SURFACE_ALT,
            fg=TEXT,
            selectbackground=ACCENT,
            selectforeground="#ffffff",
            relief=tk.FLAT,
            highlightthickness=0,
            activestyle="none",
            font=("Segoe UI", 10),
        )
        self._nmap_device_list.pack(fill=tk.BOTH, expand=True, padx=12, pady=(0, 12))
        self._nmap_device_list.bind("<<ListboxSelect>>", self._nmap_on_list_select)

        content = tk.Frame(body, bg=BG)
        content.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        toolbar = tk.Frame(content, bg=SURFACE, padx=12, pady=8)
        toolbar.pack(fill=tk.X)
        self._nmap_tool(toolbar, self.t("network_map.add_device"), self._nmap_add_device).pack(
            side=tk.LEFT
        )
        self._nmap_tool(
            toolbar, self.t("network_map.connect_cable"), self._nmap_toggle_connect
        ).pack(side=tk.LEFT, padx=(8, 0))
        self._nmap_tool(toolbar, self.t("network_map.edit"), self._nmap_edit_selected).pack(
            side=tk.LEFT, padx=(8, 0)
        )
        self._nmap_tool(
            toolbar, self.t("network_map.cable_ips"), self._nmap_edit_selected_cable
        ).pack(side=tk.LEFT, padx=(8, 0))
        self._nmap_tool(
            toolbar, self.t("network_map.delete"), self._nmap_delete_selected, danger=True
        ).pack(side=tk.LEFT, padx=(8, 0))
        self._nmap_count = tk.Label(
            toolbar, text="", bg=SURFACE, fg=MUTED, font=("Segoe UI", 10)
        )
        self._nmap_count.pack(side=tk.RIGHT)

        canvas_wrap = tk.Frame(content, bg=BG)
        canvas_wrap.pack(fill=tk.BOTH, expand=True)
        self._nmap_canvas = tk.Canvas(
            canvas_wrap,
            bg="#0b1220",
            highlightthickness=0,
            scrollregion=(0, 0, CANVAS_W, CANVAS_H),
        )
        xscroll = tk.Scrollbar(
            canvas_wrap, orient=tk.HORIZONTAL, command=self._nmap_canvas.xview
        )
        yscroll = tk.Scrollbar(
            canvas_wrap, orient=tk.VERTICAL, command=self._nmap_canvas.yview
        )
        self._nmap_canvas.configure(
            xscrollcommand=xscroll.set, yscrollcommand=yscroll.set
        )
        self._nmap_canvas.grid(row=0, column=0, sticky="nsew")
        yscroll.grid(row=0, column=1, sticky="ns")
        xscroll.grid(row=1, column=0, sticky="ew")
        canvas_wrap.grid_rowconfigure(0, weight=1)
        canvas_wrap.grid_columnconfigure(0, weight=1)

        footer = tk.Frame(content, bg=SURFACE, padx=12, pady=6)
        footer.pack(fill=tk.X)
        tk.Label(
            footer,
            textvariable=self._nmap_status,
            bg=SURFACE,
            fg=MUTED,
            anchor="w",
        ).pack(fill=tk.X)

        self._nmap_tooltip = tk.Label(
            self.root,
            bg="#052e16",
            fg="#dcfce7",
            justify=tk.LEFT,
            padx=8,
            pady=6,
            font=("Segoe UI", 9),
            relief=tk.FLAT,
        )
        self._nmap_canvas.bind("<Button-1>", self._nmap_on_press)
        self._nmap_canvas.bind("<B1-Motion>", self._nmap_on_drag)
        self._nmap_canvas.bind("<ButtonRelease-1>", self._nmap_on_release)
        self._nmap_canvas.bind("<Double-Button-1>", self._nmap_on_double)
        self._nmap_canvas.bind("<Button-3>", self._nmap_on_right)
        self._nmap_canvas.bind("<Motion>", self._nmap_on_motion)
        self._nmap_canvas.bind("<Leave>", lambda _e: self._nmap_hide_tooltip())
        self._nmap_canvas.bind("<Delete>", lambda _e: self._nmap_delete_selected())
        self._nmap_canvas.bind("<Escape>", lambda _e: self._nmap_cancel_connect())
        self._nmap_canvas.bind("<Configure>", self._nmap_on_canvas_configure)
        self._nmap_root_configure_id = self.root.bind(
            "<Configure>", self._nmap_on_root_configure, add="+"
        )
        self._nmap_root_delete_id = self.root.bind(
            "<Delete>", self._nmap_on_delete_key, add="+"
        )
        self._nmap_root_escape_id = self.root.bind(
            "<Escape>", self._nmap_on_escape_key, add="+"
        )
        self._nmap_redraw()
        if not self._nmap_load_ok:
            self._nmap_status.set(self.t("network_map.load_failed"))
        self._nmap_tick_flow()
        self.root.after(50, self._nmap_fit_devices_in_view)
        self.root.after(250, self._nmap_fit_devices_in_view)

    def persist_network_map(self) -> None:
        """Speichert die aktuelle Karte ohne Zugangsdaten."""
        data = getattr(self, "_nmap_data", None)
        if not isinstance(data, dict):
            return
        load_ok = getattr(self, "_nmap_load_ok", True)
        dirty = getattr(self, "_nmap_dirty", False)
        if not dirty:
            return
        if not load_ok:
            status = getattr(self, "_nmap_status", None)
            if status is not None:
                status.set(self.t("network_map.load_failed"))
            return
        try:
            set_data_root(self._app_data_dir())
            save_network(data, expected_fingerprint=self._nmap_fingerprint)
            self._nmap_fingerprint = network_fingerprint()
            self._nmap_load_ok = True
            self._nmap_dirty = False
        except Exception:
            status = getattr(self, "_nmap_status", None)
            if status is not None:
                try:
                    status.set(self.t("network_map.save_failed"))
                except tk.TclError:
                    pass

    def _nmap_mark_dirty(self) -> None:
        """Merkt eine Änderung, damit die Karte gespeichert werden darf."""
        self._nmap_dirty = True

    def _nmap_unbind_root(self) -> None:
        """Entfernt Fensterbindungen eines früheren Kartenaufbaus."""
        for attr, sequence in (
            ("_nmap_root_configure_id", "<Configure>"),
            ("_nmap_root_delete_id", "<Delete>"),
            ("_nmap_root_escape_id", "<Escape>"),
        ):
            bind_id = getattr(self, attr, None)
            if not bind_id:
                continue
            try:
                self.root.unbind(sequence, bind_id)
            except tk.TclError:
                pass
            setattr(self, attr, None)

    def _nmap_on_delete_key(self, _event: tk.Event) -> None:
        if self._nmap_tab_is_active():
            self._nmap_delete_selected()

    def _nmap_on_escape_key(self, _event: tk.Event) -> None:
        if self._nmap_tab_is_active() and self._nmap_connect_mode:
            self._nmap_cancel_connect()

    def network_map_on_tab_changed(self, tab_index: int) -> None:
        """Startet oder stoppt die Kabelanimation je nach aktivem Tab.

        Args:
            tab_index: Aktueller Notebook-Index.
        """
        if tab_index == 0:
            if getattr(self, "_nmap_flow_job", None) is None:
                self._nmap_tick_flow()
            self._nmap_center_pending = True
            self.root.after(40, self._nmap_fit_devices_in_view)
            return
        self._nmap_stop_flow()
        self._nmap_hide_tooltip()

    def _nmap_tool(
        self,
        parent: tk.Widget,
        text: str,
        command: Any,
        danger: bool = False,
    ) -> tk.Button:
        return tk.Button(
            parent,
            text=text,
            command=command,
            bg="#7f1d1d" if danger else ACCENT,
            fg="#ffffff",
            activebackground="#991b1b" if danger else "#1d4ed8",
            activeforeground="#ffffff",
            relief=tk.FLAT,
            padx=14,
            pady=7,
            cursor="hand2",
            font=("Segoe UI", 10),
        )

    def _nmap_redraw(self) -> None:
        canvas = getattr(self, "_nmap_canvas", None)
        if canvas is None:
            return
        try:
            if not canvas.winfo_exists():
                return
        except tk.TclError:
            return
        x_view = canvas.xview()
        y_view = canvas.yview()
        canvas.delete("all")
        self._nmap_photos.clear()
        self._nmap_cable_photos.clear()
        self._nmap_card_items.clear()
        self._nmap_cable_items.clear()
        self._nmap_draw_grid()
        self._nmap_draw_cables()
        if not (self._nmap_data.get("devices") or []):
            try:
                hint_x = max(40.0, float(canvas.winfo_width()) / 2.0)
                hint_y = max(40.0, float(canvas.winfo_height()) / 2.0)
            except tk.TclError:
                hint_x, hint_y = 80.0, 80.0
            canvas.create_text(
                hint_x,
                hint_y,
                anchor="center",
                fill=MUTED,
                font=("Segoe UI", 14),
                justify=tk.CENTER,
                text=self.t("network_map.empty"),
            )
        for device in self._nmap_data.get("devices") or []:
            shown = self._nmap_display_device(device)
            selected = device["id"] == self._nmap_selected_device
            cache_key = "|".join(
                [
                    str(device.get("id") or ""),
                    str(device.get("kind") or ""),
                    str(device.get("name") or ""),
                    str(device.get("model") or ""),
                    str(device.get("ip") or ""),
                    str(device.get("image") or ""),
                    "1" if selected else "0",
                ]
            )
            card = self._nmap_card_cache.get(cache_key)
            if card is None:
                try:
                    card = render_card(device, selected)
                except Exception:
                    safe = dict(device)
                    safe["image"] = ""
                    card = render_card(safe, selected)
                self._nmap_card_cache[cache_key] = card
            photo = ImageTk.PhotoImage(card)
            self._nmap_photos[device["id"]] = photo
            item = canvas.create_image(
                float(shown["x"]),
                float(shown["y"]),
                image=photo,
                anchor="nw",
            )
            self._nmap_card_items[device["id"]] = item
        self._nmap_refresh_list()
        count_d = len(self._nmap_data.get("devices") or [])
        count_c = len(self._nmap_data.get("cables") or [])
        self._nmap_count.configure(
            text=self.t("network_map.counts", devices=count_d, cables=count_c)
        )
        if not self._nmap_load_ok and not self._nmap_dirty:
            self._nmap_status.set(self.t("network_map.load_failed"))
        elif self._nmap_connect_mode and self._nmap_connect_from:
            self._nmap_status.set(self.t("network_map.connect_second"))
        elif self._nmap_connect_mode:
            self._nmap_status.set(self.t("network_map.connect_first"))
        else:
            self._nmap_status.set(self.t("network_map.hint"))
        if x_view:
            canvas.xview_moveto(x_view[0])
        if y_view:
            canvas.yview_moveto(y_view[0])

    def _nmap_display_device(self, device: dict[str, Any]) -> dict[str, Any]:
        """Gerät mit Anzeigeposition inklusive Zentrier-Offset.

        Args:
            device: Gespeichertes Gerät.

        Returns:
            Kopie mit verschobenen ``x``/``y``.
        """
        shown = dict(device)
        shown["x"] = float(device["x"]) + float(self._nmap_offset_x)
        shown["y"] = float(device["y"]) + float(self._nmap_offset_y)
        return shown

    def _nmap_on_root_configure(self, event: tk.Event) -> None:
        if event.widget is not self.root:
            return
        size = (int(event.width), int(event.height))
        if size == self._nmap_last_root_size:
            return
        self._nmap_last_root_size = size
        if not self._nmap_tab_is_active():
            return
        self._nmap_center_pending = True
        self._nmap_schedule_fit()

    def _nmap_on_canvas_configure(self, event: tk.Event) -> None:
        if event.widget is not self._nmap_canvas:
            return
        size = (int(event.width), int(event.height))
        if size == self._nmap_last_canvas_size:
            return
        self._nmap_last_canvas_size = size
        self._nmap_center_pending = True
        self._nmap_schedule_fit()

    def _nmap_schedule_fit(self) -> None:
        if self._nmap_fit_job is not None:
            try:
                self.root.after_cancel(self._nmap_fit_job)
            except tk.TclError:
                pass
        self._nmap_fit_job = self.root.after(60, self._nmap_fit_devices_in_view)

    def _nmap_fit_devices_in_view(self) -> None:
        """Zentriert die Gerätesymbole in der sichtbaren Kartenfläche.

        Das gilt beim Start im Fenster und nach dem Maximieren. Die gespeicherten
        Positionen bleiben erhalten, nur die Anzeige wird verschoben.
        """
        self._nmap_fit_job = None
        canvas = getattr(self, "_nmap_canvas", None)
        if canvas is None:
            return
        if self._nmap_drag_id:
            return
        try:
            self.root.update_idletasks()
            view_w = max(1, int(canvas.winfo_width()))
            view_h = max(1, int(canvas.winfo_height()))
        except tk.TclError:
            return
        if view_w < 40 or view_h < 40:
            if self._nmap_tab_is_active():
                self._nmap_schedule_fit()
            return
        devices = self._nmap_data.get("devices") or []
        self._nmap_offset_x, self._nmap_offset_y = cluster_center_offset(
            devices, float(view_w), float(view_h)
        )
        self._nmap_center_pending = False
        self._nmap_update_scrollregion(float(view_w), float(view_h))
        self._nmap_redraw()
        try:
            canvas.xview_moveto(0.0)
            canvas.yview_moveto(0.0)
        except tk.TclError:
            return

    def _nmap_update_scrollregion(self, view_w: float, view_h: float) -> None:
        """Erweitert den Scrollbereich, falls Geräte über die Standardfläche ragen.

        Args:
            view_w: Sichtbare Breite.
            view_h: Sichtbare Höhe.
        """
        max_x = float(CANVAS_W)
        max_y = float(CANVAS_H)
        for device in self._nmap_data.get("devices") or []:
            shown = self._nmap_display_device(device)
            max_x = max(max_x, float(shown["x"]) + CARD_W + VIEW_PAD)
            max_y = max(max_y, float(shown["y"]) + CARD_H + VIEW_PAD)
        max_x = max(max_x, view_w)
        max_y = max(max_y, view_h)
        try:
            self._nmap_canvas.configure(scrollregion=(0, 0, max_x, max_y))
        except tk.TclError:
            return

    def _nmap_cable_ends(
        self, cable: dict[str, Any], devices: dict[str, dict[str, Any]]
    ) -> tuple[dict[str, Any], dict[str, Any], float, float, float, float] | None:
        start = devices.get(cable["a"])
        end = devices.get(cable["b"])
        if not start or not end:
            return None
        x1, y1 = edge_point(start, *card_center(end))
        x2, y2 = edge_point(end, *card_center(start))
        return start, end, x1, y1, x2, y2

    def _nmap_draw_cables(self) -> None:
        canvas = self._nmap_canvas
        for item in self._nmap_cable_items.values():
            canvas.delete(item)
        self._nmap_cable_items.clear()
        self._nmap_cable_photos.clear()
        devices = {
            item["id"]: self._nmap_display_device(item)
            for item in self._nmap_data.get("devices") or []
        }
        for cable in self._nmap_data.get("cables") or []:
            ends = self._nmap_cable_ends(cable, devices)
            if ends is None:
                continue
            _start, _end, x1, y1, x2, y2 = ends
            selected = cable["id"] in {
                self._nmap_selected_cable,
                self._nmap_hover_cable,
            }
            image, left, top = render_cable(
                x1, y1, x2, y2, self._nmap_flow_phase, selected=selected
            )
            photo = ImageTk.PhotoImage(image)
            self._nmap_cable_photos[cable["id"]] = photo
            item = canvas.create_image(left, top, image=photo, anchor="nw")
            canvas.tag_lower(item)
            self._nmap_cable_items[cable["id"]] = item
        canvas.tag_lower("grid")

    def _nmap_tab_is_active(self) -> bool:
        try:
            return int(self.notebook.index(self.notebook.select())) == 0
        except Exception:
            return False

    def _nmap_tick_flow(self) -> None:
        self._nmap_flow_job = None
        if not self._nmap_tab_is_active():
            return
        canvas = getattr(self, "_nmap_canvas", None)
        if canvas is None:
            return
        try:
            if not canvas.winfo_exists():
                return
        except tk.TclError:
            return
        self._nmap_flow_phase = (self._nmap_flow_phase + 0.018) % 1.0
        if self._nmap_data.get("cables"):
            self._nmap_draw_cables()
            for _device_id, item in self._nmap_card_items.items():
                canvas.tag_raise(item)
        self._nmap_flow_job = self.root.after(45, self._nmap_tick_flow)

    def _nmap_stop_flow(self) -> None:
        job = getattr(self, "_nmap_flow_job", None)
        if job is None:
            return
        try:
            self.root.after_cancel(job)
        except Exception:
            pass
        self._nmap_flow_job = None

    def _nmap_draw_grid(self) -> None:
        step = 40
        canvas = self._nmap_canvas
        for x in range(0, CANVAS_W, step):
            canvas.create_line(x, 0, x, CANVAS_H, fill="#132033", tags="grid")
        for y in range(0, CANVAS_H, step):
            canvas.create_line(0, y, CANVAS_W, y, fill="#132033", tags="grid")

    def _nmap_refresh_list(self) -> None:
        listing = getattr(self, "_nmap_device_list", None)
        if listing is None:
            return
        y_view = listing.yview()
        listing.delete(0, tk.END)
        self._nmap_list_ids = []
        for device in self._nmap_data.get("devices") or []:
            kind = KIND_LABELS.get(str(device.get("kind")), "Gerät")
            listing.insert(tk.END, f"{kind}  {device.get('name')}")
            self._nmap_list_ids.append(device["id"])
            if device["id"] == self._nmap_selected_device:
                listing.selection_set(tk.END)
        if y_view:
            listing.yview_moveto(y_view[0])

    def _nmap_canvas_xy(self, event: tk.Event) -> tuple[float, float]:
        return self._nmap_canvas.canvasx(event.x), self._nmap_canvas.canvasy(event.y)

    def _nmap_device_at(self, x: float, y: float) -> str:
        for device in reversed(self._nmap_data.get("devices") or []):
            shown = self._nmap_display_device(device)
            left = float(shown["x"])
            top = float(shown["y"])
            if left <= x <= left + CARD_W and top <= y <= top + CARD_H:
                return str(device["id"])
        return ""

    def _nmap_cable_at(self, x: float, y: float) -> str:
        devices = {
            item["id"]: self._nmap_display_device(item)
            for item in self._nmap_data.get("devices") or []
        }
        best_id = ""
        best = 12.0
        for cable in self._nmap_data.get("cables") or []:
            ends = self._nmap_cable_ends(cable, devices)
            if ends is None:
                continue
            _start, _end, x1, y1, x2, y2 = ends
            dist = point_line_distance(x, y, x1, y1, x2, y2)
            if dist < best:
                best = dist
                best_id = cable["id"]
        return best_id

    def _nmap_nearer_end(
        self, cable: dict[str, Any], x: float, y: float
    ) -> dict[str, Any] | None:
        devices = {
            item["id"]: self._nmap_display_device(item)
            for item in self._nmap_data.get("devices") or []
        }
        ends = self._nmap_cable_ends(cable, devices)
        if ends is None:
            return None
        start, end, x1, y1, x2, y2 = ends
        if math.hypot(x - x1, y - y1) <= math.hypot(x - x2, y - y2):
            return start
        return end

    def _nmap_on_motion(self, event: tk.Event) -> None:
        if self._nmap_drag_id or self._nmap_connect_mode:
            self._nmap_hide_tooltip()
            return
        x, y = self._nmap_canvas_xy(event)
        if self._nmap_device_at(x, y):
            self._nmap_hide_tooltip()
            return
        cable_id = self._nmap_cable_at(x, y)
        if not cable_id:
            self._nmap_hide_tooltip()
            return
        cable = find_cable(self._nmap_data, cable_id)
        if cable is None:
            self._nmap_hide_tooltip()
            return
        device = self._nmap_nearer_end(cable, x, y)
        if device is None:
            self._nmap_hide_tooltip()
            return
        other_id = cable["b"] if device["id"] == cable["a"] else cable["a"]
        other = find_device(self._nmap_data, other_id)
        ip_addr = cable_ip(cable, str(device["id"])) or self.t("network_map.ip_missing")
        other_name = other.get("name") if other else self.t("network_map.device")
        self._nmap_tooltip.configure(
            text=self.t(
                "network_map.cable_tip",
                name=device.get("name"),
                other=other_name,
                ip=ip_addr,
            )
        )
        self._nmap_tooltip.place(
            x=event.x_root - self.root.winfo_rootx() + 16,
            y=event.y_root - self.root.winfo_rooty() + 16,
        )
        self._nmap_tooltip.lift()
        if self._nmap_hover_cable != cable_id:
            self._nmap_hover_cable = cable_id

    def _nmap_hide_tooltip(self) -> None:
        tooltip = getattr(self, "_nmap_tooltip", None)
        if tooltip is not None:
            try:
                tooltip.place_forget()
            except tk.TclError:
                pass
        self._nmap_hover_cable = ""

    def _nmap_on_press(self, event: tk.Event) -> None:
        self._nmap_canvas.focus_set()
        x, y = self._nmap_canvas_xy(event)
        device_id = self._nmap_device_at(x, y)
        if self._nmap_connect_mode:
            if device_id:
                self._nmap_connect_click(device_id)
            return
        if device_id:
            device = find_device(self._nmap_data, device_id)
            if device is None:
                return
            self._nmap_selected_device = device_id
            self._nmap_selected_cable = ""
            self._nmap_drag_id = device_id
            shown = self._nmap_display_device(device)
            self._nmap_drag_dx = x - float(shown["x"])
            self._nmap_drag_dy = y - float(shown["y"])
            self._nmap_drag_moved = False
            self._nmap_redraw()
            return
        cable_id = self._nmap_cable_at(x, y)
        self._nmap_selected_device = ""
        self._nmap_selected_cable = cable_id
        self._nmap_drag_id = ""
        self._nmap_redraw()

    def _nmap_on_drag(self, event: tk.Event) -> None:
        if not self._nmap_drag_id or self._nmap_connect_mode:
            return
        device = find_device(self._nmap_data, self._nmap_drag_id)
        if device is None:
            return
        x, y = self._nmap_canvas_xy(event)
        device["x"] = x - self._nmap_offset_x - self._nmap_drag_dx
        device["y"] = y - self._nmap_offset_y - self._nmap_drag_dy
        self._nmap_drag_moved = True
        shown = self._nmap_display_device(device)
        item = self._nmap_card_items.get(self._nmap_drag_id)
        if item is not None:
            self._nmap_canvas.coords(item, float(shown["x"]), float(shown["y"]))
        self._nmap_draw_cables()
        for _device_id, card_item in self._nmap_card_items.items():
            self._nmap_canvas.tag_raise(card_item)

    def _nmap_on_release(self, _event: tk.Event) -> None:
        if self._nmap_drag_id and self._nmap_drag_moved:
            self._nmap_mark_dirty()
            self.persist_network_map()
        self._nmap_drag_id = ""
        self._nmap_drag_moved = False

    def _nmap_on_double(self, event: tk.Event) -> None:
        x, y = self._nmap_canvas_xy(event)
        device_id = self._nmap_device_at(x, y)
        if device_id:
            self._nmap_selected_device = device_id
            self._nmap_edit_selected()
            return
        cable_id = self._nmap_cable_at(x, y)
        if cable_id:
            self._nmap_selected_cable = cable_id
            self._nmap_selected_device = ""
            self._nmap_edit_selected_cable()

    def _nmap_on_right(self, event: tk.Event) -> None:
        x, y = self._nmap_canvas_xy(event)
        device_id = self._nmap_device_at(x, y)
        old_menu = getattr(self, "_nmap_menu", None)
        if old_menu is not None:
            try:
                old_menu.destroy()
            except tk.TclError:
                pass
            self._nmap_menu = None
        if not device_id and not self._nmap_cable_at(x, y):
            return
        menu = tk.Menu(self.root, tearoff=0, bg=SURFACE, fg=TEXT)
        self._nmap_menu = menu
        if device_id:
            self._nmap_selected_device = device_id
            self._nmap_selected_cable = ""
            self._nmap_redraw()
            menu.add_command(
                label=self.t("network_map.edit"), command=self._nmap_edit_selected
            )
            menu.add_command(
                label=self.t("network_map.connect_from_here"),
                command=lambda: self._nmap_start_connect_from(device_id),
            )
            menu.add_command(
                label=self.t("network_map.delete"), command=self._nmap_delete_selected
            )
        else:
            cable_id = self._nmap_cable_at(x, y)
            self._nmap_selected_cable = cable_id
            self._nmap_selected_device = ""
            self._nmap_redraw()
            menu.add_command(
                label=self.t("network_map.cable_ips"),
                command=self._nmap_edit_selected_cable,
            )
            menu.add_command(
                label=self.t("network_map.delete_cable"),
                command=self._nmap_delete_selected,
            )
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def _nmap_on_list_select(self, _event: tk.Event) -> None:
        selection = self._nmap_device_list.curselection()
        if not selection:
            return
        self._nmap_selected_device = self._nmap_list_ids[int(selection[0])]
        self._nmap_selected_cable = ""
        self._nmap_redraw()

    def _nmap_add_device(self) -> None:
        """Öffnet den Dialog für ein neues Gerät."""
        NetworkMapDeviceDialog(self.root, self.t, on_save=self._nmap_store_device)

    def _nmap_edit_selected_cable(self) -> None:
        """Öffnet die IP-Eingabe für das markierte Kabel."""
        cable = find_cable(self._nmap_data, self._nmap_selected_cable)
        if cable is None:
            messagebox.showinfo(
                self.t("network_map.cable_ips"),
                self.t("network_map.pick_cable"),
            )
            return
        device_a = find_device(self._nmap_data, str(cable["a"]))
        device_b = find_device(self._nmap_data, str(cable["b"]))
        if device_a is None or device_b is None:
            return

        def save_ips(ip_a: str, ip_b: str) -> None:
            set_cable_ip(cable, str(device_a["id"]), ip_a)
            set_cable_ip(cable, str(device_b["id"]), ip_b)
            self._nmap_mark_dirty()
            self.persist_network_map()
            self._nmap_redraw()

        NetworkMapCableDialog(
            self.root, self.t, cable, device_a, device_b, on_save=save_ips
        )

    def _nmap_edit_selected(self) -> None:
        """Öffnet den Bearbeiten-Dialog des markierten Geräts."""
        if not self._nmap_selected_device:
            messagebox.showinfo(
                self.t("network_map.edit"),
                self.t("network_map.pick_device"),
            )
            return
        device = find_device(self._nmap_data, self._nmap_selected_device)
        if device is None:
            return
        NetworkMapDeviceDialog(
            self.root, self.t, device=device, on_save=self._nmap_store_device
        )

    def _nmap_store_device(self, incoming: dict[str, Any]) -> None:
        existing = find_device(self._nmap_data, incoming["id"])
        if existing is None:
            incoming["x"], incoming["y"] = next_device_position(
                self._nmap_data.get("devices") or []
            )
            self._nmap_data.setdefault("devices", []).append(incoming)
        else:
            existing.update(
                {
                    "kind": incoming["kind"],
                    "name": incoming["name"],
                    "model": incoming["model"],
                    "ip": incoming["ip"],
                    "image": incoming["image"],
                }
            )
        self._nmap_selected_device = incoming["id"]
        self._nmap_card_cache.clear()
        self._nmap_mark_dirty()
        self.persist_network_map()
        self._nmap_center_pending = True
        self._nmap_fit_devices_in_view()

    def _nmap_toggle_connect(self) -> None:
        """Schaltet den Kabel-Modus um."""
        if self._nmap_connect_mode:
            self._nmap_cancel_connect()
            return
        if len(self._nmap_data.get("devices") or []) < 2:
            messagebox.showinfo(
                self.t("network_map.connect_cable"),
                self.t("network_map.need_two"),
            )
            return
        self._nmap_connect_mode = True
        self._nmap_connect_from = self._nmap_selected_device
        self._nmap_selected_cable = ""
        self._nmap_canvas.focus_set()
        self._nmap_redraw()

    def _nmap_start_connect_from(self, device_id: str) -> None:
        self._nmap_connect_mode = True
        self._nmap_connect_from = device_id
        self._nmap_selected_device = device_id
        self._nmap_redraw()

    def _nmap_connect_click(self, device_id: str) -> None:
        if not self._nmap_connect_from:
            self._nmap_connect_from = device_id
            self._nmap_selected_device = device_id
            self._nmap_selected_cable = ""
            self._nmap_redraw()
            return
        if device_id == self._nmap_connect_from:
            self._nmap_status.set(self.t("network_map.pick_other"))
            return
        cable = add_cable(self._nmap_data, self._nmap_connect_from, device_id)
        if cable is None:
            self._nmap_status.set(self.t("network_map.already_connected"))
        else:
            self._nmap_mark_dirty()
            self.persist_network_map()
        self._nmap_connect_from = ""
        self._nmap_connect_mode = False
        self._nmap_selected_cable = ""
        self._nmap_selected_device = device_id
        self._nmap_redraw()
        if cable is not None:
            self._nmap_edit_selected_cable()

    def _nmap_cancel_connect(self) -> None:
        self._nmap_connect_mode = False
        self._nmap_connect_from = ""
        self._nmap_redraw()

    def _nmap_delete_selected(self) -> None:
        """Löscht das markierte Gerät oder Kabel."""
        if self._nmap_selected_device:
            device = find_device(self._nmap_data, self._nmap_selected_device)
            name = device.get("name") if device else self.t("network_map.device")
            if not messagebox.askyesno(
                self.t("network_map.delete"),
                self.t("network_map.delete_confirm", name=name),
            ):
                return
            device_id = self._nmap_selected_device
            remove_device(self._nmap_data, device_id)
            delete_device_image(device_id)
            self._nmap_selected_device = ""
            self._nmap_selected_cable = ""
            self._nmap_card_cache.clear()
            self._nmap_mark_dirty()
            self.persist_network_map()
            self._nmap_fit_devices_in_view()
            return
        if not self._nmap_selected_cable:
            return
        if not messagebox.askyesno(
            self.t("network_map.delete_cable"),
            self.t("network_map.delete_cable_confirm"),
        ):
            return
        remove_cable(self._nmap_data, self._nmap_selected_cable)
        self._nmap_selected_cable = ""
        self._nmap_mark_dirty()
        self.persist_network_map()
        self._nmap_fit_devices_in_view()
