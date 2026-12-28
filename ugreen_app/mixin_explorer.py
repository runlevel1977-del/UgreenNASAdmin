# -*- coding: utf-8 -*-
"""Auto-generiert von tools/split_ugreen_manager.py — Mixin für NASManager."""
from __future__ import annotations

import os
import logging
import posixpath
import shutil
import shlex
import stat
import sys
import uuid
import json
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, simpledialog, ttk
import base64
import threading
import time
import unicodedata
import zipfile
import tempfile
import re
import string
import socket
import errno
import ctypes
import webbrowser
import urllib.request
import urllib.parse
import subprocess

import nas_ssh
import nas_utils
from ugreen_app._paramiko import _paramiko
from ugreen_app.script_commands import docker_script_commands
from ugreen_app import docker_deploy_wizard as _ddw
from ugreen_app.scroll_helpers import (
    smooth_bind_mousewheel_tree,
    smooth_canvas_scrollregion_cb,
    smooth_canvas_wheel_handlers,
)

class MixinExplorer:
    def _tree_collect_all_iids(self, tree, parent=""):
        out = []
        for iid in tree.get_children(parent):
            out.append(iid)
            out.extend(self._tree_collect_all_iids(tree, iid))
        return out

    def _tree_select_all(self, tree):
        try:
            ids = self._tree_collect_all_iids(tree)
            if ids:
                tree.selection_set(ids)
                tree.focus(ids[0])
        except Exception:
            pass
        return "break"

    def _tree_toggle_multiselect_click(self, tree, event):
        """Einfachklick toggelt Auswahl, ohne bestehende Selektion zu verlieren."""
        try:
            item = tree.identify_row(event.y)
            if not item:
                return None
            # Expander-Pfeil normal lassen (Open/Close nicht kaputtmachen).
            elem = str(tree.identify_element(event.x, event.y) or "")
            if "indicator" in elem:
                return None
            # Bei Ctrl/Shift Standardverhalten beibehalten.
            state = int(getattr(event, "state", 0) or 0)
            if (state & 0x0004) or (state & 0x0001):
                return None
            sel = set(tree.selection())
            if item in sel and len(sel) > 1:
                tree.selection_remove(item)
            else:
                tree.selection_add(item)
                tree.focus(item)
            return "break"
        except Exception:
            return None

    def _explorer_type(self, kind):
        return self.t(f"explorer.type.{kind}")

    def _explorer_fmt_mtime_ts(self, ts: float | None) -> str:
        if ts is None:
            return "—"
        try:
            return time.strftime("%Y-%m-%d %H:%M", time.localtime(float(ts)))
        except Exception:
            return "—"

    def scan_nas(self):
        self._nas_explorer_scan_tree(self.tree, getattr(self, "lbl_explorer_path", None))

    def _nas_explorer_scan_tree(self, tree, path_label):
        tree.delete(*tree.get_children())
        for v in ["volume1", "volume2"]:
            n = tree.insert("", tk.END, text=f"  🖴 {v}", values=(self._explorer_type("drive"), "—", "—"), open=False)
            tree.insert(n, tk.END, text=self.t("explorer.loading"))
        if path_label is not None:
            path_label.config(text="/")
        self.set_status(self.t("msg.explorer_scan_done"))

    def _explorer_sanitize_ls_line(self, line):
        return nas_utils.explorer_sanitize_ls_line(line)

    def _explorer_parse_ls_long_line(self, line):
        return nas_utils.explorer_parse_ls_long_line(line)

    def _nas_fetch_dir_sizes_thread(self, seq, paths, connection):
        """Measure sizes on a separate SSH session so navigation stays responsive."""
        if not paths:
            return
        host, user, password, auth = connection
        manager = nas_ssh.SSHManager()
        try:
            for i in range(0, len(paths), 32):
                if seq != self._nas_dir_fetch_seq:
                    return
                args = " ".join(shlex.quote(p) for p in paths[i:i + 32])
                out = manager.run(host, user, password, f"LC_ALL=C du -sk {args} 2>/dev/null",
                                  **auth, command_timeout=30)
                for line in out.splitlines():
                    parsed = nas_utils.parse_du_sk_line(line)
                    if parsed:
                        size, path = parsed
                        self._nas_dir_size_cache[self._normalize_nas_tree_path(path)] = size
                self.root.after(0, self._refresh_visible_nas_size_cells)
        finally:
            manager.close()

    def _refresh_visible_nas_size_cells(self):
        for tr in (self.tree, getattr(self, "tree_n2n_ugreen", None)):
            if tr is not None:
                self._refresh_visible_nas_size_cells_for_tree(tr)

    def _refresh_visible_nas_size_cells_for_tree(self, tree):
        def walk(parent=""):
            for iid in tree.get_children(parent):
                vals = tree.item(iid, "values")
                if vals and len(vals) >= 1 and vals[0] == self._explorer_type("folder"):
                    rp = self.get_full_path_for_tree(tree, iid)
                    sz = self._nas_dir_size_cache.get(rp)
                    if sz is not None:
                        mt = vals[2] if len(vals) > 2 else "—"
                        tree.item(iid, values=(self._explorer_type("folder"), self._fmt_bytes(sz), mt))
                walk(iid)

        try:
            walk("")
        except Exception:
            pass

    def _start_local_size_preload(self, cwd):
        root = os.path.normpath(cwd or "")
        if not root:
            return
        if (
            getattr(self, "_local_size_preload_running", False)
            and getattr(self, "_local_size_preload_root", "") == root
        ):
            return
        self._local_size_preload_running = True
        self._local_size_preload_root = root
        self._local_size_preload_seq = getattr(self, "_local_size_preload_seq", 0) + 1
        seq = self._local_size_preload_seq
        self._local_dir_size_cache = {}

        def worker():
            cache = {}
            aborted = False
            root_norm = os.path.normpath(root)
            max_files = 6000
            max_depth = 6
            file_count = 0
            try:
                for cur, dirs, files in os.walk(root, topdown=True):
                    try:
                        rel = os.path.relpath(cur, root_norm)
                        depth = 0 if rel in (".", "") else rel.count(os.sep) + 1
                    except ValueError:
                        depth = 99
                    if depth >= max_depth:
                        dirs[:] = []
                    total = 0
                    for fn in files:
                        if file_count >= max_files:
                            aborted = True
                            break
                        fp = os.path.join(cur, fn)
                        try:
                            total += int(os.path.getsize(self._win_long_path_local(fp)))
                        except OSError:
                            continue
                        file_count += 1
                    if aborted:
                        break
                    cache[os.path.normpath(cur)] = total
                if not aborted:
                    for cur in sorted(cache.keys(), key=lambda p: len(p), reverse=True):
                        parent = os.path.normpath(os.path.dirname(cur))
                        if parent != cur and (
                            parent == root_norm
                            or parent.startswith(root_norm + os.sep)
                        ):
                            cache[parent] = cache.get(parent, 0) + cache[cur]
            finally:
                if seq == getattr(self, "_local_size_preload_seq", 0):
                    self._local_size_preload_running = False
                    if not aborted and cache:
                        self._local_dir_size_cache = cache
                        self.root.after(0, self._refresh_visible_local_size_cells)
                    elif not aborted and not cache:
                        self._local_dir_size_cache = {}

        threading.Thread(target=worker, daemon=True).start()

    def _refresh_visible_local_size_cells(self):
        try:
            for iid, p in list(self._local_item_paths.items()):
                vals = self.tree_local.item(iid, "values")
                if not vals or len(vals) < 1 or vals[0] != self._explorer_type("folder"):
                    continue
                sz = self._local_dir_size_cache.get(os.path.normpath(p))
                if sz is None:
                    continue
                mt = vals[2] if len(vals) > 2 else "—"
                self.tree_local.item(iid, values=(self._explorer_type("folder"), self._fmt_bytes(sz), mt))
        except Exception:
            pass

    def _nas_tree_double_click(self, tree, path_label, event):
        """Open folders from their labels even when selection consumes clicks."""
        item = tree.identify_row(event.y)
        if not item or "indicator" in str(tree.identify_element(event.x, event.y)):
            return "break"
        values = tree.item(item, "values")
        if not values or values[0] not in (self._explorer_type("folder"), self._explorer_type("drive")):
            return "break"
        tree.focus(item)
        opened = str(tree.item(item, "open")).lower() in ("1", "true", "yes")
        if opened:
            tree.item(item, open=False)
        else:
            self._nas_explorer_on_expand_tree(tree, path_label, event)
            tree.item(item, open=True)
        return "break"

    def on_tree_expand(self, event):
        self._nas_explorer_on_expand_tree(self.tree, getattr(self, "lbl_explorer_path", None), event)

    def _nas_explorer_on_expand_tree(self, tree, path_label, event):
        item = tree.focus()
        if not item:
            return
        p = self.get_full_path_for_tree(tree, item)

        for c in list(tree.get_children(item)):
            tree.delete(c)

        load_ph = tree.insert(item, tk.END, text=self.t("explorer.loading"))
        connection = self._ssh_capture_conn()

        def worker():
            self._ssh_bind_thread(connection)
            try:
                result = self.run_ssh_cmd_ex(f"LC_ALL=C ls -lnApQ -- {shlex.quote(p)}", False, update_status=False)
                res = result.output
                error = "" if result.ok else (res or "SSH")
            except (OSError, RuntimeError, ValueError) as exc:
                res, error = "", str(exc)

            def apply_listing():
                if not tree.exists(item) or not tree.exists(load_ph):
                    return
                tree.delete(load_ph)
                if error:
                    tree.insert(item, tk.END, text=self.t("ssh.error", err=error[:300]))
                    return
                self._nas_dir_fetch_seq += 1
                seq = self._nas_dir_fetch_seq
                folder_paths = []
                for line in res.splitlines():
                    parsed = self._explorer_parse_ls_long_line(line)
                    if not parsed:
                        continue
                    name, is_dir, size_b, mtime_s = parsed
                    if is_dir:
                        dir_path = self._normalize_nas_tree_path(f"{p.rstrip('/')}/{name}")
                        cached = self._nas_dir_size_cache.get(dir_path)
                        size_txt = self._fmt_bytes(cached) if cached is not None else "…"
                        x = tree.insert(
                            item,
                            tk.END,
                            text=f"  📁 {name}",
                            values=(self._explorer_type("folder"), size_txt, mtime_s or "—"),
                        )
                        tree.insert(x, tk.END, text=self.t("explorer.loading"))
                        folder_paths.append(dir_path)
                    else:
                        tree.insert(
                            item,
                            tk.END,
                            text=f"  📄 {name}",
                            values=(self._explorer_type("file"), self._fmt_bytes(size_b), mtime_s or "—"),
                        )
                self._explorer_update_breadcrumb_for_tree(tree, path_label)
                if folder_paths:
                    threading.Thread(target=self._nas_fetch_dir_sizes_thread, args=(seq, folder_paths, connection), daemon=True).start()

            self.root.after(0, apply_listing)

        threading.Thread(target=worker, daemon=True).start()

    def explorer_update_breadcrumb(self, event=None):
        self._explorer_update_breadcrumb_for_tree(self.tree, getattr(self, "lbl_explorer_path", None), event)

    def _explorer_update_breadcrumb_for_tree(self, tree, path_label, event=None):
        if path_label is None:
            return
        sel = tree.selection()
        if sel:
            p = self.get_full_path_for_tree(tree, sel[0])
            path_label.config(text=p)

    def explorer_search_current(self):
        q = ""
        try:
            q = self.explorer_search_var.get().strip()
        except Exception:
            pass
        if not q:
            return
        sel = self.tree.selection()
        base_item = sel[0] if sel else ""
        base_path = self.get_full_path_for_tree(self.tree, base_item) if base_item else "/volume1"
        cmd = f"ls -1p {shlex.quote(base_path)}"

        def worker():
            out = self.run_ssh_cmd(cmd, False, update_status=False)
            hits = []
            q_lower = q.lower()
            for line in out.splitlines():
                name = self._explorer_sanitize_ls_line(line)
                if not name:
                    continue
                name = name.rstrip("/")
                if name and q_lower in name.lower():
                    hits.append(name)

            def show_result():
                if not hits:
                    messagebox.showinfo(self.t("msg.explorer_search"), self.t("msg.explorer_no_hits", base_path=base_path, q=q))
                    return
                if len(hits) <= 20:
                    messagebox.showinfo(
                        self.t("msg.explorer_search"),
                        self.t("msg.explorer_hits_short", base_path=base_path, n=len(hits), listing="\n".join(hits)),
                    )
                else:
                    messagebox.showinfo(
                        self.t("msg.explorer_search"),
                        self.t("msg.explorer_hits_trunc", base_path=base_path, n=len(hits), listing="\n".join(hits[:20])),
                    )

            self.root.after(0, show_result)

        threading.Thread(target=worker, daemon=True).start()

    def get_full_path(self, item_id):
        return self.get_full_path_for_tree(self.tree, item_id)

    def get_full_path_for_tree(self, tree, item_id):
        parts = []
        curr = item_id
        while curr:
            text = tree.item(curr, "text")
            for prefix in ("  🖴 ", "  📁 ", "  📄 "):
                if text.startswith(prefix):
                    text = text[len(prefix):]
                    break
            parts.insert(0, text)
            curr = tree.parent(curr)
        raw = "/" + "/".join(parts)
        return self._normalize_nas_tree_path(raw)

    def _normalize_nas_tree_path(self, path):
        """Korrigiert Explorer-Pfade wie /vol1/volume1/... → /volume1/... (sonst SFTP oft errno 7)."""
        return nas_utils.normalize_nas_tree_path(path)

    def log(self, msg):
        self.log_output.insert(tk.END, f"> {msg}\n")
        self.log_output.see(tk.END)

    def _docker_catalog_default_run_command(self, image_name: str) -> str:
        img = (image_name or "").strip()
        if not img:
            return "docker run -d --name app ubuntu:latest"
        if ":" not in img and "@" not in img:
            img = f"{img}:latest"
        base = img.split("/")[-1].split(":")[0].split("@")[0]
        cname = re.sub(r"[^a-zA-Z0-9_.-]+", "_", base).strip("._-").lower() or "app"
        return f"docker run -d --name {cname} {img}"

    def _docker_catalog_default_compose_yaml(self, image_name: str) -> str:
        img = (image_name or "").strip()
        if not img:
            img = "ubuntu:latest"
        if ":" not in img and "@" not in img:
            img = f"{img}:latest"
        base = img.split("/")[-1].split(":")[0].split("@")[0]
        svc = re.sub(r"[^a-zA-Z0-9_]+", "_", base).strip("_").lower() or "app"
        img_l = img.lower()
        def _mk(
            name: str,
            *,
            ports: list[str] | None = None,
            volumes: list[str] | None = None,
            env: list[str] | None = None,
            command: str | None = None,
            extra: list[str] | None = None,
        ) -> str:
            lines = [
                "services:",
                f"  {name}:",
                f"    image: {img}",
                f"    container_name: {name}",
                "    restart: unless-stopped",
            ]
            if ports:
                lines.append("    ports:")
                for p in ports:
                    lines.append(f'      - "{p}"')
            if env:
                lines.append("    environment:")
                for e in env:
                    lines.append(f"      - {e}")
            if command:
                lines.append(f"    command: {command}")
            if volumes:
                lines.append("    volumes:")
                for v in volumes:
                    lines.append(f"      - {v}")
            for ln in (extra or []):
                lines.append(ln)
            return "\n".join(lines) + "\n"

        presets = [
            (
                ("postgres",),
                _mk(
                    "postgres",
                    ports=["127.0.0.1:5432:5432"],
                    env=["POSTGRES_DB=appdb", "POSTGRES_USER=appuser", "POSTGRES_PASSWORD=change_me"],
                    volumes=["/volume1/docker/postgres:/var/lib/postgresql/data"],
                ),
            ),
            (
                ("mariadb",),
                _mk(
                    "mariadb",
                    ports=["127.0.0.1:3306:3306"],
                    env=["MARIADB_DATABASE=appdb", "MARIADB_USER=appuser", "MARIADB_PASSWORD=change_me", "MARIADB_ROOT_PASSWORD=change_me_root"],
                    volumes=["/volume1/docker/mariadb:/var/lib/mysql"],
                ),
            ),
            (
                ("mysql",),
                _mk(
                    "mysql",
                    ports=["127.0.0.1:3306:3306"],
                    env=["MYSQL_DATABASE=appdb", "MYSQL_USER=appuser", "MYSQL_PASSWORD=change_me", "MYSQL_ROOT_PASSWORD=change_me_root"],
                    volumes=["/volume1/docker/mysql:/var/lib/mysql"],
                ),
            ),
            (
                ("redis",),
                _mk(
                    "redis",
                    ports=["127.0.0.1:6379:6379"],
                    command="redis-server --appendonly yes",
                    volumes=["/volume1/docker/redis:/data"],
                ),
            ),
            (
                ("mongo",),
                _mk(
                    "mongo",
                    ports=["127.0.0.1:27017:27017"],
                    env=["MONGO_INITDB_ROOT_USERNAME=admin", "MONGO_INITDB_ROOT_PASSWORD=change_me"],
                    volumes=["/volume1/docker/mongo:/data/db"],
                ),
            ),
            (
                ("nginx",),
                _mk(
                    "nginx",
                    ports=["8080:80"],
                    volumes=[
                        "/volume1/docker/nginx/html:/usr/share/nginx/html",
                        "/volume1/docker/nginx/conf.d:/etc/nginx/conf.d",
                    ],
                ),
            ),
            (
                ("traefik",),
                _mk(
                    "traefik",
                    ports=["80:80", "443:443", "8080:8080"],
                    command='--api.insecure=true --providers.docker=true --entrypoints.web.address=:80 --entrypoints.websecure.address=:443',
                    volumes=[
                        "/var/run/docker.sock:/var/run/docker.sock",
                        "/volume1/docker/traefik:/etc/traefik",
                    ],
                ),
            ),
            (
                ("portainer",),
                _mk(
                    "portainer",
                    ports=["9000:9000", "9443:9443"],
                    volumes=["/var/run/docker.sock:/var/run/docker.sock", "/volume1/docker/portainer:/data"],
                ),
            ),
            (
                ("watchtower",),
                _mk(
                    "watchtower",
                    command="--cleanup --schedule 0 0 4 * * *",
                    volumes=["/var/run/docker.sock:/var/run/docker.sock"],
                ),
            ),
            (
                ("nextcloud",),
                _mk(
                    "nextcloud",
                    ports=["8080:80"],
                    volumes=["/volume1/docker/nextcloud:/var/www/html"],
                ),
            ),
            (
                ("jellyfin",),
                _mk(
                    "jellyfin",
                    ports=["8096:8096"],
                    volumes=[
                        "/volume1/docker/jellyfin/config:/config",
                        "/volume1/docker/jellyfin/cache:/cache",
                        "/volume1:/media",
                    ],
                ),
            ),
            (
                ("plex",),
                _mk(
                    "plex",
                    ports=["32400:32400"],
                    env=["TZ=Europe/Berlin"],
                    volumes=["/volume1/docker/plex/config:/config", "/volume1:/data"],
                ),
            ),
            (
                ("emby",),
                _mk(
                    "emby",
                    ports=["8096:8096"],
                    volumes=["/volume1/docker/emby/config:/config", "/volume1:/mnt/share"],
                ),
            ),
            (
                ("vaultwarden", "bitwarden"),
                _mk(
                    "vaultwarden",
                    ports=["8080:80"],
                    env=["SIGNUPS_ALLOWED=false"],
                    volumes=["/volume1/docker/vaultwarden:/data"],
                ),
            ),
            (
                ("homepage", "gethomepage"),
                _mk(
                    "homepage",
                    ports=["3000:3000"],
                    volumes=["/volume1/docker/homepage:/app/config"],
                ),
            ),
            (
                ("uptime-kuma", "uptimekuma"),
                _mk(
                    "uptime_kuma",
                    ports=["3001:3001"],
                    volumes=["/volume1/docker/uptime-kuma:/app/data"],
                ),
            ),
            (
                ("adguardhome", "adguard"),
                _mk(
                    "adguardhome",
                    ports=["3000:3000", "53:53", "53:53/udp", "67:67/udp", "68:68/udp", "80:80", "443:443"],
                    volumes=[
                        "/volume1/docker/adguard/work:/opt/adguardhome/work",
                        "/volume1/docker/adguard/conf:/opt/adguardhome/conf",
                    ],
                ),
            ),
            (
                ("pihole",),
                _mk(
                    "pihole",
                    ports=["53:53/tcp", "53:53/udp", "8081:80"],
                    env=["TZ=Europe/Berlin", "WEBPASSWORD=change_me"],
                    volumes=["/volume1/docker/pihole/etc-pihole:/etc/pihole", "/volume1/docker/pihole/etc-dnsmasq.d:/etc/dnsmasq.d"],
                ),
            ),
            (
                ("grafana",),
                _mk(
                    "grafana",
                    ports=["3000:3000"],
                    volumes=["/volume1/docker/grafana:/var/lib/grafana"],
                ),
            ),
            (
                ("influxdb",),
                _mk(
                    "influxdb",
                    ports=["8086:8086"],
                    volumes=["/volume1/docker/influxdb:/var/lib/influxdb2"],
                ),
            ),
            (
                ("prometheus",),
                _mk(
                    "prometheus",
                    ports=["9090:9090"],
                    volumes=["/volume1/docker/prometheus:/prometheus", "/volume1/docker/prometheus/prometheus.yml:/etc/prometheus/prometheus.yml"],
                ),
            ),
            (
                ("node-exporter", "nodeexporter"),
                _mk(
                    "node_exporter",
                    ports=["9100:9100"],
                    command='--path.rootfs=/host',
                    volumes=["/:/host:ro,rslave"],
                ),
            ),
            (
                ("wireguard",),
                _mk(
                    "wireguard",
                    ports=["51820:51820/udp"],
                    env=["TZ=Europe/Berlin"],
                    volumes=["/volume1/docker/wireguard:/config", "/lib/modules:/lib/modules"],
                    extra=["    cap_add:", "      - NET_ADMIN", "      - SYS_MODULE"],
                ),
            ),
            (
                ("openvpn", "openvpn-as"),
                _mk(
                    "openvpn",
                    ports=["943:943", "9443:9443", "1194:1194/udp"],
                    volumes=["/volume1/docker/openvpn:/openvpn"],
                ),
            ),
            (
                ("qbittorrent",),
                _mk(
                    "qbittorrent",
                    ports=["8080:8080", "6881:6881", "6881:6881/udp"],
                    env=["TZ=Europe/Berlin", "WEBUI_PORT=8080"],
                    volumes=["/volume1/docker/qbittorrent/config:/config", "/volume1/downloads:/downloads"],
                ),
            ),
            (
                ("transmission",),
                _mk(
                    "transmission",
                    ports=["9091:9091", "51413:51413", "51413:51413/udp"],
                    env=["TZ=Europe/Berlin"],
                    volumes=["/volume1/docker/transmission/config:/config", "/volume1/downloads:/downloads"],
                ),
            ),
            (
                ("sonarr",),
                _mk(
                    "sonarr",
                    ports=["8989:8989"],
                    env=["TZ=Europe/Berlin"],
                    volumes=["/volume1/docker/sonarr/config:/config", "/volume1:/data"],
                ),
            ),
            (
                ("radarr",),
                _mk(
                    "radarr",
                    ports=["7878:7878"],
                    env=["TZ=Europe/Berlin"],
                    volumes=["/volume1/docker/radarr/config:/config", "/volume1:/data"],
                ),
            ),
            (
                ("prowlarr",),
                _mk(
                    "prowlarr",
                    ports=["9696:9696"],
                    env=["TZ=Europe/Berlin"],
                    volumes=["/volume1/docker/prowlarr/config:/config"],
                ),
            ),
            (
                ("bazarr",),
                _mk(
                    "bazarr",
                    ports=["6767:6767"],
                    env=["TZ=Europe/Berlin"],
                    volumes=["/volume1/docker/bazarr/config:/config", "/volume1:/data"],
                ),
            ),
            (
                ("jellyseerr",),
                _mk(
                    "jellyseerr",
                    ports=["5055:5055"],
                    env=["TZ=Europe/Berlin"],
                    volumes=["/volume1/docker/jellyseerr/config:/app/config"],
                ),
            ),
            (
                ("metube", "alexta69"),
                _mk(
                    "metube",
                    ports=["8081:8081"],
                    volumes=["/volume1/docker/metube/downloads:/downloads"],
                ),
            ),
            (
                ("scrutiny", "analogic"),
                _mk(
                    "scrutiny",
                    ports=["8080:8080"],
                    volumes=[
                        "/volume1/docker/scrutiny/config:/opt/scrutiny/config",
                        "/run/udev:/run/udev:ro",
                    ],
                    extra=["    cap_add:", "      - SYS_RAWIO"],
                ),
            ),
            (
                ("dozzle",),
                _mk(
                    "dozzle",
                    ports=["8080:8080"],
                    volumes=["/var/run/docker.sock:/var/run/docker.sock"],
                ),
            ),
            (
                ("minio",),
                _mk(
                    "minio",
                    ports=["9000:9000", "9001:9001"],
                    env=["MINIO_ROOT_USER=minioadmin", "MINIO_ROOT_PASSWORD=change_me_minio"],
                    command="server /data --console-address :9001",
                    volumes=["/volume1/docker/minio:/data"],
                ),
            ),
            (
                ("gitea",),
                _mk(
                    "gitea",
                    ports=["3000:3000", "222:22"],
                    volumes=["/volume1/docker/gitea:/data"],
                ),
            ),
            (
                ("registry", "docker registry"),
                _mk(
                    "registry",
                    ports=["5000:5000"],
                    volumes=["/volume1/docker/registry:/var/lib/registry"],
                ),
            ),
            (
                ("code-server", "coder"),
                _mk(
                    "code_server",
                    ports=["8443:8443"],
                    env=["TZ=Europe/Berlin", "PASSWORD=change_me"],
                    volumes=["/volume1/docker/code-server:/config"],
                ),
            ),
            (
                ("homeassistant", "home-assistant"),
                _mk(
                    "homeassistant",
                    ports=["8123:8123"],
                    env=["TZ=Europe/Berlin"],
                    volumes=["/volume1/docker/homeassistant:/config"],
                ),
            ),
        ]

        for needles, payload in presets:
            if any(n in img_l for n in needles):
                return payload

        return _mk(
            svc,
            ports=["8080:80"],
            volumes=[f"/volume1/docker/{svc}:/data"],
        )

    @staticmethod
    def _github_to_raw_url(url: str) -> str:
        u = (url or "").strip()
        if not u:
            raise ValueError("empty url")
        if u.startswith("raw.githubusercontent.com"):
            u = "https://" + u
        if "raw.githubusercontent.com" in u:
            return u.split("?")[0].split("#")[0]
        m = re.match(
            r"^https?://github\.com/([^/]+)/([^/]+)/blob/([^/]+/.+)$",
            u.split("?")[0].split("#")[0],
        )
        if m:
            return f"https://raw.githubusercontent.com/{m.group(1)}/{m.group(2)}/{m.group(3)}"
        m2 = re.match(r"^https?://github\.com/([^/]+)/([^/]+)/tree/([^/]+/.+)$", u)
        if m2:
            raise ValueError("tree link — bitte eine konkrete Datei (blob/…/docker-compose.yml) angeben")
        if u.startswith("https://") or u.startswith("http://"):
            return u
        raise ValueError("unsupported url")

    def _docker_homelab_stack_presets(self) -> list[tuple[str, str]]:
        monitoring = """services:
  uptime-kuma:
    image: louislam/uptime-kuma:1
    container_name: uptime-kuma
    restart: unless-stopped
    ports:
      - "3001:3001"
    volumes:
      - /volume1/docker/uptime-kuma:/app/data
  dozzle:
    image: amir20/dozzle:latest
    container_name: dozzle
    restart: unless-stopped
    ports:
      - "8888:8080"
    volumes:
      - /var/run/docker.sock:/var/run/docker.sock
  homepage:
    image: ghcr.io/gethomepage/homepage:latest
    container_name: homepage
    restart: unless-stopped
    ports:
      - "3000:3000"
    volumes:
      - /volume1/docker/homepage:/app/config
"""
        media = """services:
  metube:
    image: ghcr.io/alexta69/metube:latest
    container_name: metube
    restart: unless-stopped
    ports:
      - "8081:8081"
    volumes:
      - /volume1/docker/metube/downloads:/downloads
  qbittorrent:
    image: lscr.io/linuxserver/qbittorrent:latest
    container_name: qbittorrent
    restart: unless-stopped
    environment:
      - TZ=Europe/Berlin
      - WEBUI_PORT=8080
    ports:
      - "8080:8080"
      - "6881:6881"
      - "6881:6881/udp"
    volumes:
      - /volume1/docker/qbittorrent/config:/config
      - /volume1/downloads:/downloads
"""
        return [
            (self.t("docker.stack_monitoring"), monitoring),
            (self.t("docker.stack_media_download"), media),
        ]

    def open_docker_homelab_stacks(self) -> None:
        cw = tk.Toplevel(self.root)
        cw.title(self.t("docker.homelab_stacks_title"))
        cw.geometry("640x420")
        cw.minsize(480, 320)
        cw.configure(bg=self.color_surface_alt)
        cw.transient(self.root)
        tk.Label(
            cw,
            text=self.t("docker.homelab_stacks_hint"),
            bg=self.color_surface_alt,
            fg=self.color_text,
            font=("Segoe UI", 9),
            anchor="w",
            justify=tk.LEFT,
            wraplength=580,
        ).pack(fill=tk.X, padx=14, pady=(12, 8))
        lb = tk.Listbox(
            cw,
            font=self.font_base,
            bg=self.color_input_bg,
            fg=self.color_input_fg,
            selectbackground=self.color_btn_blue,
            height=8,
        )
        lb.pack(fill=tk.BOTH, expand=True, padx=14, pady=(0, 8))
        presets = self._docker_homelab_stack_presets()
        for title, _yml in presets:
            lb.insert(tk.END, title)

        def _pick():
            sel = lb.curselection()
            if not sel:
                messagebox.showinfo(cw.title(), self.t("docker.homelab_stacks_pick"), parent=cw)
                return
            _title, yml = presets[int(sel[0])]
            cw.destroy()
            self.open_docker_creator(initial_text=yml)

        btns = tk.Frame(cw, bg=self.color_surface_alt, padx=14, pady=10)
        btns.pack(fill=tk.X)
        tk.Button(
            btns,
            text=self.t("docker.homelab_stacks_use"),
            command=_pick,
            font=self.font_bold,
            padx=12,
            pady=6,
        ).pack(side=tk.LEFT)
        tk.Button(
            btns,
            text=self.t("docker.wizard.btn_close"),
            command=cw.destroy,
            font=self.font_base,
            padx=12,
            pady=6,
        ).pack(side=tk.RIGHT)

    def open_docker_catalog(self):
        cw = tk.Toplevel(self.root)
        cw.title(self.t("docker.catalog_title"))
        cw.geometry("980x620")
        cw.minsize(760, 420)
        cw.configure(bg=self.color_surface_alt)
        cw.transient(self.root)

        head = tk.Frame(cw, bg=self.color_surface_alt, padx=12, pady=10)
        head.pack(fill=tk.X)
        tk.Label(
            head,
            text=self.t("docker.catalog_hint"),
            bg=self.color_surface_alt,
            fg=self.color_text,
            font=("Segoe UI", 9),
            anchor="w",
            justify=tk.LEFT,
        ).pack(fill=tk.X)

        search_row = tk.Frame(cw, bg=self.color_surface_alt, padx=12, pady=4)
        search_row.pack(fill=tk.X)
        tk.Label(
            search_row,
            text=self.t("docker.catalog_search"),
            bg=self.color_surface_alt,
            fg=self.color_text_muted,
            font=("Segoe UI", 9, "bold"),
        ).pack(side=tk.LEFT)
        ent = tk.Entry(
            search_row,
            font=self.font_mono,
            relief="flat",
            highlightbackground=self.color_border,
            highlightthickness=1,
            bg=self.color_input_bg,
            fg=self.color_input_fg,
            insertbackground=self.color_input_fg,
        )
        ent.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(8, 8), ipady=4)
        ent.insert(0, "")

        table_wrap = tk.Frame(cw, bg=self.color_surface_alt, padx=12, pady=6)
        table_wrap.pack(fill=tk.BOTH, expand=True)
        tree = ttk.Treeview(
            table_wrap,
            columns=("stars", "pulls", "kind", "desc"),
            show="tree headings",
            selectmode="browse",
        )
        tree.heading("#0", text=self.t("docker.col_image"))
        tree.heading("stars", text=self.t("docker.catalog_col_stars"))
        tree.heading("pulls", text=self.t("docker.catalog_col_pulls"))
        tree.heading("kind", text=self.t("docker.catalog_col_kind"))
        tree.heading("desc", text=self.t("docker.catalog_col_desc"))
        tree.column("#0", width=260, anchor=tk.W)
        tree.column("stars", width=80, anchor=tk.E)
        tree.column("pulls", width=120, anchor=tk.E)
        tree.column("kind", width=100, anchor=tk.CENTER)
        tree.column("desc", width=420, anchor=tk.W)
        tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        ysb = ttk.Scrollbar(table_wrap, orient="vertical", command=tree.yview)
        ysb.pack(side=tk.RIGHT, fill=tk.Y)
        tree.configure(yscrollcommand=ysb.set)

        status = tk.Label(
            cw,
            text="",
            bg=self.color_surface_alt,
            fg=self.color_text_muted,
            font=("Segoe UI", 8),
            anchor="w",
            padx=12,
            pady=2,
        )
        status.pack(fill=tk.X)

        btns = tk.Frame(cw, bg=self.color_surface_alt, padx=12, pady=10)
        btns.pack(fill=tk.X)
        catalog_rows: list[tuple[str, int, int, str, str]] = []
        sort_desc = {"stars": True, "pulls": True}

        def _fmt_count(v):
            try:
                n = int(v)
            except Exception:
                return "0"
            if n >= 1_000_000_000:
                return f"{n/1_000_000_000:.1f}B"
            if n >= 1_000_000:
                return f"{n/1_000_000:.1f}M"
            if n >= 1_000:
                return f"{n/1_000:.1f}k"
            return str(n)

        def _render_rows(rows: list[tuple[str, int, int, str, str]]):
            for iid in tree.get_children():
                tree.delete(iid)
            for name, stars, pulls, kind, desc in rows:
                tree.insert(
                    "",
                    tk.END,
                    text=name,
                    values=(_fmt_count(stars), _fmt_count(pulls), kind, desc),
                )

        def _sort_by(metric: str):
            if not catalog_rows:
                return
            idx = 1 if metric == "stars" else 2
            desc = sort_desc.get(metric, True)
            ordered = sorted(catalog_rows, key=lambda r: int(r[idx] or 0), reverse=desc)
            _render_rows(ordered)
            sort_desc[metric] = not desc
            status.config(text=self.t("docker.catalog_sorted", metric=metric, order=("desc" if desc else "asc"), n=len(ordered)))

        def _run_search():
            q = ent.get().strip()
            for iid in tree.get_children():
                tree.delete(iid)
            status.config(text=self.t("docker.catalog_loading" if q else "docker.catalog_loading_browse"))

            def worker():
                try:
                    rows = []
                    seen = set()
                    if q:
                        url = (
                            "https://hub.docker.com/v2/search/repositories/"
                            f"?query={urllib.parse.quote_plus(q)}&page_size=100"
                        )
                        req = urllib.request.Request(
                            url,
                            headers={"User-Agent": "UgreenNASAdmin/1.0"},
                            method="GET",
                        )
                        with urllib.request.urlopen(req, timeout=18) as resp:
                            raw = resp.read().decode("utf-8", errors="replace")
                        data = json.loads(raw)
                        for item in data.get("results", []):
                            name = (item.get("repo_name") or item.get("name") or "").strip()
                            if not name or name in seen:
                                continue
                            seen.add(name)
                            desc = (item.get("short_description") or "").strip().replace("\n", " ")
                            stars = int(item.get("star_count") or 0)
                            pulls = int(item.get("pull_count") or 0)
                            kind = (
                                self.t("docker.catalog_kind_official")
                                if item.get("is_official")
                                else self.t("docker.catalog_kind_community")
                            )
                            rows.append((name, stars, pulls, kind, desc))
                    else:
                        # Browse-Modus ohne Suchbegriff: viele bekannte Images aus Docker Hub library
                        for page in (1, 2):
                            url = (
                                "https://hub.docker.com/v2/repositories/library/"
                                f"?page_size=100&page={page}"
                            )
                            req = urllib.request.Request(
                                url,
                                headers={"User-Agent": "UgreenNASAdmin/1.0"},
                                method="GET",
                            )
                            with urllib.request.urlopen(req, timeout=18) as resp:
                                raw = resp.read().decode("utf-8", errors="replace")
                            data = json.loads(raw)
                            for item in data.get("results", []):
                                short = (item.get("name") or "").strip()
                                if not short:
                                    continue
                                name = f"library/{short}"
                                if name in seen:
                                    continue
                                seen.add(name)
                                desc = (item.get("description") or "").strip().replace("\n", " ")
                                stars = int(item.get("star_count") or 0)
                                pulls = int(item.get("pull_count") or 0)
                                rows.append((name, stars, pulls, self.t("docker.catalog_kind_official"), desc))
                except Exception as e:
                    rows = None
                    err = str(e)

                def apply():
                    if rows is None:
                        status.config(text=self.t("docker.catalog_fetch_error", err=err))
                        return
                    catalog_rows.clear()
                    catalog_rows.extend(rows)
                    _render_rows(catalog_rows)
                    if not rows:
                        status.config(text=self.t("docker.catalog_no_results"))
                    else:
                        status.config(text=self.t("docker.catalog_results", n=len(rows)))

                self.root.after(0, apply)

            threading.Thread(target=worker, daemon=True).start()

        def _apply_selected():
            sel = tree.selection()
            if not sel:
                messagebox.showinfo(self.t("docker.catalog_title"), self.t("docker.catalog_pick"))
                return
            image_name = (tree.item(sel[0], "text") or "").strip()
            if not image_name:
                return
            cmd = self._docker_catalog_default_run_command(image_name)
            cw.destroy()
            self.open_docker_creator(initial_text=cmd)

        def _apply_selected_compose():
            sel = tree.selection()
            if not sel:
                messagebox.showinfo(self.t("docker.catalog_title"), self.t("docker.catalog_pick"))
                return
            image_name = (tree.item(sel[0], "text") or "").strip()
            if not image_name:
                return
            yml = self._docker_catalog_default_compose_yaml(image_name)
            cw.destroy()
            self.open_docker_creator(initial_text=yml)

        tk.Button(
            search_row,
            text=self.t("docker.catalog_search_btn"),
            command=_run_search,
            font=self.font_bold,
            padx=10,
            pady=4,
            relief=tk.RAISED,
            borderwidth=2,
            cursor="hand2",
        ).pack(side=tk.LEFT)
        tk.Button(
            search_row,
            text=self.t("docker.catalog_sort_stars"),
            command=lambda: _sort_by("stars"),
            font=("Segoe UI", 9, "bold"),
            padx=8,
            pady=4,
            relief=tk.RAISED,
            borderwidth=2,
            cursor="hand2",
        ).pack(side=tk.LEFT, padx=(6, 4))
        tk.Button(
            search_row,
            text=self.t("docker.catalog_sort_pulls"),
            command=lambda: _sort_by("pulls"),
            font=("Segoe UI", 9, "bold"),
            padx=8,
            pady=4,
            relief=tk.RAISED,
            borderwidth=2,
            cursor="hand2",
        ).pack(side=tk.LEFT)
        ent.bind("<Return>", lambda _e: _run_search())

        tk.Button(
            btns,
            text=self.t("docker.catalog_apply"),
            command=_apply_selected,
            font=self.font_bold,
            padx=10,
            pady=5,
            relief=tk.RAISED,
            borderwidth=2,
            cursor="hand2",
        ).pack(side=tk.LEFT, padx=(0, 8))
        tk.Button(
            btns,
            text=self.t("docker.catalog_apply_compose"),
            command=_apply_selected_compose,
            font=self.font_bold,
            padx=10,
            pady=5,
            relief=tk.RAISED,
            borderwidth=2,
            cursor="hand2",
        ).pack(side=tk.LEFT, padx=(0, 8))
        tk.Button(
            btns,
            text=self.t("docker.catalog_open_hub"),
            command=lambda: webbrowser.open("https://hub.docker.com/search"),
            font=self.font_bold,
            padx=10,
            pady=5,
            relief=tk.RAISED,
            borderwidth=2,
            cursor="hand2",
        ).pack(side=tk.LEFT, padx=(0, 8))
        tk.Button(
            btns,
            text=self.t("docker.wizard.btn_close"),
            command=cw.destroy,
            font=self.font_bold,
            padx=10,
            pady=5,
            relief=tk.RAISED,
            borderwidth=2,
            cursor="hand2",
        ).pack(side=tk.RIGHT)

        _run_search()

    def open_docker_creator(self, initial_text: str = ""):
        if not self._danger_gate():
            return
        dw = tk.Toplevel(self.root)
        dw.title(self.t("docker.dialog_title"))
        dw.geometry("880x680")
        dw.minsize(520, 380)
        dw.configure(bg=self.color_surface_alt)
        dw.transient(self.root)

        # Native tk.Button (relief=RAISED): wie früher klare Pack-Reihenfolge — alles sichtbar unter Windows.
        def _dock_btn(parent, text, command):
            return tk.Button(
                parent,
                text=text,
                command=command,
                font=self.font_bold,
                padx=10,
                pady=5,
                relief=tk.RAISED,
                borderwidth=2,
                cursor="hand2",
            )

        header = tk.Frame(dw, bg=self.color_btn_blue, pady=12)
        tk.Label(header, text=self.t("docker.dialog_hint"), bg=self.color_btn_blue, fg="white", font=self.font_head).pack()

        txt_frame = tk.Frame(dw, bg=self.color_surface_alt, padx=16, pady=10)
        txt = scrolledtext.ScrolledText(
            txt_frame,
            font=self.font_mono,
            height=22,
            width=82,
            bg=self.color_editor_bg,
            fg=self.color_editor_fg,
            insertbackground=self.color_editor_fg,
            relief="flat",
            highlightbackground=self.color_border,
            highlightthickness=1,
            wrap=tk.WORD,
        )
        txt.pack(fill=tk.BOTH, expand=True)
        if initial_text:
            txt.insert("1.0", initial_text)

        var_mkdir = tk.BooleanVar(value=True)
        btn_bar = tk.Frame(dw, bg=self.color_surface_alt, pady=12, padx=16)
        tools = tk.Frame(btn_bar, bg=self.color_surface_alt)
        tools.pack(fill=tk.X)
        start_row = tk.Frame(btn_bar, bg=self.color_surface_alt)
        start_row.pack(fill=tk.X, pady=(10, 0))

        dw._wiz_vars_list = []
        dw._wiz_entries = {}
        dw._wiz_is_compose = False
        dw._wiz_vars_win = None

        def _close_vars_win():
            w = getattr(dw, "_wiz_vars_win", None)
            if w is not None and w.winfo_exists():
                w.destroy()
            dw._wiz_vars_win = None

        def _destroy_dw():
            _close_vars_win()
            dw.destroy()

        def load_file():
            p = filedialog.askopenfilename(
                parent=dw,
                title=self.t("docker.wizard.load_title"),
                filetypes=[
                    (self.t("docker.wizard.ftypes"), "*.yml *.yaml *.txt *.sh"),
                    (self.t("msg.open"), "*.*"),
                ],
            )
            if not p:
                return
            try:
                with open(p, encoding="utf-8", errors="replace") as f:
                    txt.delete("1.0", tk.END)
                    txt.insert("1.0", f.read())
            except OSError as e:
                messagebox.showerror(self.t("docker.wizard.load_title"), str(e))

        def load_github():
            raw_in = simpledialog.askstring(
                self.t("docker.wizard.github_title"),
                self.t("docker.wizard.github_prompt"),
                parent=dw,
            )
            if not raw_in:
                return
            try:
                raw_url = self._github_to_raw_url(raw_in.strip())
                req = urllib.request.Request(raw_url, headers={"User-Agent": "UgreenNASAdmin"})
                with urllib.request.urlopen(req, timeout=30) as resp:
                    body = resp.read().decode("utf-8", errors="replace")
                if len(body) > 500_000:
                    raise ValueError(self.t("docker.wizard.github_too_large"))
                txt.delete("1.0", tk.END)
                txt.insert("1.0", body)
                if hasattr(self, "log"):
                    self.log(self.t("docker.wizard.github_ok", url=raw_url))
            except Exception as e:
                messagebox.showerror(self.t("docker.wizard.github_title"), str(e), parent=dw)

        def open_vars_window(vl):
            _close_vars_win()
            vw = tk.Toplevel(dw)
            dw._wiz_vars_win = vw
            vw.title(self.t("docker.wizard.vars_window_title"))
            vw.configure(bg=self.color_surface_alt)
            vw.geometry("860x480")
            vw.transient(dw)
            tk.Label(
                vw,
                text=self.t("docker.wizard.form_title"),
                bg=self.color_surface_alt,
                fg=self.color_text_muted,
                font=("Segoe UI", 9, "bold"),
                anchor="w",
            ).pack(fill=tk.X, padx=12, pady=(10, 4))

            form_outer = tk.Frame(vw, bg=self.color_surface_alt)
            form_outer.pack(fill=tk.BOTH, expand=True, padx=12, pady=(0, 8))
            canvas = tk.Canvas(form_outer, bg=self.color_surface_alt, highlightthickness=0, height=320)
            vsb = ttk.Scrollbar(form_outer, orient="vertical", command=canvas.yview)
            form_inner = tk.Frame(canvas, bg=self.color_surface_alt)

            _form_scrollregion = smooth_canvas_scrollregion_cb(self.root, canvas)
            form_inner.bind("<Configure>", _form_scrollregion)
            cw = canvas.create_window((0, 0), window=form_inner, anchor="nw")

            def _canvas_resize(event):
                canvas.itemconfig(cw, width=event.width)

            canvas.bind("<Configure>", _canvas_resize)
            canvas.configure(yscrollcommand=vsb.set)
            canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            vsb.pack(side=tk.RIGHT, fill=tk.Y)

            _ww, _w4, _w5 = smooth_canvas_wheel_handlers(canvas)
            canvas.bind("<MouseWheel>", _ww)
            if sys.platform.startswith("linux"):
                canvas.bind("<Button-4>", _w4)
                canvas.bind("<Button-5>", _w5)
            smooth_bind_mousewheel_tree(form_inner, _ww, _w4, _w5)

            for v in vl:
                row = tk.Frame(form_inner, bg=self.color_surface_alt)
                row.pack(fill=tk.X, pady=3)
                if v.kind == "placeholder":
                    lab = self.t("docker.wizard.lbl.placeholder", name=v.name)
                elif v.kind == "volume":
                    lab = self.t("docker.wizard.lbl.volume", name=v.name)
                elif v.kind == "port":
                    lab = self.t("docker.wizard.lbl.port", map=v.name, cport=v.port_container)
                else:
                    lab = self.t("docker.wizard.lbl.env", key=v.env_key)
                tk.Label(row, text=lab, bg=self.color_surface_alt, fg=self.color_text_muted, width=28, anchor="w", font=("Segoe UI", 9)).pack(side=tk.LEFT, padx=(0, 8))
                sv = tk.StringVar(value=v.default)
                dw._wiz_entries[v.id] = sv
                tk.Entry(
                    row,
                    textvariable=sv,
                    font=self.font_mono,
                    relief="flat",
                    highlightbackground=self.color_border,
                    highlightthickness=1,
                    bg=self.color_input_bg,
                    fg=self.color_input_fg,
                    insertbackground=self.color_input_fg,
                ).pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=3)
            canvas.update_idletasks()
            _form_scrollregion()

            def _on_vars_close():
                if dw._wiz_vars_win is vw:
                    dw._wiz_vars_win = None
                vw.destroy()

            bf = tk.Frame(vw, bg=self.color_surface_alt, pady=8)
            bf.pack(fill=tk.X, side=tk.BOTTOM)
            _dock_btn(bf, "OK", _on_vars_close).pack(side=tk.RIGHT, padx=12)
            vw.protocol("WM_DELETE_WINDOW", _on_vars_close)

        def scan_vars():
            _close_vars_win()
            raw = txt.get("1.0", tk.END).strip()
            dw._wiz_entries.clear()
            if not raw:
                messagebox.showinfo(self.t("docker.wizard.scan"), self.t("docker.wizard.empty"))
                return
            vl, is_comp = _ddw.analyze_docker_text(raw)
            dw._wiz_vars_list = vl
            dw._wiz_is_compose = is_comp
            if not vl:
                dw._wiz_vars_list = []
                messagebox.showinfo(self.t("docker.wizard.scan"), self.t("docker.wizard.none"))
                return
            open_vars_window(vl)

        def run_it():
            raw = txt.get("1.0", tk.END).strip()
            if not raw:
                return
            vl = dw._wiz_vars_list
            vals = {k: sv.get() for k, sv in dw._wiz_entries.items()}
            content = raw
            if vl and dw._wiz_entries:
                content = _ddw.apply_docker_vars(content, vl, vals)
                self.log(self.t("docker.wizard.log_applied"))

            if _ddw.contains_default_password(content):
                messagebox.showwarning(
                    self.t("msg.docker_status"),
                    "Bitte zuerst die voreingestellten Passwörter ersetzen."
                    if getattr(self, "ui_lang", "de") == "de" else
                    "Replace the default passwords before deploying.",
                )
                return
            is_yaml = content.startswith("version:") or "services:" in content or content.lstrip().startswith("services:")

            deploy_yaml = ""
            if is_yaml:
                self.log("📄 Modus: Docker-Compose (YAML)")
                deploy_yaml = f"/volume1/docker/.ugreen_deploy_{uuid.uuid4().hex[:10]}.yaml"
                temp_yaml = deploy_yaml
                self.run_ssh_cmd("mkdir -p /volume1/docker", True)

                b64_content = base64.b64encode(content.encode()).decode()
                written = self.run_ssh_cmd_ex(
                    f"echo '{b64_content}' | base64 -d > {shlex.quote(temp_yaml)}",
                    True,
                )
                if not getattr(written, "ok", False):
                    messagebox.showerror(self.t("msg.docker_status"), (written.output or "").strip() or self.t("ssh.error"))
                    return

                volume_matches = _ddw.list_bind_host_paths(content)

                import hashlib
                proj = "ugreen_" + hashlib.sha256(content.encode("utf-8", errors="replace")).hexdigest()[:12]
                qyaml = shlex.quote(temp_yaml)
                final_cmd = (
                    f"docker compose -p {proj} -f {qyaml} up -d || "
                    f"docker-compose -p {proj} -f {qyaml} up -d"
                )
            else:
                self.log("🚀 Modus: Docker CLI (Run)")
                volume_matches = _ddw.list_bind_host_paths(content)
                final_cmd = content

            if var_mkdir.get() and volume_matches:
                self.log(self.t("docker.wizard.log_mkdir", n=len(volume_matches)))
                for host_path in volume_matches:
                    if host_path.startswith("/"):
                        self.run_ssh_cmd(
                            f"mkdir -p {shlex.quote(host_path)} && chmod 755 {shlex.quote(host_path)}",
                            True,
                        )
                        self.log(f"✅ {host_path}")

            self.log("⏳ Sende Befehl an NAS...")

            def _docker_start_worker(cmd=final_cmd, yaml_path=deploy_yaml) -> None:
                res = None
                try:
                    res = self.run_ssh_cmd_ex(cmd, True, long_running=True, command_timeout=3600)
                finally:
                    if yaml_path:
                        try:
                            self.run_ssh_cmd(f"rm -f -- {shlex.quote(yaml_path)}", True, update_status=False)
                        except Exception:
                            pass
                text = (res.output or "") if res is not None else ""

                def _done() -> None:
                    if text:
                        self.log(f"📝 Rückmeldung: {text[:200]}...")
                    if not getattr(res, "ok", False):
                        messagebox.showerror(self.t("msg.docker_status"), text.strip()[:1500] or self.t("ssh.error"))
                        return
                    messagebox.showinfo(self.t("msg.docker_status"), self.t("msg.docker_status_done"))
                    _close_vars_win()
                    try:
                        if dw.winfo_exists():
                            dw.destroy()
                    except tk.TclError:
                        pass
                    self.root.after(2000, self.refresh_docker_list)

                self.root.after(0, _done)

            threading.Thread(target=_docker_start_worker, daemon=True).start()
            return

        _dock_btn(tools, self.t("docker.wizard.load_file"), load_file).pack(side=tk.LEFT, padx=(0, 8))
        _dock_btn(tools, self.t("docker.wizard.load_github"), load_github).pack(side=tk.LEFT, padx=(0, 8))
        _dock_btn(tools, self.t("docker.wizard.scan"), scan_vars).pack(side=tk.LEFT, padx=(0, 8))
        tk.Checkbutton(
            tools,
            text=self.t("docker.wizard.mkdir"),
            variable=var_mkdir,
            bg=self.color_surface_alt,
            fg=self.color_text,
            selectcolor=self.color_surface,
            activebackground=self.color_surface_alt,
            font=self.font_base,
        ).pack(side=tk.LEFT, padx=(12, 0))
        _dock_btn(start_row, self.t("docker.start"), run_it).pack(fill=tk.X)

        # Wie im ursprünglichen Commit: zuerst Header + Editor, Leiste zuletzt mit side=BOTTOM.
        header.pack(fill=tk.X)
        txt_frame.pack(fill=tk.BOTH, expand=True)
        btn_bar.pack(fill=tk.X, side=tk.BOTTOM)

        dw.protocol("WM_DELETE_WINDOW", _destroy_dw)
        try:
            dw.lift()
            txt.focus_set()
        except Exception:
            pass

    def backup_scripts_to_local(self):
        import datetime
        try:
            ts = datetime.datetime.now().strftime("%Y-%m-%d_%H-%M")
            b_dir = os.path.join(self._app_data_dir(), f"Backup_{ts}")
            if not os.path.exists(b_dir): os.makedirs(b_dir)
            self.log(f"📂 Backup nach: {b_dir}")
            listed = self.run_ssh_cmd_ex("ls -1 /volume1/scripts/")
            if not getattr(listed, "ok", False) or nas_utils.looks_like_ssh_error_output(listed.output or ""):
                self.log(f"❌ {(listed.output or '').strip() or self.t('ssh.error')}")
                return
            files = []
            for raw_name in (listed.output or "").splitlines():
                fn = raw_name.strip()
                if not fn or fn in (".", "..") or "/" in fn or "\\" in fn or ".." in fn:
                    continue
                if not re.fullmatch(r"[A-Za-z0-9._-]{1,180}", fn):
                    continue
                files.append(fn)
            for fn in files:
                got = self.run_ssh_cmd_ex(f"cat -- {shlex.quote(posixpath.join('/volume1/scripts', fn))}")
                if not getattr(got, "ok", False) or nas_utils.looks_like_ssh_error_output(got.output or ""):
                    self.log(f"  -> {fn} fehlgeschlagen")
                    continue
                with open(os.path.join(b_dir, fn), "wb") as f:
                    f.write((got.output or "").encode("utf-8", errors="surrogateescape"))
                self.log(f"  -> {fn} ok")
            self.log(f"✅ Backup fertig")
        except Exception as e:
            self.log(f"❌ Fehler: {str(e)}")

    def toggle_scheduler(self):
        if not self.scheduler_expanded:
            try:
                current_w = self.root.winfo_width()
                target_w = max(current_w, self.base_width + self.drawer_width)
            except Exception:
                target_w = self.base_width + self.drawer_width
            self._set_main_window_size(target_w, self.height)
            self.scheduler_drawer.pack(side=tk.RIGHT, fill=tk.BOTH)
            self.scheduler_expanded = True
            
            fn = self.entry_filename.get().strip()
            if fn and fn != "STABLE_TASKS":
                self.sync_scheduler(fn)
        else: 
            self.scheduler_drawer.pack_forget()
            self._set_main_window_size(self.base_width, self.height)
            self.scheduler_expanded = False

    def edit_cronjobs(self):
        res = self._read_stable_cron_raw()
        if res is None:
            messagebox.showerror(self.t("msg.save_error"), self.t("ssh.error"))
            return
        self.entry_filename.delete(0, tk.END)
        self.entry_filename.insert(0, "STABLE_TASKS")
        self.text_editor.delete("1.0", tk.END)
        self.text_editor.insert("1.0", res)

    def clear_fields(self): 
        self.entry_filename.delete(0, tk.END)
        self.text_editor.delete("1.0", tk.END)

    def delete_script(self):
        if not self._danger_gate():
            return
        sel = self.script_listbox.curselection()
        if sel:
            fn = self.script_listbox.get(sel[0]).strip()
            if hasattr(self, "_script_notify_clean_list_name"):
                fn = self._script_notify_clean_list_name(fn)
            path = self._script_path_for_action(fn)
            if path is None:
                return
            if messagebox.askyesno(self.t("msg.delete"), self.t("msg.delete_confirm_file", fn=fn)):
                self.run_ssh_cmd(f"rm -- {shlex.quote(path)}", True)
                self.refresh_script_list()
                self.clear_fields()

    def test_script_now(self):
        if not self._danger_gate():
            return
        fn = self.entry_filename.get().strip()
        if fn and fn != "STABLE_TASKS":
            path = self._script_path_for_action(fn)
            if path is None:
                return
            self.log(f"🚀 Testlauf (Host) {fn}...")
            marker = "__UG_SCRIPT_EXIT__:"
            cmd = f"/bin/bash {shlex.quote(path)}; rc=$?; echo {marker}$rc"
            out = self.run_ssh_cmd(cmd, True)
            self.log(out)
            ok = False
            for line in str(out or "").splitlines():
                s = line.strip()
                if s.startswith(marker):
                    ok = s == f"{marker}0"
                    break
            if hasattr(self, "script_notify_send_for_result"):
                try:
                    self.script_notify_send_for_result(fn, ok, out)
                except Exception:
                    pass

    def test_script_docker(self):
        if not self._danger_gate():
            return
        fn = self.entry_filename.get().strip()
        if fn and fn != "STABLE_TASKS":
            if self._script_path_for_action(fn) is None:
                return
            self.log(f"🐳 Starte {fn} manuell in Docker...")
            remove_cmd, cmd = docker_script_commands(fn)
            removed = self.run_ssh_cmd_ex(remove_cmd, True)
            started = self.run_ssh_cmd_ex(cmd, True)
            out = (started.output or "") if started is not None else ""
            if not getattr(removed, "ok", True) and (removed.output or "").strip():
                self.log(f"⚠️ {(removed.output or '').strip()[:300]}")
            if not getattr(started, "ok", False):
                self.log(f"❌ {(out or '').strip()[:500] or self.t('ssh.error')}")
                return
            self.log(f"✅ Container gestartet! ID: {out.strip()[:12]}")
            self.log("Wechsle in den 'Docker Manager' Tab für den Status und die Logs.")

            self.root.after(1000, self.refresh_docker_list)

    def open_powershell(self):
        if not self._danger_gate():
            return
        try:
            port = int((self.entry_port.get() or "22").strip())
        except Exception:
            port = 22
        # Keep profile values out of cmd.exe and quote PowerShell literals.
        user = "'" + self.entry_user.get().replace("'", "''") + "'"
        host = "'" + self.entry_ip.get().replace("'", "''") + "'"
        command = f"& ssh.exe -p {port} -l {user} -- {host}"
        encoded = base64.b64encode(command.encode("utf-16le")).decode("ascii")
        subprocess.Popen(
            ["powershell.exe", "-NoProfile", "-NoExit", "-EncodedCommand", encoded],
            creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
        )

    def show_context_menu(self, event):
        item = self.tree.identify_row(event.y)
        if item:
            if item not in self.tree.selection():
                self.tree.selection_set(item)
            vals = self.tree.item(item, "values")
            is_dir = (self._explorer_type("folder") in vals) or (self._explorer_type("drive") in vals)
            try:
                for label in [self.t("explorer.ctx.upload_files"), self.t("explorer.ctx.upload_folder")]:
                    try:
                        self.context_menu.entryconfig(label, state=("normal" if is_dir else "disabled"))
                    except Exception:
                        pass
            except Exception:
                pass
            u = self.danger_functions_unlocked
            if not u:
                for label in [
                    self.t("explorer.ctx.perms755"),
                    self.t("explorer.ctx.nas_copy_to"),
                    self.t("explorer.ctx.nas_move_to"),
                    self.t("explorer.ctx.upload_files"),
                    self.t("explorer.ctx.upload_folder"),
                    self.t("explorer.ctx.delete_nas"),
                ]:
                    try:
                        self.context_menu.entryconfig(label, state=tk.DISABLED)
                    except Exception:
                        pass
            else:
                for label in [
                    self.t("explorer.ctx.perms755"),
                    self.t("explorer.ctx.nas_copy_to"),
                    self.t("explorer.ctx.nas_move_to"),
                    self.t("explorer.ctx.delete_nas"),
                ]:
                    try:
                        self.context_menu.entryconfig(label, state=tk.NORMAL)
                    except Exception:
                        pass
            self.context_menu.post(event.x_root, event.y_root)

    def explorer_copy_path(self): 
        sel = self.tree.selection()
        if sel:
            self.root.clipboard_clear()
            self.root.clipboard_append(self.get_full_path(sel[0]))

    _NAS_CLIP_BLOCKED_NAMES = frozenset({"#recycle", "#snapshot", "lost+found"})
    _NAS_CLIP_BLOCKED_ROOTS = frozenset({
        "/", "/home", "/root", "/etc", "/usr", "/bin", "/sbin", "/var", "/tmp", "/opt", "/boot",
    })

    def _nas_clip_norm_path(self, path: str) -> str:
        """Normalize a NAS POSIX path (no trailing slash except root)."""
        raw = (path or "").replace("\\", "/").strip()
        p = posixpath.normpath(raw)
        if p != "/":
            p = p.rstrip("/")
        return p or "/"

    def _nas_clip_is_protected_source(self, path: str) -> bool:
        """Return True if path must not be copied or moved as a source."""
        p = self._nas_clip_norm_path(path)
        if p in self._NAS_CLIP_BLOCKED_ROOTS:
            return True
        if re.fullmatch(r"/volume\d+", p):
            return True
        blocked = {n.lower() for n in self._NAS_CLIP_BLOCKED_NAMES}
        for part in p.split("/"):
            if not part:
                continue
            if part.startswith("@") or part.lower() in blocked:
                return True
        return False

    def _nas_clip_is_protected_dest(self, path: str) -> bool:
        """Return True if path must not be used as paste destination."""
        p = self._nas_clip_norm_path(path)
        if p == "/":
            return True
        blocked = {n.lower() for n in self._NAS_CLIP_BLOCKED_NAMES}
        for part in p.split("/"):
            if not part:
                continue
            if part.startswith("@") or part.lower() in blocked:
                return True
        return False

    def _nas_clip_selected_sources(self) -> list[str]:
        """Return unique selected NAS paths, or an empty list."""
        sel = self.tree.selection()
        if not sel:
            return []
        out: list[str] = []
        seen: set[str] = set()
        for iid in sel:
            p = self._nas_clip_norm_path(self.get_full_path(iid))
            if p in seen:
                continue
            seen.add(p)
            out.append(p)
        return out

    def _nas_clip_dest_inside_source(self, dest: str, sources: list[str]) -> bool:
        """Return True if dest is a source folder or nested inside one."""
        d = self._nas_clip_norm_path(dest)
        for src in sources:
            s = self._nas_clip_norm_path(src)
            if d == s or d.startswith(s + "/"):
                return True
        return False

    def _nas_tree_collect_folder_paths(self) -> list[str]:
        """Return folder/drive paths currently loaded in the NAS explorer tree."""
        folders: list[str] = []
        seen: set[str] = set()
        loading = self.t("explorer.loading")

        def walk(parent: str) -> None:
            for iid in self.tree.get_children(parent):
                text = str(self.tree.item(iid, "text") or "").strip()
                if not text or text == loading:
                    continue
                vals = self.tree.item(iid, "values")
                is_dir = (self._explorer_type("folder") in vals) or (self._explorer_type("drive") in vals)
                if is_dir:
                    path = self._nas_clip_norm_path(self.get_full_path(iid))
                    if path not in seen and not self._nas_clip_is_protected_dest(path):
                        seen.add(path)
                        folders.append(path)
                walk(iid)

        walk("")
        folders.sort(key=lambda s: s.lower())
        return folders

    def _nas_clip_unique_folder_named(self, name: str, folders: list[str]) -> str | None:
        """Return the only loaded folder whose basename matches name, else None."""
        want = (name or "").strip().strip("/").lower()
        if not want or want in {".", ".."}:
            return None
        hits = [p for p in folders if posixpath.basename(p).lower() == want]
        if len(hits) == 1:
            return hits[0]
        return None

    def _nas_clip_resolve_typed_dest(self, typed: str, folders: list[str]) -> str | None:
        """Map a typed path to a real folder; offer unique basename matches."""
        dest = self._nas_clip_norm_path(typed)
        if dest in folders:
            return dest
        guess = self._nas_clip_unique_folder_named(posixpath.basename(dest), folders)
        if guess and guess != dest:
            if messagebox.askyesno(
                self.t("msg.nas_paste_title"),
                self.t("msg.nas_paste_resolved", typed=dest, found=guess),
                parent=self.root,
            ):
                return guess
            return None
        return dest

    def _nas_clip_pick_dest_dialog(self, default: str, sources: list[str]) -> str | None:
        """Show a folder picker from the NAS tree (plus optional typed path)."""
        folders = [
            p
            for p in self._nas_tree_collect_folder_paths()
            if p not in sources and not self._nas_clip_dest_inside_source(p, sources)
        ]
        result: dict[str, str | None] = {"path": None}

        dw = tk.Toplevel(self.root)
        dw.title(self.t("msg.nas_paste_title"))
        dw.geometry("640x460")
        dw.minsize(480, 320)
        dw.configure(bg=self.color_surface)
        dw.transient(self.root)
        dw.grab_set()

        tk.Label(
            dw,
            text=self.t("msg.nas_paste_pick_hint"),
            bg=self.color_surface,
            fg=self.color_text,
            font=self.font_base,
            wraplength=600,
            justify=tk.LEFT,
            anchor="w",
        ).pack(fill=tk.X, padx=14, pady=(12, 6))

        row = tk.Frame(dw, bg=self.color_surface)
        row.pack(fill=tk.X, padx=14, pady=(0, 6))
        tk.Label(
            row,
            text=self.t("msg.nas_paste_filter"),
            bg=self.color_surface,
            fg=self.color_text_muted,
            font=self.font_base,
        ).pack(side=tk.LEFT)
        filter_var = tk.StringVar(value="")
        entry = tk.Entry(
            row,
            textvariable=filter_var,
            font=self.font_mono,
            bg=self.color_input_bg,
            fg=self.color_input_fg,
            insertbackground=self.color_input_fg,
            relief="flat",
            highlightbackground=self.color_border,
            highlightthickness=1,
        )
        entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(8, 0), ipady=3)

        list_fr = tk.Frame(dw, bg=self.color_surface)
        list_fr.pack(fill=tk.BOTH, expand=True, padx=14, pady=(0, 8))
        ysb = ttk.Scrollbar(list_fr, orient="vertical")
        lb = tk.Listbox(
            list_fr,
            font=self.font_mono,
            bg=self.color_input_bg,
            fg=self.color_input_fg,
            selectbackground=self.color_selected_bg,
            selectforeground=self.color_selected_fg,
            relief="flat",
            highlightbackground=self.color_border,
            highlightthickness=1,
            yscrollcommand=ysb.set,
        )
        ysb.config(command=lb.yview)
        ysb.pack(side=tk.RIGHT, fill=tk.Y)
        lb.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        shown: list[str] = []

        def refresh_list(*_args: object) -> None:
            needle = (filter_var.get() or "").strip().lower()
            want_base = posixpath.basename(needle.strip("/")) if needle else ""
            lb.delete(0, tk.END)
            shown.clear()
            for path in folders:
                if needle:
                    pl = path.lower()
                    if needle not in pl and posixpath.basename(path).lower() != want_base:
                        continue
                shown.append(path)
                lb.insert(tk.END, path)
            if default in shown:
                idx = shown.index(default)
                lb.selection_set(idx)
                lb.see(idx)
            elif shown:
                lb.selection_set(0)

        def accept(_evt: object | None = None) -> None:
            sel = lb.curselection()
            if sel:
                result["path"] = shown[int(sel[0])]
                dw.destroy()
                return
            typed = (filter_var.get() or "").strip()
            dw.destroy()
            if not typed:
                return
            result["path"] = self._nas_clip_resolve_typed_dest(typed, folders)

        def cancel() -> None:
            result["path"] = None
            dw.destroy()

        filter_var.trace_add("write", refresh_list)
        refresh_list()
        lb.bind("<Double-Button-1>", accept)
        dw.bind("<Return>", accept)
        dw.bind("<Escape>", lambda e: cancel())

        btns = tk.Frame(dw, bg=self.color_surface)
        btns.pack(fill=tk.X, padx=14, pady=(0, 12))
        tk.Button(
            btns,
            text=self.t("msg.nas_paste_cancel"),
            command=cancel,
            font=self.font_bold,
            padx=10,
            pady=5,
            relief=tk.RAISED,
            borderwidth=2,
            cursor="hand2",
        ).pack(side=tk.RIGHT)
        tk.Button(
            btns,
            text=self.t("msg.nas_paste_ok"),
            command=accept,
            font=self.font_bold,
            padx=10,
            pady=5,
            relief=tk.RAISED,
            borderwidth=2,
            cursor="hand2",
        ).pack(side=tk.RIGHT, padx=(0, 8))

        entry.focus_set()
        dw.wait_window()
        return result["path"]

    def _ask_transfer_extensions(self) -> tuple[str, ...] | None:
        """Ask which extensions to keep. None means cancel, () means every file."""
        from ugreen_app.transfer_filter import ExtensionFilterError, parse_extensions

        while True:
            raw = simpledialog.askstring(
                self.t("msg.ext_filter_title"),
                self.t("msg.ext_filter_prompt"),
                parent=self.root,
            )
            if raw is None:
                return None
            try:
                return parse_extensions(raw)
            except ExtensionFilterError as exc:
                messagebox.showerror(
                    self.t("msg.ext_filter_title"),
                    self.t("msg.ext_filter_bad", token=exc.token),
                    parent=self.root,
                )

    def _confirm_extension_filter(self, extensions: tuple[str, ...], match: int, skip: int) -> bool:
        """Show how many folder files match. An empty filter needs no question."""
        if not extensions:
            return True
        return bool(
            messagebox.askyesno(
                self.t("msg.ext_filter_title"),
                self.t(
                    "msg.ext_filter_confirm",
                    exts=", ".join(extensions),
                    match=match,
                    skip=skip,
                ),
                parent=self.root,
            )
        )

    def _stop_extension_filter(self, extensions: tuple[str, ...], match: int, skip: int) -> bool:
        """Tell the user why a filtered folder transfer will not start."""
        if match == 0 and skip == 0:
            messagebox.showinfo(
                self.t("msg.ext_filter_title"),
                self.t("msg.ext_filter_empty_tree"),
                parent=self.root,
            )
            return True
        if match == 0:
            messagebox.showinfo(
                self.t("msg.ext_filter_title"),
                self.t("msg.ext_filter_none", exts=", ".join(extensions)),
                parent=self.root,
            )
            return True
        return False

    def _tree_selection_has_folder(self, tree) -> bool:
        """Return True when the selection contains a NAS folder or volume."""
        folder = self._explorer_type("folder")
        drive = self._explorer_type("drive")
        for iid in tree.selection():
            vals = tree.item(iid, "values") or ()
            if folder in vals or drive in vals:
                return True
        return False

    def explorer_nas_copy_to(self) -> None:
        """Copy selected NAS items into a destination folder (right-click)."""
        self._explorer_nas_transfer("copy")

    def explorer_nas_move_to(self) -> None:
        """Move selected NAS items into a destination folder (right-click)."""
        self._explorer_nas_transfer("move")

    def _explorer_nas_transfer(self, mode: str) -> None:
        """Ask for a NAS destination, then copy or move the current selection there."""
        if not self._danger_gate():
            return
        if getattr(self, "_nas_clip_busy", False):
            messagebox.showinfo(self.t("msg.nas_paste_title"), self.t("msg.nas_paste_busy"))
            return
        sources = self._nas_clip_selected_sources()
        if not sources:
            messagebox.showinfo(self.t("msg.nas_paste_title"), self.t("msg.nas_clip_empty_sel"))
            return
        for p in sources:
            if self._nas_clip_is_protected_source(p):
                messagebox.showwarning(self.t("msg.nas_paste_title"), self.t("msg.nas_clip_blocked", path=p))
                return
        names: set[str] = set()
        for src in sources:
            base = posixpath.basename(src)
            if base in names:
                messagebox.showwarning(self.t("msg.nas_paste_title"), self.t("msg.nas_paste_same_name", name=base))
                return
            names.add(base)
        default = posixpath.dirname(sources[0]) if sources else "/volume1"
        dest = self._nas_clip_pick_dest_dialog(default, sources)
        if not dest:
            return
        if self._nas_clip_is_protected_dest(dest):
            messagebox.showwarning(self.t("msg.nas_paste_title"), self.t("msg.nas_paste_blocked_dest", path=dest))
            return
        if self._nas_clip_dest_inside_source(dest, sources):
            messagebox.showwarning(self.t("msg.nas_paste_title"), self.t("msg.nas_paste_inside"))
            return
        folder_kind = self._explorer_type("folder")
        drive_kind = self._explorer_type("drive")
        is_dir: dict[str, bool] = {}
        for iid in self.tree.selection():
            path = self._nas_clip_norm_path(self.get_full_path(iid))
            vals = self.tree.item(iid, "values") or ()
            is_dir[path] = folder_kind in vals or drive_kind in vals
        extensions: tuple[str, ...] = ()
        filter_match = 0
        filter_skip = 0
        if mode == "copy" and any(is_dir.get(src) for src in sources):
            asked = self._ask_transfer_extensions()
            if asked is None:
                return
            extensions = asked
        if extensions:
            from ugreen_app.transfer_filter import parse_remote_count, remote_count_script

            dirs = [src for src in sources if is_dir.get(src)]
            self.set_status(self.t("status.ext_filter_count"))
            self.root.update_idletasks()
            counted = self.run_ssh_cmd_ex(
                remote_count_script(dirs, extensions),
                True,
                update_status=False,
                command_timeout=120,
            )
            parsed = parse_remote_count(counted.output or "")
            if (not counted.ok) or parsed is None:
                detail = ((counted.output or "").strip() or self.t("msg.nas_paste_fail"))[-800:]
                messagebox.showerror(
                    self.t("msg.ext_filter_title"),
                    self.t("msg.ext_filter_count_fail", detail=detail),
                    parent=self.root,
                )
                return
            filter_match, filter_skip = parsed
            file_sources = [src for src in sources if not is_dir.get(src)]
            if filter_match == 0 and not file_sources:
                self._stop_extension_filter(extensions, filter_match, filter_skip)
                return
        preview = "\n".join(sources[:8])
        if len(sources) > 8:
            preview += f"\n... +{len(sources) - 8}"
        confirm_key = "msg.nas_paste_confirm_move" if mode == "move" else "msg.nas_paste_confirm_copy"
        confirm_body = self.t(confirm_key, n=len(sources), dest=dest, preview=preview)
        if extensions:
            confirm_body += self.t(
                "msg.ext_filter_nas_extra",
                exts=", ".join(extensions),
                match=filter_match,
                skip=filter_skip,
            )
        if not messagebox.askyesno(self.t("msg.nas_paste_title"), confirm_body):
            return
        self._nas_clip_busy = True
        self.set_status(self.t("status.nas_paste_running"))
        self.log(f"{'Verschieben' if mode == 'move' else 'Kopieren'} → {dest}")

        def worker() -> None:
            err = ""
            try:
                check = (
                    f"if [ ! -d {shlex.quote(dest)} ]; then echo UG_NOTDIR; exit 10; fi; "
                )
                for src in sources:
                    tgt = posixpath.join(dest, posixpath.basename(src))
                    check += (
                        f"if [ ! -e {shlex.quote(src)} ]; then echo UG_MISSING:{shlex.quote(src)}; exit 11; fi; "
                        f"if [ -e {shlex.quote(tgt)} ]; then echo UG_EXISTS:{shlex.quote(tgt)}; exit 12; fi; "
                    )
                pre = self.run_ssh_cmd_ex(check, True, update_status=False, command_timeout=60)
                out = (pre.output or "").strip()
                if (not pre.ok) or out.startswith("UG_"):
                    if "UG_NOTDIR" in out:
                        err = self.t("msg.nas_paste_not_dir", path=dest)
                    elif "UG_MISSING" in out:
                        err = self.t("msg.nas_paste_missing", detail=out)
                    elif "UG_EXISTS" in out:
                        err = self.t("msg.nas_paste_exists", detail=out.replace("UG_EXISTS:", "", 1))
                    else:
                        err = out or self.t("msg.nas_paste_fail")
                else:
                    for idx, src in enumerate(sources, start=1):
                        if mode == "move":
                            cmd = f"mv -- {shlex.quote(src)} {shlex.quote(dest)}/"
                        elif extensions and is_dir.get(src):
                            from ugreen_app.transfer_filter import rsync_filtered_dir_command

                            cmd = rsync_filtered_dir_command(src, dest, extensions)
                        else:
                            cmd = f"rsync -aH -- {shlex.quote(src)} {shlex.quote(dest)}/"
                        res = self.run_ssh_cmd_ex(cmd, True, update_status=True, long_running=True)
                        if not res.ok:
                            detail = (res.output or "").strip()[-1200:]
                            err = detail or self.t("msg.nas_paste_fail")
                            break
                        self.root.after(
                            0,
                            lambda i=idx: self.set_status(
                                self.t("status.nas_paste_progress", idx=i, total=len(sources))
                            ),
                        )
            except Exception as exc:
                err = str(exc)

            def done() -> None:
                self._nas_clip_busy = False
                if err:
                    self.set_status(self.t("msg.nas_paste_fail"))
                    self.log(f"NAS Kopieren/Verschieben fehlgeschlagen: {err}")
                    messagebox.showerror(self.t("msg.nas_paste_title"), err)
                    return
                ok_key = "msg.nas_paste_ok_move" if mode == "move" else "msg.nas_paste_ok_copy"
                self.log(self.t(ok_key, n=len(sources), dest=dest))
                self.set_status(self.t(ok_key, n=len(sources), dest=dest))
                self.scan_nas()
                messagebox.showinfo(self.t("msg.nas_paste_title"), self.t(ok_key, n=len(sources), dest=dest))

            self.root.after(0, done)

        threading.Thread(target=worker, daemon=True).start()

    def explorer_delete_item(self):
        if not self._danger_gate():
            return
        sel = self.tree.selection()
        if sel:
            paths = [self.get_full_path(x) for x in sel]
            preview = "\n".join(paths[:8])
            if len(paths) > 8:
                preview += f"\n... +{len(paths)-8} weitere"
            blocked = [p for p in paths if not nas_utils.remote_user_tree_allowed(p)]
            if blocked:
                messagebox.showerror(self.t("msg.delete"), "Dieser Pfad wird nicht gelöscht:\n" + "\n".join(blocked[:8]))
                return
            if messagebox.askyesno(self.t("msg.delete"), self.t("msg.delete_confirm_multi", n=len(paths), preview=preview)):
                failed = []
                for idx, (item_id, p) in enumerate(zip(sel, paths), start=1):
                    res = self.run_ssh_cmd_ex(f"rm -rf {shlex.quote(p)}", True)
                    if not getattr(res, "ok", False):
                        failed.append(p)
                        continue
                    self.set_status(self.t("msg.delete_progress", idx=idx, total=len(paths), path=p))
                    try:
                        self.tree.delete(item_id)
                    except Exception:
                        pass
                if failed:
                    messagebox.showerror(self.t("msg.delete"), "Nicht gelöscht:\n" + "\n".join(failed[:8]))
                else:
                    self.set_status(self.t("msg.delete_done_nas", n=len(paths)))

    def _local_next_iid(self):
        self._local_iid_seq += 1
        return f"loc{self._local_iid_seq}"

    def _local_is_pc_root(self):
        return self.explorer_local_cwd == ""

    def _local_windows_drive_roots(self):
        """GetDriveTypeW: kein Mount/Netzwerk-Timeout wie bei os.path.exists auf jedem Buchstaben."""
        roots = []
        if sys.platform != "win32":
            return roots
        try:
            gdt = ctypes.windll.kernel32.GetDriveTypeW
            gdt.argtypes = (ctypes.c_wchar_p,)
            gdt.restype = ctypes.c_uint
            for letter in string.ascii_uppercase:
                path = f"{letter}:\\"
                try:
                    t = gdt(path)
                except Exception:
                    continue
                if t >= 2:
                    roots.append(path)
            return roots
        except Exception:
            pass
        for letter in string.ascii_uppercase:
            root = f"{letter}:\\"
            try:
                if os.path.exists(root):
                    roots.append(root)
            except OSError:
                pass
        return roots

    def _local_is_windows_volume_root(self, path):
        if sys.platform != "win32":
            return False
        p = os.path.normcase(os.path.normpath(path))
        return bool(re.fullmatch(r"[a-z]:\\", p))

    def explorer_local_show_drives(self):
        self.explorer_local_cwd = ""
        if hasattr(self, "lbl_explorer_path_local"):
            self.lbl_explorer_path_local.config(text=self.t("explorer.loading_drives"))
        self.explorer_local_refresh()

    def _explorer_local_listdir_failed(self, token, cwd, err):
        if token != getattr(self, "_local_refresh_token", 0) or self.explorer_local_cwd != cwd:
            return
        messagebox.showerror(self.t("msg.pc_folder"), str(err))

    def _explorer_local_apply_scandir(self, token, cwd, entries):
        if token != getattr(self, "_local_refresh_token", 0) or self.explorer_local_cwd != cwd:
            return
        self._local_item_paths.clear()
        for x in self.tree_local.get_children():
            self.tree_local.delete(x)
        dirs = sorted([x for x in entries if x[1]], key=lambda s: s[0].lower())
        files = sorted([x for x in entries if not x[1]], key=lambda s: s[0].lower())
        for n, _isd, _sz, mtime_ts in dirs:
            p = os.path.join(cwd, n)
            iid = self._local_next_iid()
            self._local_item_paths[iid] = p
            cached = self._local_dir_size_cache.get(os.path.normpath(p))
            size_txt = self._fmt_bytes(cached) if cached is not None else "…"
            self.tree_local.insert(
                "",
                tk.END,
                iid=iid,
                text=f"  📁 {n}",
                values=(self._explorer_type("folder"), size_txt, self._explorer_fmt_mtime_ts(mtime_ts)),
            )
        for n, _isd, sz, mtime_ts in files:
            p = os.path.join(cwd, n)
            iid = self._local_next_iid()
            self._local_item_paths[iid] = p
            self.tree_local.insert(
                "",
                tk.END,
                iid=iid,
                text=f"  📄 {n}",
                values=(self._explorer_type("file"), self._fmt_bytes(sz), self._explorer_fmt_mtime_ts(mtime_ts)),
            )
        if hasattr(self, "lbl_explorer_path_local"):
            self.lbl_explorer_path_local.config(text=cwd)
        self._refresh_visible_local_size_cells()
        self.root.after(100, lambda t=token, c=cwd: self._local_deferred_size_preload(t, c))

    def _local_deferred_size_preload(self, token, cwd):
        if token != getattr(self, "_local_refresh_token", 0):
            return
        cur = os.path.normpath(self.explorer_local_cwd or "")
        if os.path.normpath(cwd or "") != cur:
            return
        self._start_local_size_preload(cwd)

    def explorer_local_refresh(self):
        if not hasattr(self, "tree_local"):
            return
        cwd = self.explorer_local_cwd
        if cwd == "":
            self._local_refresh_token = getattr(self, "_local_refresh_token", 0) + 1
            self._local_item_paths.clear()
            for x in self.tree_local.get_children():
                self.tree_local.delete(x)
            if sys.platform == "win32":
                for root in self._local_windows_drive_roots():
                    iid = self._local_next_iid()
                    self._local_item_paths[iid] = root
                    letter = root.rstrip("\\")
                    self.tree_local.insert("", tk.END, iid=iid, text=f"  💿 {letter}", values=(self._explorer_type("drive"), "—", "—"))
            else:
                iid = self._local_next_iid()
                self._local_item_paths[iid] = "/"
                self.tree_local.insert("", tk.END, iid=iid, text="  📁 /", values=(self._explorer_type("folder"), "—", "—"))
            if hasattr(self, "lbl_explorer_path_local"):
                self.lbl_explorer_path_local.config(text=self.t("explorer.pc_root_hint"))
            return

        self._local_refresh_token = getattr(self, "_local_refresh_token", 0) + 1
        token = self._local_refresh_token
        self._local_item_paths.clear()
        self._local_dir_size_cache = {}
        for x in self.tree_local.get_children():
            self.tree_local.delete(x)
        if hasattr(self, "lbl_explorer_path_local"):
            self.lbl_explorer_path_local.config(text=self.t("explorer.local_path_loading", cwd=cwd))

        def work():
            try:
                entries = []
                with os.scandir(cwd) as it:
                    for e in it:
                        try:
                            is_dir = e.is_dir(follow_symlinks=False)
                            size_b = 0
                            mtime_ts = None
                            try:
                                st = e.stat(follow_symlinks=False)
                                mtime_ts = float(st.st_mtime)
                                if not is_dir:
                                    size_b = int(st.st_size)
                            except OSError:
                                pass
                            entries.append((e.name, is_dir, size_b, mtime_ts))
                        except OSError:
                            continue
            except OSError as err:
                self.root.after(0, lambda error=err: self._explorer_local_listdir_failed(token, cwd, error))
                return
            self.root.after(0, lambda: self._explorer_local_apply_scandir(token, cwd, entries))

        threading.Thread(target=work, daemon=True).start()

    def explorer_local_go_up(self):
        if self._local_is_pc_root():
            return
        norm = os.path.normpath(self.explorer_local_cwd)
        parent = os.path.dirname(norm)
        if not parent or parent == norm:
            self.explorer_local_cwd = ""
            self.explorer_local_refresh()
            return
        self.explorer_local_cwd = parent
        self.explorer_local_refresh()

    def explorer_local_choose_folder(self):
        init = self.explorer_local_cwd if self.explorer_local_cwd else (os.path.expanduser("~") if sys.platform == "win32" else "/")
        d = filedialog.askdirectory(title=self.t("msg.local_folder_dialog"), initialdir=init)
        if d:
            self.explorer_local_cwd = os.path.normpath(d)
            self.explorer_local_refresh()

    def on_local_tree_double(self, event):
        row = self.tree_local.identify_row(event.y)
        if not row or row not in self._local_item_paths:
            return
        p = self._local_item_paths[row]
        if os.path.isdir(p):
            self.explorer_local_cwd = os.path.normpath(p)
            self.explorer_local_refresh()
        elif sys.platform == "win32":
            try:
                os.startfile(p)
            except OSError:
                pass

    def show_context_menu_local(self, event):
        row = self.tree_local.identify_row(event.y)
        if row:
            if row not in self.tree_local.selection():
                self.tree_local.selection_set(row)
            try:
                self.context_menu_local.entryconfig(3, state=(tk.NORMAL if self.danger_functions_unlocked else tk.DISABLED))
            except Exception:
                pass
            self.context_menu_local.post(event.x_root, event.y_root)

    def explorer_copy_path_local(self):
        sel = self.tree_local.selection()
        if sel and sel[0] in self._local_item_paths:
            self.root.clipboard_clear()
            self.root.clipboard_append(self._local_item_paths[sel[0]])

    def explorer_local_open_selected(self):
        sel = self.tree_local.selection()
        if not sel or sel[0] not in self._local_item_paths:
            return
        p = self._local_item_paths[sel[0]]
        if os.path.isdir(p):
            self.explorer_local_cwd = p
            self.explorer_local_refresh()
        elif sys.platform == "win32":
            try:
                os.startfile(p)
            except OSError as e:
                messagebox.showerror(self.t("msg.open"), str(e))

    def explorer_delete_local(self):
        if not self._danger_gate():
            return
        sel = self.tree_local.selection()
        if not sel:
            messagebox.showinfo(self.t("msg.pc_delete"), self.t("msg.pc_select_right"))
            return
        paths = [self._local_item_paths[i] for i in sel if i in self._local_item_paths]
        if not paths:
            return
        for p in paths:
            if self._local_is_windows_volume_root(p):
                messagebox.showinfo(self.t("msg.pc_delete"), self.t("msg.pc_no_drive_root"))
                return
        preview = "\n".join(paths[:8])
        if len(paths) > 8:
            preview += f"\n... +{len(paths)-8} weitere"
        if not messagebox.askyesno(self.t("msg.pc_delete"), self.t("msg.pc_delete_confirm", n=len(paths), preview=preview)):
            return
        for p in paths:
            try:
                if os.path.isdir(p):
                    shutil.rmtree(p)
                else:
                    os.remove(p)
            except OSError as e:
                messagebox.showerror(self.t("msg.pc_delete"), f"{p}\n{e}")
                self.explorer_local_refresh()
                return
        self.explorer_local_refresh()
        self.set_status(self.t("msg.pc_deleted_local", n=len(paths)))

    def _collect_local_upload_items_from_paths(self, paths, extensions: tuple[str, ...] = ()):
        """Collect upload items. Files picked one by one are always included.

        Returns:
            items, matching folder files, skipped folder files.
        """
        from ugreen_app.transfer_filter import name_matches

        items = []
        seen = set()
        match = 0
        skip = 0
        for raw in paths:
            p = os.path.normpath(raw)
            if not os.path.exists(p):
                continue
            if os.path.isfile(p):
                key = ("f", p)
                if key not in seen:
                    seen.add(key)
                    items.append((p, os.path.basename(p)))
            else:
                base_name = os.path.basename(p.rstrip(os.sep))
                if not base_name:
                    continue
                for root_dir, _, files in os.walk(p):
                    for fn in files:
                        if extensions and not name_matches(fn, extensions):
                            skip += 1
                            continue
                        if extensions:
                            match += 1
                        lp = os.path.join(root_dir, fn)
                        rel = os.path.relpath(lp, p).replace("\\", "/")
                        remote_rel = f"{base_name}/{rel}"
                        key = ("f", lp)
                        if key not in seen:
                            seen.add(key)
                            items.append((lp, remote_rel))
        return items, match, skip

    def _nas_expand_selection_to_download_pairs(self, extensions: tuple[str, ...] = ()):
        return self._nas_expand_tree_selection_to_download_pairs(self.tree, extensions)

    def _nas_expand_tree_selection_to_download_pairs(self, tree, extensions: tuple[str, ...] = ()):
        selection = self._nas_download_selection_snapshot(tree)
        return self._nas_expand_download_selection(selection, extensions)

    def _nas_download_selection_snapshot(self, tree):
        """Read tree selection on the UI thread before starting SSH work."""
        selection = []
        file_type = self._explorer_type("file")
        folder_types = (self._explorer_type("folder"), self._explorer_type("drive"))
        for item_id in tree.selection():
            vals = tree.item(item_id, "values")
            if file_type in vals:
                selection.append((self.get_full_path_for_tree(tree, item_id), "file"))
            elif any(kind in vals for kind in folder_types):
                selection.append((self.get_full_path_for_tree(tree, item_id), "folder"))
        return selection

    def _nas_expand_download_selection(self, selection, extensions=(), cancel_event=None):
        from ugreen_app.transfer_filter import name_matches

        pairs = []
        seen_remote = set()
        folder_match = 0
        folder_skip = 0
        for path, kind in selection:
            if cancel_event is not None and cancel_event.is_set():
                raise RuntimeError("Download abgebrochen")
            if kind == "file":
                if path not in seen_remote:
                    seen_remote.add(path)
                    pairs.append((path, os.path.basename(path)))
            elif kind == "folder":
                base = path.rstrip("/")
                base_name = posixpath.basename(base) or "download"
                result = self.run_ssh_cmd_ex(
                    f"find {shlex.quote(base)} -type f -print0",
                    False, update_status=False, long_running=True,
                )
                if not result.ok:
                    raise OSError(result.output or f"Ordner konnte nicht gelesen werden: {base}")
                for line in result.output.split("\0"):
                    if cancel_event is not None and cancel_event.is_set():
                        raise RuntimeError("Download abgebrochen")
                    if not line.startswith("/"):
                        continue
                    if extensions and not name_matches(posixpath.basename(line), extensions):
                        folder_skip += 1
                        continue
                    if extensions:
                        folder_match += 1
                    if line not in seen_remote:
                        seen_remote.add(line)
                        try:
                            rel = posixpath.relpath(line, base)
                            if rel.startswith(".."):
                                rel = posixpath.basename(line)
                        except ValueError:
                            rel = posixpath.basename(line)
                        rel = posixpath.normpath(f"{base_name}/{rel}")
                        pairs.append((line, rel.replace("/", os.sep)))
        return pairs, folder_match, folder_skip

    def _ensure_unique_dst_in_local(self, local_root, rel, reserved=None):
        parts = []
        for part in str(rel or "").replace("\\", "/").split("/"):
            part = re.sub(r'[:<>"|?*]', "_", part).strip()
            if part in ("", ".", ".."):
                part = "_"
            parts.append(part)
        rel = "/".join(parts)
        rel_os = rel.replace("/", os.sep)
        root = os.path.abspath(local_root)
        cand = os.path.normpath(os.path.join(root, rel_os))
        try:
            if os.path.commonpath([root, cand]) != root:
                cand = os.path.join(root, "_")
        except ValueError:
            cand = os.path.join(root, "_")
        parent = os.path.dirname(cand)
        if parent:
            os.makedirs(parent, exist_ok=True)
        taken = reserved if isinstance(reserved, set) else set()

        def occupied(path: str) -> bool:
            return os.path.exists(path) or path.casefold() in taken

        if not occupied(cand):
            taken.add(cand.casefold())
            return cand
        d, b = os.path.split(cand)
        stem, ext = os.path.splitext(b)
        n = 1
        while True:
            alt = os.path.join(d, f"{stem}_{n}{ext}")
            if not occupied(alt):
                taken.add(alt.casefold())
                return alt
            n += 1

    def explorer_copy_local_to_nas(self):
        if not self._danger_gate():
            return
        sel = self.tree_local.selection()
        if not sel:
            messagebox.showinfo(self.t("msg.copy_to_nas"), self.t("msg.copy_nas_select_pc"))
            return
        paths = [self._local_item_paths[i] for i in sel if i in self._local_item_paths]
        extensions: tuple[str, ...] = ()
        if any(os.path.isdir(p) for p in paths):
            asked = self._ask_transfer_extensions()
            if asked is None:
                return
            extensions = asked
        items, match, skip = self._collect_local_upload_items_from_paths(paths, extensions)
        if not items:
            if extensions:
                self._stop_extension_filter(extensions, match, skip)
            else:
                messagebox.showinfo(self.t("msg.copy_to_nas"), self.t("msg.copy_nas_no_files"))
            return
        if extensions and not self._confirm_extension_filter(extensions, match, skip):
            return
        remote_dir = self._explorer_remote_target_dir()
        if not remote_dir:
            messagebox.showinfo(self.t("msg.copy_to_nas"), self.t("msg.copy_nas_select_target"))
            return
        self._start_upload_queue(remote_dir, items, title_suffix="PC → NAS")

    def explorer_copy_nas_to_local(self):
        extensions: tuple[str, ...] = ()
        if self._tree_selection_has_folder(self.tree):
            asked = self._ask_transfer_extensions()
            if asked is None:
                return
            extensions = asked
        selection = self._nas_download_selection_snapshot(self.tree)
        if any(kind == "folder" for _, kind in selection):
            self._prepare_nas_download(selection, extensions)
            return
        self._finish_nas_download_selection(self._nas_expand_download_selection(selection, extensions), extensions)

    def _prepare_nas_download(self, selection, extensions):
        """Enumerate folders off the UI thread and show preparation immediately."""
        connection = self._ssh_capture_conn()
        cancelled = threading.Event()
        window = tk.Toplevel(self.root)
        window.title(self.t("msg.download_running_title"))
        window.transient(self.root)
        window.geometry("420x120")
        tk.Label(window, text=self.t("explorer.loading")).pack(pady=12)
        progress = ttk.Progressbar(window, mode="indeterminate")
        progress.pack(fill=tk.X, padx=20)
        progress.start(12)

        def cancel():
            cancelled.set()
            window.destroy()

        tk.Button(window, text=self.t("msg.upload_cancel"), command=cancel).pack(pady=8)
        window.protocol("WM_DELETE_WINDOW", cancel)
        window.grab_set()

        def worker():
            self._ssh_bind_thread(connection)
            result = None
            error = None
            try:
                result = self._nas_expand_download_selection(selection, extensions, cancelled)
            except (OSError, RuntimeError, ValueError) as exc:
                error = exc

            def finish():
                if cancelled.is_set():
                    return
                window.destroy()
                if error is not None:
                    messagebox.showerror(self.t("msg.download_failed_title"), str(error), parent=self.root)
                elif result is not None:
                    self._finish_nas_download_selection(result, extensions)

            self.root.after(0, finish)

        threading.Thread(target=worker, daemon=True).start()

    def _finish_nas_download_selection(self, result, extensions):
        pairs, match, skip = result
        if not pairs:
            if extensions:
                self._stop_extension_filter(extensions, match, skip)
            else:
                messagebox.showinfo(self.t("msg.copy_to_pc"), self.t("msg.copy_pc_select_nas"))
            return
        if extensions and not self._confirm_extension_filter(extensions, match, skip):
            return
        if self._local_is_pc_root():
            messagebox.showinfo(self.t("msg.copy_to_pc"), self.t("msg.copy_pc_open_first"))
            return
        local_root = self.explorer_local_cwd
        full_pairs = []
        reserved: set[str] = set()
        for remote, rel in pairs:
            dst = self._ensure_unique_dst_in_local(local_root, rel, reserved)
            full_pairs.append((remote, dst))
        self._start_download_queue(full_pairs)
