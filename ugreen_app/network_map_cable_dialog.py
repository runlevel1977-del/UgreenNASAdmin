# -*- coding: utf-8 -*-
"""Dialog zum Eintragen der IP-Adressen an beiden Kabelenden."""

from __future__ import annotations

import tkinter as tk
from typing import Any, Callable

from ugreen_app.network_map_store import KIND_LABELS, cable_ip

BG = "#0f172a"
TEXT = "#e5e7eb"
MUTED = "#9ca3af"
BORDER = "#334155"
ACCENT = "#3498db"
INPUT_BG = "#0b1220"

Translate = Callable[..., str]


class NetworkMapCableDialog(tk.Toplevel):
    """Eingabe der Anschluss-IP an jedem Ende eines Netzwerkkabels."""

    def __init__(
        self,
        master: tk.Misc,
        translate: Translate,
        cable: dict[str, Any],
        device_a: dict[str, Any],
        device_b: dict[str, Any],
        on_save: Callable[[str, str], None] | None = None,
    ) -> None:
        super().__init__(master)
        self._t = translate
        self.title(self._t("network_map.cable_ips"))
        self.configure(bg=BG)
        self.resizable(False, False)
        self.transient(master)
        self.grab_set()
        self._on_save = on_save
        self.ip_a = tk.StringVar(value=cable_ip(cable, str(device_a["id"])))
        self.ip_b = tk.StringVar(value=cable_ip(cable, str(device_b["id"])))

        pad = tk.Frame(self, bg=BG, padx=18, pady=16)
        pad.pack(fill=tk.BOTH, expand=True)
        tk.Label(
            pad,
            text=self._t(
                "network_map.cable_hint",
                a=device_a.get("name"),
                b=device_b.get("name"),
            ),
            bg=BG,
            fg=TEXT,
            justify=tk.LEFT,
        ).pack(anchor="w", pady=(0, 12))
        self._ip_row(pad, device_a, self.ip_a)
        self._ip_row(pad, device_b, self.ip_b)

        actions = tk.Frame(self, bg=BG, padx=18, pady=12)
        actions.pack(fill=tk.X)
        tk.Button(
            actions,
            text=self._t("network_map.cancel"),
            command=self.destroy,
            bg="#334155",
            fg="#ffffff",
            relief=tk.FLAT,
            padx=12,
            pady=5,
        ).pack(side=tk.RIGHT)
        tk.Button(
            actions,
            text=self._t("network_map.save"),
            command=self._save,
            bg=ACCENT,
            fg="#ffffff",
            relief=tk.FLAT,
            padx=12,
            pady=5,
        ).pack(side=tk.RIGHT, padx=(0, 8))
        self.after(40, self._center)

    def _ip_row(
        self, parent: tk.Widget, device: dict[str, Any], variable: tk.StringVar
    ) -> None:
        kind = KIND_LABELS.get(str(device.get("kind")), "Gerät")
        tk.Label(
            parent,
            text=self._t(
                "network_map.cable_ip_at",
                name=device.get("name"),
                kind=kind,
            ),
            bg=BG,
            fg=MUTED,
        ).pack(anchor="w")
        entry = tk.Entry(
            parent,
            textvariable=variable,
            bg=INPUT_BG,
            fg=TEXT,
            insertbackground=TEXT,
            relief=tk.FLAT,
            highlightthickness=1,
            highlightbackground=BORDER,
            highlightcolor=ACCENT,
            width=36,
        )
        entry.pack(fill=tk.X, pady=(2, 10), ipady=5)

    def _center(self) -> None:
        self.update_idletasks()
        parent = self.master
        x = parent.winfo_rootx() + (parent.winfo_width() - self.winfo_width()) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - self.winfo_height()) // 2
        self.geometry(f"+{max(x, 40)}+{max(y, 40)}")

    def _save(self) -> None:
        if self._on_save:
            self._on_save(self.ip_a.get().strip(), self.ip_b.get().strip())
        self.destroy()
