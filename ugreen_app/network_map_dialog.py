# -*- coding: utf-8 -*-
"""Dialog zum Anlegen und Bearbeiten eines Netzwerkgeräts ohne Zugangsdaten."""

from __future__ import annotations

import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Any, Callable

from PIL import Image, ImageTk

from ugreen_app.network_map_images import (
    copy_device_image,
    delete_device_image,
    download_first_symbol,
    download_symbol,
    fallback_symbol,
    import_local_symbol,
    load_device_symbol,
    save_symbol,
    search_device_images,
)
from ugreen_app.network_map_store import DEVICE_KINDS, KIND_LABELS, new_id

BG = "#0f172a"
SURFACE = "#111827"
TEXT = "#e5e7eb"
MUTED = "#9ca3af"
BORDER = "#334155"
ACCENT = "#3498db"
INPUT_BG = "#0b1220"

Translate = Callable[..., str]


class NetworkMapDeviceDialog(tk.Toplevel):
    """Eingabe für NAS, Router, Switch oder PC inklusive automatischer Bildsuche."""

    def __init__(
        self,
        master: tk.Misc,
        translate: Translate,
        device: dict[str, Any] | None = None,
        on_save: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        super().__init__(master)
        self._t = translate
        self.title(
            self._t("network_map.edit_device")
            if device
            else self._t("network_map.add_device")
        )
        self.configure(bg=BG)
        self.resizable(False, False)
        self.transient(master)
        self.grab_set()
        self._on_save = on_save
        self._device_id = str((device or {}).get("id") or new_id())
        self._preview_stem = f"{self._device_id}_dlg"
        self._image_rel = str((device or {}).get("image") or "")
        self._saved_image_rel = self._image_rel
        self._candidates: list[dict[str, str]] = []
        self._candidate_index = 0
        self._preview_photo: ImageTk.PhotoImage | None = None
        self._search_job = 0
        self._busy = False
        self._closed = False
        self._custom_image = bool(self._image_rel)
        self._search_failed = False
        self._last_model = str((device or {}).get("model") or "").strip()

        self.kind_var = tk.StringVar(value=str((device or {}).get("kind") or "nas"))
        self.name_var = tk.StringVar(value=str((device or {}).get("name") or ""))
        self.model_var = tk.StringVar(value=str((device or {}).get("model") or ""))
        self.ip_var = tk.StringVar(value=str((device or {}).get("ip") or ""))
        self.status_var = tk.StringVar(value=self._t("network_map.model_hint"))

        self._build()
        self._refresh_preview()
        self.model_var.trace_add("write", self._on_model_typed)
        self.protocol("WM_DELETE_WINDOW", self._cancel)
        self.after(50, self._center)
        if self.model_var.get().strip() and not self._image_rel:
            self.after(200, self.start_search)

    def _center(self) -> None:
        self.update_idletasks()
        parent = self.master
        x = parent.winfo_rootx() + (parent.winfo_width() - self.winfo_width()) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - self.winfo_height()) // 2
        self.geometry(f"+{max(x, 40)}+{max(y, 40)}")

    def _build(self) -> None:
        pad = tk.Frame(self, bg=BG, padx=18, pady=16)
        pad.pack(fill=tk.BOTH, expand=True)

        form = tk.Frame(pad, bg=BG)
        form.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self._label(form, self._t("network_map.kind"))
        kinds = tk.Frame(form, bg=BG)
        kinds.pack(anchor="w", pady=(0, 10))
        self._kind_btns: dict[str, tk.Button] = {}
        for kind in DEVICE_KINDS:
            button = tk.Button(
                kinds,
                text=KIND_LABELS[kind],
                command=lambda current=kind: self._select_kind(current),
                relief=tk.FLAT,
                padx=12,
                pady=5,
                cursor="hand2",
                font=("Segoe UI", 9),
            )
            button.pack(side=tk.LEFT, padx=(0, 8))
            self._kind_btns[kind] = button
        self._paint_kinds()

        self._label(form, self._t("network_map.name"))
        self._entry(form, self.name_var)
        self._label(form, self._t("network_map.model"))
        model_entry = self._entry(form, self.model_var)
        model_entry.bind("<FocusOut>", lambda _event: self._on_model_focus_out())
        model_entry.bind("<Return>", lambda _event: self.start_search())
        self._label(form, self._t("network_map.ip_optional"))
        self._entry(form, self.ip_var)

        btns = tk.Frame(form, bg=BG)
        btns.pack(fill=tk.X, pady=(8, 0))
        self._button(btns, self._t("network_map.search_image"), self.start_search).pack(
            side=tk.LEFT
        )
        self._button(btns, self._t("network_map.next_image"), self.next_image).pack(
            side=tk.LEFT, padx=(8, 0)
        )
        self._button(btns, self._t("network_map.choose_file"), self.choose_file).pack(
            side=tk.LEFT, padx=(8, 0)
        )

        tk.Label(
            form,
            textvariable=self.status_var,
            bg=BG,
            fg=MUTED,
            wraplength=340,
            justify=tk.LEFT,
        ).pack(anchor="w", pady=(12, 0))

        side = tk.Frame(pad, bg=SURFACE, padx=12, pady=12)
        side.pack(side=tk.RIGHT, fill=tk.Y, padx=(18, 0))
        tk.Label(side, text=self._t("network_map.symbol"), bg=SURFACE, fg=MUTED).pack(
            anchor="w"
        )
        self.preview = tk.Label(side, bg=SURFACE)
        self.preview.pack(pady=(8, 0))

        actions = tk.Frame(self, bg=BG, padx=18, pady=12)
        actions.pack(fill=tk.X)
        self._button(
            actions, self._t("network_map.cancel"), self._cancel, secondary=True
        ).pack(side=tk.RIGHT)
        self._button(actions, self._t("network_map.save"), self._save).pack(
            side=tk.RIGHT, padx=(0, 8)
        )

    def _label(self, parent: tk.Widget, text: str) -> None:
        tk.Label(parent, text=text, bg=BG, fg=MUTED).pack(anchor="w")

    def _entry(self, parent: tk.Widget, variable: tk.StringVar) -> tk.Entry:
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
            width=38,
        )
        entry.pack(fill=tk.X, pady=(2, 10), ipady=5)
        return entry

    def _button(
        self,
        parent: tk.Widget,
        text: str,
        command: Callable[[], None],
        secondary: bool = False,
    ) -> tk.Button:
        return tk.Button(
            parent,
            text=text,
            command=command,
            bg="#334155" if secondary else ACCENT,
            fg="#ffffff",
            activebackground="#1d4ed8" if not secondary else "#475569",
            activeforeground="#ffffff",
            relief=tk.FLAT,
            padx=12,
            pady=6,
            cursor="hand2",
            font=("Segoe UI", 9),
        )

    def _select_kind(self, kind: str) -> None:
        """Setzt die Geräteart und aktualisiert das Symbol.

        Args:
            kind: Gewählte Art.
        """
        self.kind_var.set(kind)
        self._paint_kinds()
        self._refresh_preview()

    def _paint_kinds(self) -> None:
        current = self.kind_var.get()
        for kind, button in self._kind_btns.items():
            active = kind == current
            button.configure(
                bg=ACCENT if active else SURFACE,
                fg="#ffffff" if active else TEXT,
                activebackground="#1d4ed8" if active else "#1f2937",
                activeforeground="#ffffff",
            )

    def _on_model_typed(self, *_args: object) -> None:
        if self._busy:
            return
        self.status_var.set(self._t("network_map.search_when_ready"))

    def _refresh_preview(self) -> None:
        kind = self.kind_var.get()
        label = self.model_var.get().strip() or KIND_LABELS.get(kind, kind)
        image = load_device_symbol(self._image_rel, kind, label)
        preview = image.resize((160, 160), Image.Resampling.LANCZOS)
        self._preview_photo = ImageTk.PhotoImage(preview)
        self.preview.configure(image=self._preview_photo)

    def _on_model_focus_out(self) -> None:
        """Sucht nur, wenn sich das Modell geändert hat und kein eigenes Bild gesetzt ist."""
        query = self.model_var.get().strip()
        if query == self._last_model:
            return
        if self._custom_image:
            self._last_model = query
            return
        self.start_search()

    def _source_label(self, source: str) -> str:
        """Übersetzt die Bildquelle für die Statuszeile.

        Args:
            source: Interner Quellenname.

        Returns:
            Sichtbarer Text in der aktuellen Sprache.
        """
        key = {
            "search": "network_map.source_search",
            "UGREEN": "network_map.source_ugreen",
            "QNAP": "network_map.source_qnap",
            "Internet": "network_map.source_internet",
        }.get(source or "", "network_map.source_internet")
        return self._t(key)

    def start_search(self) -> None:
        """Startet die automatische Bildsuche im Hintergrund."""
        query = self.model_var.get().strip()
        if not query or self._busy:
            return
        self._busy = True
        self._search_failed = False
        self._custom_image = False
        self._last_model = query
        self._search_job += 1
        job = self._search_job
        kind = self.kind_var.get()
        self.status_var.set(self._t("network_map.searching"))

        def worker() -> None:
            error = ""
            candidates: list[dict[str, str]] = []
            saved: tuple[str, dict[str, str]] | None = None
            try:
                candidates = search_device_images(query, kind)
                saved = download_first_symbol(candidates, self._preview_stem)
            except Exception as exc:  # noqa: BLE001
                error = str(exc)
            try:
                self.after(
                    0,
                    lambda: self._search_done(job, candidates, saved, error),
                )
            except tk.TclError:
                delete_device_image(self._preview_stem)

        threading.Thread(target=worker, daemon=True).start()

    def _search_done(
        self,
        job: int,
        candidates: list[dict[str, str]],
        saved: tuple[str, dict[str, str]] | None,
        error: str,
    ) -> None:
        if self._closed or job != self._search_job:
            delete_device_image(self._preview_stem)
            return
        self._busy = False
        self._candidates = candidates
        self._candidate_index = 0
        if saved:
            self._image_rel = saved[0]
            source = self._source_label(saved[1].get("source") or "Internet")
            title = saved[1].get("title") or self.model_var.get().strip()
            self.status_var.set(
                self._t("network_map.image_taken", source=source, title=title)
            )
        else:
            self._search_failed = True
            self.status_var.set(
                self._t("network_map.search_failed")
                if error
                else self._t("network_map.no_image")
            )
            if not self._saved_image_rel:
                kind = self.kind_var.get()
                fallback = fallback_symbol(
                    kind, self.model_var.get().strip() or KIND_LABELS[kind]
                )
                self._image_rel = save_symbol(fallback, self._preview_stem)
        self._refresh_preview()

    def next_image(self) -> None:
        """Nimmt den nächsten gefundenen Bildtreffer."""
        if not self._candidates:
            self.start_search()
            return
        self._candidate_index = (self._candidate_index + 1) % len(self._candidates)
        item = self._candidates[self._candidate_index]
        self.status_var.set(self._t("network_map.loading_other"))

        def worker() -> None:
            error = ""
            path = ""
            try:
                path = download_symbol(item["url"], self._preview_stem)
            except Exception as exc:  # noqa: BLE001
                error = str(exc)
            try:
                self.after(0, lambda: self._next_done(path, item, error))
            except tk.TclError:
                delete_device_image(self._preview_stem)

        threading.Thread(target=worker, daemon=True).start()

    def _next_done(self, path: str, item: dict[str, str], error: str) -> None:
        if self._closed:
            delete_device_image(self._preview_stem)
            return
        if path:
            self._image_rel = path
            self._custom_image = False
            self.status_var.set(
                self._t(
                    "network_map.image_taken",
                    source=self._source_label(item.get("source") or "Internet"),
                    title=item.get("title") or item.get("url"),
                )
            )
            self._refresh_preview()
            return
        self.status_var.set(self._t("network_map.image_load_failed"))
        if error:
            self.status_var.set(self._t("network_map.image_load_failed"))

    def choose_file(self) -> None:
        """Übernimmt ein eigenes Bild von der Festplatte."""
        chosen = filedialog.askopenfilename(
            parent=self,
            title=self._t("network_map.choose_file"),
            filetypes=[
                (self._t("network_map.images"), "*.png;*.jpg;*.jpeg;*.webp;*.bmp;*.gif"),
                (self._t("network_map.all_files"), "*.*"),
            ],
        )
        if not chosen:
            return
        try:
            self._image_rel = import_local_symbol(Path(chosen), self._preview_stem)
        except (OSError, ValueError):
            messagebox.showerror(
                self._t("network_map.symbol"),
                self._t("network_map.file_unreadable"),
            )
            return
        self._custom_image = True
        self._search_failed = False
        self.status_var.set(self._t("network_map.own_image"))
        self._refresh_preview()

    def _save(self) -> None:
        name = self.name_var.get().strip()
        model = self.model_var.get().strip()
        kind = self.kind_var.get()
        if kind not in DEVICE_KINDS:
            kind = "pc"
        if not name:
            name = model or KIND_LABELS[kind]
        if model and not self._image_rel and not self._busy and not self._search_failed:
            self.start_search()
            self.status_var.set(self._t("network_map.wait_search"))
            return
        if self._busy:
            self.status_var.set(self._t("network_map.wait_search"))
            return
        image_rel = self._image_rel
        if image_rel.endswith(f"{self._preview_stem}.png"):
            copied = copy_device_image(self._preview_stem, self._device_id)
            if copied:
                image_rel = copied
        elif not image_rel and model:
            kind_label = KIND_LABELS[kind]
            fallback = fallback_symbol(kind, model or kind_label)
            image_rel = save_symbol(fallback, self._device_id)
        device = {
            "id": self._device_id,
            "kind": kind,
            "name": name,
            "model": model,
            "ip": self.ip_var.get().strip(),
            "image": image_rel,
        }
        if self._on_save:
            self._on_save(device)
        self._closed = True
        delete_device_image(self._preview_stem)
        self.destroy()

    def _cancel(self) -> None:
        """Schließt den Dialog und verwirft ungespeicherte Bildänderungen."""
        self._closed = True
        self._search_job += 1
        delete_device_image(self._preview_stem)
        self.destroy()
