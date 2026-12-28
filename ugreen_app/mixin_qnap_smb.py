# -*- coding: utf-8 -*-
"""Tab „NAS ↔ NAS“: Ugreen (SSH) links, zweites NAS (SMB) rechts — Zugangsdaten in Settings."""
from __future__ import annotations

import nas_utils
import os
import posixpath
import shlex
import shutil
import sys
import tempfile
import threading
import tkinter as tk
from tkinter import messagebox, ttk

_QNAP_PH = "qnap_smb_placeholder"
_N2N_TAB_INDEX = 4


class MixinQnapSmb:
    def n2n_clear_peer_tree_ui(self) -> None:
        """SMB-Peer-Baum leeren (z. B. nach Profilwechsel), Verbindungen vorher per n2n_disconnect_peer_smb trennen."""
        if sys.platform != "win32":
            return
        tree = getattr(self, "tree_n2n_peer", None)
        if tree is None:
            return
        try:
            if not tree.winfo_exists():
                return
        except tk.TclError:
            return
        try:
            for c in tree.get_children():
                tree.delete(c)
        except tk.TclError:
            return
        try:
            self._n2n_peer_meta.clear()
        except Exception:
            pass
        w = getattr(self, "lbl_n2n_peer_path", None)
        if w is not None:
            try:
                if w.winfo_exists():
                    w.config(text=self.t("nas2nas.peer_path_placeholder"))
            except tk.TclError:
                pass
        self._n2n_peer_set_status("")

    def _n2n_busy_enter(self) -> None:
        self._n2n_smb_busy = int(getattr(self, "_n2n_smb_busy", 0) or 0) + 1

    def _n2n_busy_leave(self) -> None:
        self._n2n_smb_busy = max(0, int(getattr(self, "_n2n_smb_busy", 0) or 0) - 1)

    def _n2n_start_thread(self, work) -> None:
        """SMB-Sitzung halten, solange ein Hintergrundlauf auf die Freigabe zugreift."""

        def _run() -> None:
            self._n2n_busy_enter()
            try:
                work()
            finally:
                try:
                    self.root.after(0, self._n2n_busy_leave)
                except tk.TclError:
                    self._n2n_busy_leave()

        threading.Thread(target=_run, daemon=True).start()

    def n2n_disconnect_peer_smb(self) -> None:
        conns = getattr(self, "_n2n_smb_connected", None)
        if not conns:
            return
        try:
            from ugreen_app import win_smb_peer

            win_smb_peer.disconnect_many(list(conns))
        except Exception:
            pass
        try:
            self._n2n_smb_connected.clear()
        except Exception:
            pass

    def _n2n_on_notebook_tab_changed(self, idx: int) -> None:
        prev = getattr(self, "_n2n_prev_notebook_idx", None)
        self._n2n_prev_notebook_idx = idx
        if prev == _N2N_TAB_INDEX and idx != _N2N_TAB_INDEX:
            if int(getattr(self, "_n2n_smb_busy", 0) or 0) > 0:
                return
            self.n2n_disconnect_peer_smb()

    @staticmethod
    def _tk_entry_value(entry, default: str = "", *, strip: bool = True) -> str:
        """Liest Entry-Text nur wenn das Widget noch existiert (nach rebuild_ui sind alte Tk-Namen ungültig)."""
        if entry is None:
            return default
        try:
            if not entry.winfo_exists():
                return default
            s = entry.get()
            return (s or "").strip() if strip else (s or "")
        except tk.TclError:
            return default

    def _second_nas_creds(self) -> tuple[str, str, str]:
        h = self._tk_entry_value(getattr(self, "entry_settings_second_nas_host", None))
        u = self._tk_entry_value(getattr(self, "entry_settings_second_nas_user", None))
        p = self._tk_entry_value(getattr(self, "entry_settings_second_nas_pwd", None), strip=False)
        return h, u, p

    def _second_nas_peer_display_name(self) -> str:
        s = self._tk_entry_value(getattr(self, "entry_settings_second_nas_peer_label", None))
        if s:
            return s
        return self.t("nas2nas.peer_display_default")

    def _n2n_refresh_peer_pane_title(self) -> None:
        w = getattr(self, "lbl_n2n_peer_pane_title", None)
        if w is None:
            return
        try:
            if w.winfo_exists():
                w.config(text=self._second_nas_peer_display_name())
        except tk.TclError:
            pass

    @staticmethod
    def _parse_unc_server_share(unc: str) -> tuple[str | None, str | None]:
        u = (unc or "").replace("/", "\\").rstrip("\\")
        if not u.startswith("\\\\"):
            return None, None
        parts = [x for x in u[2:].split("\\") if x]
        if len(parts) < 2:
            return None, None
        return parts[0], parts[1]

    def setup_nas_to_nas_tab(self) -> None:
        tab = self.tab_nas2nas
        self._n2n_smb_connected = set()
        self._n2n_peer_meta: dict[str, dict] = {}

        shell = tk.Frame(tab, bg=self.color_bg_left)
        shell.pack(fill=tk.BOTH, expand=True, padx=20, pady=20)

        toolbar = self._ui_rounded_card_pack(
            shell,
            fill=tk.X,
            pady=(0, 8),
            hug_inner_height=True,
            inner_pad=5,
            card_radius=11,
        )
        t_main = tk.Frame(toolbar, bg=self.color_surface)
        t_main.pack(fill=tk.X, padx=12, pady=(6, 2))

        btn_col = tk.Frame(t_main, bg=self.color_surface)
        btn_col.pack(side=tk.LEFT, anchor=tk.N, padx=(0, 12))
        _n2n_btn_kw = dict(padx=11, pady=6, radius=10)
        self.create_modern_btn(
            btn_col,
            self.t("nas2nas.scan_ugreen"),
            lambda: self._nas_explorer_scan_tree(self.tree_n2n_ugreen, self.lbl_n2n_ugreen_path),
            self.color_btn_blue,
            **_n2n_btn_kw,
        ).pack(side=tk.TOP, fill=tk.X)
        self.create_modern_btn(
            btn_col,
            self.t("migration.open_btn"),
            self.open_migration_assistant,
            self.color_btn_purple,
            **_n2n_btn_kw,
        ).pack(side=tk.TOP, fill=tk.X, pady=(5, 0))
        if sys.platform == "win32":
            self.create_modern_btn(
                btn_col,
                self.t("qnap_smb.scan_btn"),
                self._n2n_peer_scan_clicked,
                self.color_btn_purple,
                **_n2n_btn_kw,
            ).pack(side=tk.TOP, fill=tk.X, pady=(5, 0))

        info_col = tk.Frame(t_main, bg=self.color_surface)
        info_col.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        tk.Label(
            info_col,
            text=self.t("nas2nas.toolbar_ugreen"),
            bg=self.color_surface,
            fg=self.color_text,
            font=self.font_bold,
            anchor="w",
        ).pack(anchor="w", fill=tk.X)
        tk.Label(
            info_col,
            text=self.t("nas2nas.toolbar_peer"),
            bg=self.color_surface,
            fg=self.color_text,
            font=self.font_bold,
            anchor="w",
        ).pack(anchor="w", fill=tk.X, pady=(2, 0))
        if sys.platform == "win32":
            peer_sel_row = tk.Frame(info_col, bg=self.color_surface)
            peer_sel_row.pack(anchor="w", fill=tk.X, pady=(1, 0))
            tk.Label(
                peer_sel_row,
                text=self.t("nas2nas.peer_select_short"),
                bg=self.color_surface,
                fg=self.color_text_muted,
                font=("Segoe UI", 9),
            ).pack(side=tk.LEFT, padx=(0, 8))
            self.combo_n2n_second_peer = ttk.Combobox(peer_sel_row, state="readonly", width=24, font=self.font_base)
            self.combo_n2n_second_peer.pack(side=tk.LEFT)
            self.combo_n2n_second_peer.bind("<<ComboboxSelected>>", self._second_nas_n2n_combo_selected)
        else:
            self.combo_n2n_second_peer = None  # type: ignore[assignment]
        tk.Label(
            info_col,
            text=self.t("nas2nas.smb_credentials_hint"),
            bg=self.color_surface,
            fg=self.color_text_muted,
            font=("Segoe UI", 9),
            wraplength=520,
            justify=tk.LEFT,
            anchor="w",
        ).pack(anchor="w", fill=tk.X, pady=(2, 0))

        self._n2n_lbl_smb_status = tk.Label(toolbar, text="", bg=self.color_surface, fg=self.color_text_muted, font=("Segoe UI", 8))
        self._n2n_lbl_smb_status.pack(side=tk.BOTTOM, anchor="w", padx=12, pady=(3, 6))

        body_outer = self._ui_rounded_card_pack(shell, fill=tk.BOTH, expand=True)
        body_pad = tk.Frame(body_outer, bg=self.color_surface)
        body_pad.pack(fill=tk.BOTH, expand=True, padx=14, pady=14)

        paned = ttk.PanedWindow(body_pad, orient=tk.HORIZONTAL)
        paned.pack(fill=tk.BOTH, expand=True)

        left_pane = tk.Frame(paned, bg=self.color_surface)
        right_pane = tk.Frame(paned, bg=self.color_surface)
        paned.add(left_pane, weight=1)
        paned.add(right_pane, weight=1)

        tk.Label(left_pane, text=self.t("nas2nas.pane_ugreen"), bg=self.color_surface, fg=self.color_text_muted, font=self.font_bold, anchor="w", padx=8, pady=4).pack(fill=tk.X)
        tc_ug = tk.Frame(left_pane, highlightbackground=self.color_border, highlightthickness=1)
        tc_ug.pack(fill=tk.BOTH, expand=True)
        self.lbl_n2n_ugreen_path = tk.Label(tc_ug, text="/", bg=self.color_surface, fg=self.color_text_muted, font=self.font_mono, anchor="w", padx=10, pady=8)
        self.lbl_n2n_ugreen_path.pack(fill=tk.X)
        tw_ug = tk.Frame(tc_ug)
        tw_ug.pack(fill=tk.BOTH, expand=True)
        self.tree_n2n_ugreen = ttk.Treeview(tw_ug, columns=("type", "size", "mtime"), show="tree headings", selectmode="extended")
        self.tree_n2n_ugreen.heading("#0", text=self.t("explorer.col_name"))
        self.tree_n2n_ugreen.heading("type", text=self.t("explorer.col_type"))
        self.tree_n2n_ugreen.heading("size", text=self.t("explorer.col_size"))
        self.tree_n2n_ugreen.heading("mtime", text=self.t("explorer.col_mtime"))
        self.tree_n2n_ugreen.column("type", width=88, anchor=tk.CENTER)
        self.tree_n2n_ugreen.column("size", width=88, anchor=tk.E)
        self.tree_n2n_ugreen.column("mtime", width=120, anchor=tk.CENTER)
        self.tree_n2n_ugreen.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        ysb_ug = ttk.Scrollbar(tw_ug, orient="vertical", command=self.tree_n2n_ugreen.yview)
        ysb_ug.pack(side=tk.RIGHT, fill=tk.Y)
        self.tree_n2n_ugreen.configure(yscrollcommand=ysb_ug.set)
        self.tree_n2n_ugreen.bind("<<TreeviewOpen>>", lambda e: self._nas_explorer_on_expand_tree(self.tree_n2n_ugreen, self.lbl_n2n_ugreen_path, e))
        self.tree_n2n_ugreen.bind("<Double-1>", lambda e: self._nas_tree_double_click(self.tree_n2n_ugreen, self.lbl_n2n_ugreen_path, e))
        self.tree_n2n_ugreen.bind("<<TreeviewSelect>>", lambda e: self._explorer_update_breadcrumb_for_tree(self.tree_n2n_ugreen, self.lbl_n2n_ugreen_path, e))
        self.tree_n2n_ugreen.bind("<Button-1>", lambda e: setattr(self, "_explorer_focus_tree", self.tree_n2n_ugreen))
        self.tree_n2n_ugreen.bind("<Control-a>", lambda e: self._tree_select_all(self.tree_n2n_ugreen))
        self.tree_n2n_ugreen.bind("<Control-A>", lambda e: self._tree_select_all(self.tree_n2n_ugreen))
        self.tree_n2n_ugreen.bind("<Button-1>", lambda e: self._tree_toggle_multiselect_click(self.tree_n2n_ugreen, e), add="+")
        self.tree_n2n_ugreen.bind("<Button-3>", self._n2n_show_menu_ugreen)

        self.lbl_n2n_peer_pane_title = tk.Label(
            right_pane,
            text=self._second_nas_peer_display_name(),
            bg=self.color_surface,
            fg=self.color_text_muted,
            font=self.font_bold,
            anchor="w",
            padx=8,
            pady=4,
        )
        self.lbl_n2n_peer_pane_title.pack(fill=tk.X)
        tc_peer = tk.Frame(right_pane, highlightbackground=self.color_border, highlightthickness=1)
        tc_peer.pack(fill=tk.BOTH, expand=True)
        self.lbl_n2n_peer_path = tk.Label(tc_peer, text=self.t("nas2nas.peer_path_placeholder"), bg=self.color_surface, fg=self.color_text_muted, font=self.font_mono, anchor="w", padx=10, pady=8)
        self.lbl_n2n_peer_path.pack(fill=tk.X)

        peer_inner = tk.Frame(tc_peer)
        peer_inner.pack(fill=tk.BOTH, expand=True)

        self.context_menu_n2n_ugreen = tk.Menu(self.root, tearoff=0, font=self.font_base, bg=self.color_surface, fg=self.color_text, activebackground=self.color_selected_bg, activeforeground=self.color_selected_fg, relief="flat", borderwidth=1)
        self.context_menu_n2n_ugreen.add_command(label=self.t("nas2nas.ctx_upload"), command=self._n2n_ugreen_upload_to_peer)
        self.context_menu_n2n_ugreen.add_command(label=self.t("nas2nas.ctx_delete"), command=self._n2n_ugreen_delete_selected, foreground=self.color_root)

        if sys.platform == "win32":
            self.tree_n2n_peer = ttk.Treeview(
                peer_inner, columns=("typ", "size", "mtime", "hinweis"), show="tree headings", selectmode="extended"
            )
            self.tree_n2n_peer.heading("#0", text=self.t("qnap_smb.col_name"))
            self.tree_n2n_peer.heading("typ", text=self.t("qnap_smb.col_type"))
            self.tree_n2n_peer.heading("size", text=self.t("explorer.col_size"))
            self.tree_n2n_peer.heading("mtime", text=self.t("explorer.col_mtime"))
            self.tree_n2n_peer.heading("hinweis", text=self.t("qnap_smb.col_remark"))
            self.tree_n2n_peer.column("typ", width=64, anchor=tk.CENTER)
            self.tree_n2n_peer.column("size", width=80, anchor=tk.E)
            self.tree_n2n_peer.column("mtime", width=110, anchor=tk.CENTER)
            self.tree_n2n_peer.column("hinweis", width=96, anchor=tk.W)
            self.tree_n2n_peer.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            ysb_p = ttk.Scrollbar(peer_inner, orient="vertical", command=self.tree_n2n_peer.yview)
            ysb_p.pack(side=tk.RIGHT, fill=tk.Y)
            self.tree_n2n_peer.configure(yscrollcommand=ysb_p.set)
            self.tree_n2n_peer.bind("<<TreeviewOpen>>", self._n2n_peer_on_open)
            self.tree_n2n_peer.bind("<Control-a>", lambda e: self._tree_select_all(self.tree_n2n_peer))
            self.tree_n2n_peer.bind("<Control-A>", lambda e: self._tree_select_all(self.tree_n2n_peer))
            self.tree_n2n_peer.bind("<Button-1>", lambda e: self._tree_toggle_multiselect_click(self.tree_n2n_peer, e), add="+")
            self.tree_n2n_peer.bind("<Button-3>", self._n2n_show_menu_peer)

            self.context_menu_n2n_peer = tk.Menu(self.root, tearoff=0, font=self.font_base, bg=self.color_surface, fg=self.color_text, activebackground=self.color_selected_bg, activeforeground=self.color_selected_fg, relief="flat", borderwidth=1)
            self.context_menu_n2n_peer.add_command(label=self.t("nas2nas.ctx_upload"), command=self._n2n_peer_upload_to_ugreen)
            self.context_menu_n2n_peer.add_command(label=self.t("nas2nas.ctx_delete"), command=self._n2n_peer_delete_selected, foreground=self.color_root)

            from ugreen_app.tooltip import TreeviewTooltip

            TreeviewTooltip(self.tree_n2n_ugreen, lambda iid: self.get_full_path_for_tree(self.tree_n2n_ugreen, iid) if iid else "")
            TreeviewTooltip(
                self.tree_n2n_peer,
                lambda iid: (self._n2n_peer_meta.get(iid) or {}).get("unc", "") if iid else "",
            )
        else:
            self.tree_n2n_peer = None
            self.context_menu_n2n_peer = None
            tk.Label(
                peer_inner,
                text=self.t("qnap_smb.win_only"),
                bg=self.color_surface,
                fg=self.color_text_muted,
                font=self.font_base,
                wraplength=360,
                justify=tk.LEFT,
            ).pack(anchor=tk.NW, padx=12, pady=12)

        self.root.after(20, lambda: self._nas_explorer_scan_tree(self.tree_n2n_ugreen, self.lbl_n2n_ugreen_path))

    def _n2n_peer_set_status(self, msg: str) -> None:
        if hasattr(self, "_n2n_lbl_smb_status") and self._n2n_lbl_smb_status.winfo_exists():
            self._n2n_lbl_smb_status.config(text=msg or "")
            self.root.update_idletasks()

    def _n2n_peer_scan_clicked(self) -> None:
        if sys.platform != "win32" or self.tree_n2n_peer is None:
            return
        host, user, pw = self._second_nas_creds()
        if not host:
            messagebox.showinfo(self.t("msg.connection"), self.t("nas2nas.open_settings_for_smb"), parent=self.root)
            return
        self._n2n_peer_set_status(self.t("qnap_smb.scan_busy"))
        tree = self.tree_n2n_peer

        def work() -> None:
            ipc_unc = ""
            try:
                from ugreen_app import win_smb_peer

                ipc_unc = win_smb_peer.wnet_add_ipc_session(host, user or None, pw or None)
                shares = win_smb_peer.net_share_enum_visible_disk_shares(host)
            except Exception as e:
                err = str(e)
                self.root.after(0, lambda err=err: self._n2n_peer_scan_fail(err))
                return
            finally:
                try:
                    from ugreen_app import win_smb_peer

                    if ipc_unc:
                        win_smb_peer.wnet_cancel(ipc_unc, force=True)
                except Exception:
                    pass

            self.root.after(0, lambda: self._n2n_peer_scan_done(host, user, pw, shares))

        self._n2n_start_thread(work)

    def _n2n_peer_scan_fail(self, err: str) -> None:
        self._n2n_peer_set_status("")
        messagebox.showerror(self.t("tab.nas2nas"), self.t("qnap_smb.scan_error", err=err), parent=self.root)

    def _n2n_peer_scan_done(self, host: str, user: str, pw: str, shares: list) -> None:
        self._n2n_peer_set_status("")
        tree = self.tree_n2n_peer
        if tree is None:
            return
        for c in tree.get_children():
            tree.delete(c)
        self._n2n_peer_meta.clear()
        self.lbl_n2n_peer_path.config(text=f"\\\\{host}")
        if not shares:
            messagebox.showinfo(self.t("tab.nas2nas"), self.t("qnap_smb.no_shares"), parent=self.root)
            return
        for sh in shares:
            name = sh.get("name") or ""
            remark = sh.get("remark") or ""
            iid = tree.insert("", "end", text=name, values=(self.t("qnap_smb.type_share"), "—", "—", remark))
            self._n2n_peer_meta[iid] = {
                "kind": "share",
                "server": host,
                "share": name,
                "user": user,
                "password": pw,
            }
            ph = tree.insert(iid, "end", text="…", values=("", "", "", ""), tags=(_QNAP_PH,))
            self._n2n_peer_meta[ph] = {"kind": "placeholder"}

    def _n2n_peer_on_open(self, _event=None) -> None:
        if self.tree_n2n_peer is None:
            return
        tree = self.tree_n2n_peer
        item = tree.focus()
        if not item:
            return
        kids = tree.get_children(item)
        if not kids or not any(_QNAP_PH in tree.item(k, "tags") for k in kids):
            return
        meta = self._n2n_peer_meta.get(item)
        if meta and meta.get("kind") == "share":
            self._n2n_peer_expand_share(item, meta)
        elif meta and meta.get("kind") == "dir":
            self._n2n_peer_expand_dir(item, meta)

    def _n2n_peer_expand_share(self, item: str, meta: dict) -> None:
        server = meta["server"]
        share = meta["share"]
        user_l = (meta.get("user") or "").strip() or None
        pw_l = meta.get("password") or ""
        self._n2n_peer_set_status(self.t("qnap_smb.open_share_busy", share=share))

        def work_open() -> None:
            try:
                from ugreen_app import win_smb_peer

                remote = win_smb_peer.wnet_connect_disk_share(server, share, user_l, pw_l or None)
                self._n2n_smb_connected.add(remote)
                unc_root = win_smb_peer.server_unc(server) + "\\" + share.replace("/", "\\")
                entries = win_smb_peer.list_unc_directory(unc_root)
            except Exception as e:
                err = str(e)
                self.root.after(0, lambda err=err: self._n2n_peer_open_fail(err))
                return
            self.root.after(0, lambda: self._n2n_peer_fill_dir(item, unc_root, server, share, user_l, pw_l, entries))

        self._n2n_start_thread(work_open)

    def _n2n_peer_expand_dir(self, item: str, meta: dict) -> None:
        unc = meta["unc"]
        server = meta["server"]
        share = meta["share"]
        user_l = meta.get("user")
        pw_l = meta.get("password") or ""

        def work_dir() -> None:
            try:
                from ugreen_app import win_smb_peer

                remote = win_smb_peer.wnet_connect_disk_share(server, share, user_l, pw_l or None)
                self._n2n_smb_connected.add(remote)
                entries = win_smb_peer.list_unc_directory(unc)
            except Exception as e:
                err = str(e)
                self.root.after(0, lambda err=err: self._n2n_peer_open_fail(err))
                return
            self.root.after(0, lambda: self._n2n_peer_fill_dir(item, unc, server, share, user_l, pw_l, entries))

        self._n2n_start_thread(work_dir)

    def _n2n_peer_open_fail(self, err: str) -> None:
        self._n2n_peer_set_status("")
        messagebox.showerror(self.t("tab.nas2nas"), err, parent=self.root)

    def _n2n_peer_fill_dir(self, parent_iid: str, unc_base: str, server: str, share: str, user_l: str | None, pw_l: str, entries: list) -> None:
        self._n2n_peer_set_status("")
        tree = self.tree_n2n_peer
        if tree is None or not tree.exists(parent_iid):
            return
        try:
            self.lbl_n2n_peer_path.config(text=unc_base)
        except Exception:
            pass
        for k in tree.get_children(parent_iid):
            tree.delete(k)
        for name, is_dir, sz, mtime_ts in entries:
            display = name + ("/" if is_dir else "")
            typ = self.t("qnap_smb.type_folder") if is_dir else self.t("qnap_smb.type_file")
            if is_dir:
                size_txt = "—"
            else:
                size_txt = self._fmt_bytes(sz) if sz is not None else "—"
            mtxt = self._explorer_fmt_mtime_ts(mtime_ts)
            child = tree.insert(parent_iid, "end", text=display, values=(typ, size_txt, mtxt, ""))
            if is_dir:
                unc = unc_base.rstrip("\\") + "\\" + name
                self._n2n_peer_meta[child] = {
                    "kind": "dir",
                    "unc": unc,
                    "server": server,
                    "share": share,
                    "user": user_l,
                    "password": pw_l,
                }
                p = tree.insert(child, "end", text="…", values=("", "", "", ""), tags=(_QNAP_PH,))
                self._n2n_peer_meta[p] = {"kind": "placeholder"}
            else:
                unc = unc_base.rstrip("\\") + "\\" + name
                self._n2n_peer_meta[child] = {"kind": "file", "unc": unc}

        pmeta = self._n2n_peer_meta.get(parent_iid)
        if pmeta and pmeta.get("kind") == "share":
            from ugreen_app import win_smb_peer

            self._n2n_peer_meta[parent_iid] = {
                **pmeta,
                "unc": win_smb_peer.server_unc(server) + "\\" + share.replace("/", "\\"),
            }

    def _n2n_ugreen_target_dir(self) -> str | None:
        tree = self.tree_n2n_ugreen
        sel = tree.selection()
        if not sel:
            return None
        item_id = sel[-1]
        path = self.get_full_path_for_tree(tree, item_id)
        vals = tree.item(item_id, "values")
        if self._explorer_type("file") in vals:
            return posixpath.dirname(path) or "/"
        return path

    def _n2n_peer_target_dir_unc(self) -> str | None:
        if self.tree_n2n_peer is None:
            return None
        sel = self.tree_n2n_peer.selection()
        if not sel:
            return None
        iid = sel[-1]
        meta = self._n2n_peer_meta.get(iid) or {}
        kind = meta.get("kind")
        if kind == "placeholder":
            return None
        if kind == "file" and meta.get("unc"):
            return os.path.dirname(meta["unc"])
        if kind in ("dir", "share") and meta.get("unc"):
            return meta["unc"]
        if kind == "share":
            server, share = meta.get("server"), meta.get("share")
            if server and share:
                from ugreen_app import win_smb_peer

                return win_smb_peer.server_unc(str(server)) + "\\" + str(share).replace("/", "\\")
        return None

    def _n2n_show_menu_peer(self, event) -> None:
        if self.tree_n2n_peer is None:
            return
        item = self.tree_n2n_peer.identify_row(event.y)
        if not item:
            return
        # Mehrfachauswahl erhalten, wenn der Klick auf einer markierten Zeile war.
        if item not in self.tree_n2n_peer.selection():
            self.tree_n2n_peer.selection_set(item)
        meta = self._n2n_peer_meta.get(item) or {}
        if meta.get("kind") == "placeholder":
            return
        self.context_menu_n2n_peer.post(event.x_root, event.y_root)

    def _n2n_show_menu_ugreen(self, event) -> None:
        item = self.tree_n2n_ugreen.identify_row(event.y)
        if not item:
            return
        if item not in self.tree_n2n_ugreen.selection():
            self.tree_n2n_ugreen.selection_set(item)
        self.context_menu_n2n_ugreen.post(event.x_root, event.y_root)

    def _n2n_peer_delete_selected(self) -> None:
        if not self._danger_gate() or self.tree_n2n_peer is None:
            return
        sel = self.tree_n2n_peer.selection()
        if not sel:
            return
        targets: list[tuple[str, str, bool]] = []
        for iid in sel:
            meta = self._n2n_peer_meta.get(iid) or {}
            kind = meta.get("kind")
            unc = meta.get("unc")
            if kind in ("file", "dir") and unc:
                targets.append((iid, str(unc), kind == "dir"))
        if not targets:
            messagebox.showinfo(self.t("tab.nas2nas"), self.t("nas2nas.delete_peer_need_file_or_dir"), parent=self.root)
            return
        preview = "\n".join([u for _, u, _ in targets[:8]])
        if len(targets) > 8:
            preview += f"\n... +{len(targets) - 8}"
        if not messagebox.askyesno(
            self.t("msg.delete"),
            self.t("msg.delete_confirm_multi", n=len(targets), preview=preview),
            parent=self.root,
        ):
            return

        def work() -> None:
            deleted: list[str] = []
            err = ""
            for iid, unc, is_dir in targets:
                lp = self._win_long_path_local(unc)
                try:
                    if is_dir:
                        shutil.rmtree(lp, ignore_errors=False)
                    else:
                        os.remove(lp)
                    deleted.append(iid)
                except Exception as e:
                    err = str(e)
                    break
            self.root.after(0, lambda: self._n2n_after_peer_delete_many(deleted, err))

        self._n2n_start_thread(work)

    def _n2n_after_peer_delete_many(self, iids: list[str], err: str) -> None:
        if err:
            messagebox.showerror(self.t("tab.nas2nas"), err, parent=self.root)
        for iid in iids:
            self._n2n_peer_delete_branch(iid)
        if iids and not err:
            self.set_status(self.t("nas2nas.delete_done"))

    def _n2n_peer_delete_branch(self, iid: str) -> None:
        tree = self.tree_n2n_peer
        if tree is None:
            return
        for c in tree.get_children(iid):
            self._n2n_peer_delete_branch(c)
        self._n2n_peer_meta.pop(iid, None)
        try:
            tree.delete(iid)
        except tk.TclError:
            pass

    def _n2n_ugreen_delete_selected(self) -> None:
        if not self._danger_gate():
            return
        sel = self.tree_n2n_ugreen.selection()
        if not sel:
            return
        paths = [self.get_full_path_for_tree(self.tree_n2n_ugreen, x) for x in sel]
        preview = "\n".join(paths[:8])
        if len(paths) > 8:
            preview += f"\n... +{len(paths) - 8}"
        if not messagebox.askyesno(self.t("msg.delete"), self.t("msg.delete_confirm_multi", n=len(paths), preview=preview), parent=self.root):
            return
        blocked = [p for p in paths if not nas_utils.remote_user_tree_allowed(p)]
        if blocked:
            messagebox.showerror(
                self.t("msg.delete"),
                self.t("msg.delete_path_blocked", path="\n".join(blocked[:8])),
                parent=self.root,
            )
            return
        failed: list[str] = []
        for item_id, p in zip(sel, paths):
            res = self.run_ssh_cmd_ex(f"rm -rf -- {shlex.quote(p)}", True)
            if not getattr(res, "ok", False):
                failed.append(p)
                continue
            try:
                self.tree_n2n_ugreen.delete(item_id)
            except tk.TclError:
                pass
        if failed:
            messagebox.showerror(self.t("msg.delete"), self.t("ssh.error"), parent=self.root)
            return
        self.set_status(self.t("msg.delete_done_nas", n=len(paths)))

    def _n2n_collect_unc_upload_items(
        self,
        unc_path: str,
        *,
        is_dir: bool,
        extensions: tuple[str, ...] = (),
    ) -> tuple[list[tuple[str, str]], int, int]:
        """Collect peer files. A folder filter skips other extensions.

        Returns:
            items, matching folder files, skipped folder files.
        """
        from ugreen_app.transfer_filter import name_matches

        root = unc_path.rstrip("\\")
        items: list[tuple[str, str]] = []
        if not is_dir:
            items.append((root, os.path.basename(root)))
            return items, 0, 0
        base_name = os.path.basename(root) or "folder"
        match = 0
        skip = 0
        for r, _, files in os.walk(self._win_long_path_local(root)):
            for fn in files:
                if extensions and not name_matches(fn, extensions):
                    skip += 1
                    continue
                if extensions:
                    match += 1
                fp = os.path.join(r, fn)
                rel = os.path.relpath(fp, root).replace("\\", "/")
                items.append((fp, f"{base_name}/{rel}".replace("/", os.sep)))
        return items, match, skip

    def _n2n_peer_upload_to_ugreen(self) -> None:
        if not self._danger_gate() or self.tree_n2n_peer is None:
            return
        sel = self.tree_n2n_peer.selection()
        if not sel:
            return
        remote_dir = self._n2n_ugreen_target_dir()
        if not remote_dir:
            messagebox.showinfo(self.t("tab.nas2nas"), self.t("nas2nas.pick_ugreen_folder"), parent=self.root)
            return
        has_dir = any((self._n2n_peer_meta.get(iid) or {}).get("kind") == "dir" for iid in sel)
        extensions: tuple[str, ...] = ()
        if has_dir:
            asked = self._ask_transfer_extensions()
            if asked is None:
                return
            extensions = asked
        items: list[tuple[str, str]] = []
        match = 0
        skip = 0
        for iid in sel:
            meta = self._n2n_peer_meta.get(iid) or {}
            kind = meta.get("kind")
            unc = meta.get("unc")
            if kind not in ("file", "dir") or not unc:
                continue
            got, one_match, one_skip = self._n2n_collect_unc_upload_items(
                unc,
                is_dir=(kind == "dir"),
                extensions=extensions if kind == "dir" else (),
            )
            items.extend(got)
            match += one_match
            skip += one_skip
        if not items:
            if extensions:
                self._stop_extension_filter(extensions, match, skip)
            else:
                messagebox.showinfo(self.t("tab.nas2nas"), self.t("nas2nas.pick_peer_files"), parent=self.root)
            return
        if extensions and not self._confirm_extension_filter(extensions, match, skip):
            return
        self._n2n_busy_enter()
        self._start_upload_queue(
            remote_dir,
            items,
            title_suffix=self.t("nas2nas.upload_peer_to_ugreen"),
            on_finished=self._n2n_busy_leave,
        )

    def _n2n_open_transfer_sftp(self):
        from ugreen_app._paramiko import _paramiko

        pk = _paramiko()
        ssh = pk.SSHClient()
        self._prepare_ssh_client(ssh)
        ssh.connect(
            self.entry_ip.get().strip(),
            **self._ssh_connect_kwargs(
                timeout=30,
                banner_timeout=60,
                auth_timeout=60,
                look_for_keys=False,
                allow_agent=False,
                compress=False,
            ),
        )
        self._paramiko_tune_fast_transfer(ssh, for_upload=False)
        sftp = ssh.open_sftp()
        ch0 = sftp.get_channel()
        if ch0 is not None:
            try:
                ch0.settimeout(None)
            except Exception:
                pass
        return ssh, sftp

    def _n2n_ugreen_upload_to_peer(self) -> None:
        if not self._danger_gate():
            return
        if sys.platform != "win32" or self.tree_n2n_peer is None:
            messagebox.showinfo(self.t("tab.nas2nas"), self.t("qnap_smb.win_only"), parent=self.root)
            return
        dst_base = self._n2n_peer_target_dir_unc()
        if not dst_base or not dst_base.startswith("\\\\"):
            messagebox.showinfo(self.t("tab.nas2nas"), self.t("nas2nas.pick_peer_folder"), parent=self.root)
            return
        extensions: tuple[str, ...] = ()
        if self._tree_selection_has_folder(self.tree_n2n_ugreen):
            asked = self._ask_transfer_extensions()
            if asked is None:
                return
            extensions = asked
        pairs, match, skip = self._nas_expand_tree_selection_to_download_pairs(self.tree_n2n_ugreen, extensions)
        if not pairs:
            if extensions:
                self._stop_extension_filter(extensions, match, skip)
            else:
                messagebox.showinfo(self.t("tab.nas2nas"), self.t("nas2nas.pick_ugreen_files"), parent=self.root)
            return
        if extensions and not self._confirm_extension_filter(extensions, match, skip):
            return
        srv, shr = self._parse_unc_server_share(dst_base)
        if not srv or not shr:
            messagebox.showerror(self.t("tab.nas2nas"), self.t("nas2nas.bad_unc_target"), parent=self.root)
            return
        smb_host, smb_user, smb_pw = self._second_nas_creds()
        if not smb_host:
            messagebox.showinfo(self.t("msg.connection"), self.t("nas2nas.open_settings_for_smb"), parent=self.root)
            return

        self.set_status(self.t("nas2nas.upload_ugreen_to_peer_busy"))

        def work() -> None:
            err = ""
            try:
                from ugreen_app import win_smb_peer

                remote = win_smb_peer.wnet_connect_disk_share(srv, shr, smb_user or None, smb_pw or None)
                self._n2n_smb_connected.add(remote)
                ssh, sftp = self._n2n_open_transfer_sftp()
                try:
                    for remote_posix, rel in pairs:
                        dst = self._ensure_unique_dst_in_local(dst_base, rel)
                        fd, tmp = tempfile.mkstemp(prefix="n2n_", suffix=".dat")
                        os.close(fd)
                        try:
                            self._sftp_get_try(sftp, remote_posix, tmp)
                            shutil.copy2(self._win_long_path_local(tmp), self._win_long_path_local(dst))
                        finally:
                            try:
                                os.remove(tmp)
                            except OSError:
                                pass
                finally:
                    try:
                        sftp.close()
                    except Exception:
                        pass
                    try:
                        ssh.close()
                    except Exception:
                        pass
            except Exception as e:
                err = str(e)
            self.root.after(0, lambda: self._n2n_after_ugreen_to_peer(err))

        self._n2n_start_thread(work)

    def _n2n_after_ugreen_to_peer(self, err: str) -> None:
        if err:
            messagebox.showerror(self.t("tab.nas2nas"), err, parent=self.root)
            self.set_status(self.t("status.ready"))
            return
        messagebox.showinfo(self.t("tab.nas2nas"), self.t("nas2nas.upload_done"), parent=self.root)
        self.set_status(self.t("nas2nas.upload_done"))
