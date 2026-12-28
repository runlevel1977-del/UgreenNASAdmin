# -*- coding: utf-8 -*-
"""Auto-generiert von tools/split_ugreen_manager.py — Mixin für NASManager."""
from __future__ import annotations

import os
import posixpath
import shlex
import shutil
import stat
import sys
import uuid
import json
from ugreen_app.secret_settings import write_settings_json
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
import urllib.request
import urllib.parse
import io

import nas_ssh
import nas_utils
from ugreen_app._paramiko import _paramiko
from ugreen_app.dash_sparkline import DashSparkline
from ugreen_app.fan_curve import (
    CURVE_CRON_BEGIN,
    CURVE_CRON_END,
    REMOTE_CURVE_ENV,
    REMOTE_CURVE_SH,
    append_curve_cron_block,
    any_curve_enabled,
    build_apply_script_body,
    build_multi_env_body,
    normalize_points,
    parse_all_curve_settings,
    parse_curve_settings,
    remote_curve_cleanup_shell,
    strip_cron_block,
    interpolate_pwm,
)
from ugreen_app.ugos_api_client import UgosApiClient, UgosApiError
from ugreen_app.webcam_sources import (
    WebcamSource,
    build_ffmpeg_input,
    build_ffmpeg_probe_input,
    ffmpeg_input_via_concat,
    ffconcat_document,
    stream_has_userinfo,
    extract_live_url,
    is_usb_source,
    make_rtsp_source,
    parse_preflight_output,
    parse_ugos_cameras_response,
    parse_usb_scan_output,
    preflight_shell,
    source_from_combo_label,
    usb_scan_shell,
)
from ugreen_app.fan_devices import (
    MAX_FAN_DEVICES,
    device_label,
    device_pwm_secondary,
    match_rpm_pair,
    merge_scan_names,
    parse_fan_devices,
    state_file_for_id,
)
from ugreen_app.rounded_ui import RoundedCard
from ugreen_app.ugos_api_dashboard import (
    format_dashboard_ugos_extra,
    format_disk_line_short,
    format_pool_line_short,
    format_sysinfo_header,
    merge_dashboard_snapshots,
)
from PIL import Image, ImageTk

class MixinScriptsDockerMonitor:
    def _docker_state_snapshot(self, name: str, *, runner=None):
        qn = shlex.quote(name)
        marker = "__UG_DOCKER_STATE__:"
        cmd = (
            "docker inspect --format "
            "'{{.State.Running}}|{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}|{{.Config.Image}}|{{.Image}}' "
            f"{qn}; rc=$?; echo {marker}$rc"
        )
        run = runner or self.run_ssh_cmd
        out = run(cmd + " 2>&1", True, update_status=False) or ""
        rc = 1
        data = ""
        for ln in str(out).splitlines():
            s = ln.strip()
            if s.startswith(marker):
                try:
                    rc = int(s.replace(marker, "", 1).strip())
                except Exception:
                    rc = 1
            elif "|" in s and data == "":
                data = s
        if rc != 0 or not data:
            return None
        parts = data.split("|", 3)
        if len(parts) < 4:
            return None
        running_s, health_s, image_ref, image_id = [p.strip() for p in parts]
        return {
            "running": running_s.lower() == "true",
            "health": health_s.lower() if health_s else "none",
            "image_ref": image_ref,
            "image_id": image_id,
        }

    def _docker_wait_healthy(self, name: str, timeout_s: int = 45, *, runner=None):
        start = time.time()
        last = None
        while (time.time() - start) < max(3, timeout_s):
            snap = self._docker_state_snapshot(name, runner=runner)
            if snap is None:
                return False, "unknown"
            last = snap.get("health", "none")
            if last in ("healthy", "none"):
                return True, last
            if last == "unhealthy":
                return False, last
            time.sleep(3.0)
        return False, last or "unknown"

    def _docker_selected_names(self):
        sel = self.docker_tree.selection() if hasattr(self, "docker_tree") else ()
        names = []
        for iid in sel:
            n = (self.docker_tree.item(iid, "text") or "").strip()
            if n:
                names.append(n)
        return names

    def _docker_exclude_get(self):
        try:
            cfg = self._load_app_settings()
            section = dict(cfg.get("docker_update") or {})
            raw = section.get("exclude_containers") or []
            if not isinstance(raw, list):
                return set()
            return {str(x).strip() for x in raw if str(x).strip()}
        except Exception:
            return set()

    def _docker_exclude_save(self, names):
        try:
            cfg = self._load_app_settings()
            section = dict(cfg.get("docker_update") or {})
            section["exclude_containers"] = sorted({str(x).strip() for x in names if str(x).strip()})
            cfg["docker_update"] = section
            write_settings_json(self._app_settings_path(), cfg)
            return True
        except Exception:
            return False

    def _docker_all_container_names(self):
        out = self.run_ssh_cmd("docker ps -a --format '{{.Names}}'", True, update_status=False) or ""
        return [x.strip() for x in str(out).splitlines() if x.strip()]

    def open_docker_exclusion_dialog(self):
        win = tk.Toplevel(self.root)
        win.title(self.t("docker.exclude_title"))
        win.geometry("620x520")
        win.minsize(500, 420)
        win.configure(bg=self.color_surface_alt)
        win.transient(self.root)
        win.grab_set()

        top = tk.Frame(win, bg=self.color_surface_alt, padx=12, pady=10)
        top.pack(fill=tk.X)
        tk.Label(
            top,
            text=self.t("docker.exclude_hint"),
            bg=self.color_surface_alt,
            fg=self.color_text_muted,
            justify=tk.LEFT,
            anchor="w",
            wraplength=580,
        ).pack(fill=tk.X)

        action_row = tk.Frame(win, bg=self.color_surface_alt, padx=12)
        action_row.pack(fill=tk.X, pady=(0, 6))
        tk.Label(action_row, text=self.t("docker.exclude_action"), bg=self.color_surface_alt, fg=self.color_text, font=self.font_bold).pack(side=tk.LEFT)
        action_add = self.t("docker.exclude_action_add")
        action_remove = self.t("docker.exclude_action_remove")
        var_action = tk.StringVar(value=action_add)
        action_combo = ttk.Combobox(
            action_row,
            textvariable=var_action,
            values=[action_add, action_remove],
            state="readonly",
            width=10,
            font=self.font_base,
        )
        action_combo.pack(side=tk.LEFT, padx=(8, 0))
        action_combo.current(0)
        tk.Label(
            action_row,
            text=self.t("docker.exclude_action_help"),
            bg=self.color_surface_alt,
            fg=self.color_text_muted,
            font=("Segoe UI", 8),
        ).pack(side=tk.LEFT, padx=(8, 0))

        list_wrap = tk.Frame(win, bg=self.color_surface_alt, padx=12, pady=6)
        list_wrap.pack(fill=tk.BOTH, expand=True)
        lb = tk.Listbox(
            list_wrap,
            selectmode=tk.EXTENDED,
            bg=self.color_surface,
            fg=self.color_text,
            selectbackground=self.color_selected_bg,
            selectforeground=self.color_selected_fg,
            font=self.font_mono,
        )
        lb.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        ysb = ttk.Scrollbar(list_wrap, orient="vertical", command=lb.yview)
        ysb.pack(side=tk.RIGHT, fill=tk.Y)
        lb.configure(yscrollcommand=ysb.set)

        status = tk.Label(win, text="", bg=self.color_surface_alt, fg=self.color_text_muted, anchor="w", padx=12)
        status.pack(fill=tk.X)

        current_excluded = self._docker_exclude_get()
        all_names = self._docker_all_container_names()
        for name in all_names:
            prefix = "[X] " if name in current_excluded else "[ ] "
            lb.insert(tk.END, prefix + name)
        status.config(text=self.t("docker.exclude_status", n=len(current_excluded)))

        def _selected_names():
            picked = []
            for i in lb.curselection():
                raw = lb.get(i)
                picked.append(raw[4:].strip() if len(raw) > 4 else raw.strip())
            return [x for x in picked if x]

        def _apply_action():
            chosen = _selected_names()
            if not chosen:
                messagebox.showinfo(self.t("msg.docker_admin"), self.t("docker.exclude_pick"), parent=win)
                return
            action_label = (var_action.get() or action_add).strip()
            excluded_set = set(self._docker_exclude_get())
            if action_label == action_remove:
                excluded_set.difference_update(chosen)
            else:
                excluded_set.update(chosen)
            if not self._docker_exclude_save(excluded_set):
                messagebox.showerror(self.t("msg.docker_admin"), self.t("docker.exclude_save_failed"), parent=win)
                return
            for idx in range(lb.size()):
                raw = lb.get(idx)
                name = raw[4:].strip() if len(raw) > 4 else raw.strip()
                prefix = "[X] " if name in excluded_set else "[ ] "
                lb.delete(idx)
                lb.insert(idx, prefix + name)
            status.config(text=self.t("docker.exclude_status", n=len(excluded_set)))
            self.set_status(self.t("docker.exclude_saved_short", n=len(excluded_set)))

        btns = tk.Frame(win, bg=self.color_surface_alt, padx=12, pady=10)
        btns.pack(fill=tk.X)
        self.create_modern_btn(btns, self.t("docker.exclude_apply"), _apply_action, self.color_btn_blue, width=10).pack(side=tk.LEFT)
        self.create_modern_btn(btns, self.t("docker.wizard.btn_close"), win.destroy, self.color_btn_secondary, width=8).pack(side=tk.RIGHT)

    def _get_ssh_port(self):
        try:
            raw = self.entry_port.get().strip() if hasattr(self, "entry_port") else "22"
            p = int(raw or "22")
            if 1 <= p <= 65535:
                return p
        except Exception:
            pass
        return 22

    def _ssh_auth_payload(self):
        use_key = False
        key_path = ""
        key_pass = ""
        try:
            use_key = bool(self.var_ssh_use_key.get())
            key_path = self.entry_ssh_key_path.get().strip()
            key_pass = self.entry_ssh_key_pass.get()
        except Exception:
            pass
        if not key_pass:
            try:
                host = self.entry_ip.get().strip() if hasattr(self, "entry_ip") else ""
                user = self.entry_user.get().strip() if hasattr(self, "entry_user") else ""
                if host and user:
                    from ugreen_app import keyring_helper

                    kr = keyring_helper.get_ssh_key_passphrase(host, user)
                    if kr:
                        key_pass = kr
            except Exception:
                pass
        return {
            "ssh_port": self._get_ssh_port(),
            "ssh_use_key": use_key,
            "ssh_key_path": key_path,
            "ssh_key_passphrase": key_pass,
        }

    def _ssh_connect_kwargs(
        self,
        *,
        timeout=20,
        banner_timeout=60,
        auth_timeout=60,
        look_for_keys=False,
        allow_agent=False,
        compress=False,
    ):
        _host, user, password, auth = self._ssh_conn_now()
        kwargs = {
            "username": user,
            "password": password,
            "port": auth["ssh_port"],
            "timeout": timeout,
            "look_for_keys": look_for_keys,
            "allow_agent": allow_agent,
            "compress": compress,
        }
        if banner_timeout is not None:
            kwargs["banner_timeout"] = banner_timeout
        if auth_timeout is not None:
            kwargs["auth_timeout"] = auth_timeout
        if auth["ssh_use_key"] and auth["ssh_key_path"]:
            kwargs["key_filename"] = auth["ssh_key_path"]
            if auth["ssh_key_passphrase"]:
                kwargs["passphrase"] = auth["ssh_key_passphrase"]
        return kwargs

    def _ssh_transport_keepalive(self, ssh, *, interval_sec: int = 45) -> None:
        """SSH/TCP aktiv halten — weniger neue Sitzungen (manche NAS melden jede Anmeldung per Telegram)."""
        try:
            t = ssh.get_transport()
            if t is None:
                return
            t.set_keepalive(max(5, min(120, int(interval_sec))))
        except Exception:
            pass

    def _prepare_ssh_client(self, ssh, host: str | None = None, port: int | None = None) -> None:
        """TOFU host-key policy for ad-hoc SSHClient instances."""
        import nas_ssh

        conn_host, _user, _password, auth = self._ssh_conn_now()
        h = (host if host is not None else conn_host).strip()
        p = int(port if port is not None else auth["ssh_port"])
        nas_ssh.prepare_ssh_client(ssh, h, p)

    def _ssh_connect_with_host_keys(self, ssh, host: str | None = None, **connect_kwargs):
        """connect() with TOFU policy; remaps BadHostKeyException to HostKeyChangedError."""
        import nas_ssh
        from ugreen_app.ssh_host_keys import HostKeyChangedError

        h = (host if host is not None else self.entry_ip.get()).strip()
        port = int(connect_kwargs.get("port") or self._get_ssh_port())
        self._prepare_ssh_client(ssh, h, port)
        try:
            ssh.connect(h, **connect_kwargs)
        except Exception as exc:
            pk = _paramiko()
            if isinstance(exc, pk.BadHostKeyException):
                raise HostKeyChangedError.from_bad_host_key(h, port, exc) from exc
            raise

    def schedule_update_human_text(self):
        """Cron-Klartext: Tastatur-Events entprellen (weniger UI-Last beim Tippen)."""
        jid = getattr(self, "_human_text_job", None)
        if jid is not None:
            try:
                self.root.after_cancel(jid)
            except Exception:
                pass
        self._human_text_job = self.root.after(90, self._apply_scheduled_human_text)

    def _apply_scheduled_human_text(self):
        self._human_text_job = None
        self.update_human_text()

    def update_human_text(self):
        m = self.get_cron_val("Minute", self.cron_fields["Minute"].get())
        h = self.get_cron_val("Stunde", self.cron_fields["Stunde"].get())
        d = self.get_cron_val("Tag", self.cron_fields["Tag"].get())
        mo = self.get_cron_val("Monat", self.cron_fields["Monat"].get())
        wd = self.get_cron_val("Wochentag", self.cron_fields["Wochentag"].get())

        txt = self.t("cron.human.prefix")
        if h == "*" and m == "*":
            txt += self.t("cron.human.every_minute")
        elif h == "*":
            txt += self.t("cron.human.hour_at_min", m=m)
        else:
            txt += self.t("cron.human.at_time", h=h.zfill(2), m=m.zfill(2))

        if wd != "*":
            wd_names = {"0": self.t("weekday.0"), "1": self.t("weekday.1"), "2": self.t("weekday.2"), "3": self.t("weekday.3"), "4": self.t("weekday.4"), "5": self.t("weekday.5"), "6": self.t("weekday.6"), "7": self.t("weekday.7")}
            wd_disp = wd_names.get(wd, self.t("weekday.fallback", wd=wd))
            txt += self.t("cron.human.weekday", wd=wd_disp)
        elif d == "*":
            txt += self.t("cron.human.every_day")
        else:
            txt += self.t("cron.human.day_of_month", d=d)

        if self.var_first_week.get():
            txt += self.t("cron.human.first_week")
            
        if hasattr(self, "txt_human_time"):
            self.txt_human_time.config(state="normal")
            self.txt_human_time.delete("1.0", tk.END)
            self.txt_human_time.insert("1.0", txt)
            self.txt_human_time.config(state="disabled")

    def docker_action(self, action, confirm=False):
        if not self._danger_gate():
            return
        names = self._docker_selected_names()
        if not names:
            return
        n = len(names)
        preview = "\n".join(names[:8])
        if n > 8:
            preview += f"\n... +{n-8}"
        if confirm or action == "rm -f":
            if n == 1:
                ok = messagebox.askyesno(self.t("msg.docker_admin"), self.t("msg.docker_rm", name=names[0]))
            else:
                ok = messagebox.askyesno(self.t("msg.docker_admin"), self.t("msg.docker_rm_multi", n=n, preview=preview))
            if not ok:
                return
        elif action == "stop":
            if n == 1:
                ok = messagebox.askyesno(self.t("msg.docker_admin"), self.t("msg.docker_stop_confirm", name=names[0]))
            else:
                ok = messagebox.askyesno(self.t("msg.docker_admin"), self.t("msg.docker_stop_confirm_multi", n=n, preview=preview))
            if not ok:
                return
        elif action == "restart":
            if n == 1:
                ok = messagebox.askyesno(self.t("msg.docker_admin"), self.t("msg.docker_restart_confirm", name=names[0]))
            else:
                ok = messagebox.askyesno(self.t("msg.docker_admin"), self.t("msg.docker_restart_confirm_multi", n=n, preview=preview))
            if not ok:
                return
        cmd = f"docker {action} " + " ".join(shlex.quote(x) for x in names)
        result = self.run_ssh_cmd_ex(cmd, True)
        if not getattr(result, "ok", False):
            messagebox.showerror(self.t("msg.docker_admin"), (result.output or "").strip()[:1500] or self.t("ssh.error"))
            return
        self.root.after(1000, self.refresh_docker_list)

    def docker_update_selected(self):
        if not self._danger_gate():
            return
        selected_names = self._docker_selected_names()
        if not selected_names:
            messagebox.showinfo(self.t("msg.docker_admin"), self.t("docker.update_pick"))
            return
        excluded = self._docker_exclude_get()
        names = [n for n in selected_names if n not in excluded]
        skipped = [n for n in selected_names if n in excluded]
        if not names:
            messagebox.showinfo(self.t("msg.docker_admin"), self.t("docker.update_all_excluded"))
            return
        preview = "\n".join(names[:8])
        if len(names) > 8:
            preview += f"\n... +{len(names)-8}"
        if not messagebox.askyesno(
            self.t("msg.docker_admin"),
            self.t("docker.update_confirm_multi", n=len(names), preview=preview),
        ):
            return

        self.docker_log_view.delete("1.0", tk.END)
        self.docker_log_view.insert("1.0", self.t("docker.update_log_start", n=len(names)))
        if skipped:
            self.docker_log_view.insert(
                tk.END,
                self.t("docker.update_skipped_excluded", n=len(skipped), names=", ".join(skipped[:8])) + "\n",
            )
        continue_on_error = bool(getattr(self, "var_docker_update_continue_on_error", tk.BooleanVar(value=False)).get())
        upd_host = self.entry_ip.get().strip()
        upd_user = self.entry_user.get()
        upd_pw = self._get_effective_ssh_password()
        upd_auth = self._ssh_auth_payload()
        upd_mgr = nas_ssh.SSHManager()

        def _upd_run(cmd, use_sudo=False, *, update_status=True, long_running=False, command_timeout=None):
            limit = command_timeout if command_timeout is not None else 3600
            return upd_mgr.run(
                upd_host,
                upd_user,
                upd_pw,
                cmd,
                ssh_port=upd_auth["ssh_port"],
                ssh_use_key=upd_auth["ssh_use_key"],
                ssh_key_path=upd_auth["ssh_key_path"],
                ssh_key_passphrase=upd_auth["ssh_key_passphrase"],
                use_sudo=use_sudo,
                command_timeout=limit,
                set_status=None,
                status_connected="",
                status_failed="",
                error_message_fmt="{e}",
                timeout_message="timed out",
            )

        def worker():
            total = len(names)
            total_start = time.time()
            failed_names: list[str] = []
            for idx, name in enumerate(names, start=1):
                step_start = time.time()
                qname = shlex.quote(name)
                pre = self._docker_state_snapshot(name, runner=_upd_run)
                if pre is None:
                    def apply_pre_fail(i=idx, n=total, nm=name):
                        self.docker_log_view.insert(
                            tk.END,
                            self.t("docker.update_precheck_failed", i=i, n=n, name=nm) + "\n",
                        )
                        self.docker_log_view.see(tk.END)
                    self.root.after(0, apply_pre_fail)
                    if continue_on_error:
                        continue
                    self.root.after(0, lambda: messagebox.showerror(self.t("msg.docker_admin"), self.t("docker.update_done_with_error")))
                    return
                # Strikt seriell: genau ein Container pro watchtower-Lauf.
                cmd_base = (
                    "docker run --rm "
                    "-v /var/run/docker.sock:/var/run/docker.sock "
                    "containrrr/watchtower "
                    "--run-once --cleanup --include-stopped "
                    f"{qname}"
                )
                marker = "__UG_DOCKER_UPDATE_RC__:"
                wrapped = f"( {cmd_base} ) 2>&1; rc=$?; echo {marker}$rc"
                out = _upd_run(
                    wrapped, True, update_status=False, long_running=True, command_timeout=3600
                ) or ""
                txt = str(out)
                rc = 1
                body_lines = []
                for ln in txt.splitlines():
                    s = ln.strip()
                    if s.startswith(marker):
                        try:
                            rc = int(s.replace(marker, "", 1).strip())
                        except Exception:
                            rc = 1
                    else:
                        body_lines.append(ln)
                txt_body = "\n".join(body_lines).strip()
                failed = rc != 0

                post = self._docker_state_snapshot(name, runner=_upd_run)
                verify_ok = True
                verify_note = []
                if post is None:
                    verify_ok = False
                    verify_note.append(self.t("docker.update_verify_no_post_state"))
                else:
                    # Running-Status: war vorher running, muss danach running bleiben.
                    if pre.get("running") and not post.get("running"):
                        verify_ok = False
                        verify_note.append(self.t("docker.update_verify_not_running"))
                    # Healthcheck: falls vorhanden, auf healthy warten.
                    pre_h = pre.get("health", "none")
                    if pre_h != "none":
                        ok_h, h = self._docker_wait_healthy(name, timeout_s=45, runner=_upd_run)
                        if not ok_h:
                            verify_ok = False
                            verify_note.append(self.t("docker.update_verify_bad_health", health=h))
                        else:
                            verify_note.append(self.t("docker.update_verify_health_ok", health=h))
                    # Image-ID-Änderung als Info (nicht hartes Kriterium).
                    if pre.get("image_id") != post.get("image_id"):
                        verify_note.append(self.t("docker.update_verify_image_changed"))
                    else:
                        verify_note.append(self.t("docker.update_verify_image_same"))

                failed = failed or (not verify_ok)
                elapsed = int(time.time() - step_start)

                pre_snap = dict(pre) if isinstance(pre, dict) else {}

                def apply_step(i=idx, n=total, nm=name, log=txt_body, code=rc, notes=list(verify_note), sec=elapsed, pre=pre_snap):
                    pre_line = self.t(
                        "docker.update_pre_state_line",
                        running=("yes" if pre.get("running") else "no"),
                        health=pre.get("health", "none"),
                        image=pre.get("image_ref", "?"),
                    )
                    notes_block = "\n".join(f"- {x}" for x in notes) if notes else "-"
                    self.docker_log_view.insert(
                        tk.END,
                        f"\n--- [{i}/{n}] {nm} (rc={code}, {sec}s) ---\n{pre_line}\n{log}\n{notes_block}\n",
                    )
                    self.docker_log_view.see(tk.END)
                    self.root.after(600, self.refresh_docker_list)

                self.root.after(0, apply_step)

                if failed:
                    failed_names.append(name)
                    if continue_on_error:
                        def apply_warn(i=idx, n=total, nm=name):
                            self.docker_log_view.insert(
                                tk.END,
                                self.t("docker.update_continue_after_error", i=i, n=n, name=nm) + "\n",
                            )
                            self.docker_log_view.see(tk.END)

                        self.root.after(0, apply_warn)
                        continue
                    else:
                        def apply_fail(i=idx, n=total, nm=name):
                            self.docker_log_view.insert(
                                tk.END,
                                self.t("docker.update_abort_on_error", i=i, n=n, name=nm) + "\n",
                            )
                            self.docker_log_view.insert(
                                tk.END,
                                self.t("docker.update_recovery_hint", name=nm, image=(pre.get("image_ref", "?") if pre else "?")) + "\n",
                            )
                            self.docker_log_view.see(tk.END)
                            messagebox.showerror(self.t("msg.docker_admin"), self.t("docker.update_done_with_error"))

                        self.root.after(0, apply_fail)
                        return

            def apply_done():
                total_sec = int(time.time() - total_start)
                self.docker_log_view.insert(tk.END, self.t("docker.update_total_done", sec=total_sec) + "\n")
                self.docker_log_view.see(tk.END)
                self.root.after(1200, self.refresh_docker_list)
                if failed_names:
                    messagebox.showerror(
                        self.t("msg.docker_admin"),
                        self.t("docker.update_done_with_error") + "\n" + ", ".join(failed_names[:8]),
                    )
                else:
                    messagebox.showinfo(self.t("msg.docker_admin"), self.t("docker.update_done"))

            self.root.after(0, apply_done)

        threading.Thread(target=worker, daemon=True).start()

    def docker_stop_all(self):
        if not self._danger_gate():
            return
        if not messagebox.askyesno(self.t("msg.docker_admin"), self.t("msg.docker_stop_all")):
            return

        self.docker_log_view.delete("1.0", tk.END)
        self.docker_log_view.insert("1.0", self.t("docker.log_stopping_all") + "\n")

        listed = self.run_ssh_cmd_ex("docker ps -q", True)
        if not getattr(listed, "ok", False) or nas_utils.looks_like_ssh_error_output(listed.output or ""):
            messagebox.showerror(self.t("msg.docker_admin"), (listed.output or "").strip()[:1500] or self.t("ssh.error"))
            return
        ids = [x.strip() for x in (listed.output or "").splitlines() if re.fullmatch(r"[0-9a-fA-F]{12,64}", x.strip())]
        if not ids:
            self.docker_log_view.insert(tk.END, self.t("msg.docker_no_running") + "\n")
            messagebox.showinfo(self.t("msg.docker_admin"), self.t("msg.docker_no_running"))
            return

        stopped = self.run_ssh_cmd_ex(f"docker stop {' '.join(ids)}", True)
        out = stopped.output or ""
        if not getattr(stopped, "ok", False):
            messagebox.showerror(self.t("msg.docker_admin"), out.strip()[:1500] or self.t("ssh.error"))
        if out:
            self.docker_log_view.insert(tk.END, out)

        self.root.after(1000, self.refresh_docker_list)

    def show_docker_stats(self):
        self.docker_log_view.delete("1.0", tk.END)
        self.docker_log_view.insert("1.0", self.t("docker.log_loading_stats") + "\n")

        def worker():
            res = self.run_ssh_cmd(
                "docker stats --no-stream --format 'table {{.Name}}\t{{.CPUPerc}}\t{{.MemUsage}}\t{{.NetIO}}'",
                True,
                update_status=False,
            )

            def apply():
                self.docker_log_view.insert(tk.END, res)

            self.root.after(0, apply)

        threading.Thread(target=worker, daemon=True).start()

    def show_docker_inspect(self):
        sel = self.docker_tree.selection()
        if sel:
            name = (self.docker_tree.item(sel[0], "text") or "").strip()
            if not name:
                return
            self.docker_log_view.delete("1.0", tk.END)
            self.docker_log_view.insert("1.0", self.t("docker.log_inspect", name=name) + "\n")

            def worker():
                res = self.run_ssh_cmd(f"docker inspect {shlex.quote(name)}", True, update_status=False)

                def apply():
                    self.docker_log_view.insert(tk.END, res)

                self.root.after(0, apply)

            threading.Thread(target=worker, daemon=True).start()

    def docker_fix_perms(self):
        if not self._danger_gate():
            return
        res = self.run_ssh_cmd("docker inspect --format '{{json .Mounts}}' $(docker ps -a -q)", True)
        paths = set()
        try:
            for line in res.splitlines():
                if not line.strip():
                    continue
                mounts = json.loads(line)
                if not isinstance(mounts, list):
                    raise ValueError("Invalid Docker mount list")
                for mount in mounts:
                    if not isinstance(mount, dict):
                        raise ValueError("Invalid Docker mount")
                    raw = str(mount.get("Source") or "")
                    p = posixpath.normpath(raw)
                    if re.fullmatch(r"/volume[0-9]+/.+", p) and not any(ord(c) < 32 for c in p):
                        paths.add(p)
        except (ValueError, TypeError):
            messagebox.showerror(self.t("msg.docker_admin"), "Docker-Mounts konnten nicht sicher gelesen werden / Invalid mount data.")
            return
        if not paths:
            return
        if not messagebox.askyesno(self.t("msg.docker_admin"), "Nur diese Mount-Verzeichnisse auf 755 setzen / Set only these mount directories to 755?\n" + "\n".join(sorted(paths))):
            return
        for p in sorted(paths):
            self.run_ssh_cmd(f"chmod 755 -- {shlex.quote(p)}", True)
        messagebox.showinfo(self.t("msg.docker_admin"), self.t("msg.docker_chmod_ok"))

    def docker_compose_path_raw(self):
        p = ""
        if hasattr(self, "entry_docker_compose"):
            p = self.entry_docker_compose.get().strip()
        return p or "/volume1/docker/docker-compose.yml"

    def _docker_compose_remote_cmd(self, compose_file: str, subcmd: str) -> str:
        """SSH-Befehl: nutzt docker compose (Plugin) oder fallback docker-compose (Legacy). subcmd fest aus App-Code."""
        qf = shlex.quote(compose_file)
        body = (
            f"if docker compose version >/dev/null 2>&1; then "
            f"docker compose -f {qf} {subcmd}; "
            f"elif command -v docker-compose >/dev/null 2>&1; then "
            f"docker-compose -f {qf} {subcmd}; "
            f"else "
            f'echo "compose: docker compose (plugin) and docker-compose not found" >&2; '
            f"exit 127; "
            f"fi"
        )
        return f"bash -lc {shlex.quote(body)}"

    def _docker_compose_exec(self, subcmd: str, *, use_worker: bool = True):
        """subcmd z. B. 'config' oder 'ps -a' oder 'up -d' (ohne docker compose -f)."""
        path = self.docker_compose_path_raw()
        if not path:
            messagebox.showinfo(self.t("msg.docker_admin"), self.t("docker.compose_need_path"))
            return
        full = self._docker_compose_remote_cmd(path, subcmd)

        def apply_out(out: str):
            try:
                self.docker_log_view.delete("1.0", tk.END)
                self.docker_log_view.insert("1.0", out)
            except (tk.TclError, AttributeError):
                pass

        if use_worker:
            def worker():
                out = self.run_ssh_cmd(f"{full} 2>&1", True, update_status=False)

                def apply():
                    apply_out(out)

                self.root.after(0, apply)

            threading.Thread(target=worker, daemon=True).start()
        else:
            out = self.run_ssh_cmd(f"{full} 2>&1", True)
            apply_out(out)

    def docker_compose_config(self):
        self._docker_compose_exec("config")

    def docker_compose_ps(self):
        self._docker_compose_exec("ps -a")

    def docker_compose_up_d(self):
        if not self._danger_gate():
            return
        path = self.docker_compose_path_raw()
        if not messagebox.askyesno(self.t("msg.docker_admin"), self.t("docker.compose_up_confirm", path=path)):
            return
        self._docker_compose_exec("up -d", use_worker=False)
        self.root.after(800, self.refresh_docker_list)

    def _docker_tail_append(self, text: str):
        try:
            self.docker_log_view.insert(tk.END, text)
            self.docker_log_view.see(tk.END)
        except tk.TclError:
            pass

    def docker_log_tail_stop(self):
        ev = getattr(self, "_docker_tail_stop_event", None)
        if ev is not None:
            ev.set()
        th = getattr(self, "_docker_tail_thread", None)
        if th is not None and th.is_alive():
            th.join(timeout=3.0)
        self._docker_tail_thread = None
        self._docker_tail_stop_event = None

    def _docker_log_tail_worker(self, container_name: str, host: str, connect_kwargs: dict) -> None:
        pk = _paramiko()
        ssh = pk.SSHClient()
        self._prepare_ssh_client(ssh, host, connect_kwargs.get("port"))
        stop_ev = getattr(self, "_docker_tail_stop_event", None)
        try:
            ssh.connect(host, **connect_kwargs)
            self._ssh_transport_keepalive(ssh)
            cmd = f"docker logs -f --tail 200 {shlex.quote(container_name)}"
            stdin, stdout, _stderr = ssh.exec_command(cmd)
            try:
                stdin.close()
            except Exception:
                pass
            ch = stdout.channel
            while stop_ev is not None and not stop_ev.is_set():
                if ch.recv_ready():
                    chunk = ch.recv(8192)
                    if not chunk:
                        time.sleep(0.05)
                        if ch.exit_status_ready():
                            break
                        continue
                    text = chunk.decode("utf-8", errors="replace")
                    self.root.after(0, lambda t=text: self._docker_tail_append(t))
                elif ch.recv_stderr_ready():
                    chunk = ch.recv_stderr(8192)
                    if not chunk:
                        time.sleep(0.05)
                        continue
                    text = chunk.decode("utf-8", errors="replace")
                    self.root.after(0, lambda t=text: self._docker_tail_append(t))
                else:
                    if ch.exit_status_ready():
                        code = ch.recv_exit_status()
                        self.root.after(0, lambda c=code: self._docker_tail_append(f"\n[exit {c}]\n"))
                        break
                    time.sleep(0.08)
        except Exception as e:
            err = str(e)
            self.root.after(0, lambda m=err: self._docker_tail_append(f"\n{self.t('docker.log_tail_error', err=m)}\n"))
        finally:
            try:
                ssh.close()
            except Exception:
                pass

    def docker_log_tail_start(self):
        sel = self.docker_tree.selection()
        if not sel:
            messagebox.showinfo(self.t("msg.docker_admin"), self.t("docker.log_tail_pick"))
            return
        name = (self.docker_tree.item(sel[0], "text") or "").strip()
        if not name:
            return
        self.docker_log_tail_stop()
        try:
            host = self.entry_ip.get().strip()
            connect_kwargs = self._ssh_connect_kwargs(timeout=25, banner_timeout=45, auth_timeout=45)
        except Exception:
            messagebox.showinfo(self.t("msg.docker_admin"), self.t("dash.ssh_needed"))
            return
        if not host:
            messagebox.showinfo(self.t("msg.docker_admin"), self.t("dash.ssh_needed"))
            return
        self._docker_tail_stop_event = threading.Event()
        try:
            self.docker_log_view.delete("1.0", tk.END)
            self.docker_log_view.insert("1.0", self.t("docker.log_live_banner", name=name))
        except tk.TclError:
            pass
        t = threading.Thread(
            target=self._docker_log_tail_worker,
            args=(name, host, connect_kwargs),
            daemon=True,
        )
        self._docker_tail_thread = t
        t.start()

    def refresh_docker_list(self, *, ssh_output=None, update_status=True):
        if ssh_output is None:
            res = self.run_ssh_cmd(
                "docker ps -a --format '{{.Names}}|{{.Status}}|{{.Image}}'",
                True,
                update_status=update_status,
            )
        else:
            res = ssh_output
        self.docker_tree.delete(*self.docker_tree.get_children())
        for line in res.splitlines():
            if "|" in line:
                n, s, i = line.split("|")
                self.docker_tree.insert("", tk.END, text=f"  {n}", values=(s, i))

    def show_docker_logs(self):
        self.docker_log_tail_stop()
        sel = self.docker_tree.selection()
        if sel:
            name = self.docker_tree.item(sel[0], "text").strip()

            def worker():
                res = self.run_ssh_cmd(f"docker logs --tail 100 {shlex.quote(name)}", True, update_status=False)

                def apply():
                    self.docker_log_view.delete("1.0", tk.END)
                    self.docker_log_view.insert("1.0", self.t("docker.logs_banner", name=name) + res)
                    self.docker_log_view.see(tk.END)

                self.root.after(0, apply)

            threading.Thread(target=worker, daemon=True).start()

    def _get_ssh_cmd_timeout(self) -> int:
        """Standard-Timeout für kurze SSH-Befehle (Sekunden)."""
        try:
            cfg = self._load_app_settings()
            raw = int((cfg.get("ssh") or {}).get("cmd_timeout_sec", 120))
            return max(5, min(3600, raw))
        except Exception:
            return 120

    def _get_ssh_long_timeout(self) -> int:
        """Timeout für rsync/du/Backup — 0 = unbegrenzt."""
        try:
            cfg = self._load_app_settings()
            raw = int((cfg.get("ssh") or {}).get("long_timeout_sec", 0))
            if raw <= 0:
                return 0
            return max(60, min(86400, raw))
        except Exception:
            return 0

    def _ssh_capture_conn(self) -> tuple:
        """Read connection widgets. Call this on the UI thread."""
        return (
            self.entry_ip.get(),
            self.entry_user.get(),
            self._get_effective_ssh_password(),
            self._ssh_auth_payload(),
        )

    def _ssh_bind_thread(self, snap: tuple) -> None:
        """Use a UI-thread snapshot for SSH calls on this worker thread."""
        tls = getattr(self, "_ssh_tls", None)
        if tls is None:
            self._ssh_tls = threading.local()
            tls = self._ssh_tls
        tls.snap = snap

    def _ssh_conn_now(self) -> tuple:
        tls = getattr(self, "_ssh_tls", None)
        snap = getattr(tls, "snap", None) if tls is not None else None
        if isinstance(snap, tuple) and len(snap) == 4:
            return snap
        return self._ssh_capture_conn()

    def run_ssh_cmd(self, cmd, use_sudo=False, *, update_status=True, long_running=False, command_timeout=None):
        host, user, password, auth = self._ssh_conn_now()
        if command_timeout is None:
            command_timeout = self._get_ssh_long_timeout() if long_running else self._get_ssh_cmd_timeout()
        return self._ssh_mgr.run(
            host,
            user,
            password,
            cmd,
            ssh_port=auth["ssh_port"],
            ssh_use_key=auth["ssh_use_key"],
            ssh_key_path=auth["ssh_key_path"],
            ssh_key_passphrase=auth["ssh_key_passphrase"],
            use_sudo=use_sudo,
            command_timeout=command_timeout,
            set_status=self.set_status if update_status else None,
            status_connected=self.t("status.ssh_connected"),
            status_failed=self.t("status.ssh_failed"),
            error_message_fmt=self.t("ssh.error"),
            timeout_message=self.t("ssh.timeout"),
        )

    def run_ssh_cmd_ex(self, cmd, use_sudo=False, *, update_status=True, long_running=False, command_timeout=None, keep_tail=False) -> nas_ssh.SSHRunResult:
        host, user, password, auth = self._ssh_conn_now()
        if command_timeout is None:
            command_timeout = self._get_ssh_long_timeout() if long_running else self._get_ssh_cmd_timeout()
        return self._ssh_mgr.run_ex(
            host,
            user,
            password,
            cmd,
            ssh_port=auth["ssh_port"],
            ssh_use_key=auth["ssh_use_key"],
            ssh_key_path=auth["ssh_key_path"],
            ssh_key_passphrase=auth["ssh_key_passphrase"],
            use_sudo=use_sudo,
            command_timeout=command_timeout,
            set_status=self.set_status if update_status else None,
            status_connected=self.t("status.ssh_connected"),
            status_failed=self.t("status.ssh_failed"),
            error_message_fmt=self.t("ssh.error"),
            timeout_message=self.t("ssh.timeout"),
            keep_tail=keep_tail,
        )

    def add_grid_field(self, parent, label, default, col, is_pwd=False, row=0, width=16, *, justify="center", padx=5):
        bg = self.color_surface_alt
        f = tk.Frame(parent, bg=bg)
        f.grid(row=row, column=col, padx=padx, sticky="w")
        tk.Label(f, text=label, bg=bg, fg=self.color_header_subtle, font=('Segoe UI', 8, 'bold')).pack(anchor=tk.W)
        e = tk.Entry(f, show="*" if is_pwd else "", font=self.font_mono, justify=justify, width=width,
                     bg=self.color_input_bg, fg=self.color_input_fg, insertbackground=self.color_input_fg, relief="flat", highlightbackground=self.color_border, highlightthickness=1)
        e.insert(0, default)
        e.pack(pady=(2, 0), ipady=3)
        return e

    @staticmethod
    def _dash_fmt_rate(bps: float) -> str:
        bps = max(0.0, float(bps))
        for u, div in (("TB/s", 1099511627776), ("GB/s", 1073741824), ("MB/s", 1048576), ("KB/s", 1024)):
            if bps >= div:
                return f"{bps / div:.2f} {u}"
        return f"{bps:.0f} B/s"

    @staticmethod
    def _dash_fmt_size_1kblocks(blocks_1024_byte: int) -> str:
        """df -P-Spalten: Anzahl der 1024-Byte-Blöcke → lesbare IEC-Angabe."""
        nbytes = max(0, int(blocks_1024_byte)) * 1024
        if nbytes <= 0:
            return "0 B"
        for unit, dv in ("TiB", 2**40), ("GiB", 2**30), ("MiB", 2**20), ("KiB", 1024):
            if nbytes >= dv:
                q = nbytes / dv
                if dv >= 2**30:
                    s = f"{q:.2f}"
                elif dv >= 2**20:
                    s = f"{q:.1f}"
                else:
                    s = f"{int(q)}"
                s = s.rstrip("0").rstrip(".")
                return f"{s} {unit}"
        return "0 B"

    @staticmethod
    def _dash_is_nas_dashboard_mount(mp: str) -> bool:
        """Root, Pool-Volumes (/volumeN) plus USB-/Extern-Mounts (UGOS ``/mnt/@usb/…``, typische Hinweis-Pfade)."""
        if mp == "/":
            return True
        if bool(re.match(r"^/volume\d+$", mp, flags=re.I)):
            return True
        return nas_utils.is_dashboard_usb_df_mount(mp)

    @staticmethod
    def _dash_mount_sort_key(mp: str) -> tuple[int, ...]:
        if mp == "/":
            return (-1,)
        m = re.match(r"^/volume(\d+)$", mp, flags=re.I)
        if m:
            return (0, int(m.group(1)))
        return (9,)+tuple(ord(c) for c in mp.casefold())

    @staticmethod
    def _dash_collect_volume_metrics(df_text: str) -> list[dict[str, int | float | str]]:
        """Pro erkanntem Mount: Belegungsgrad + used/total aus df -P (1024-Byte-Blöcke)."""
        found: dict[str, dict[str, int | float | str]] = {}
        for raw in df_text.splitlines():
            line = raw.strip()
            if not line or line.startswith("Filesystem"):
                continue
            parts = line.split()
            if len(parts) < 6:
                continue
            mp = posixpath.normpath((parts[-1] or "/").rstrip("/") or "/")
            pct_s = str(parts[-2] or "").strip()
            if not MixinScriptsDockerMonitor._dash_is_nas_dashboard_mount(mp):
                continue
            try:
                total_1k = int(parts[-5])
                used_1k = int(parts[-4])
            except (ValueError, IndexError):
                continue
            if total_1k < 0 or used_1k < 0:
                continue
            if pct_s.endswith("%"):
                try:
                    p = float(pct_s[:-1].strip())
                except ValueError:
                    p = 100.0 * used_1k / max(1, total_1k)
            elif pct_s in ("-", "—"):
                p = 100.0 * used_1k / max(1, total_1k)
            else:
                try:
                    p = float(pct_s)
                except ValueError:
                    p = 100.0 * used_1k / max(1, total_1k)
            found[mp] = {
                "path": mp,
                "pct": p,
                "used_1k": used_1k,
                "total_1k": total_1k,
            }
        return sorted(found.values(), key=lambda r: MixinScriptsDockerMonitor._dash_mount_sort_key(str(r["path"])))

    def _dash_disk_volume_caption(self, row: dict) -> str:
        try:
            su = self._dash_fmt_size_1kblocks(int(row["used_1k"]))
            st = self._dash_fmt_size_1kblocks(int(row["total_1k"]))
        except (KeyError, TypeError, ValueError):
            return "—"
        pc = row.get("pct")
        try:
            if pc is not None:
                pct_i = int(round(float(pc)))
                return self.t("dash.disk_size_line", used=su, total=st, pct=pct_i)
        except (TypeError, ValueError):
            pass
        return self.t("dash.disk_size_line_npct", used=su, total=st)

    @staticmethod
    def _dash_physical_iface_counters(net_text: str) -> dict[str, tuple[int, int]]:
        """Alle nicht-virtualen Interfaces mit Zählern (eth*, en*, bond*, auch bei 0 B Traffic)."""
        out: dict[str, tuple[int, int]] = {}
        badpfx = (
            "docker",
            "br-",
            "veth",
            "virbr",
            "lxc",
            "ovs-system",
            "sit",
            "tun",
            "tap",
            "wg",
            "zt",
            "tailscale",
        )
        for line in net_text.splitlines():
            if ":" not in line:
                continue
            iface, rest = line.split(":", 1)
            iface = iface.strip()
            if (
                not iface
                or iface == "lo"
                or "." in iface
                or any(iface.lower().startswith(p) for p in badpfx)
                or "@" in iface
            ):
                continue
            toks = rest.split()
            if len(toks) < 16:
                continue
            try:
                rx_b = int(toks[0])
                tx_b = int(toks[8])
            except ValueError:
                continue
            out[iface] = (rx_b, tx_b)
        return dict(sorted(out.items(), key=lambda kv: kv[0].lower()))

    @staticmethod
    def _dash_parse_ip_j_addr_forifaces(ipj_blob: str, physical_ifaces: dict[str, tuple[int, int]]) -> dict[str, dict[str, object]]:
        """JSON von `ip -j addr` auf physische NICs (Schlüssel wie in /proc/net/dev) abbilden."""
        out: dict[str, dict[str, object]] = {}
        for n in physical_ifaces.keys():
            out[str(n)] = {
                "operstate": "",
                "mac": "",
                "ipv4": "",
                "prefixlen": 24,
                "dynamic": False,
                "default_gw": "",
                "is_default_route_dev": False,
            }
        try:
            data = json.loads((ipj_blob or "").strip() or "[]")
        except json.JSONDecodeError:
            return out
        if not isinstance(data, list):
            return out
        for ent in data:
            if not isinstance(ent, dict):
                continue
            ifname = str(ent.get("ifname") or "")
            if not ifname or ifname not in out:
                continue
            row = out[ifname]
            row["operstate"] = str(ent.get("operstate") or "")
            row["mac"] = str(ent.get("address") or "")
            ipv4 = ""
            pfx = 24
            dyn = False
            best_global: tuple[str, int, bool] | None = None
            best_any: tuple[str, int, bool] | None = None
            for ai in ent.get("addr_info") or []:
                if not isinstance(ai, dict) or ai.get("family") != "inet":
                    continue
                loc = str(ai.get("local") or "")
                if not loc:
                    continue
                try:
                    pli = int(ai.get("prefixlen", 24))
                except (TypeError, ValueError):
                    pli = 24
                ddy = bool(ai.get("dynamic"))
                scope = str(ai.get("scope") or "")
                tup = (loc, pli, ddy)
                if scope == "global":
                    best_global = tup
                    break
                if best_any is None:
                    best_any = tup
            pick = best_global or best_any
            if pick:
                ipv4, pfx, dyn = pick[0], pick[1], pick[2]
            row["ipv4"] = ipv4
            row["prefixlen"] = pfx
            row["dynamic"] = dyn
        return out

    @staticmethod
    def _dash_parse_ip_j_route_default(rt_blob: str) -> tuple[str, str]:
        """Erste IPv4-Standardroute: (gateway, dev)."""
        try:
            data = json.loads((rt_blob or "").strip() or "[]")
        except json.JSONDecodeError:
            return "", ""
        if not isinstance(data, list):
            return "", ""
        for ent in data:
            if not isinstance(ent, dict):
                continue
            dst = str(ent.get("dst") or "")
            if dst not in ("default", "0.0.0.0"):
                continue
            fam = ent.get("family")
            if fam is not None and str(fam) not in ("inet", ""):
                continue
            g = ent.get("gateway") or ent.get("nexthop")
            d = ent.get("dev")
            if g and d:
                gs = str(g)
                if ":" in gs:
                    continue
                return gs, str(d)
        return "", ""

    @staticmethod
    def _dash_merge_default_route_into_iface_info(info_by_if: dict[str, dict[str, object]], rt_blob: str) -> None:
        gw, dev = MixinScriptsDockerMonitor._dash_parse_ip_j_route_default(rt_blob)
        if dev and dev in info_by_if:
            info_by_if[dev]["default_gw"] = gw
            info_by_if[dev]["is_default_route_dev"] = True

    def _dash_net_settings_dashboard_dict(self) -> dict[str, str]:
        cfg = self._load_app_settings()
        dash = dict(cfg.get("dashboard") or {})
        return {
            "net_detail_iface": str(dash.get("net_detail_iface") or "").strip(),
            "net_monitor_filter": str(dash.get("net_monitor_filter") or "").strip(),
        }

    def _dash_net_save_dashboard_partial(self, **updates: str) -> None:
        try:
            cfg = self._load_app_settings()
            sec = dict(cfg.get("dashboard") or {})
            for k, v in updates.items():
                sec[k] = v
            cfg["dashboard"] = sec
            write_settings_json(self._app_settings_path(), cfg)
        except Exception:
            pass

    def _dash_net_monitor_filter_ifaces(self) -> frozenset[str] | None:
        s = self._dash_net_settings_dashboard_dict().get("net_monitor_filter") or ""
        if not s.strip():
            return None
        parts = {x.strip() for x in s.replace(";", ",").split(",") if x.strip()}
        return frozenset(parts) if parts else None

    def _dash_net_format_live_config(self, ifn: str, row: dict[str, object] | None) -> str:
        if not row:
            return f"{ifn}\n—"
        ipv4 = str(row.get("ipv4") or "")
        pfx = row.get("prefixlen", "")
        st = str(row.get("operstate") or "")
        mac = str(row.get("mac") or "")
        dyn = bool(row.get("dynamic"))
        mode = "DHCP" if dyn else "statisch"
        if getattr(self, "ui_lang", "de") != "de":
            mode = "DHCP" if dyn else "static"
        gw = str(row.get("default_gw") or "")
        def_dev = bool(row.get("is_default_route_dev"))
        lines = [
            f"{ifn}  ({st})",
        ]
        if mac:
            lines.append(f"MAC  {mac}")
        if ipv4:
            lines.append(f"IPv4 {ipv4}/{pfx}  ({mode})")
        else:
            lines.append(f"IPv4 —  ({mode})")
        if def_dev and gw:
            lines.append(f"Standard-Gateway  {gw}" if getattr(self, "ui_lang", "de") == "de" else f"Default via  {gw}")
        elif gw and not def_dev:
            hint = "(anderes Interface routet Standard)" if getattr(self, "ui_lang", "de") == "de" else "(default route on another iface)"
            lines.append(hint)
        return "\n".join(lines)

    def _dash_net_refresh_config_display(self) -> None:
        tw = getattr(self, "dash_net_config_text", None)
        cb = getattr(self, "dash_net_iface_combo", None)
        info = getattr(self, "_dash_net_last_info", None)
        if tw is None or cb is None or not isinstance(info, dict):
            return
        ifn = (cb.get() or "").strip()
        if not ifn:
            keys = sorted(info.keys(), key=lambda z: z.lower())
            ifn = keys[0] if keys else ""
            if ifn and hasattr(cb, "set"):
                cb.set(ifn)
        row = info.get(ifn) if ifn else None
        txt = self._dash_net_format_live_config(ifn, row if isinstance(row, dict) else None)
        if getattr(tw, "_ug_dash_txt", None) == txt:
            return
        try:
            tw.configure(state=tk.NORMAL)
            tw.delete("1.0", tk.END)
            tw.insert("1.0", txt)
            tw.configure(state=tk.DISABLED)
            tw._ug_dash_txt = txt
        except tk.TclError:
            pass

    def _dash_net_on_iface_selected(self, _evt=None) -> None:
        cb = getattr(self, "dash_net_iface_combo", None)
        if cb is None:
            return
        v = (cb.get() or "").strip()
        if v:
            self._dash_net_save_dashboard_partial(net_detail_iface=v)
        self._dash_net_refresh_config_display()

    def _dash_net_fill_from_last_snap(self) -> None:
        cb = getattr(self, "dash_net_iface_combo", None)
        info = getattr(self, "_dash_net_last_info", None)
        if cb is None or not isinstance(info, dict):
            return
        ifn = (cb.get() or "").strip()
        row = info.get(ifn) if ifn else None
        if not isinstance(row, dict):
            return
        ip_e = getattr(self, "dash_net_entry_ip", None)
        pfx_e = getattr(self, "dash_net_entry_pfx", None)
        gw_e = getattr(self, "dash_net_entry_gw", None)
        mc = getattr(self, "dash_net_mode_combo", None)
        if ip_e is not None:
            ip_e.delete(0, tk.END)
            ip_e.insert(0, str(row.get("ipv4") or ""))
        if pfx_e is not None:
            pfx_e.delete(0, tk.END)
            pfx_e.insert(0, str(row.get("prefixlen") or "24"))
        if gw_e is not None:
            gw_e.delete(0, tk.END)
            gw_e.insert(0, str(row.get("default_gw") or ""))
        if mc is not None:
            dyn = bool(row.get("dynamic"))
            static_l = self.t("dash.net_mode_static")
            dhcp_l = self.t("dash.net_mode_dhcp")
            mc.set(dhcp_l if dyn else static_l)

    def _dash_net_save_filter_clicked(self) -> None:
        ent = getattr(self, "dash_net_filter_entry", None)
        if ent is None:
            return
        raw = ent.get().strip()
        self._dash_net_save_dashboard_partial(net_monitor_filter=raw)
        self.set_status(self.t("dash.net_filter_saved"))

    def _dash_net_apply_clicked(self) -> None:
        if not getattr(self, "_danger_gate", lambda: True)():
            return
        cb = getattr(self, "dash_net_iface_combo", None)
        mc = getattr(self, "dash_net_mode_combo", None)
        ip_e = getattr(self, "dash_net_entry_ip", None)
        pfx_e = getattr(self, "dash_net_entry_pfx", None)
        gw_e = getattr(self, "dash_net_entry_gw", None)
        if cb is None or mc is None:
            return
        iface = (cb.get() or "").strip()
        if not iface:
            messagebox.showwarning(self.t("tab.dashboard"), self.t("dash.net_err_form"))
            return
        mode = mc.get() or ""
        static_l = self.t("dash.net_mode_static")
        dhcp_l = self.t("dash.net_mode_dhcp")
        qi = shlex.quote(iface)

        net_snap = self._ssh_capture_conn()

        def worker_dhcp():
            self._ssh_bind_thread(net_snap)
            inner = (
                f"PATH=/sbin:/usr/sbin:/bin:/usr/bin; "
                f"if command -v dhclient >/dev/null 2>&1; then "
                f"dhclient -r {qi} 2>/dev/null; dhclient -nw {qi}; "
                f"elif command -v dhcpcd >/dev/null 2>&1; then "
                f"dhcpcd -k {qi} 2>/dev/null; dhcpcd {qi}; "
                f"else echo 'no dhclient/dhcpcd'; exit 1; fi"
            )
            out = self.run_ssh_cmd(inner, use_sudo=True, update_status=False) or ""
            msg = self.t("dash.net_apply_out", out=str(out)[:8000])
            self.root.after(0, lambda m=msg: messagebox.showinfo(self.t("tab.dashboard"), m))

        raw_ip = ip_e.get().strip() if ip_e else ""
        raw_pfx = pfx_e.get().strip() if pfx_e else "24"
        raw_gw = gw_e.get().strip() if gw_e else ""

        def worker_static():
            self._ssh_bind_thread(net_snap)
            try:
                pfx_i = max(1, min(32, int(raw_pfx)))
            except ValueError:
                self.root.after(
                    0,
                    lambda: messagebox.showwarning(self.t("tab.dashboard"), self.t("dash.net_err_form")),
                )
                return
            parts = raw_ip.split(".")
            if len(parts) != 4 or not all(p.isdigit() and 0 <= int(p) <= 255 for p in parts):
                self.root.after(
                    0,
                    lambda: messagebox.showwarning(self.t("tab.dashboard"), self.t("dash.net_err_form")),
                )
                return
            qip = shlex.quote(raw_ip)
            inner = (
                f"set -e; "
                f"ip link set {qi} up; "
                f"ip -4 addr flush dev {qi}; "
                f"ip -4 addr add {qip}/{pfx_i} dev {qi}; "
            )
            if raw_gw:
                qgw = shlex.quote(raw_gw)
                inner += (
                    f"ip -4 route replace default via {qgw} dev {qi} 2>/dev/null || "
                    f"ip -4 route add default via {qgw} dev {qi}; "
                )
            out = self.run_ssh_cmd(inner, use_sudo=True, update_status=False) or ""
            msg = self.t("dash.net_apply_out", out=str(out)[:8000])
            self.root.after(0, lambda m=msg: messagebox.showinfo(self.t("tab.dashboard"), m))

        if mode == dhcp_l:
            if not messagebox.askyesno(self.t("tab.dashboard"), self.t("dash.net_confirm_dhcp", iface=iface)):
                return
            threading.Thread(target=worker_dhcp, daemon=True).start()
            return
        if not messagebox.askyesno(self.t("tab.dashboard"), self.t("dash.net_confirm_static")):
            return

        threading.Thread(target=worker_static, daemon=True).start()

    def _dash_parse_fan_rpms(self, raw: str) -> list[tuple[str, int]]:
        """UGOS it86: z. B. ``sysfan1 speed:482``; hwmon: ``fan1_input 1200``."""
        out: list[tuple[str, int]] = []
        for ln in (raw or "").splitlines():
            s = (ln or "").strip()
            if not s or "__UG_" in s:
                continue
            m = re.search(r"(?i)^\s*(\S+)\s+speed:\s*(\d+)", s)
            if m:
                out.append((m.group(1), int(m.group(2))))
                continue
            m = re.search(r"(?i)^\s*(\S+)\s+rpm[:\s,]+\s*(\d+)", s)
            if m:
                out.append((m.group(1), int(m.group(2))))
                continue
            parts = s.split()
            if len(parts) >= 2 and parts[-1].isdigit():
                try:
                    rpm = int(parts[-1])
                except ValueError:
                    continue
                if not (0 <= rpm < 50000):
                    continue
                name = parts[0]
                nl = name.lower()
                if "fan" in nl or nl.startswith("fan"):
                    out.append((name, rpm))
        return out

    def _dash_fan_classify_slots(
        self, pairs: list[tuple[str, int]]
    ) -> tuple[tuple[str, int] | None, tuple[str, int] | None]:
        """Kacheln: links System, rechts CPU — wie UGOS /proc/it86/fan benennt (sysfan1 vs cpufan1; vgl. tools/ugos_dump …/ug-load-drive.sh it86x-sio vs it86x-cpufan)."""
        if not pairs:
            return None, None

        def _nl(n: str) -> str:
            return (n or "").lower()

        def _is_sys(n: str) -> bool:
            return "sysfan" in _nl(n)

        def _is_cpu(n: str) -> bool:
            x = _nl(n)
            if "cpufan" in x:
                return True
            if "sysfan" in x:
                return False
            return x.startswith("cpu_fan") or (x.startswith("cpu") and "fan" in x)

        sys_cand = [p for p in pairs if _is_sys(p[0])]
        cpu_cand = [p for p in pairs if _is_cpu(p[0])]
        sys_cand.sort(key=lambda p: p[0].lower())
        cpu_cand.sort(key=lambda p: p[0].lower())
        sys_pair = sys_cand[0] if sys_cand else None
        cpu_pair = cpu_cand[0] if cpu_cand else None

        if sys_pair is None and cpu_pair is None:
            if len(pairs) >= 2:
                return pairs[0], pairs[1]
            return pairs[0], None
        if sys_pair is None and cpu_pair is not None:
            others = [p for p in pairs if p != cpu_pair]
            if others:
                return others[0], cpu_pair
            return None, cpu_pair
        if cpu_pair is None and sys_pair is not None:
            others = [p for p in pairs if p != sys_pair]
            if others:
                return sys_pair, others[0]
            return sys_pair, None
        return sys_pair, cpu_pair

    def _dash_fan_text_from_raw(self, raw: str) -> str:
        pairs = self._dash_parse_fan_rpms(raw)
        sys_p, cpu_p = self._dash_fan_classify_slots(pairs)
        parts: list[str] = []
        if sys_p:
            parts.append(f"{sys_p[0]}: {sys_p[1]}")
        if cpu_p:
            parts.append(f"{cpu_p[0]}: {cpu_p[1]}")
        return " · ".join(parts)

    @staticmethod
    def _dash_fan_pair_line(pair: tuple[str, int] | None) -> str:
        if not pair:
            return ""
        return f"{pair[0]}: {pair[1]}"

    def _dash_parse_cpu_temp_c(self, raw: str) -> float | None:
        """Erste Zeile der Remote-Ausgabe: ganzahl °C (0 = kein Sensor)."""
        for ln in (raw or "").splitlines():
            s = (ln or "").strip()
            if not s:
                continue
            try:
                v = int(s.split()[0])
            except (ValueError, IndexError):
                continue
            if 1 <= v <= 125:
                return float(v)
        return None

    def _dash_fan_ui_caption(self) -> str:
        return "Lüfter (RPM)" if getattr(self, "ui_lang", "de") == "de" else "Fan (RPM)"

    def _dash_fan_ui_na(self) -> str:
        return "nicht lesbar" if getattr(self, "ui_lang", "de") == "de" else "unavailable"

    def _dash_fan_tile_labels(self) -> dict[str, str]:
        en = getattr(self, "ui_lang", "de") != "de"
        if en:
            return {
                "title": "Fan",
                "fan_slot1": "System fan",
                "fan_slot_cpu": "CPU fan",
                "silent": "Silent",
                "standard": "Standard",
                "max": "Max",
                "pwm": "Manual (%)",
                "apply": "Apply",
                "handover": "Return UGOS control",
                "ok": "OK:",
                "run": "…",
            }
        return {
            "title": "Lüfter",
            "fan_slot1": "System-Lüfter",
            "fan_slot_cpu": "CPU-Lüfter",
            "silent": "Leise",
            "standard": "Standard",
            "max": "Max",
            "pwm": "Manuell (%)",
            "apply": "Übernehmen",
            "handover": "UGOS-Steuerung zurückgeben",
            "ok": "OK:",
            "run": "…",
        }

    def _dash_fan_load_devices(self) -> list[dict]:
        dash = dict(self._load_app_settings().get("dashboard") or {})
        return parse_fan_devices(dash)

    def _dash_fan_save_devices(self, devices: list[dict]) -> None:
        try:
            cfg = self._load_app_settings()
            sec = dict(cfg.get("dashboard") or {})
            sec["fan_devices"] = [
                {
                    "id": str(d.get("id") or ""),
                    "rpm_key": str(d.get("rpm_key") or "").strip().lower(),
                    "label": str(d.get("label") or d.get("rpm_key") or ""),
                    "pwm_secondary": bool(d.get("pwm_secondary")),
                }
                for d in devices[:MAX_FAN_DEVICES]
                if str(d.get("id") or "").strip()
            ]
            cfg["dashboard"] = sec
            write_settings_json(self._app_settings_path(), cfg)
        except Exception:
            pass

    def _dash_fan_device_by_id(self, fan_id: str) -> dict | None:
        fid = str(fan_id or "").strip()
        if not fid:
            return None
        for d in self._dash_fan_load_devices():
            if str(d.get("id") or "") == fid:
                return d
        return None

    def _dash_fan_use_secondary_for_device(self, fan_id: str) -> bool:
        dev = self._dash_fan_device_by_id(fan_id)
        return device_pwm_secondary(dev) if dev else False

    def _dash_fan_tile_status(self, fan_id: str):
        tiles = getattr(self, "_dash_fan_tiles", None) or {}
        ent = tiles.get(fan_id) or {}
        return ent.get("status")

    def _dash_fan_tile_pwm_combo(self, fan_id: str):
        tiles = getattr(self, "_dash_fan_tiles", None) or {}
        ent = tiles.get(fan_id) or {}
        return ent.get("pwm_combo")

    def _dash_fan_display_pair_for_device(
        self,
        dev: dict,
        pairs: list[tuple[str, int]],
    ) -> tuple[str, int] | None:
        pick = match_rpm_pair(dev, pairs)
        if pick:
            return pick
        rk = str(dev.get("rpm_key") or "").strip().lower()
        if rk:
            for nm, rpm in pairs:
                n = (nm or "").strip().lower()
                if rk == n or rk in n or n.startswith(rk):
                    return (nm, rpm)
        return None

    def _dash_fan_curve_state_paths(self) -> list[str]:
        paths: list[str] = []
        for dev in self._dash_fan_load_devices():
            fid = str(dev.get("id") or "").strip()
            if fid:
                paths.append(state_file_for_id(fid))
        return paths

    def _dash_fan_scan_remote_cmd(self) -> str:
        """Sammelt /proc/it86/fan, HWMON-Zeilen und Meta — ein Shell-Block."""
        return (
            "echo '__UGF_PROC__'\n"
            "if [ -e /proc/it86/fan ]; then cat /proc/it86/fan 2>/dev/null; else echo '__NO_IT86__'; fi\n"
            "echo '__UGF_HWM__'\n"
            "for f in /sys/class/hwmon/hwmon*/fan*_input; do "
            '[ -r "$f" ] || continue; echo "$f $(cat "$f" 2>/dev/null)"; done 2>/dev/null\n'
            "echo '__UGF_META__'\n"
            "if [ -e /proc/it86/fan ]; then ls -la /proc/it86/fan 2>/dev/null; else echo 'no /proc/it86/fan'; fi\n"
            "HWM=$(systemctl is-active hwmonitor 2>/dev/null || echo unknown); echo \"hwmonitor:$HWM\"\n"
        )

    def _dash_fan_parse_scan(self, raw: str) -> tuple[str, list[str], bool, bool]:
        """Rohbericht, Sensornamen (RPM-Zeilen), it86 vorhanden, vermutlich schreibbar."""
        text = (raw or "").replace("\r\n", "\n").strip()
        proc_s = ""
        hw_s = ""
        meta_s = ""
        is_de = getattr(self, "ui_lang", "de") == "de"
        if "__UGF_PROC__" in text and "__UGF_HWM__" in text and "__UGF_META__" in text:
            try:
                _, rest = text.split("__UGF_PROC__", 1)
                proc_s, rest = rest.split("__UGF_HWM__", 1)
                hw_s, meta_s = rest.split("__UGF_META__", 1)
                proc_s = proc_s.strip()
                hw_s = hw_s.strip()
                meta_s = meta_s.strip()
            except ValueError:
                proc_s = text.strip()
                hw_s = ""
                meta_s = ""
        else:
            proc_s = text.strip()
            hw_s = ""
            meta_s = ""

        pairs = self._dash_parse_fan_rpms(proc_s + "\n" + hw_s if hw_s else proc_s)
        names = sorted({(p[0] or "").strip() for p in pairs if (p[0] or "").strip()})

        proc_mark = "__NO_IT86__" in proc_s or proc_s.strip() == "__NO_IT86__"
        has_it86 = bool(proc_s) and not proc_mark
        mlow = meta_s.lower()
        writable_guess = bool(meta_s.strip()) and (
            "root" in mlow and ("/proc/it86/fan" in meta_s or "it86/fan" in mlow.replace(" ", ""))
        )

        report = "\n".join(
            [
                "=== /proc/it86/fan ===",
                proc_s or ("(nicht vorhanden)" if is_de else "(missing)"),
                "=== hwmon fan*_input ===",
                hw_s or "—",
                "=== Meta ===",
                meta_s or "—",
            ]
        ).strip()
        return report, names, has_it86, writable_guess

    def _dash_fan_open_setup_dialog(self) -> None:
        ei = getattr(self, "entry_ip", None)
        if ei is None or not str(ei.get() or "").strip():
            messagebox.showinfo(self.t("dash.fan_setup_title"), self.t("dash.fan_setup_need_conn"))
            return
        devices = self._dash_fan_load_devices()
        pwm_labels = (
            self.t("dash.fan_pwm_channel_1"),
            self.t("dash.fan_pwm_channel_2"),
        )

        win = tk.Toplevel(self.root)
        win.title(self.t("dash.fan_setup_title"))
        win.geometry("720x580")
        win.minsize(560, 440)
        win.configure(bg=getattr(self, "color_surface_alt", "#f8fafc"))
        win.transient(self.root)

        frm = tk.Frame(win, bg=win.cget("bg"))
        frm.pack(fill=tk.BOTH, expand=True, padx=14, pady=12)

        tk.Label(
            frm,
            text=self.t("dash.fan_setup_explain"),
            bg=frm.cget("bg"),
            fg=getattr(self, "color_text_muted", "#64748b"),
            font=("Segoe UI", 9),
            anchor="w",
            justify=tk.LEFT,
            wraplength=680,
        ).pack(fill=tk.X, pady=(0, 8))

        txt = tk.Text(frm, height=12, wrap=tk.WORD, font=("Consolas", 9), bd=1, relief="solid")
        txt.pack(fill=tk.BOTH, expand=True)
        txt.insert(tk.END, self.t("dash.fan_setup_scanning"))
        txt.configure(state=tk.DISABLED)

        map_hdr = tk.Label(
            frm,
            text=self.t("dash.fan_setup_map_hdr"),
            bg=frm.cget("bg"),
            font=("Segoe UI", 9, "bold"),
            anchor="w",
        )
        map_hdr.pack(fill=tk.X, pady=(10, 4))

        map_wrap = tk.Frame(frm, bg=frm.cget("bg"))
        map_wrap.pack(fill=tk.X, pady=(0, 4))
        map_canvas = tk.Canvas(map_wrap, bg=frm.cget("bg"), highlightthickness=0, height=120)
        map_scroll = ttk.Scrollbar(map_wrap, orient="vertical", command=map_canvas.yview)
        map_inner = tk.Frame(map_canvas, bg=frm.cget("bg"))
        map_inner.bind("<Configure>", lambda e: map_canvas.configure(scrollregion=map_canvas.bbox("all")))
        map_canvas.create_window((0, 0), window=map_inner, anchor="nw")
        map_canvas.configure(yscrollcommand=map_scroll.set)
        map_canvas.pack(fill=tk.BOTH, expand=True, side=tk.LEFT)
        map_scroll.pack(fill=tk.Y, side=tk.RIGHT)

        row_widgets: list[dict] = []

        def _pwm_sel_is_secondary(sel: str) -> bool:
            s = str(sel or "").strip()
            try:
                return pwm_labels.index(s) == 1
            except ValueError:
                return s.endswith("2)") or pwm_labels[1] in s

        def _build_map_rows(devs: list[dict], names: list[str]) -> None:
            for w in map_inner.winfo_children():
                w.destroy()
            row_widgets.clear()
            merged = merge_scan_names(names, devs) if names else list(devs)
            if not merged:
                tk.Label(
                    map_inner,
                    text=self.t("dash.fan_setup_no_fans"),
                    bg=frm.cget("bg"),
                    fg=getattr(self, "color_text_muted", "#64748b"),
                    font=("Segoe UI", 9),
                    anchor="w",
                ).grid(row=0, column=0, columnspan=3, sticky="w", pady=4)
                return
            for i, dev in enumerate(merged):
                lbl = device_label(dev)
                tk.Label(map_inner, text=f"{i + 1}. {lbl}", bg=frm.cget("bg"), font=("Segoe UI", 9)).grid(
                    row=i, column=0, sticky="w", padx=(0, 8), pady=3
                )
                cb_pwm = ttk.Combobox(map_inner, state="readonly", width=34, values=pwm_labels, font=self.font_base)
                cb_pwm.grid(row=i, column=1, sticky="w", pady=3)
                cb_pwm.set(pwm_labels[1] if device_pwm_secondary(dev) else pwm_labels[0])
                rpm_vals = [lbl] + [n for n in names if n.lower() != str(dev.get("rpm_key") or "").lower()]
                if lbl not in rpm_vals:
                    rpm_vals = [lbl] + names
                cb_rpm = ttk.Combobox(map_inner, state="readonly", width=22, values=rpm_vals, font=self.font_base)
                cb_rpm.grid(row=i, column=2, sticky="w", padx=(8, 0), pady=3)
                rk = str(dev.get("rpm_key") or "").strip().lower()
                pick = lbl
                for n in names:
                    if n.lower() == rk or (rk and rk in n.lower()):
                        pick = n
                        break
                cb_rpm.set(pick)
                row_widgets.append({"dev": dev, "cb_pwm": cb_pwm, "cb_rpm": cb_rpm})

        _build_map_rows(devices, [])

        def save_clicked() -> None:
            out_devs: list[dict] = []
            for row in row_widgets:
                dev = dict(row["dev"])
                dev["pwm_secondary"] = _pwm_sel_is_secondary(row["cb_pwm"].get())
                rpm_sel = str(row["cb_rpm"].get() or "").strip()
                dev["rpm_key"] = rpm_sel.lower()
                dev["label"] = rpm_sel or device_label(dev)
                out_devs.append(dev)
            if out_devs:
                self._dash_fan_save_devices(out_devs)
                self._dash_fan_rebuild_tiles()
            messagebox.showinfo(self.t("dash.fan_setup_title"), self.t("dash.fan_setup_saved"))
            try:
                win.destroy()
            except tk.TclError:
                pass

        btn_bar = tk.Frame(frm, bg=frm.cget("bg"))
        btn_bar.pack(fill=tk.X, pady=(12, 0))
        self.create_modern_btn(
            btn_bar,
            self.t("dash.fan_setup_save"),
            save_clicked,
            getattr(self, "color_user", "#2563eb"),
            "white",
            width=16,
        ).pack(side=tk.RIGHT)

        def worker() -> None:
            cmd = self._dash_fan_scan_remote_cmd()
            out = str(self.run_ssh_cmd(cmd, use_sudo=True, update_status=False) or "")
            report, names, _hi, _wr = self._dash_fan_parse_scan(out)

            def ui() -> None:
                txt.configure(state=tk.NORMAL)
                txt.delete("1.0", tk.END)
                txt.insert(tk.END, report)
                if names:
                    txt.insert(tk.END, "\n\n" + self.t("dash.fan_setup_found", n=len(names)))
                txt.configure(state=tk.DISABLED)
                _build_map_rows(self._dash_fan_load_devices(), names)

            try:
                self.root.after(0, ui)
            except Exception:
                pass

        threading.Thread(target=worker, daemon=True).start()

    @staticmethod
    def _dash_fan_ssh_err(res: str) -> bool:
        low = (res or "").lower()
        return nas_utils.looks_like_ssh_error_output(res or "") or "permission denied" in low

    def _dash_fan_run_sudo_inner(
        self,
        inner: str,
        *,
        detail: str,
        fan_id: str = "",
        after_ok=None,
    ) -> None:
        if not self._danger_gate():
            return
        lb = self._dash_fan_tile_labels()
        st = self._dash_fan_tile_status(fan_id) if fan_id else None

        def work():
            res = self.run_ssh_cmd(inner, use_sudo=True, update_status=False)
            res = (res or "").strip()
            hook = after_ok

            def done():
                if st is None:
                    if hook and not self._dash_fan_ssh_err(res):
                        try:
                            hook()
                        except Exception:
                            pass
                    return
                if self._dash_fan_ssh_err(res):
                    st.config(
                        text=(res.replace("\n", " ")[:200]) or res,
                        fg=getattr(self, "color_cron", "#b45309"),
                    )
                else:
                    st.config(
                        text=f"{lb['ok']} {detail}".strip(),
                        fg=getattr(self, "color_text_muted", "#64748b"),
                    )
                    if hook:
                        try:
                            hook()
                        except Exception:
                            pass

            self.root.after(0, done)

        threading.Thread(target=work, daemon=True).start()
        if st is not None:
            st.config(text=f"{lb['apply']} {lb['run']}", fg=getattr(self, "color_text_muted", "#64748b"))

    def _dash_fan_precheck(self, fan_id: str = "") -> bool:
        """Preflight vor Fan-Write: hwmonitor vorhanden/aktivierbar + /proc/it86/fan erreichbar."""
        st = self._dash_fan_tile_status(fan_id) if fan_id else None
        chk = (
            "HWM=$(systemctl is-active hwmonitor 2>/dev/null || service hwmonitor status 2>/dev/null || echo unknown); "
            "if [ ! -e /proc/it86/fan ]; then echo '__UG_NO_IT86__'; exit 2; fi; "
            "if [ ! -w /proc/it86/fan ]; then echo '__UG_NO_IT86_W__'; exit 3; fi; "
            "echo '__UG_FAN_OK__:'\"$HWM\""
        )
        out = str(self.run_ssh_cmd(chk, use_sudo=True, update_status=False) or "").strip()
        if "__UG_FAN_OK__" in out:
            return True
        msg = "Fan precheck failed"
        if "__UG_NO_IT86__" in out:
            msg = "/proc/it86/fan fehlt (Modell/Driver nicht aktiv)"
        elif "__UG_NO_IT86_W__" in out:
            msg = "/proc/it86/fan nicht schreibbar (root/driver)"
        elif out:
            msg = out.replace("\n", " ")[:220]
        if st is not None:
            try:
                st.config(text=msg, fg=getattr(self, "color_cron", "#b45309"))
            except tk.TclError:
                pass
        return False

    @staticmethod
    def _dash_fan_pct_to_pwm(pct: int) -> int:
        """PWM 0–255 aus %-Wert (UGOS: Stufe ~ proportional zu 255)."""
        p = max(0, min(100, int(pct)))
        return max(0, min(255, int(round(p * 255 / 100))))

    def _dash_fan_write_pair(self, val: int, *, fan2: bool = False) -> str:
        """UGOS it86 (ug_aging_test.sh): zuerst ``set``, dann ``cpu`` — gleiches PWM für beide Kanäle."""
        v = max(0, min(255, int(val)))
        if not fan2:
            return f"echo 'set {v}' > /proc/it86/fan && echo 'cpu {v}' > /proc/it86/fan"
        return (
            f"( echo 'set2 {v}' > /proc/it86/fan 2>/dev/null; "
            f"echo 'cpu2 {v}' > /proc/it86/fan 2>/dev/null; "
            f"echo 'fan2 {v}' > /proc/it86/fan 2>/dev/null; true )"
        )

    @staticmethod
    def _dash_fan_stop_hwmonitor_sh() -> str:
        """Wie ``usr/sbin/ug_aging_test.sh``: ``systemctl stop hwmonitor`` vor it86-Schreiben.
        Kein ``mask``: UGOS-App soll anschließend wieder normal auf Standard/Silent umstellen können."""
        return (
            "systemctl unmask hwmonitor 2>/dev/null || true; "
            "systemctl stop hwmonitor 2>/dev/null || service hwmonitor stop 2>/dev/null || true; "
            "sleep 1; "
        )

    def _dash_fan_wrap_fixed_pwm(self, core: str) -> str:
        """Festwerte / manuell: hwmonitor stoppen, dann it86 wie im UGOS-Dump."""
        return self._dash_fan_stop_hwmonitor_sh() + core

    DASH_FAN_BOOT_BEGIN = "# UG-NAS-Admin: fan boot BEGIN"
    DASH_FAN_BOOT_END = "# UG-NAS-Admin: fan boot END"
    DASH_FAN_REMOTE_BOOT_SH = "/volume1/scripts/ugreen_fan_boot_apply.sh"
    DASH_FAN_REMOTE_BOOT_ENV = "/volume1/scripts/ugreen_fan_boot.env"

    def _dash_fan_boot_script_body(self) -> str:
        envf = self.DASH_FAN_REMOTE_BOOT_ENV
        return (
            "#!/bin/sh\n"
            "# UG-NAS-Admin: Fest-PWM für FAN_COUNT Geräte\n"
            f"ENVF={shlex.quote(envf)}\n"
            "sleep 65\n"
            "[ ! -r \"$ENVF\" ] && exit 0\n"
            ". \"$ENVF\" || exit 0\n"
            "systemctl unmask hwmonitor 2>/dev/null || true\n"
            "systemctl stop hwmonitor 2>/dev/null || service hwmonitor stop 2>/dev/null || true\n"
            "sleep 2\n"
            "i=0\n"
            'while [ "$i" -lt "$FAN_COUNT" ]; do\n'
            '  eval PWM=\\$F${i}_PWM\n'
            '  eval USE2=\\$F${i}_USE2\n'
            '  [ -z "$PWM" ] && i=$((i+1)) && continue\n'
            '  if [ "$USE2" = "1" ]; then\n'
            '    echo "set2 $PWM" > /proc/it86/fan 2>/dev/null\n'
            '    echo "cpu2 $PWM" > /proc/it86/fan 2>/dev/null\n'
            '    echo "fan2 $PWM" > /proc/it86/fan 2>/dev/null\n'
            "  else\n"
            '    echo "set $PWM" > /proc/it86/fan 2>/dev/null\n'
            '    echo "cpu $PWM" > /proc/it86/fan 2>/dev/null\n'
            "  fi\n"
            "  i=$((i+1))\n"
            "done\n"
            "exit 0\n"
        )

    def _dash_fan_deploy_boot_profile(self) -> bool:
        """Schreibt env + Skript auf dem NAS und verankert @reboot in papa_jobs (wie Script-Cron-Flow)."""
        if not getattr(self, "write_root_file", None):
            return False
        devices = self._dash_fan_load_devices()
        if not devices:
            return False

        def _pct_from_combo(cb) -> int:
            if cb is None:
                return 50
            m = re.search(r"(\d+)", str(cb.get() or ""))
            return max(0, min(100, int(m.group(1)))) if m else 50

        lines = ["# UG-NAS-Admin boot PWM", f"FAN_COUNT={min(len(devices), MAX_FAN_DEVICES)}"]
        for i, dev in enumerate(devices[:MAX_FAN_DEVICES]):
            fid = str(dev.get("id") or f"fan{i}")
            cb = self._dash_fan_tile_pwm_combo(fid)
            pct = _pct_from_combo(cb)
            pwm = self._dash_fan_pct_to_pwm(pct)
            use2 = 1 if device_pwm_secondary(dev) else 0
            lines.append(f"F{i}_PWM={pwm}")
            lines.append(f"F{i}_USE2={use2}")
        env_body = "\n".join(lines) + "\n"
        self.run_ssh_cmd("mkdir -p /volume1/scripts", True, update_status=False)
        if not self.write_root_file(self.DASH_FAN_REMOTE_BOOT_ENV, env_body.rstrip()):
            return False
        if not self.write_root_file(self.DASH_FAN_REMOTE_BOOT_SH, self._dash_fan_boot_script_body().rstrip()):
            return False
        self.run_ssh_cmd(f"chmod 755 {shlex.quote(self.DASH_FAN_REMOTE_BOOT_SH)}", True, update_status=False)

        cron_path = getattr(self, "stable_cron_path", "/etc/cron.d/papa_jobs")
        raw = self._read_stable_cron_raw()
        if raw and len(raw.strip()) > 5:
            san = self._sanitize_stable_cron_text(raw) if hasattr(self, "_sanitize_stable_cron_text") else (raw or "")
            block_pat = re.compile(
                rf"{re.escape(self.DASH_FAN_BOOT_BEGIN)}\s*\n.*?{re.escape(self.DASH_FAN_BOOT_END)}\s*\n?",
                re.DOTALL,
            )
            san = block_pat.sub("", san).rstrip()
            boot_line = f"@reboot root sleep 65 && /bin/bash {self.DASH_FAN_REMOTE_BOOT_SH}"
            new_cron = san + "\n\n" + self.DASH_FAN_BOOT_BEGIN + "\n" + boot_line + "\n" + self.DASH_FAN_BOOT_END + "\n"
            if not self.write_root_file(cron_path, new_cron.strip() + "\n"):
                return False
            self.run_ssh_cmd(
                "/etc/init.d/cron restart 2>/dev/null || service cron restart 2>/dev/null || true",
                True,
                update_status=False,
            )
            return True
        return False

    def _dash_fan_curves_load_all(self) -> dict[str, dict]:
        dash = dict(self._load_app_settings().get("dashboard") or {})
        return parse_all_curve_settings(dash)

    def _dash_fan_curve_load_local(self, fan_id: str) -> dict:
        return parse_curve_settings(
            dict(self._load_app_settings().get("dashboard") or {}),
            fan_id=fan_id,
        )

    def _dash_fan_curve_save_local(self, data: dict) -> None:
        try:
            fan_id = str(data.get("fan_id") or "").strip()
            if not fan_id:
                return
            cfg = self._load_app_settings()
            sec = dict(cfg.get("dashboard") or {})
            curves = parse_all_curve_settings(sec)
            curves[fan_id] = {
                "enabled": True,
                "sensor": data.get("sensor", "cpu"),
                "disk_dev": data.get("disk_dev", ""),
                "points": [[t, p] for t, p in data.get("points", [])],
                "hyst_c": int(data.get("hyst_c", 2)),
            }
            sec["fan_curves"] = dict(curves)
            if "fan_curve" in sec:
                del sec["fan_curve"]
            cfg["dashboard"] = sec
            write_settings_json(self._app_settings_path(), cfg)
        except Exception:
            pass

    def _dash_fan_curve_disable_slot_local(self, fan_id: str) -> None:
        try:
            cfg = self._load_app_settings()
            sec = dict(cfg.get("dashboard") or {})
            curves = parse_all_curve_settings(sec)
            if fan_id in curves:
                curves[fan_id]["enabled"] = False
            sec["fan_curves"] = dict(curves)
            cfg["dashboard"] = sec
            write_settings_json(self._app_settings_path(), cfg)
        except Exception:
            pass

    def _dash_fan_strip_cron_block(self, cron_text: str, begin: str, end: str) -> str:
        san = cron_text or ""
        if hasattr(self, "_sanitize_stable_cron_text"):
            san = self._sanitize_stable_cron_text(san)
        return strip_cron_block(san, begin, end)

    def _dash_fan_write_cron_file(self, cron_body: str) -> bool:
        cron_path = getattr(self, "stable_cron_path", "/etc/cron.d/papa_jobs")
        if not self.write_root_file(cron_path, cron_body.strip() + "\n"):
            return False
        self.run_ssh_cmd(
            "/etc/init.d/cron restart 2>/dev/null || service cron restart 2>/dev/null || true",
            True,
            update_status=False,
        )
        return True

    def _dash_fan_remove_curve_from_nas(self, *, update_cron: bool = True) -> None:
        if update_cron:
            raw = self._read_stable_cron_raw()
            if raw:
                new_cron = self._dash_fan_strip_cron_block(raw, CURVE_CRON_BEGIN, CURVE_CRON_END)
                self._dash_fan_write_cron_file(new_cron)
        state_rm = " ".join(shlex.quote(p) for p in self._dash_fan_curve_state_paths())
        self.run_ssh_cmd(
            remote_curve_cleanup_shell() + (f"; rm -f {state_rm}" if state_rm else ""),
            True,
            update_status=False,
        )

    def _dash_fan_remove_boot_from_nas(self, *, update_cron: bool = True) -> None:
        if update_cron:
            raw = self._read_stable_cron_raw()
            if raw:
                new_cron = self._dash_fan_strip_cron_block(raw, self.DASH_FAN_BOOT_BEGIN, self.DASH_FAN_BOOT_END)
                self._dash_fan_write_cron_file(new_cron)
        self.run_ssh_cmd(
            f"rm -f {shlex.quote(self.DASH_FAN_REMOTE_BOOT_SH)} {shlex.quote(self.DASH_FAN_REMOTE_BOOT_ENV)} "
            "2>/dev/null || true",
            True,
            update_status=False,
        )

    def _dash_fan_list_disks_remote(self) -> list[str]:
        out = self.run_ssh_cmd(
            "lsblk -d -n -o NAME,TYPE 2>/dev/null | awk '$2==\"disk\"{print \"/dev/\"$1}'",
            True,
            update_status=False,
        ) or ""
        cand: list[str] = []
        for line in out.splitlines():
            d = (line or "").strip()
            if not d:
                continue
            lo = d.lower()
            if "sudo" in lo or "password" in lo or "fehler" in lo:
                continue
            if re.fullmatch(r"/dev/sd[a-z]+", d) or re.fullmatch(r"/dev/nvme\d+n\d+", d):
                cand.append(d)
        return cand

    def _dash_fan_deploy_all_curves(self) -> bool:
        """Deploy all enabled per-fan curves (one NAS script + cron)."""
        if not getattr(self, "write_root_file", None):
            return False
        devices = self._dash_fan_load_devices()
        curves = self._dash_fan_curves_load_all()
        self.run_ssh_cmd("mkdir -p /volume1/scripts", True, update_status=False)
        cron_path = getattr(self, "stable_cron_path", "/etc/cron.d/papa_jobs")
        raw = self._read_stable_cron_raw()
        if not raw or len(raw.strip()) < 5:
            return False

        if not any_curve_enabled(curves, devices):
            self._dash_fan_remove_curve_from_nas(update_cron=True)
            return True

        self._dash_fan_remove_boot_from_nas(update_cron=False)
        env_body = build_multi_env_body(devices, curves)
        if not self.write_root_file(REMOTE_CURVE_ENV, env_body.rstrip()):
            return False
        if not self.write_root_file(REMOTE_CURVE_SH, build_apply_script_body().rstrip()):
            return False
        self.run_ssh_cmd(f"chmod 755 {shlex.quote(REMOTE_CURVE_SH)}", True, update_status=False)
        new_cron = append_curve_cron_block(
            self._dash_fan_strip_cron_block(raw, self.DASH_FAN_BOOT_BEGIN, self.DASH_FAN_BOOT_END)
        )
        if not self._dash_fan_write_cron_file(new_cron):
            return False
        self.run_ssh_cmd(f"sh {shlex.quote(REMOTE_CURVE_SH)}", True, update_status=False)
        return True

    def _dash_fan_disable_curve_slot(self, fan_id: str) -> None:
        """Manual fixed PWM for one fan: disable only that fan's curve, redeploy others."""
        self._dash_fan_curve_disable_slot_local(fan_id)
        self._dash_fan_deploy_all_curves()

    def _dash_fan_curve_preview_shell(self, sensor: str, disk_dev: str) -> str:
        disk_q = shlex.quote(disk_dev or "/dev/sda")
        cpu_sh = (
            "max=0\n"
            'for z in /sys/class/thermal/thermal_zone*/temp; do\n'
            '  [ ! -r "$z" ] && continue\n'
            '  v=$(cat "$z" 2>/dev/null) || continue\n'
            '  case "$v" in ""|*[!0-9]*) continue ;; esac\n'
            '  [ "$v" -gt 1000 ] && v=$((v/1000))\n'
            '  [ "$v" -gt "$max" ] && [ "$v" -lt 200 ] && max=$v\n'
            "done\n"
            'for f in /sys/class/hwmon/hwmon*/temp*_input; do\n'
            '  [ ! -r "$f" ] && continue\n'
            '  case "$f" in *temp*_label*) continue ;; esac\n'
            '  v=$(cat "$f" 2>/dev/null) || continue\n'
            '  case "$v" in ""|*[!0-9]*) continue ;; esac\n'
            '  [ "$v" -gt 3000 ] && v=$((v/1000))\n'
            '  [ "$v" -gt "$max" ] && [ "$v" -lt 200 ] && max=$v\n'
            "done\n"
            'echo "$max"\n'
        )
        disk_sh = (
            f"dev={disk_q}\n"
            't=$(smartctl -A "$dev" 2>/dev/null | awk -F: \'\n'
            "  /Temperature|Airflow_Temperature|Temperature_Celsius/ {\n"
            '    gsub(/[^0-9.]/, "", $2); if ($2+0 > 0) { print int($2+0); exit }\n'
            "  }')\n"
            'if [ -z "$t" ]; then\n'
            '  t=$(smartctl -a "$dev" 2>/dev/null | awk \'/Temperature:/ {print $2; exit}\')\n'
            "fi\n"
            'echo "${t:-0}"\n'
        )
        sensor_part = disk_sh if sensor == "disk" else cpu_sh
        fan_sh = (
            "cat /proc/it86/fan 2>/dev/null || "
            "for f in /sys/class/hwmon/hwmon*/fan*_input; do "
            '[ -r "$f" ] && echo "$(basename "$f") $(cat "$f")"; done 2>/dev/null'
        )
        return (
            "echo __UG_TEMP__\n"
            f"{sensor_part}"
            "echo __UG_FAN__\n"
            f"{fan_sh}\n"
        )

    def _dash_fan_curve_parse_preview_raw(self, raw: str, fan_id: str) -> dict[str, object]:
        out: dict[str, object] = {"temp_c": None, "fan_rpm": None, "fan_name": ""}
        if not raw or self._dash_fan_ssh_err(raw):
            return out
        parts = raw.split("__UG_FAN__", 1)
        temp_blob = parts[0].split("__UG_TEMP__", 1)[-1] if "__UG_TEMP__" in parts[0] else ""
        fan_blob = parts[1] if len(parts) > 1 else ""
        temp_c = self._dash_parse_cpu_temp_c(temp_blob.strip())
        if temp_c is not None and temp_c < 1:
            temp_c = None
        out["temp_c"] = temp_c
        fan_pairs = self._dash_parse_fan_rpms(fan_blob)
        dev = self._dash_fan_device_by_id(fan_id)
        pick = self._dash_fan_display_pair_for_device(dev, fan_pairs) if dev else None
        if pick:
            out["fan_name"] = pick[0]
            out["fan_rpm"] = pick[1]
        elif fan_pairs:
            out["fan_name"] = fan_pairs[0][0]
            out["fan_rpm"] = fan_pairs[0][1]
        return out

    def _dash_fan_open_curve_dialog(self, fan_id: str) -> None:
        fan_id = str(fan_id or "").strip()
        dev = self._dash_fan_device_by_id(fan_id)
        if not dev:
            return
        if not (self.entry_ip.get() or "").strip():
            messagebox.showinfo(self.t("dash.fan_curve_title"), self.t("dash.fan_setup_need_conn"))
            return
        fan_name = device_label(dev)
        cur = self._dash_fan_curve_load_local(fan_id)
        win = tk.Toplevel(self.root)
        win.title(self.t("dash.fan_curve_title_slot", fan=fan_name))
        win.minsize(500, 480)
        win.transient(self.root)
        win.grab_set()
        preview_alive = {"on": True}
        frm = tk.Frame(win, padx=12, pady=10)
        frm.pack(fill=tk.X)

        def _resize_curve_win() -> None:
            try:
                if not win.winfo_exists():
                    return
            except tk.TclError:
                return
            win.update_idletasks()
            req_w = max(500, frm.winfo_reqwidth() + 28)
            req_h = min(frm.winfo_reqheight() + 28, int(win.winfo_screenheight() * 0.92))
            req_h = max(480, req_h)
            geo = win.geometry()
            pos = ""
            if "+" in geo:
                pos = geo[geo.index("+") :]
            win.geometry(f"{req_w}x{req_h}{pos}")
        tk.Label(
            frm,
            text=self.t("dash.fan_curve_explain"),
            wraplength=440,
            justify=tk.LEFT,
            font=("Segoe UI", 9),
        ).pack(anchor="w", pady=(0, 10))

        src_row = tk.Frame(frm)
        src_row.pack(fill=tk.X, pady=(0, 6))
        tk.Label(src_row, text=self.t("dash.fan_curve_sensor"), font=("Segoe UI", 9)).pack(side=tk.LEFT)
        sensor_var = tk.StringVar(value="disk" if cur.get("sensor") == "disk" else "cpu")
        tk.Radiobutton(
            src_row,
            text=self.t("dash.fan_curve_sensor_cpu"),
            variable=sensor_var,
            value="cpu",
            font=("Segoe UI", 9),
        ).pack(side=tk.LEFT, padx=(10, 4))
        tk.Radiobutton(
            src_row,
            text=self.t("dash.fan_curve_sensor_disk"),
            variable=sensor_var,
            value="disk",
            font=("Segoe UI", 9),
        ).pack(side=tk.LEFT)

        disk_row = tk.Frame(frm)
        disk_row.pack(fill=tk.X, pady=(0, 6))
        tk.Label(disk_row, text=self.t("dash.fan_curve_disk"), font=("Segoe UI", 9)).pack(side=tk.LEFT)
        cb_disk = ttk.Combobox(disk_row, state="readonly", width=28, font=self.font_base)
        cb_disk.pack(side=tk.LEFT, padx=(8, 6))
        if cur.get("disk_dev"):
            cb_disk.set(str(cur["disk_dev"]))

        def _on_disk_pick(_evt=None) -> None:
            if preview_alive["on"]:
                win.after(100, _poll_live)

        cb_disk.bind("<<ComboboxSelected>>", _on_disk_pick)

        def _load_disks() -> None:
            cb_disk.set(self.t("dash.fan_curve_loading_disks"))
            cb_disk.config(state="disabled")

            def work():
                disks = self._dash_fan_list_disks_remote()

                def ui():
                    cb_disk.config(state="readonly")
                    cb_disk["values"] = disks
                    want = (cur.get("disk_dev") or "").strip()
                    if want in disks:
                        cb_disk.set(want)
                    elif disks:
                        cb_disk.set(disks[0])
                    else:
                        cb_disk.set("")

                self.root.after(0, ui)

            threading.Thread(target=work, daemon=True).start()

        self.create_modern_btn(
            disk_row,
            self.t("dash.fan_curve_disk_refresh"),
            _load_disks,
            getattr(self, "color_btn_secondary", "#64748b"),
            "white",
            width=14,
        ).pack(side=tk.LEFT)
        _load_disks()

        preview_bg = getattr(self, "color_surface_alt", "#f1f5f9")
        if getattr(self, "current_theme", "light") == "dark":
            preview_bg = getattr(self, "color_surface", "#1e293b")
        preview_box = tk.Frame(frm, bg=preview_bg, highlightbackground="#94a3b8", highlightthickness=1)
        preview_box.pack(fill=tk.X, pady=(0, 10))
        preview_in = tk.Frame(preview_box, bg=preview_bg, padx=10, pady=8)
        preview_in.pack(fill=tk.X)
        tk.Label(
            preview_in,
            text=self.t("dash.fan_curve_live_title"),
            bg=preview_bg,
            font=("Segoe UI", 9, "bold"),
            anchor="w",
        ).pack(fill=tk.X)
        live_temp_lbl = tk.Label(
            preview_in,
            text=self.t("dash.fan_curve_live_busy"),
            bg=preview_bg,
            font=("Segoe UI", 10),
            anchor="w",
        )
        live_temp_lbl.pack(fill=tk.X, pady=(4, 0))
        live_rpm_lbl = tk.Label(
            preview_in,
            text="",
            bg=preview_bg,
            font=("Segoe UI", 10),
            anchor="w",
        )
        live_rpm_lbl.pack(fill=tk.X)
        live_target_lbl = tk.Label(
            preview_in,
            text="",
            bg=preview_bg,
            font=("Segoe UI", 9),
            fg=getattr(self, "color_text_muted", "#64748b"),
            anchor="w",
        )
        live_target_lbl.pack(fill=tk.X, pady=(2, 0))

        hdr = tk.Frame(frm)
        hdr.pack(fill=tk.X)
        tk.Label(hdr, text=self.t("dash.fan_curve_col_temp"), font=("Segoe UI", 9, "bold"), width=8).pack(
            side=tk.LEFT, padx=(0, 8)
        )
        tk.Label(hdr, text=self.t("dash.fan_curve_col_pwm"), font=("Segoe UI", 9, "bold"), width=8).pack(side=tk.LEFT)

        rows_frame = tk.Frame(frm)
        rows_frame.pack(fill=tk.X, pady=(4, 8))
        row_entries: list[tuple[tk.Entry, tk.Entry]] = []

        def _add_row(temp: str = "50", pwm: str = "50") -> None:
            r = tk.Frame(rows_frame)
            r.pack(fill=tk.X, pady=2)
            e_t = tk.Entry(r, width=8, font=self.font_base)
            e_t.pack(side=tk.LEFT, padx=(0, 8))
            e_t.insert(0, temp)
            e_p = tk.Entry(r, width=8, font=self.font_base)
            e_p.pack(side=tk.LEFT)
            e_p.insert(0, pwm)
            row_entries.append((e_t, e_p))
            _resize_curve_win()

        def _remove_row() -> None:
            if len(row_entries) <= 2:
                return
            e_t, e_p = row_entries.pop()
            try:
                e_t.master.destroy()
            except tk.TclError:
                pass
            _resize_curve_win()

        for t, p in cur.get("points") or [(40, 25), (55, 45), (70, 75), (80, 100)]:
            _add_row(str(t), str(p))

        btn_row = tk.Frame(frm)
        btn_row.pack(fill=tk.X, pady=(0, 8))
        self.create_modern_btn(
            btn_row,
            self.t("dash.fan_curve_add_row"),
            _add_row,
            getattr(self, "color_user", "#2563eb"),
            "white",
            width=10,
        ).pack(side=tk.LEFT, padx=(0, 6))
        self.create_modern_btn(
            btn_row,
            self.t("dash.fan_curve_remove_row"),
            _remove_row,
            getattr(self, "color_btn_secondary", "#64748b"),
            "white",
            width=10,
        ).pack(side=tk.LEFT)

        def _points_from_entries() -> list[tuple[int, int]] | None:
            raw_pts: list[list[int]] = []
            for e_t, e_p in row_entries:
                try:
                    raw_pts.append([int((e_t.get() or "0").strip()), int((e_p.get() or "0").strip())])
                except ValueError:
                    return None
            try:
                return normalize_points(raw_pts)
            except ValueError:
                return None

        def _update_live_labels(data: dict[str, object]) -> None:
            temp_c = data.get("temp_c")
            if isinstance(temp_c, (int, float)) and float(temp_c) >= 1:
                live_temp_lbl.config(text=self.t("dash.fan_curve_live_temp", temp=int(round(float(temp_c)))))
            else:
                live_temp_lbl.config(text=self.t("dash.fan_curve_live_temp_na"))
            fan_rpm = data.get("fan_rpm")
            fan_name = str(data.get("fan_name") or "").strip()
            if isinstance(fan_rpm, int) and fan_rpm >= 0:
                if fan_name:
                    live_rpm_lbl.config(text=self.t("dash.fan_curve_live_rpm", rpm=fan_rpm, name=fan_name))
                else:
                    live_rpm_lbl.config(text=self.t("dash.fan_curve_live_rpm_short", rpm=fan_rpm))
            else:
                live_rpm_lbl.config(text=self.t("dash.fan_curve_live_rpm_na"))
            pts = _points_from_entries()
            if pts and isinstance(temp_c, (int, float)) and float(temp_c) >= 1:
                tgt = interpolate_pwm(float(temp_c), pts)
                live_target_lbl.config(text=self.t("dash.fan_curve_live_target", pct=tgt))
            else:
                live_target_lbl.config(text=self.t("dash.fan_curve_live_target_na"))

        poll_gen = {"n": 0}

        def _poll_live() -> None:
            if not preview_alive["on"]:
                return
            poll_gen["n"] += 1
            token = poll_gen["n"]

            def work():
                sensor = sensor_var.get()
                disk_dev = (cb_disk.get() or "").strip()
                if sensor == "disk" and not re.fullmatch(r"/dev/(sd[a-z]+|nvme\d+n\d+)", disk_dev):
                    data: dict[str, object] = {"temp_c": None, "fan_rpm": None, "fan_name": ""}
                else:
                    cmd = self._dash_fan_curve_preview_shell(sensor, disk_dev)
                    raw = self.run_ssh_cmd(cmd, True, update_status=False) or ""
                    data = self._dash_fan_curve_parse_preview_raw(raw, fan_id)

                def ui():
                    if token != poll_gen["n"] or not preview_alive["on"]:
                        return
                    try:
                        if not win.winfo_exists():
                            return
                    except tk.TclError:
                        return
                    _update_live_labels(data)
                    if preview_alive["on"]:
                        win.after(3000, _poll_live)

                self.root.after(0, ui)

            threading.Thread(target=work, daemon=True).start()

        def _stop_preview() -> None:
            preview_alive["on"] = False

        def _close_win() -> None:
            _stop_preview()
            try:
                win.grab_release()
            except tk.TclError:
                pass
            win.destroy()

        win.protocol("WM_DELETE_WINDOW", _close_win)
        sensor_var.trace_add("write", lambda *_a: win.after(100, _poll_live) if preview_alive["on"] else None)

        def _save() -> None:
            if not self._danger_gate():
                return
            raw_pts: list[list[int]] = []
            for e_t, e_p in row_entries:
                try:
                    raw_pts.append([int((e_t.get() or "0").strip()), int((e_p.get() or "0").strip())])
                except ValueError:
                    messagebox.showerror(self.t("dash.fan_curve_title"), self.t("dash.fan_curve_err_points"))
                    return
            try:
                points = normalize_points(raw_pts)
            except ValueError:
                messagebox.showerror(self.t("dash.fan_curve_title"), self.t("dash.fan_curve_err_points"))
                return
            sensor = sensor_var.get()
            disk_dev = (cb_disk.get() or "").strip()
            if sensor == "disk" and not re.fullmatch(r"/dev/(sd[a-z]+|nvme\d+n\d+)", disk_dev):
                messagebox.showerror(self.t("dash.fan_curve_title"), self.t("dash.fan_curve_err_disk"))
                return
            payload = {
                "sensor": sensor,
                "disk_dev": disk_dev if sensor == "disk" else "",
                "fan_id": fan_id,
                "points": points,
            }
            self._dash_fan_curve_save_local(payload)
            if not self._dash_fan_deploy_all_curves():
                messagebox.showerror(self.t("dash.fan_curve_title"), self.t("dash.fan_curve_err_deploy"))
                return
            messagebox.showinfo(
                self.t("dash.fan_curve_title"),
                self.t("dash.fan_curve_saved", fan=fan_name),
            )
            st = self._dash_fan_tile_status(fan_id)
            if st is not None:
                en = getattr(self, "ui_lang", "de") == "en"
                hint = "Fan curve active (cron)" if en else "Lüfterkurve aktiv (Cron)"
                try:
                    st.config(text=hint, fg=getattr(self, "color_cron", "#b45309"))
                except tk.TclError:
                    pass
            _close_win()

        save_row = tk.Frame(frm)
        save_row.pack(fill=tk.X, pady=(4, 0))
        self.create_modern_btn(
            save_row,
            self.t("dash.fan_curve_save"),
            _save,
            getattr(self, "color_cron", "#b45309"),
            "white",
            width=28,
        ).pack(anchor="e")

        win.after(50, _resize_curve_win)
        win.after(200, _poll_live)

    def _dash_fan_release_to_ugos(self) -> None:
        """Gibt die Lüfter vollständig an UGOS zurück (Auto + hwmonitor + Cron-Block entfernen)."""
        if not self._danger_gate():
            return
        ft = self._dash_fan_tile_labels()
        raw = self._read_stable_cron_raw()
        if raw:
            new_cron = self._dash_fan_strip_cron_block(
                self._dash_fan_strip_cron_block(raw, self.DASH_FAN_BOOT_BEGIN, self.DASH_FAN_BOOT_END),
                CURVE_CRON_BEGIN,
                CURVE_CRON_END,
            )
            self._dash_fan_write_cron_file(new_cron)
        state_rm = " ".join(shlex.quote(p) for p in self._dash_fan_curve_state_paths())
        cleanup = remote_curve_cleanup_shell()
        if state_rm:
            cleanup = f"{cleanup}; rm -f {state_rm}"
        script = (
            "systemctl unmask hwmonitor 2>/dev/null || true; "
            "( systemctl restart hwmonitor 2>/dev/null || service hwmonitor restart 2>/dev/null || true ); "
            "echo 'set auto' > /proc/it86/fan 2>/dev/null || true; "
            "echo 'cpu auto' > /proc/it86/fan 2>/dev/null || true; "
            "echo 'auto' > /proc/it86/fan 2>/dev/null || true; "
            "echo 'set2 auto' > /proc/it86/fan 2>/dev/null || true; "
            "echo 'cpu2 auto' > /proc/it86/fan 2>/dev/null || true; "
            f"rm -f {shlex.quote(self.DASH_FAN_REMOTE_BOOT_SH)} {shlex.quote(self.DASH_FAN_REMOTE_BOOT_ENV)} "
            "2>/dev/null || true; "
            f"{cleanup}; "
            "/etc/init.d/cron restart 2>/dev/null || service cron restart 2>/dev/null || true"
        )
        try:
            cfg = self._load_app_settings()
            sec = dict(cfg.get("dashboard") or {})
            curves = parse_all_curve_settings(sec)
            for fid in list(curves.keys()):
                curves[fid]["enabled"] = False
            sec["fan_curves"] = dict(curves)
            if "fan_curve" in sec:
                del sec["fan_curve"]
            cfg["dashboard"] = sec
            write_settings_json(self._app_settings_path(), cfg)
        except Exception:
            pass
        first_id = ""
        devs = self._dash_fan_load_devices()
        if devs:
            first_id = str(devs[0].get("id") or "")
        self._dash_fan_run_sudo_inner(
            f"bash -lc {shlex.quote(script)}",
            detail=f"{ft['handover']}",
            fan_id=first_id,
        )

    def _dash_fan_apply_mode(self, fan_id: str, mode: str) -> None:
        """silent / standard / max — wie im Cursor-Verlauf zu UGOS (/proc/it86/fan)."""
        fan_id = str(fan_id or "").strip()
        if not fan_id:
            return
        if not self._dash_fan_precheck(fan_id):
            return
        ft = self._dash_fan_tile_labels()
        dev = self._dash_fan_device_by_id(fan_id)
        tag = device_label(dev) if dev else fan_id
        fan_ch2 = self._dash_fan_use_secondary_for_device(fan_id)
        if mode == "silent":
            inner = self._dash_fan_wrap_fixed_pwm(self._dash_fan_write_pair(50, fan2=fan_ch2))
            self._dash_fan_run_sudo_inner(inner, detail=f"{tag}: {ft['silent']} (~50)", fan_id=fan_id)
            return
        if mode == "max":
            inner = self._dash_fan_wrap_fixed_pwm(self._dash_fan_write_pair(255, fan2=fan_ch2))
            self._dash_fan_run_sudo_inner(inner, detail=f"{tag}: {ft['max']}", fan_id=fan_id)
            return
        if mode == "standard":
            if not fan_ch2:
                inner = (
                    "systemctl unmask hwmonitor 2>/dev/null || true; "
                    "( systemctl restart hwmonitor 2>/dev/null || service hwmonitor restart 2>/dev/null || true ); "
                    "echo 'cpu auto' > /proc/it86/fan 2>/dev/null; "
                    "echo 'set auto' > /proc/it86/fan 2>/dev/null; "
                    "echo 'auto' > /proc/it86/fan 2>/dev/null; "
                    "echo 'set 128' > /proc/it86/fan 2>/dev/null; "
                    "echo 'cpu 128' > /proc/it86/fan 2>/dev/null"
                )
            else:
                inner = (
                    "systemctl unmask hwmonitor 2>/dev/null || true; "
                    "( systemctl restart hwmonitor 2>/dev/null || service hwmonitor restart 2>/dev/null || true ); "
                    "echo 'cpu2 auto' > /proc/it86/fan 2>/dev/null; "
                    "echo 'set2 auto' > /proc/it86/fan 2>/dev/null; "
                    "echo 'set2 128' > /proc/it86/fan 2>/dev/null; "
                    "echo 'cpu2 128' > /proc/it86/fan 2>/dev/null"
                )
            self._dash_fan_run_sudo_inner(inner, detail=f"{tag}: {ft['standard']} (Auto)", fan_id=fan_id)
            return

    def _dash_ssh_sudo_bash_lc(self, ssh, inner: str, password: str | None = None) -> str:
        """Ein mehrzeiliges Remote-Skript mit sudo -S (Passwort wie bei run_ssh_cmd) — nötig für /proc/it86/fan."""
        pwd = self._get_effective_ssh_password() if password is None else password
        full = f"sudo -S bash -lc {nas_ssh.quote_remote_bash_lc(inner)}"
        stdin, stdout, stderr = ssh.exec_command(full)
        try:
            stdin.write((pwd or "") + "\n")
            stdin.flush()
            try:
                stdin.channel.shutdown_write()
            except Exception:
                pass
        except Exception:
            try:
                stdin.close()
            except Exception:
                pass
        try:
            stdout.channel.settimeout(45)
        except Exception:
            pass
        try:
            out_b = stdout.read() or b""
            err_b = stderr.read() or b""
        except Exception as exc:
            return f"timed out: {exc}"
        try:
            code = stdout.channel.recv_exit_status()
        except Exception:
            code = -1
        decoded_out = out_b.decode(errors="replace")
        decoded_err = err_b.decode(errors="replace")
        if code == 0:
            return decoded_out
        return decoded_out + decoded_err

    def _dash_fan_apply_pwm_combo(self, fan_id: str) -> None:
        fan_id = str(fan_id or "").strip()
        if not fan_id:
            return
        if not self._dash_fan_precheck(fan_id):
            return
        cb = self._dash_fan_tile_pwm_combo(fan_id)
        if cb is None:
            return
        m = re.search(r"(\d+)", str(cb.get() or ""))
        if not m:
            return
        pct = max(0, min(100, int(m.group(1))))
        pwm = self._dash_fan_pct_to_pwm(pct)
        inner = self._dash_fan_wrap_fixed_pwm(
            self._dash_fan_write_pair(pwm, fan2=self._dash_fan_use_secondary_for_device(fan_id))
        )
        dev = self._dash_fan_device_by_id(fan_id)
        fan_lab = device_label(dev) if dev else fan_id

        def _after_ok() -> None:
            self._dash_fan_disable_curve_slot(fan_id)
            ok = self._dash_fan_deploy_boot_profile()
            if not ok:
                return
            st = self._dash_fan_tile_status(fan_id)
            if st is None:
                return
            en = getattr(self, "ui_lang", "de") == "en"
            hint = " (saved for reboot)" if en else " (nach Neustart gespeichert)"
            try:
                cur = st.cget("text") or ""
                if "Neustart" not in cur and "reboot" not in cur.lower():
                    st.config(text=cur + hint)
            except tk.TclError:
                pass

        self._dash_fan_run_sudo_inner(
            inner,
            detail=f"{fan_lab}: {pct}% (~PWM {pwm})",
            fan_id=fan_id,
            after_ok=_after_ok,
        )

    def _dash_fan_rebuild_tiles(self) -> None:
        """Rebuild fan control tiles from fan_devices (1..N)."""
        frame = getattr(self, "_dash_fan_tiles_frame", None)
        if frame is None:
            return
        for w in frame.winfo_children():
            w.destroy()
        self._dash_fan_tiles = {}

        try:
            tile_page = self.dash_container.cget("bg")
        except tk.TclError:
            tile_page = getattr(self, "color_surface", "#ffffff")
        tile_bg = getattr(self, "_dash_tile_bg", getattr(self, "color_surface_alt", "#f8fafc"))
        tile_border = getattr(self, "color_header_border", getattr(self, "color_border", "#64748b"))
        fg_muted = self.color_text_muted
        fg_val = self.color_text
        _ft = self._dash_fan_tile_labels()
        combo_vals = [f"{p} %" for p in range(0, 101, 5)]
        wrap_fan = 280
        devices = self._dash_fan_load_devices()
        if not devices:
            tk.Label(
                frame,
                text=self.t("dash.fan_setup_no_fans"),
                bg=tile_page,
                fg=fg_muted,
                font=("Segoe UI", 9),
                anchor="w",
                wraplength=520,
                justify=tk.LEFT,
            ).grid(row=0, column=0, columnspan=2, sticky="ew", padx=5, pady=8)
            return

        for i, dev in enumerate(devices):
            fan_id = str(dev.get("id") or f"fan{i}")
            title = device_label(dev)
            col = i % 2
            row = i // 2
            card = RoundedCard(
                self,
                frame,
                page_bg=tile_page,
                fill_bg=tile_bg,
                radius=11,
                shadow=False,
                outline=tile_border,
                outline_width=2,
            )
            card.grid(row=row, column=col, sticky="nsew", padx=5, pady=5)
            fin = tk.Frame(card.inner, bg=tile_bg, highlightthickness=0)
            fin.pack(fill=tk.BOTH, expand=True, padx=8, pady=(6, 8))
            fh = tk.Frame(fin, bg=tile_bg)
            fh.pack(fill=tk.X)
            tk.Label(fh, text=f"🌀 {title}", bg=tile_bg, fg=fg_muted, font=("Segoe UI", 9, "bold")).pack(
                side=tk.LEFT
            )
            rpm_lb = tk.Label(
                fin,
                text="—",
                bg=tile_bg,
                fg=fg_val,
                font=("Segoe UI", 9),
                anchor="w",
            )
            rpm_lb.pack(fill=tk.X, pady=(0, 6))
            btn_r = tk.Frame(fin, bg=tile_bg)
            btn_r.pack(fill=tk.X, pady=(0, 4))
            self._register_danger_rounded(
                self.create_modern_btn(
                    btn_r,
                    _ft["silent"],
                    lambda fid=fan_id: self._dash_fan_apply_mode(fid, "silent"),
                    getattr(self, "color_btn_secondary", "#64748b"),
                    "white",
                    width=9,
                )
            ).pack(side=tk.LEFT, padx=(0, 4))
            self._register_danger_rounded(
                self.create_modern_btn(
                    btn_r,
                    _ft["standard"],
                    lambda fid=fan_id: self._dash_fan_apply_mode(fid, "standard"),
                    getattr(self, "color_user", "#2563eb"),
                    "white",
                    width=9,
                )
            ).pack(side=tk.LEFT, padx=(0, 4))
            self._register_danger_rounded(
                self.create_modern_btn(
                    btn_r,
                    _ft["max"],
                    lambda fid=fan_id: self._dash_fan_apply_mode(fid, "max"),
                    getattr(self, "color_root", "#dc2626"),
                    "white",
                    width=9,
                )
            ).pack(side=tk.LEFT)
            pwm_row = tk.Frame(fin, bg=tile_bg)
            pwm_row.pack(fill=tk.X)
            tk.Label(pwm_row, text=_ft["pwm"], bg=tile_bg, fg=fg_muted, font=("Segoe UI", 8)).pack(
                side=tk.LEFT, padx=(0, 6)
            )
            cb = ttk.Combobox(pwm_row, values=combo_vals, state="readonly", width=7, font=self.font_base)
            cb.pack(side=tk.LEFT, padx=(0, 6))
            cb.set("50 %")
            self._register_danger_rounded(
                self.create_modern_btn(
                    pwm_row,
                    _ft["apply"],
                    lambda fid=fan_id: self._dash_fan_apply_pwm_combo(fid),
                    getattr(self, "color_cron", "#b45309"),
                    "white",
                    width=10,
                )
            ).pack(side=tk.LEFT)
            curve_row = tk.Frame(fin, bg=tile_bg)
            curve_row.pack(fill=tk.X, pady=(4, 0))
            self._register_danger_rounded(
                self.create_modern_btn(
                    curve_row,
                    self.t("dash.fan_curve_btn"),
                    lambda fid=fan_id: self._dash_fan_open_curve_dialog(fid),
                    getattr(self, "color_cron", "#b45309"),
                    "white",
                    width=16,
                )
            ).pack(side=tk.LEFT)
            if i == 0:
                rel_row = tk.Frame(fin, bg=tile_bg)
                rel_row.pack(fill=tk.X, pady=(6, 0))
                self._register_danger_rounded(
                    self.create_modern_btn(
                        rel_row,
                        _ft["handover"],
                        self._dash_fan_release_to_ugos,
                        getattr(self, "color_btn_secondary", "#64748b"),
                        "white",
                        width=24,
                    )
                ).pack(side=tk.LEFT)
            st = tk.Label(
                fin,
                text="",
                bg=tile_bg,
                fg=fg_muted,
                font=("Segoe UI", 7),
                anchor="w",
                wraplength=wrap_fan,
                justify=tk.LEFT,
            )
            st.pack(fill=tk.X, pady=(4, 0))
            self._dash_fan_tiles[fan_id] = {
                "card": card,
                "rpm_lbl": rpm_lb,
                "status": st,
                "pwm_combo": cb,
            }

        for c in range(2):
            frame.columnconfigure(c, weight=1, uniform="dash_fan_tiles")
        nrows = (len(devices) + 1) // 2
        for r in range(nrows):
            frame.rowconfigure(r, weight=1)

    def setup_dashboard_ui(self):
        try:
            tile_page = self.dash_container.cget("bg")
        except tk.TclError:
            tile_page = self.color_surface
        fg_muted = self.color_text_muted
        fg_val = self.color_text
        is_dark = getattr(self, "current_theme", "light") == "dark"
        cpu_fill = "#dbeafe" if not is_dark else "#1e3a5f"
        ram_fill = "#ede9fe" if not is_dark else "#312e81"
        dash_grid = "#cbd5e1" if not is_dark else "#475569"
        line_disk_a = "#0ea5e9" if not is_dark else "#38bdf8"
        line_disk_b = "#0369a1" if not is_dark else "#7dd3fc"
        line_net = "#059669" if not is_dark else "#34d399"
        dock_led = "#16a34a" if not is_dark else "#4ade80"
        setattr(self, "_dash_docker_led_fg", dock_led)

        tile_bg = getattr(self, "color_surface_alt", self.color_surface)
        if is_dark:
            tile_bg = self.color_surface
        tile_border = getattr(self, "color_header_border", getattr(self, "color_border", "#64748b"))
        setattr(self, "_dash_tile_bg", tile_bg)
        setattr(self, "_dash_spark_grid", dash_grid)
        setattr(
            self,
            "_dash_disk_palette",
            [line_disk_a, line_disk_b, "#0891b2", "#0f766e", "#155e75", "#164e63"],
        )
        setattr(self, "_dash_net_palette", [line_net, "#10b981", "#14b8a6", "#047857", "#065f46"])

        for c in range(2):
            self.dash_container.columnconfigure(c, weight=1, uniform="dash_tiles")
        self.dash_container.rowconfigure(0, weight=1)
        self.dash_container.rowconfigure(1, weight=0)
        self.dash_container.rowconfigure(2, weight=1)
        self.dash_container.rowconfigure(3, weight=0)
        self.dash_container.rowconfigure(4, weight=1)
        self.dash_container.rowconfigure(5, weight=0)
        self.dash_container.rowconfigure(6, weight=0)
        self.dash_container.rowconfigure(7, weight=0)

        def make_tile_grid(r: int, c: int, *, hug_inner: bool = False) -> tk.Frame:
            card = RoundedCard(
                self,
                self.dash_container,
                page_bg=tile_page,
                fill_bg=tile_bg,
                radius=11,
                shadow=False,
                outline=tile_border,
                outline_width=2,
                hug_inner_height=hug_inner,
            )
            card.grid(row=r, column=c, sticky="nsew", padx=5, pady=5)
            inn = tk.Frame(card.inner, bg=tile_bg, highlightthickness=0)
            inn.pack(fill=tk.BOTH, expand=True, padx=8, pady=(6, 8))
            return inn

        def spark_common(parent_inner: tk.Frame, **kw) -> DashSparkline:
            box = tk.Frame(parent_inner, bg=tile_bg, highlightthickness=0)
            box.pack(fill=tk.X)
            sp = DashSparkline(box, bg=tile_bg, grid_color=dash_grid, area_fill=False, **kw)
            sp.pack(fill=tk.X)
            sp.bind_width_to(box)
            return sp

        # —— CPU-Kachel (Auslastung + Temperatur) ——
        cpu_in = make_tile_grid(0, 0)
        hdr = tk.Frame(cpu_in, bg=tile_bg)
        hdr.pack(fill=tk.X)
        tk.Label(hdr, text=self.t("dash.cpu"), bg=tile_bg, fg=fg_muted, font=("Segoe UI", 9, "bold")).pack(
            side=tk.LEFT
        )
        cpu_hdr_right = tk.Frame(hdr, bg=tile_bg)
        cpu_hdr_right.pack(side=tk.RIGHT)
        self.dash_cpu_temp_lbl = tk.Label(
            cpu_hdr_right,
            text="—",
            bg=tile_bg,
            fg=fg_muted,
            font=("Segoe UI", 11),
        )
        self.dash_cpu_temp_lbl.pack(side=tk.LEFT, padx=(0, 10))
        self.cpu_label = tk.Label(cpu_hdr_right, text="—%", bg=tile_bg, fg=fg_val, font=("Segoe UI", 16, "bold"))
        self.cpu_label.pack(side=tk.LEFT)
        self.dash_cpu_spark = spark_common(
            cpu_in,
            width=220,
            height=50,
            line_color=self.color_btn_blue,
            fill_color=cpu_fill,
            line_width=2,
            clamp_pct=True,
        )
        self.dash_load_lbl = tk.Label(
            cpu_in,
            text="—",
            bg=tile_bg,
            fg=fg_val,
            font=("Segoe UI", 8),
            anchor="w",
        )
        self.dash_load_lbl.pack(fill=tk.X, pady=(4, 0))

        # —— RAM-Kachel ——
        ram_in = make_tile_grid(0, 1)
        hdr_r = tk.Frame(ram_in, bg=tile_bg)
        hdr_r.pack(fill=tk.X)
        tk.Label(hdr_r, text=self.t("dash.ram"), bg=tile_bg, fg=fg_muted, font=("Segoe UI", 9, "bold")).pack(
            side=tk.LEFT
        )
        self.ram_label = tk.Label(hdr_r, text="—%", bg=tile_bg, fg=fg_val, font=("Segoe UI", 16, "bold"))
        self.ram_label.pack(side=tk.RIGHT)
        self.dash_ram_spark = spark_common(
            ram_in,
            width=220,
            height=50,
            line_color=self.color_btn_purple,
            fill_color=ram_fill,
            line_width=2,
            clamp_pct=True,
        )

        # —— Speicher-Kachel: erkannte / + /volumeN (+ USB-Zeilen) ——
        # hug_inner: sonst klemmt RoundedCard die Innenhöhe — untere Platten/USB-Zeilen werden abgeschnitten.
        disk_in = make_tile_grid(4, 0, hug_inner=True)
        tk.Label(
            disk_in,
            text=self.t("dash.disk_short"),
            bg=tile_bg,
            fg=fg_muted,
            font=("Segoe UI", 9, "bold"),
        ).pack(anchor="w")
        self.dash_disk_body = tk.Frame(disk_in, bg=tile_bg)
        self.dash_disk_body.pack(fill=tk.BOTH, expand=True, pady=(2, 0))
        self._dash_disk_wrap_labels: list[tk.Label] = []
        self.dash_disk_body.bind("<Configure>", self._dash_disk_sync_wrap_labels, add="+")
        self._dash_disk_mount_key = None
        self._dash_disk_sparks: dict[str, DashSparkline] = {}
        self._dash_disk_detail_labels: dict[str, tk.Label] = {}

        # —— Netzwerk-Kachel (Live + aktuelle Konfiguration + Filter + Bearbeiten) ——
        net_in = make_tile_grid(4, 1, hug_inner=True)
        net_hdr = tk.Frame(net_in, bg=tile_bg)
        net_hdr.pack(fill=tk.X)
        tk.Label(net_hdr, text=self.t("dash.net_short"), bg=tile_bg, fg=fg_muted, font=("Segoe UI", 9, "bold")).pack(
            side=tk.LEFT
        )
        net_sel = tk.Frame(net_in, bg=tile_bg)
        net_sel.pack(fill=tk.X, pady=(4, 2))
        tk.Label(net_sel, text=self.t("dash.net_iface_label"), bg=tile_bg, fg=fg_muted, font=("Segoe UI", 8)).pack(
            side=tk.LEFT
        )
        self.dash_net_iface_combo = ttk.Combobox(
            net_sel, width=14, state="readonly", font=self.font_base, values=tuple()
        )
        self.dash_net_iface_combo.pack(side=tk.LEFT, padx=(6, 0))
        self.dash_net_iface_combo.bind("<<ComboboxSelected>>", self._dash_net_on_iface_selected)

        tk.Label(net_in, text=self.t("dash.net_config_live"), bg=tile_bg, fg=fg_muted, font=("Segoe UI", 8)).pack(
            anchor="w", pady=(2, 0)
        )
        _in_bg = getattr(self, "color_input_bg", tile_bg)
        self.dash_net_config_text = tk.Text(
            net_in,
            height=7,
            wrap=tk.WORD,
            font=("Consolas", 8),
            bg=tile_bg,
            fg=fg_val,
            relief="flat",
            highlightthickness=0,
            state=tk.DISABLED,
        )
        self.dash_net_config_text.pack(fill=tk.X, pady=(0, 4))

        tk.Label(
            net_in,
            text=self.t("dash.net_monitor_filter_ph"),
            bg=tile_bg,
            fg=fg_muted,
            font=("Segoe UI", 7),
            anchor="w",
        ).pack(anchor="w")
        filt_row = tk.Frame(net_in, bg=tile_bg)
        filt_row.pack(fill=tk.X)
        self.dash_net_filter_entry = tk.Entry(
            filt_row,
            font=("Segoe UI", 8),
            bg=_in_bg,
            fg=fg_val,
            insertbackground=fg_val,
            relief="flat",
            highlightbackground=tile_border,
            highlightthickness=1,
        )
        self.dash_net_filter_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=2)
        _cfd = self._dash_net_settings_dashboard_dict()
        self.dash_net_filter_entry.insert(0, _cfd.get("net_monitor_filter") or "")
        self.create_modern_btn(
            filt_row,
            self.t("dash.net_filter_save"),
            self._dash_net_save_filter_clicked,
            getattr(self, "color_btn_secondary", "#64748b"),
            "white",
            width=11,
        ).pack(side=tk.LEFT, padx=(6, 0))

        edit_row = tk.Frame(net_in, bg=tile_bg)
        edit_row.pack(fill=tk.X, pady=(6, 2))
        tk.Label(edit_row, text=self.t("dash.net_ipv4"), bg=tile_bg, fg=fg_muted, font=("Segoe UI", 8)).pack(
            side=tk.LEFT
        )
        self.dash_net_entry_ip = tk.Entry(
            edit_row,
            width=13,
            font=self.font_mono,
            bg=_in_bg,
            fg=fg_val,
            insertbackground=fg_val,
            relief="flat",
            highlightbackground=tile_border,
            highlightthickness=1,
        )
        self.dash_net_entry_ip.pack(side=tk.LEFT, padx=(4, 8), ipady=2)
        tk.Label(edit_row, text=self.t("dash.net_prefix"), bg=tile_bg, fg=fg_muted, font=("Segoe UI", 8)).pack(
            side=tk.LEFT
        )
        self.dash_net_entry_pfx = tk.Entry(
            edit_row,
            width=4,
            font=self.font_mono,
            bg=_in_bg,
            fg=fg_val,
            insertbackground=fg_val,
            relief="flat",
            highlightbackground=tile_border,
            highlightthickness=1,
        )
        self.dash_net_entry_pfx.insert(0, "24")
        self.dash_net_entry_pfx.pack(side=tk.LEFT, padx=(4, 8), ipady=2)
        tk.Label(edit_row, text=self.t("dash.net_gw"), bg=tile_bg, fg=fg_muted, font=("Segoe UI", 8)).pack(side=tk.LEFT)
        self.dash_net_entry_gw = tk.Entry(
            edit_row,
            width=13,
            font=self.font_mono,
            bg=_in_bg,
            fg=fg_val,
            insertbackground=fg_val,
            relief="flat",
            highlightbackground=tile_border,
            highlightthickness=1,
        )
        self.dash_net_entry_gw.pack(side=tk.LEFT, padx=(4, 0), ipady=2)

        edit_row2 = tk.Frame(net_in, bg=tile_bg)
        edit_row2.pack(fill=tk.X, pady=(0, 4))
        tk.Label(edit_row2, text=self.t("dash.net_mode"), bg=tile_bg, fg=fg_muted, font=("Segoe UI", 8)).pack(
            side=tk.LEFT
        )
        _mode_vals = (self.t("dash.net_mode_static"), self.t("dash.net_mode_dhcp"))
        self.dash_net_mode_combo = ttk.Combobox(
            edit_row2, values=_mode_vals, state="readonly", width=22, font=self.font_base
        )
        self.dash_net_mode_combo.set(_mode_vals[0])
        self.dash_net_mode_combo.pack(side=tk.LEFT, padx=(6, 12))

        self.create_modern_btn(
            edit_row2,
            self.t("dash.net_fill_from_nas"),
            self._dash_net_fill_from_last_snap,
            getattr(self, "color_user", "#2563eb"),
            "white",
            width=14,
        ).pack(side=tk.LEFT, padx=(0, 6))
        self._register_danger_rounded(
            self.create_modern_btn(
                edit_row2,
                self.t("dash.net_apply"),
                self._dash_net_apply_clicked,
                getattr(self, "color_root", "#dc2626"),
                "white",
                width=14,
            )
        ).pack(side=tk.LEFT)

        self._dash_net_last_info: dict[str, dict[str, object]] = {}

        self.dash_net_body = tk.Frame(net_in, bg=tile_bg)
        self.dash_net_body.pack(fill=tk.BOTH, expand=True, pady=(4, 3))
        self._dash_net_iface_key = None
        self._dash_net_sparks: dict[str, DashSparkline] = {}
        self.dash_net_lbl = tk.Label(
            net_in,
            text="—",
            bg=tile_bg,
            fg=fg_val,
            font=self.font_mono,
            anchor="w",
            justify=tk.LEFT,
        )
        self.dash_net_lbl.pack(fill=tk.X)

        # —— Lüfter: Toolbar + zwei Kacheln ——
        fan_toolbar = tk.Frame(self.dash_container, bg=tile_page, highlightthickness=0)
        fan_toolbar.grid(row=1, column=0, columnspan=2, sticky="ew", padx=8, pady=(2, 0))
        self.create_modern_btn(
            fan_toolbar,
            self.t("dash.fan_setup_btn"),
            self._dash_fan_open_setup_dialog,
            getattr(self, "color_btn_secondary", "#64748b"),
            "white",
            width=28,
        ).pack(side=tk.LEFT)
        tk.Label(
            fan_toolbar,
            text=self.t("dash.fan_setup_hint"),
            bg=tile_page,
            fg=fg_muted,
            font=("Segoe UI", 8),
            anchor="w",
            wraplength=520,
            justify=tk.LEFT,
        ).pack(side=tk.LEFT, padx=(10, 0), fill=tk.X, expand=True)

        _ft = self._dash_fan_tile_labels()

        self._dash_fan_tiles_frame = tk.Frame(self.dash_container, bg=tile_page, highlightthickness=0)
        self._dash_fan_tiles_frame.grid(row=2, column=0, columnspan=2, sticky="nsew", padx=0, pady=0)
        self._dash_fan_tiles: dict[str, dict] = {}
        self._dash_fan_rebuild_tiles()

        # —— UGOS-API: Pools + physische Disks (wie UGOS-Web-UI) ——
        ugos_card = RoundedCard(
            self,
            self.dash_container,
            page_bg=tile_page,
            fill_bg=tile_bg,
            radius=11,
            shadow=False,
            outline=tile_border,
            outline_width=2,
            hug_inner_height=True,
        )
        ugos_card.grid(row=3, column=0, columnspan=2, sticky="ew", padx=5, pady=5)
        ugos_in = tk.Frame(ugos_card.inner, bg=tile_bg, highlightthickness=0)
        ugos_in.pack(fill=tk.X, expand=True, padx=8, pady=(6, 8))
        ugos_hdr = tk.Frame(ugos_in, bg=tile_bg)
        ugos_hdr.pack(fill=tk.X)
        tk.Label(
            ugos_hdr,
            text=self.t("dash.ugos_tile_title"),
            bg=tile_bg,
            fg=fg_muted,
            font=("Segoe UI", 9, "bold"),
        ).pack(side=tk.LEFT)
        self.dash_ugos_model_lbl = tk.Label(
            ugos_hdr,
            text="",
            bg=tile_bg,
            fg=fg_muted,
            font=("Segoe UI", 8),
        )
        self.dash_ugos_model_lbl.pack(side=tk.RIGHT)
        ugos_cols = tk.Frame(ugos_in, bg=tile_bg)
        ugos_cols.pack(fill=tk.X, pady=(4, 0))
        ugos_cols.columnconfigure(0, weight=1)
        ugos_cols.columnconfigure(1, weight=1)
        ugos_left = tk.Frame(ugos_cols, bg=tile_bg)
        ugos_left.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        ugos_right = tk.Frame(ugos_cols, bg=tile_bg)
        ugos_right.grid(row=0, column=1, sticky="nsew")
        tk.Label(
            ugos_left,
            text=self.t("dash.ugos_pools_hdr"),
            bg=tile_bg,
            fg=fg_muted,
            font=("Segoe UI", 8, "bold"),
        ).pack(anchor="w")
        self.dash_ugos_pools_body = tk.Frame(ugos_left, bg=tile_bg)
        self.dash_ugos_pools_body.pack(fill=tk.X, anchor="w")
        tk.Label(
            ugos_right,
            text=self.t("dash.ugos_disks_hdr"),
            bg=tile_bg,
            fg=fg_muted,
            font=("Segoe UI", 8, "bold"),
        ).pack(anchor="w")
        self.dash_ugos_disks_body = tk.Frame(ugos_right, bg=tile_bg)
        self.dash_ugos_disks_body.pack(fill=tk.X, anchor="w")
        self.dash_ugos_extra_lbl = tk.Label(
            ugos_in,
            text="",
            bg=tile_bg,
            fg=fg_muted,
            font=self.font_mono,
            anchor="w",
            justify=tk.LEFT,
        )
        self.dash_ugos_extra_lbl.pack(fill=tk.X, pady=(2, 0))
        self.dash_ugos_status_lbl = tk.Label(
            ugos_in,
            text=self.t("dash.ugos_waiting"),
            bg=tile_bg,
            fg=fg_muted,
            font=("Segoe UI", 7),
            anchor="w",
            justify=tk.LEFT,
        )
        self.dash_ugos_status_lbl.pack(fill=tk.X, pady=(4, 0))

        # —— Docker-Kachel (volle Breite), flacher Kopf ——
        dock_card = RoundedCard(
            self,
            self.dash_container,
            page_bg=tile_page,
            fill_bg=tile_bg,
            radius=11,
            shadow=False,
            outline=tile_border,
            outline_width=2,
        )
        dock_card.grid(row=5, column=0, columnspan=2, sticky="nsew", padx=5, pady=5)
        dock_in = tk.Frame(dock_card.inner, bg=tile_bg, highlightthickness=0)
        dock_in.pack(fill=tk.BOTH, expand=True, padx=8, pady=(4, 7))
        dock_hdr = tk.Frame(dock_in, bg=tile_bg)
        dock_hdr.pack(fill=tk.X, pady=(0, 1))
        tk.Label(
            dock_hdr,
            text=self.t("dash.docker_tile_title"),
            bg=tile_bg,
            fg=fg_muted,
            font=("Segoe UI", 8, "bold"),
        ).pack(anchor="w")
        wrap = tk.Frame(dock_in, bg=tile_bg)
        wrap.pack(fill=tk.BOTH, expand=True, pady=(1, 0))
        self.dash_docker_canvas = tk.Canvas(
            wrap,
            bg=tile_bg,
            highlightthickness=0,
            bd=0,
            height=96,
        )
        dock_sb = tk.Scrollbar(wrap, orient=tk.VERTICAL, command=self.dash_docker_canvas.yview)
        self.dash_docker_canvas.configure(yscrollcommand=dock_sb.set)
        self.dash_docker_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        dock_sb.pack(side=tk.RIGHT, fill=tk.Y)
        self.dash_docker_inner = tk.Frame(self.dash_docker_canvas, bg=tile_bg)
        dock_win = self.dash_docker_canvas.create_window((0, 0), window=self.dash_docker_inner, anchor="nw")

        def _dock_cfg_inner(_event=None):
            self.dash_docker_canvas.update_idletasks()
            bbox = self.dash_docker_canvas.bbox("all")
            if bbox:
                self.dash_docker_canvas.configure(scrollregion=bbox)

        def _dock_cfg_canvas(event):
            self.dash_docker_canvas.itemconfig(dock_win, width=max(1, event.width - 22))

        self.dash_docker_inner.bind("<Configure>", lambda _e: _dock_cfg_inner())
        self.dash_docker_canvas.bind("<Configure>", _dock_cfg_canvas)
        # Mausrad: bind_all-Router in mixin_tabs_setup (über Kacheln-Lables hinaus, mit smooth_canvas_wheel_handlers)

        script_card = RoundedCard(
            self,
            self.dash_container,
            page_bg=tile_page,
            fill_bg=tile_bg,
            radius=11,
            shadow=False,
            outline=tile_border,
            outline_width=2,
        )
        script_card.grid(row=6, column=0, columnspan=2, sticky="nsew", padx=5, pady=5)
        script_in = tk.Frame(script_card.inner, bg=tile_bg, highlightthickness=0)
        script_in.pack(fill=tk.BOTH, expand=True, padx=8, pady=(4, 7))
        tk.Label(
            script_in,
            text=self.t("dash.script_jobs_title"),
            bg=tile_bg,
            fg=fg_muted,
            font=("Segoe UI", 8, "bold"),
        ).pack(anchor="w")
        script_wrap = tk.Frame(script_in, bg=tile_bg)
        script_wrap.pack(fill=tk.BOTH, expand=True, pady=(1, 0))
        self.dash_script_jobs_canvas = tk.Canvas(
            script_wrap,
            bg=tile_bg,
            highlightthickness=0,
            bd=0,
            height=104,
        )
        script_sb = tk.Scrollbar(script_wrap, orient=tk.VERTICAL, command=self.dash_script_jobs_canvas.yview)
        self.dash_script_jobs_canvas.configure(yscrollcommand=script_sb.set)
        self.dash_script_jobs_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        script_sb.pack(side=tk.RIGHT, fill=tk.Y)
        self.dash_script_jobs_inner = tk.Frame(self.dash_script_jobs_canvas, bg=tile_bg)
        script_jobs_win = self.dash_script_jobs_canvas.create_window((0, 0), window=self.dash_script_jobs_inner, anchor="nw")

        def _script_jobs_cfg_inner(_event=None):
            self.dash_script_jobs_canvas.update_idletasks()
            bbox = self.dash_script_jobs_canvas.bbox("all")
            if bbox:
                self.dash_script_jobs_canvas.configure(scrollregion=bbox)

        def _script_jobs_cfg_canvas(event):
            self.dash_script_jobs_canvas.itemconfig(script_jobs_win, width=max(1, event.width - 22))

        self.dash_script_jobs_inner.bind("<Configure>", lambda _e: _script_jobs_cfg_inner())
        self.dash_script_jobs_canvas.bind("<Configure>", _script_jobs_cfg_canvas)

        st_row = tk.Frame(self.dash_container, bg=tile_page)
        st_row.grid(row=7, column=0, columnspan=2, sticky="ew", padx=6, pady=(0, 4))
        self.dash_status_lbl = tk.Label(
            st_row,
            text=self.t("dash.ssh_needed"),
            bg=tile_page,
            fg=fg_muted,
            font=("Segoe UI", 8),
            anchor="w",
        )
        self.dash_status_lbl.pack(fill=tk.X)

    def _dash_disk_sync_wrap_labels(self, _evt=None) -> None:
        """Platten-Zeilen: lange Mount-Pfade umbrechen statt abzuschneiden (schmale Kachel-Spalte)."""
        body = getattr(self, "dash_disk_body", None)
        labels = getattr(self, "_dash_disk_wrap_labels", None)
        if body is None or not labels:
            return
        try:
            w = int(body.winfo_width())
        except (tk.TclError, ValueError):
            return
        if w <= 1:
            try:
                self.root.after_idle(lambda: self._dash_disk_sync_wrap_labels())
            except tk.TclError:
                pass
            return
        wl = max(48, w - 4)
        for lb in labels:
            try:
                lb.configure(wraplength=wl, justify=tk.LEFT)
            except tk.TclError:
                pass

    def _ensure_dashboard_disk_rows(self, paths: tuple[str, ...]) -> None:
        body = getattr(self, "dash_disk_body", None)
        if body is None:
            return
        key = getattr(self, "_dash_disk_mount_key", None)
        if key == paths:
            return
        self._dash_disk_mount_key = paths
        for ch in body.winfo_children():
            ch.destroy()
        wl: list[tk.Label] = []
        setattr(self, "_dash_disk_wrap_labels", wl)

        sparks: dict[str, DashSparkline] = {}
        details: dict[str, tk.Label] = {}
        tb = getattr(self, "_dash_tile_bg", self.color_surface)
        pal = getattr(self, "_dash_disk_palette", ["#0ea5e9"])
        grd = getattr(self, "_dash_spark_grid", "#cbd5e1")
        fg_muted = getattr(self, "color_text_muted", "#64748b")
        fg_val = getattr(self, "color_text", "#0f172a")

        if not paths:
            none_lbl = tk.Label(
                body,
                text=self.t("dash.disk_none"),
                bg=tb,
                fg=fg_muted,
                font=("Segoe UI", 8),
                anchor="w",
            )
            none_lbl.pack(anchor="w", pady=2)
            wl.append(none_lbl)
            self._dash_disk_sparks = sparks
            self._dash_disk_detail_labels = details
            try:
                self.root.after_idle(lambda: self._dash_disk_sync_wrap_labels())
            except tk.TclError:
                pass
            self._dashboard_metrics_touch_scrollregion()
            return

        for i, mp in enumerate(paths):
            row_title = mp
            if nas_utils.is_dashboard_usb_df_mount(mp):
                row_title = f'{mp}  ({self.t("dash.disk_usb_tag")})'
            t_lbl = tk.Label(
                body,
                text=row_title,
                bg=tb,
                fg=fg_muted,
                font=("Segoe UI", 8, "bold"),
                anchor="w",
            )
            t_lbl.pack(anchor="w")
            wl.append(t_lbl)
            cap_l = tk.Label(
                body,
                text="—",
                bg=tb,
                fg=fg_val,
                font=self.font_mono,
                anchor="w",
                justify=tk.LEFT,
            )
            cap_l.pack(anchor="w", pady=(0, 1))
            wl.append(cap_l)
            details[mp] = cap_l
            bx = tk.Frame(body, bg=tb)
            bx.pack(fill=tk.X)
            ln = pal[i % len(pal)] if pal else "#0ea5e9"
            sp = DashSparkline(
                bx,
                width=220,
                height=30,
                bg=tb,
                line_color=ln,
                fill_color=ln,
                grid_color=grd,
                area_fill=False,
                line_width=2,
                clamp_pct=True,
            )
            sp.pack(fill=tk.X)
            sp.bind_width_to(bx)
            sparks[mp] = sp
        self._dash_disk_sparks = sparks
        self._dash_disk_detail_labels = details
        try:
            self.root.after_idle(lambda: self._dash_disk_sync_wrap_labels())
        except tk.TclError:
            pass
        self._dashboard_metrics_touch_scrollregion()

    def _ensure_dashboard_net_rows(self, paths: tuple[str, ...]) -> None:
        body = getattr(self, "dash_net_body", None)
        if body is None:
            return
        key = getattr(self, "_dash_net_iface_key", None)
        if key == paths:
            return
        self._dash_net_iface_key = paths
        for ch in body.winfo_children():
            ch.destroy()

        sparks: dict[str, DashSparkline] = {}
        tb = getattr(self, "_dash_tile_bg", self.color_surface)
        pal = getattr(self, "_dash_net_palette", ["#059669"])
        grd = getattr(self, "_dash_spark_grid", "#cbd5e1")
        fg_muted = getattr(self, "color_text_muted", "#64748b")

        if not paths:
            self._dash_net_sparks = sparks
            self._dashboard_metrics_touch_scrollregion()
            return

        for i, ifn in enumerate(paths):
            tk.Label(
                body,
                text=ifn,
                bg=tb,
                fg=fg_muted,
                font=("Segoe UI", 8),
            ).pack(anchor="w")
            bx = tk.Frame(body, bg=tb)
            bx.pack(fill=tk.X, pady=(0, 1))
            ln = pal[i % len(pal)] if pal else "#059669"
            sp = DashSparkline(
                bx,
                width=220,
                height=26,
                bg=tb,
                line_color=ln,
                fill_color=ln,
                grid_color=grd,
                area_fill=False,
                line_width=2,
                clamp_pct=False,
            )
            sp.pack(fill=tk.X)
            sp.bind_width_to(bx)
            sparks[ifn] = sp
        self._dash_net_sparks = sparks
        self._dashboard_metrics_touch_scrollregion()

    @staticmethod
    def _dash_script_job_container_name(fn: str) -> str:
        return f"job_{(fn or '').replace('.', '_')}"

    def _dash_parse_papa_jobs(self, text: str) -> list[dict]:
        """Liest # Job (Host|Docker): <name> bzw. # ScheduledBackup … + folgende cron-Zeile aus papa_jobs."""
        jobs: list[dict] = []
        lines = (text or "").replace("\r", "").splitlines()
        i = 0
        while i < len(lines):
            raw = lines[i].strip()
            if raw.startswith("# Job (Host):"):
                kind = "host"
                name = raw.split(":", 1)[1].strip()
            elif raw.startswith("# Job (Docker):"):
                kind = "docker"
                name = raw.split(":", 1)[1].strip()
            elif raw.startswith("# ScheduledBackup"):
                kind = "backup"
                name = ""
                if "label=" in raw:
                    name = raw.split("label=", 1)[1].strip()
                name = name or self.t("dash.script_job_kind_backup_fallback")
            else:
                i += 1
                continue
            i += 1
            while i < len(lines) and not lines[i].strip():
                i += 1
            if i >= len(lines):
                break
            sched_line = lines[i].strip()
            if sched_line.startswith("#") or not sched_line:
                i += 1
                continue
            parts = sched_line.split()
            sched = ""
            if parts and parts[0] == "@reboot":
                sched = "@reboot"
            elif len(parts) >= 7 and parts[5] == "root":
                sched = " ".join(parts[0:5])
            if name and sched:
                jobs.append({"name": name, "kind": kind, "schedule": sched})
            i += 1
        return jobs

    @staticmethod
    def _dash_parse_notify_running_ps(text: str) -> set[str]:
        out: set[str] = set()
        for line in (text or "").replace("\r", "").splitlines():
            if "--script-name" not in line:
                continue
            idx = line.find("--script-name")
            rest = line[idx + len("--script-name") :].lstrip()
            if not rest:
                continue
            if rest.startswith("'"):
                q = rest.find("'", 1)
                name = rest[1:q] if q > 0 else ""
            elif rest.startswith('"'):
                q = rest.find('"', 1)
                name = rest[1:q] if q > 0 else ""
            else:
                name = rest.split(None, 1)[0]
            name = (name or "").strip()
            if name:
                out.add(name)
        return out

    def _dash_cron_schedule_hint(self, sched: str) -> str:
        s = (sched or "").strip()
        if s == "@reboot":
            return self.t("dash.script_sched_reboot")
        p = s.split()
        if len(p) != 5:
            return ""
        m, h, dom, mon, dow = p
        try:
            if m.startswith("*/") and m[2:].isdigit() and h == dom == mon == dow == "*":
                return self.t("dash.script_sched_every_n_min", n=int(m[2:]))
            if m == h == dom == mon == dow == "*":
                try:
                    return self.t("cron.human.every_minute").strip()
                except Exception:
                    return ""
            if dom == mon == dow == "*" and "/" not in m and m.isdigit() and h.isdigit():
                return self.t("dash.script_sched_daily_at", h=int(h), m=int(m))
            if dom == mon == dow == "*" and "/" not in m and m.isdigit() and h == "*":
                return self.t("dash.script_sched_hourly_at", m=int(m))
        except (ValueError, TypeError):
            return ""
        return ""

    def _dash_refresh_script_job_rows(self, jobs: list[dict], running: set[str], docker_names: list[str]) -> None:
        inner = getattr(self, "dash_script_jobs_inner", None)
        cv = getattr(self, "dash_script_jobs_canvas", None)
        if inner is None or cv is None:
            return
        bg = getattr(self, "_dash_tile_bg", self.color_surface)
        dnames = {str(x).strip() for x in (docker_names or []) if str(x).strip()}
        rendered: list[tuple[str, str, str, str, bool]] = []
        for j in jobs:
            name = str(j.get("name") or "?").strip() or "?"
            kind = j.get("kind") or "host"
            sched = str(j.get("schedule") or "—").strip() or "—"
            if kind == "docker":
                kind_l = self.t("dash.script_job_kind_docker")
            elif kind == "backup":
                kind_l = self.t("dash.script_job_kind_backup")
            else:
                kind_l = self.t("dash.script_job_kind_host")
            hint = self._dash_cron_schedule_hint(sched)
            is_run = name in running
            if kind == "docker" and self._dash_script_job_container_name(name) in dnames:
                is_run = True
            rendered.append((name, kind_l, sched, hint, is_run))
        fp = (getattr(self, "ui_lang", ""), tuple(rendered))
        if getattr(inner, "_ug_dash_fp", None) == fp and inner.winfo_children():
            return
        for w in inner.winfo_children():
            w.destroy()
        if not rendered:
            tk.Label(
                inner,
                text=self.t("dash.script_jobs_empty"),
                bg=bg,
                fg=self.color_text_muted,
                font=("Segoe UI", 9),
                anchor="w",
                justify=tk.LEFT,
            ).pack(anchor="w", pady=2)
        else:
            run_fg = getattr(self, "color_user", "#059669")
            for name, kind_l, sched, hint, is_run in rendered:
                row = tk.Frame(inner, bg=bg)
                row.pack(fill=tk.X, pady=1)
                led = "●" if is_run else "○"
                led_fg = run_fg if is_run else self.color_text_muted
                tk.Label(row, text=led, bg=bg, fg=led_fg, font=("Segoe UI", 11)).pack(side=tk.LEFT, anchor="n", pady=0)
                mid = tk.Frame(row, bg=bg)
                mid.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(6, 0))
                tk.Label(
                    mid,
                    text=f"{name}  •  {kind_l}  •  {sched}",
                    bg=bg,
                    fg=self.color_text,
                    font=self.font_mono,
                    anchor="w",
                    justify=tk.LEFT,
                ).pack(anchor="w")
                sub_bits: list[str] = []
                if hint:
                    sub_bits.append(hint)
                if is_run:
                    sub_bits.append(self.t("dash.script_running_now"))
                if sub_bits:
                    tk.Label(
                        mid,
                        text="  •  ".join(sub_bits),
                        bg=bg,
                        fg=run_fg if is_run else self.color_text_muted,
                        font=("Segoe UI", 8),
                        anchor="w",
                        justify=tk.LEFT,
                    ).pack(anchor="w")
        inner._ug_dash_fp = fp
        inner.update_idletasks()
        bbox = cv.bbox("all")
        if bbox:
            cv.configure(scrollregion=bbox)
        self._dashboard_metrics_touch_scrollregion()

    def _dash_ugos_status_labels(self) -> dict[str, str]:
        lang = getattr(self, "ui_lang", "de")
        cached = getattr(self, "_dash_ugos_labels_cache", None)
        if isinstance(cached, tuple) and cached[0] == lang:
            return cached[1]
        labels = {
            "none": self.t("dash.ugos_none"),
            "pool_line": self.t("dash.ugos_pool_line"),
            "pool_line_used": self.t("dash.ugos_pool_line_used"),
            "pool_alloc_short": self.t("dash.ugos_pool_alloc_short"),
            "disk_line": self.t("dash.ugos_disk_line"),
            "disk_temp": self.t("dash.ugos_disk_temp"),
            "uptime": self.t("dash.ugos_uptime"),
            "serial": self.t("dash.ugos_serial"),
            "fan_line": self.t("dash.ugos_fan_line"),
            "net_warn": self.t("dash.ugos_net_warn"),
            "vol_line": self.t("dash.ugos_vol_line"),
        }
        for kind in ("disk", "pool", "volume"):
            for code in range(4):
                labels[f"{kind}_status_{code}"] = self.t(f"ugos.status.{kind}.{code}")
        for code in range(4):
            labels[f"volume_health_{code}"] = self.t(f"ugos.status.volume.{code}")
        self._dash_ugos_labels_cache = (lang, labels)
        return labels

    def _dash_ugos_pool_line(self, pool: dict) -> str:
        return format_pool_line_short(pool, self._dash_ugos_status_labels())

    def _dash_ugos_disk_line(self, disk: dict) -> str:
        return format_disk_line_short(disk, self._dash_ugos_status_labels())

    def _dash_refresh_ugos_storage_tile(self, snap: dict) -> None:
        pools_body = getattr(self, "dash_ugos_pools_body", None)
        disks_body = getattr(self, "dash_ugos_disks_body", None)
        if pools_body is None or disks_body is None:
            return
        tb = getattr(self, "_dash_tile_bg", self.color_surface)
        fg_val = getattr(self, "color_text", "#0f172a")
        fg_muted = getattr(self, "color_text_muted", "#64748b")
        lang = getattr(self, "ui_lang", "")
        if not snap.get("ugos_ok"):
            fp: tuple = (lang, False, self.t("dash.ugos_unavailable"))
        else:
            pools = [p for p in (snap.get("ugos_pools") or []) if isinstance(p, dict)]
            disks = [d for d in (snap.get("ugos_disks") or []) if isinstance(d, dict)]
            pool_lines = tuple(self._dash_ugos_pool_line(p) for p in pools[:8]) or (self.t("dash.ugos_none"),)
            disk_lines = tuple(self._dash_ugos_disk_line(d) for d in disks[:12]) or (self.t("dash.ugos_none"),)
            hdr_metrics = {
                "model": snap.get("ugos_model") or "",
                "sysinfo": snap.get("ugos_sysinfo") or {},
            }
            hdr = format_sysinfo_header(hdr_metrics, self._dash_ugos_status_labels())
            hdr_line = hdr.splitlines()[0] if hdr else str(snap.get("ugos_model") or "").strip()
            extra = format_dashboard_ugos_extra(snap, self._dash_ugos_status_labels())
            fp = (lang, True, pool_lines, disk_lines, hdr_line, extra)
        if getattr(pools_body, "_ug_dash_fp", None) == fp and pools_body.winfo_children():
            return

        for body in (pools_body, disks_body):
            for ch in body.winfo_children():
                ch.destroy()

        if not snap.get("ugos_ok"):
            tk.Label(
                pools_body,
                text=self.t("dash.ugos_none"),
                bg=tb,
                fg=fg_muted,
                font=("Segoe UI", 8),
                anchor="w",
            ).pack(anchor="w")
            tk.Label(
                disks_body,
                text=self.t("dash.ugos_none"),
                bg=tb,
                fg=fg_muted,
                font=("Segoe UI", 8),
                anchor="w",
            ).pack(anchor="w")
            st = getattr(self, "dash_ugos_status_lbl", None)
            if st is not None:
                st.config(text=self.t("dash.ugos_unavailable"), fg=fg_muted)
            ml = getattr(self, "dash_ugos_model_lbl", None)
            if ml is not None:
                ml.config(text="")
            xl = getattr(self, "dash_ugos_extra_lbl", None)
            if xl is not None:
                xl.config(text="")
            pools_body._ug_dash_fp = fp
            self._dashboard_metrics_touch_scrollregion()
            return

        pools = [p for p in (snap.get("ugos_pools") or []) if isinstance(p, dict)]
        disks = [d for d in (snap.get("ugos_disks") or []) if isinstance(d, dict)]
        if not pools:
            tk.Label(
                pools_body,
                text=self.t("dash.ugos_none"),
                bg=tb,
                fg=fg_muted,
                font=("Segoe UI", 8),
                anchor="w",
            ).pack(anchor="w")
        else:
            for p in pools[:8]:
                tk.Label(
                    pools_body,
                    text=self._dash_ugos_pool_line(p),
                    bg=tb,
                    fg=fg_val,
                    font=self.font_mono,
                    anchor="w",
                ).pack(anchor="w")

        if not disks:
            tk.Label(
                disks_body,
                text=self.t("dash.ugos_none"),
                bg=tb,
                fg=fg_muted,
                font=("Segoe UI", 8),
                anchor="w",
            ).pack(anchor="w")
        else:
            for d in disks[:12]:
                tk.Label(
                    disks_body,
                    text=self._dash_ugos_disk_line(d),
                    bg=tb,
                    fg=fg_val,
                    font=self.font_mono,
                    anchor="w",
                ).pack(anchor="w")

        hdr_metrics = {
            "model": snap.get("ugos_model") or "",
            "sysinfo": snap.get("ugos_sysinfo") or {},
        }
        hdr = format_sysinfo_header(hdr_metrics, self._dash_ugos_status_labels())
        ml = getattr(self, "dash_ugos_model_lbl", None)
        if ml is not None:
            ml.config(
                text=hdr.splitlines()[0] if hdr else str(snap.get("ugos_model") or "").strip()
            )
        xl = getattr(self, "dash_ugos_extra_lbl", None)
        if xl is not None:
            extra = format_dashboard_ugos_extra(snap, self._dash_ugos_status_labels())
            xl.config(text=extra)
        st = getattr(self, "dash_ugos_status_lbl", None)
        if st is not None:
            st.config(text="", fg=fg_muted)
        pools_body._ug_dash_fp = fp
        self._dashboard_metrics_touch_scrollregion()

    def start_dashboard_live(self, *, reset_fails: bool = True) -> None:
        lk = getattr(self, "_dash_live_lock", None)
        if lk is None:
            lk = threading.Lock()
            self._dash_live_lock = lk
        with lk:
            if self.is_monitoring:
                return
            if reset_fails:
                self._dash_live_fails = 0
            try:
                host = str(self.entry_ip.get() or "").strip()
                if not host:
                    return
                self._dash_live_host = host
                self._dash_live_password = self._get_effective_ssh_password()
                self._dash_live_connect = self._ssh_connect_kwargs(
                    timeout=5, banner_timeout=20, auth_timeout=20
                )
            except Exception:
                return
            self._dash_live_gen = int(getattr(self, "_dash_live_gen", 0) or 0) + 1
            generation = self._dash_live_gen
            self.is_monitoring = True
            threading.Thread(
                target=self.dashboard_monitor_loop, args=(generation,), daemon=True
            ).start()

    def stop_dashboard_live(self):
        self.is_monitoring = False

    def sync_dashboard_live_for_tab_index(self, tab_index: int) -> None:
        if tab_index == 1:
            self.start_dashboard_live()
        else:
            self.stop_dashboard_live()

    def toggle_monitor(self):
        """Früher: manueller Start/Stop — Live-Daten nur noch automatisch auf dem Dashboard."""

    def dashboard_monitor_loop(self, generation: int | None = None):
        ssh = None
        last_idle, last_total = 0, 0
        last_iface_counters: dict[str, tuple[int, int]] = {}
        try:
            host = str(getattr(self, "_dash_live_host", "") or "")
            connect_kwargs = getattr(self, "_dash_live_connect", None)
            live_password = str(getattr(self, "_dash_live_password", "") or "")
            if not host or not isinstance(connect_kwargs, dict):
                self.is_monitoring = False
                return
            pk = _paramiko()
            ssh = pk.SSHClient()
            self._prepare_ssh_client(ssh, host, connect_kwargs.get("port"))
            ssh.connect(host, **connect_kwargs)
            self._ssh_transport_keepalive(ssh)
            ri = getattr(self, "_nas_release_info", None) or {}
            if not (ri.get("os_version") or ri.get("pretty")):
                try:
                    os_raw = self._dash_ssh_sudo_bash_lc(
                        ssh,
                        "grep -E \"^(PRETTY_NAME|OS_VERSION|OS_IS_BETA)=\" /etc/os-release 2>/dev/null || true\n",
                        live_password,
                    )
                except Exception:
                    os_raw = ""
                try:
                    self.root.after(0, lambda t=os_raw: self._apply_nas_release_from_osrel_text(t))
                except Exception:
                    try:
                        self._apply_nas_release_from_osrel_text(os_raw)
                    except Exception:
                        pass
            cron_path = shlex.quote(getattr(self, "stable_cron_path", "/etc/cron.d/papa_jobs"))
            _remote_cpu_temp = """max=0
for z in /sys/class/thermal/thermal_zone*/temp; do
  [ ! -r "$z" ] && continue
  v=$(cat "$z" 2>/dev/null)
  case "$v" in
  ""|*[!0-9]*) continue ;;
  esac
  if [ "$v" -gt 1000 ]; then v=$((v/1000)); fi
  if [ "$v" -gt "$max" ] && [ "$v" -lt 200 ]; then max=$v; fi
done
for f in /sys/class/hwmon/hwmon*/temp*_input; do
  [ ! -r "$f" ] && continue
  case "$f" in
  *temp*_label*) continue ;;
  esac
  v=$(cat "$f" 2>/dev/null)
  case "$v" in
  ""|*[!0-9]*) continue ;;
  esac
  if [ "$v" -gt 3000 ]; then v=$((v/1000)); fi
  if [ "$v" -gt "$max" ] && [ "$v" -lt 200 ]; then max=$v; fi
done
echo "$max"
"""
            df_slow = (
                "df -P 2>/dev/null | tail -n +2\n"
                # UGOS: USB oft nicht in der globalen df-Liste; gezielt nachmounten + findmnt-Nachzug
                "[ -d /mnt/@usb ] && df -P /mnt/@usb 2>/dev/null | tail -n +2 || true\n"
                "for _ug_x in /mnt/@usb/*; do [ -e \"$_ug_x\" ] || continue; df -P \"$_ug_x\" 2>/dev/null | tail -n +2 || true; done\n"
                "PATH=/usr/bin:/bin:/usr/sbin:/sbin; "
                "command -v findmnt >/dev/null 2>&1 && findmnt -rn -o TARGET 2>/dev/null | "
                "while IFS= read -r _ug_m || [ -n \"$_ug_m\" ]; do "
                "[ -z \"$_ug_m\" ] && continue; "
                "case \"$_ug_m\" in /|/mnt/dm-*|/volume[0-9]) continue ;; esac; "
                "printf %s \"$_ug_m\" | grep -Eqi '@usb|volumeusb|/media/|/run/media/|[/][Uu]sb|removabledisk|externaldisk' || continue; "
                "df -P \"$_ug_m\" 2>/dev/null | tail -n +2 || true; "
                "done\n"
            )
            fan_tail = (
                "cat /proc/it86/fan 2>/dev/null || "
                "for f in /sys/class/hwmon/hwmon*/fan*_input; do "
                '[ -r "$f" ] && echo "$(basename "$f") $(cat "$f")"; done 2>/dev/null\n'
            )

            def _live_script(slow: bool) -> str:
                if slow:
                    df_body = df_slow
                    ipj_body = "PATH=/usr/sbin:/sbin:/usr/bin:/bin; ip -j addr 2>/dev/null || echo []\n"
                    rt_body = "PATH=/usr/sbin:/sbin:/usr/bin:/bin; ip -j route 2>/dev/null || echo []\n"
                    docker_body = "(docker ps --format '{{.Names}}' 2>/dev/null || true) | head -n 48\n"
                    script_body = (
                        "ps -ww -o args= -C python3 2>/dev/null | "
                        "grep -F -- 'ugreen_script_notify_runner.py --script-name' | head -n 40 || true\n"
                    )
                    cron_body = f"cat {cron_path} 2>/dev/null || true\n"
                else:
                    df_body = ipj_body = rt_body = docker_body = script_body = cron_body = "echo __UG_KEEP__\n"
                return (
                    "grep '^cpu ' /proc/stat | head -1\n"
                    "echo __UG_CPU_TEMP__\n"
                    f"{_remote_cpu_temp}"
                    "echo __UG_MEM__\n"
                    "free | grep Mem\n"
                    "echo __UG_DF__\n"
                    f"{df_body}"
                    "echo __UG_NET__\n"
                    "cat /proc/net/dev\n"
                    "echo __UG_IPJ__\n"
                    f"{ipj_body}"
                    "echo __UG_RT__\n"
                    f"{rt_body}"
                    "echo __UG_DOCKER__\n"
                    f"{docker_body}"
                    "echo __UG_SCRIPT_PS__\n"
                    f"{script_body}"
                    "echo __UG_CRON__\n"
                    f"{cron_body}"
                    "echo __UG_LOAD__\n"
                    "cat /proc/loadavg\n"
                    "echo __UG_FAN__\n"
                    f"{fan_tail}"
                )

            ugos_cache: dict | None = None
            ugos_tick = 0
            slow_keep = {3: "", 5: "[]\n", 6: "[]\n", 7: "", 8: "", 9: ""}
            last_net_mono = 0.0
            while self.is_monitoring and (
                generation is None or generation == getattr(self, "_dash_live_gen", generation)
            ):
                ugos_tick += 1
                do_slow = ugos_tick == 1 or ugos_tick % 5 == 0
                if ugos_tick == 1 or ugos_tick % 8 == 0:
                    if hasattr(self, "_ugos_api_fetch_dashboard_metrics"):
                        try:
                            ugos_cache = self._ugos_api_fetch_dashboard_metrics()
                        except Exception:
                            ugos_cache = None

                raw = self._dash_ssh_sudo_bash_lc(ssh, _live_script(do_slow), live_password)

                chunks: list[str] | None = []
                remainder = raw
                for sep in (
                    "__UG_CPU_TEMP__",
                    "__UG_MEM__",
                    "__UG_DF__",
                    "__UG_NET__",
                    "__UG_IPJ__",
                    "__UG_RT__",
                    "__UG_DOCKER__",
                    "__UG_SCRIPT_PS__",
                    "__UG_CRON__",
                    "__UG_LOAD__",
                    "__UG_FAN__",
                ):
                    if sep not in remainder:
                        chunks = None
                        break
                    head, remainder = remainder.split(sep, 1)
                    chunks.append(head)
                if chunks is not None:
                    chunks.append(remainder)

                if not chunks or len(chunks) < 12:
                    time.sleep(1)
                    continue
                for keep_idx in (3, 5, 6, 7, 8, 9):
                    if chunks[keep_idx].strip() == "__UG_KEEP__":
                        chunks[keep_idx] = slow_keep[keep_idx]
                    else:
                        slow_keep[keep_idx] = chunks[keep_idx]

                cpu_usage = ram_usage = None
                cpu_block = chunks[0]
                temp_block = chunks[1]
                mem_block = chunks[2]
                df_block = chunks[3]
                net_txt = chunks[4]
                ipj_blob = chunks[5]
                rt_blob = chunks[6]
                docker_txt = chunks[7]
                script_ps_txt = chunks[8]
                cron_txt = chunks[9]
                load_txt = chunks[10]
                fan_txt = chunks[11]

                cpu_lines = cpu_block.strip().splitlines()
                line0 = cpu_lines[0] if cpu_lines else ""
                if line0:
                    sp = line0.split()
                    if len(sp) >= 5:
                        nums = list(map(int, sp[1:]))
                        idle, total = nums[3], sum(nums)
                        diff_idle, diff_total = idle - last_idle, total - last_total
                        if diff_total > 0 and last_total > 0:
                            cpu_usage = 100 * (1 - diff_idle / diff_total)
                        last_idle, last_total = idle, total

                mem_toks = mem_block.strip().split()
                if len(mem_toks) >= 3:
                    try:
                        ram_usage = (int(mem_toks[2]) / max(1, int(mem_toks[1]))) * 100
                    except (ValueError, ZeroDivisionError):
                        ram_usage = None

                disk_lines_txt = df_block.strip()
                load_txt = load_txt.strip()
                disk_volumes = self._dash_collect_volume_metrics(disk_lines_txt)

                phys = self._dash_physical_iface_counters(net_txt)
                filt = self._dash_net_monitor_filter_ifaces()
                if filt is not None:
                    phys = {k: v for k, v in phys.items() if k in filt}
                info_by_if = self._dash_parse_ip_j_addr_forifaces(ipj_blob, phys)
                self._dash_merge_default_route_into_iface_info(info_by_if, rt_blob)
                net_iface_info = {k: dict(v) for k, v in info_by_if.items()}
                now_mono = time.monotonic()
                elapsed = (now_mono - last_net_mono) if last_net_mono else 0.0
                last_net_mono = now_mono
                net_ifaces_out: dict[str, dict[str, float | None]] = {}
                for ifn in phys:
                    rx_k, tx_k = phys[ifn]
                    pr = last_iface_counters.get(ifn)
                    rx_r = tx_r = thru = None
                    if pr is not None and elapsed >= 0.2:
                        rx_r = max(0.0, float(rx_k - pr[0])) / elapsed
                        tx_r = max(0.0, float(tx_k - pr[1])) / elapsed
                        thru = float(rx_r + tx_r)
                    last_iface_counters[ifn] = (rx_k, tx_k)
                    net_ifaces_out[ifn] = {
                        "rx_bps": rx_r,
                        "tx_bps": tx_r,
                        "through_bps": thru,
                    }

                docker_names = [
                    ln.strip()
                    for ln in docker_txt.replace("\r", "").splitlines()
                    if ln.strip()
                ]

                script_jobs = self._dash_parse_papa_jobs(cron_txt)
                script_running = self._dash_parse_notify_running_ps(script_ps_txt)

                load_human = ""
                la = load_txt.strip().split()
                if len(la) >= 3:
                    load_human = f"{la[0]}  {la[1]}  {la[2]}"

                fan_raw = fan_txt.strip()
                fan_pairs = self._dash_parse_fan_rpms(fan_raw)
                fan_lines: dict[str, str] = {}
                fh_bits: list[str] = []
                for dev in self._dash_fan_load_devices():
                    fid = str(dev.get("id") or "")
                    pick = self._dash_fan_display_pair_for_device(dev, fan_pairs)
                    line = self._dash_fan_pair_line(pick)
                    if fid:
                        fan_lines[fid] = line
                    if pick:
                        fh_bits.append(f"{pick[0]}: {pick[1]}")
                fan_human = " · ".join(fh_bits) if fh_bits else self._dash_fan_text_from_raw(fan_raw)
                fan_count = len(fan_pairs)
                cpu_temp_c = self._dash_parse_cpu_temp_c(temp_block.strip())

                snapshot = {
                    "cpu": cpu_usage,
                    "ram": ram_usage,
                    "load": load_human,
                    "cpu_temp_c": cpu_temp_c,
                    "fan_text": fan_human,
                    "fan_lines": dict(fan_lines),
                    "fan_count": fan_count,
                    "disk_volumes": [dict(v) for v in disk_volumes],
                    "net_ifaces": net_ifaces_out,
                    "net_iface_info": net_iface_info,
                    "docker_names": docker_names,
                    "script_jobs": script_jobs,
                    "script_running": sorted(script_running),
                    "ok": True,
                }
                snapshot = merge_dashboard_snapshots(snapshot, ugos_cache)
                scopy = dict(snapshot)
                self._dash_live_fails = 0
                self.root.after(0, lambda s=scopy: self._apply_dashboard_snapshot(s))
                time.sleep(1)

        except Exception:
            self.is_monitoring = False
            try:
                self.root.after(0, lambda: self._apply_dashboard_snapshot({"ok": False}))
            except Exception:
                pass
            fails = int(getattr(self, "_dash_live_fails", 0) or 0) + 1
            self._dash_live_fails = fails
            if fails <= 5:
                delay = min(15000, 2000 * fails)

                def _retry(n: int = fails) -> None:
                    try:
                        if not self.root.winfo_exists():
                            return
                        if int(self.notebook.index(self.notebook.select())) != 1:
                            return
                    except Exception:
                        return
                    self._dash_live_fails = n
                    self.start_dashboard_live(reset_fails=False)

                try:
                    self.root.after(delay, _retry)
                except Exception:
                    pass
        finally:
            if ssh is not None:
                try:
                    ssh.close()
                except Exception:
                    pass

    def _reset_monitor_btn(self):
        btn = getattr(self, "btn_monitor", None)
        if btn is None:
            return
        try:
            btn.set_text(self.t("sidebar.monitor_go"))
            btn.set_theme(self.color_btn_blue, "white")
        except tk.TclError:
            pass

    def _dashboard_metrics_touch_scrollregion(self) -> None:
        oc = getattr(self, "dashboard_metrics_canvas", None)
        if oc is None:
            return
        try:
            oc.update_idletasks()
            bb = oc.bbox("all")
            if bb:
                oc.configure(scrollregion=bb)
        except tk.TclError:
            pass

    def _dash_refresh_docker_rows(self, names: list[str]) -> None:
        led = getattr(self, "_dash_docker_led_fg", "#16a34a")
        inner = getattr(self, "dash_docker_inner", None)
        cv = getattr(self, "dash_docker_canvas", None)
        if inner is None or cv is None:
            return
        shown = tuple(sorted((str(n).strip() for n in names if str(n).strip()), key=str.lower))
        fp = (getattr(self, "ui_lang", ""), shown)
        if getattr(inner, "_ug_dash_fp", None) == fp and inner.winfo_children():
            return
        for w in inner.winfo_children():
            w.destroy()
        bg = getattr(self, "_dash_tile_bg", self.color_surface)
        if not shown:
            tk.Label(
                inner,
                text=self.t("dash.docker_empty"),
                bg=bg,
                fg=self.color_text_muted,
                font=("Segoe UI", 9),
                anchor="w",
            ).pack(anchor="w", pady=2)
        else:
            for nm in shown:
                row = tk.Frame(inner, bg=bg)
                row.pack(fill=tk.X, pady=1)
                tk.Label(row, text="●", bg=bg, fg=led, font=("Segoe UI", 11)).pack(
                    side=tk.LEFT, anchor="n", pady=0
                )
                tk.Label(
                    row,
                    text=nm,
                    bg=bg,
                    fg=self.color_text,
                    font=self.font_mono,
                    anchor="w",
                ).pack(side=tk.LEFT, padx=(6, 0))
        inner._ug_dash_fp = fp
        inner.update_idletasks()
        bbox = cv.bbox("all")
        if bbox:
            cv.configure(scrollregion=bbox)
        self._dashboard_metrics_touch_scrollregion()

    def _apply_dashboard_snapshot(self, snap: dict) -> None:
        if not snap.get("ok"):
            try:
                self.dash_status_lbl.config(text=self.t("dash.ssh_needed"))
                inner = getattr(self, "dash_docker_inner", None)
                cv = getattr(self, "dash_docker_canvas", None)
                bg_tile = getattr(self, "_dash_tile_bg", self.color_surface)
                if inner is not None:
                    for w in inner.winfo_children():
                        w.destroy()
                    tk.Label(
                        inner,
                        text=self.t("dash.ssh_needed"),
                        bg=bg_tile,
                        fg=self.color_text_muted,
                        font=("Segoe UI", 9),
                        anchor="w",
                    ).pack(anchor="w", pady=2)
                if cv is not None:
                    cv.update_idletasks()
                    bbox = cv.bbox("all")
                    if bbox:
                        cv.configure(scrollregion=bbox)
                sj_inner = getattr(self, "dash_script_jobs_inner", None)
                sj_cv = getattr(self, "dash_script_jobs_canvas", None)
                if sj_inner is not None:
                    for w in sj_inner.winfo_children():
                        w.destroy()
                    tk.Label(
                        sj_inner,
                        text=self.t("dash.ssh_needed"),
                        bg=bg_tile,
                        fg=self.color_text_muted,
                        font=("Segoe UI", 9),
                        anchor="w",
                    ).pack(anchor="w", pady=2)
                if sj_cv is not None:
                    sj_cv.update_idletasks()
                    sj_bb = sj_cv.bbox("all")
                    if sj_bb:
                        sj_cv.configure(scrollregion=sj_bb)
                dct = getattr(self, "dash_cpu_temp_lbl", None)
                if dct is not None:
                    dct.config(text="—", fg=self.color_text_muted)
                df1 = getattr(self, "dash_fan_lbl_1", None)
                if df1 is not None:
                    df1.config(text="—")
                df2 = getattr(self, "dash_fan_lbl_2", None)
                if df2 is not None:
                    df2.config(text="—")
                tiles = getattr(self, "_dash_fan_tiles", None) or {}
                for ent in tiles.values():
                    rpm_lb = ent.get("rpm_lbl")
                    st = ent.get("status")
                    if rpm_lb is not None:
                        try:
                            rpm_lb.config(text="—")
                        except tk.TclError:
                            pass
                    if st is not None:
                        try:
                            st.config(text="")
                        except tk.TclError:
                            pass
                for _ds in ("dash_fan_tile_status_1", "dash_fan_tile_status_2"):
                    dfs = getattr(self, _ds, None)
                    if dfs is not None:
                        dfs.config(text="")
                self._dashboard_metrics_touch_scrollregion()
            except (tk.TclError, AttributeError):
                pass
            return

        cpu_val = snap.get("cpu")
        ram_val = snap.get("ram")
        cpu_temp_snap = snap.get("cpu_temp_c")
        try:
            if cpu_val is not None:
                self.dash_cpu_spark.push(cpu_val)
                self.cpu_label.config(text=f"{int(cpu_val)}%")
            if ram_val is not None:
                self.dash_ram_spark.push(ram_val)
                self.ram_label.config(text=f"{int(ram_val)}%")
            dt_lbl = getattr(self, "dash_cpu_temp_lbl", None)
            if dt_lbl is not None:
                if isinstance(cpu_temp_snap, (int, float)):
                    dt_lbl.config(text=f"{float(cpu_temp_snap):.0f} °C", fg=self.color_text)
                else:
                    dt_lbl.config(text="—", fg=self.color_text_muted)
        except (tk.TclError, AttributeError):
            pass

        load_human = snap.get("load") or ""
        try:
            vol_rows = snap.get("disk_volumes")
            if vol_rows is not None and isinstance(vol_rows, list):
                dk = tuple(
                    str(r["path"])
                    for r in vol_rows
                    if isinstance(r, dict) and r.get("path") is not None
                )
                self._ensure_dashboard_disk_rows(dk)
                dsp = getattr(self, "_dash_disk_sparks", {})
                dcap = getattr(self, "_dash_disk_detail_labels", {})
                for r in vol_rows:
                    if not isinstance(r, dict):
                        continue
                    mp = r.get("path")
                    if mp is None:
                        continue
                    lb = dcap.get(mp)
                    if lb is not None:
                        try:
                            lb.config(text=self._dash_disk_volume_caption(r))
                        except (tk.TclError, AttributeError):
                            pass
                    pct = r.get("pct")
                    if pct is None:
                        continue
                    sp_w = dsp.get(str(mp))
                    if sp_w is not None:
                        try:
                            sp_w.push(float(pct))
                        except (TypeError, ValueError):
                            pass

            if load_human:
                self.dash_load_lbl.config(text=f'{self.t("dash.load")}: {load_human}')
            cap = self._dash_fan_ui_caption()
            na_fan = self._dash_fan_ui_na()
            fan_lines = snap.get("fan_lines") if isinstance(snap.get("fan_lines"), dict) else {}
            tiles = getattr(self, "_dash_fan_tiles", None) or {}
            for fid, ent in tiles.items():
                rpm_lb = ent.get("rpm_lbl")
                if rpm_lb is None:
                    continue
                line = fan_lines.get(fid) or ""
                try:
                    rpm_lb.config(text=f"{cap}: {line}" if line else f"{cap}: {na_fan}")
                except tk.TclError:
                    pass
            # Legacy fallback (falls alte Widgets noch existieren)
            devices = self._dash_fan_load_devices()
            l1 = (fan_lines.get(str(devices[0].get("id"))) if devices else "") or snap.get("fan_line_1") or ""
            l2 = snap.get("fan_line_2") or ""
            df1 = getattr(self, "dash_fan_lbl_1", None)
            if df1 is not None:
                df1.config(text=f"{cap}: {l1}" if l1 else f"{cap}: {na_fan}")
            df2 = getattr(self, "dash_fan_lbl_2", None)
            if df2 is not None:
                df2.config(text=f"{cap}: {l2}" if l2 else f"{cap}: {na_fan}")
            ninfo = snap.get("net_iface_info")
            if isinstance(ninfo, dict) and ninfo:
                self._dash_net_last_info = dict(ninfo)
                cb = getattr(self, "dash_net_iface_combo", None)
                if cb is not None:
                    keys_sorted = tuple(sorted(ninfo.keys(), key=lambda z: z.lower()))
                    try:
                        if getattr(self, "_dash_net_combo_keys", None) != keys_sorted:
                            self._dash_net_combo_keys = keys_sorted
                            cb.configure(values=keys_sorted)
                        want = self._dash_net_settings_dashboard_dict().get("net_detail_iface") or ""
                        cur = (cb.get() or "").strip()
                        target = ""
                        if want and want in ninfo:
                            target = want
                        elif cur and cur in ninfo:
                            target = cur
                        elif keys_sorted:
                            target = keys_sorted[0]
                        if target and cur != target:
                            cb.set(target)
                    except tk.TclError:
                        pass
                self._dash_net_refresh_config_display()
            nid = snap.get("net_ifaces")
            if isinstance(nid, dict):
                order = tuple(sorted(nid.keys(), key=lambda z: z.lower()))
                self._ensure_dashboard_net_rows(order)
                nsp = getattr(self, "_dash_net_sparks", {})
                for ifn, nm in nid.items():
                    thru = nm.get("through_bps") if isinstance(nm, dict) else None
                    if thru is not None and ifn in nsp:
                        try:
                            nsp[ifn].push(float(thru))
                        except (TypeError, ValueError):
                            pass

                ln: list[str] = []
                for ifn in order:
                    nm = nid[ifn]
                    if not isinstance(nm, dict):
                        continue
                    rx_a = nm.get("rx_bps")
                    tx_a = nm.get("tx_bps")
                    if rx_a is not None and tx_a is not None:
                        ln.append(
                            self.t(
                                "dash.net_line",
                                iface=ifn,
                                rx=self._dash_fmt_rate(float(rx_a)),
                                tx=self._dash_fmt_rate(float(tx_a)),
                            )
                        )
                    else:
                        ln.append(f"{ifn} — {self.t('dash.net_wait')}")
                if ln:
                    self.dash_net_lbl.config(text="\n".join(ln))
                else:
                    self.dash_net_lbl.config(text=self.t("dash.net_empty"))

            if snap.get("docker_names") is not None:
                self._dash_refresh_docker_rows(list(snap.get("docker_names") or []))

            jobs_snap = snap.get("script_jobs")
            if not isinstance(jobs_snap, list):
                jobs_snap = []
            rsnap = snap.get("script_running")
            run_set = set(rsnap) if isinstance(rsnap, list) else set()
            self._dash_refresh_script_job_rows(jobs_snap, run_set, list(snap.get("docker_names") or []))

            self._dash_refresh_ugos_storage_tile(snap)

            self.dash_status_lbl.config(text="")
        except (tk.TclError, AttributeError):
            pass

    def open_webcam_panel(self):
        existing = getattr(self, "_webcam_win", None)
        if existing is not None:
            try:
                if existing.winfo_exists():
                    existing.lift()
                    existing.focus_force()
                    return
            except Exception:
                pass

        win = tk.Toplevel(self.root)
        self._webcam_win = win
        win.title(self.t("webcam.title"))
        win.geometry("1120x700")
        win.minsize(860, 520)
        win.configure(bg=self.color_surface_alt)
        win.transient(self.root)

        main = tk.Frame(win, bg=self.color_surface_alt)
        main.pack(fill=tk.BOTH, expand=True, padx=12, pady=10)
        left = tk.Frame(main, bg=self.color_surface_alt)
        left.pack(side=tk.LEFT, fill=tk.Y)
        right = tk.Frame(main, bg=self.color_surface_alt)
        right.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(16, 0))

        box = tk.Frame(left, bg=self.color_surface, highlightbackground=self.color_border, highlightthickness=1, padx=10, pady=10)
        box.pack(fill=tk.Y, expand=False)
        tk.Label(box, text=self.t("webcam.settings"), bg=self.color_surface, fg=self.color_text, font=self.font_bold, anchor="w").pack(fill=tk.X, pady=(0, 8))

        row_dev = tk.Frame(box, bg=self.color_surface)
        row_dev.pack(fill=tk.X, pady=4)
        tk.Label(row_dev, text=self.t("webcam.device"), bg=self.color_surface, fg=self.color_text_muted).pack(side=tk.LEFT)
        combo_dev = ttk.Combobox(row_dev, state="readonly", width=36, font=self.font_base)
        combo_dev.pack(side=tk.LEFT, padx=(8, 8))
        self.create_modern_btn(row_dev, self.t("webcam.scan"), lambda: self._webcam_scan_devices(combo_dev), self.color_btn_blue, width=8).pack(side=tk.LEFT)

        row_rtsp = tk.Frame(box, bg=self.color_surface)
        row_rtsp.pack(fill=tk.X, pady=4)
        tk.Label(row_rtsp, text=self.t("webcam.rtsp_url"), bg=self.color_surface, fg=self.color_text_muted).pack(side=tk.LEFT)
        entry_rtsp = tk.Entry(row_rtsp, width=28, font=self.font_mono, bg=self.color_input_bg, fg=self.color_input_fg, insertbackground=self.color_input_fg, relief="flat", highlightbackground=self.color_border, highlightthickness=1)
        entry_rtsp.pack(side=tk.LEFT, padx=(8, 8), ipady=3)
        self.create_modern_btn(
            row_rtsp,
            self.t("webcam.add_rtsp"),
            lambda: self._webcam_add_rtsp_source(combo_dev, entry_rtsp),
            self.color_btn_secondary,
            width=10,
        ).pack(side=tk.LEFT)

        row_res = tk.Frame(box, bg=self.color_surface)
        row_res.pack(fill=tk.X, pady=4)
        tk.Label(row_res, text=self.t("webcam.resolution"), bg=self.color_surface, fg=self.color_text_muted).pack(side=tk.LEFT)
        combo_res = ttk.Combobox(row_res, state="readonly", width=16, font=self.font_base, values=("640x480", "1280x720", "1920x1080"))
        combo_res.pack(side=tk.LEFT, padx=(8, 8))
        combo_res.set("1280x720")
        tk.Label(row_res, text=self.t("webcam.fps_label"), bg=self.color_surface, fg=self.color_text_muted).pack(side=tk.LEFT, padx=(8, 4))
        entry_fps = tk.Entry(row_res, width=5, font=self.font_mono, bg=self.color_input_bg, fg=self.color_input_fg, insertbackground=self.color_input_fg, relief="flat", highlightbackground=self.color_border, highlightthickness=1)
        entry_fps.insert(0, "25")
        entry_fps.pack(side=tk.LEFT, ipady=3)

        row_ctl = tk.Frame(box, bg=self.color_surface)
        row_ctl.pack(fill=tk.X, pady=4)
        var_auto_exp = tk.BooleanVar(value=True)
        tk.Checkbutton(
            row_ctl,
            text=self.t("webcam.auto_exposure"),
            variable=var_auto_exp,
            bg=self.color_surface,
            fg=self.color_text,
            selectcolor=self.color_surface_alt,
            activebackground=self.color_surface,
            font=self.font_base,
        ).pack(side=tk.LEFT, padx=(0, 10))
        tk.Label(row_ctl, text=self.t("webcam.exposure"), bg=self.color_surface, fg=self.color_text_muted).pack(side=tk.LEFT)
        entry_exp = tk.Entry(row_ctl, width=6, font=self.font_mono, bg=self.color_input_bg, fg=self.color_input_fg, insertbackground=self.color_input_fg, relief="flat", highlightbackground=self.color_border, highlightthickness=1)
        entry_exp.insert(0, "800")
        entry_exp.pack(side=tk.LEFT, padx=(6, 8), ipady=3)
        tk.Label(row_ctl, text=self.t("webcam.gain"), bg=self.color_surface, fg=self.color_text_muted).pack(side=tk.LEFT)
        entry_gain = tk.Entry(row_ctl, width=5, font=self.font_mono, bg=self.color_input_bg, fg=self.color_input_fg, insertbackground=self.color_input_fg, relief="flat", highlightbackground=self.color_border, highlightthickness=1)
        entry_gain.insert(0, "40")
        entry_gain.pack(side=tk.LEFT, padx=(6, 8), ipady=3)
        tk.Label(row_ctl, text=self.t("webcam.power_line"), bg=self.color_surface, fg=self.color_text_muted).pack(side=tk.LEFT)
        combo_pl = ttk.Combobox(row_ctl, state="readonly", width=5, font=self.font_base, values=("50", "60"))
        combo_pl.set("50")
        combo_pl.pack(side=tk.LEFT, padx=(6, 0))

        row_dep = tk.Frame(box, bg=self.color_surface)
        row_dep.pack(fill=tk.X, pady=4)
        self.create_modern_btn(
            row_dep,
            self.t("webcam.check_tools"),
            lambda: self._webcam_check_dependencies(),
            self.color_btn_secondary,
            width=12,
        ).pack(side=tk.LEFT, padx=(0, 6))
        self._register_danger_rounded(
            self.create_modern_btn(
                row_dep,
                self.t("webcam.install_tools"),
                lambda: self._webcam_install_tools(),
                self.color_cron,
                width=12,
            )
        ).pack(side=tk.LEFT)

        row_profile = tk.Frame(box, bg=self.color_surface)
        row_profile.pack(fill=tk.X, pady=4)
        tk.Label(row_profile, text=self.t("webcam.quality_profile"), bg=self.color_surface, fg=self.color_text_muted).pack(side=tk.LEFT)
        combo_quality = ttk.Combobox(row_profile, state="readonly", width=12, font=self.font_base, values=("compatible", "hq", "space"))
        combo_quality.set("hq")
        combo_quality.pack(side=tk.LEFT, padx=(8, 10))
        var_motion = tk.BooleanVar(value=False)
        tk.Checkbutton(
            row_profile,
            text=self.t("webcam.motion_detection"),
            variable=var_motion,
            bg=self.color_surface,
            fg=self.color_text,
            selectcolor=self.color_surface_alt,
            activebackground=self.color_surface,
            font=self.font_base,
        ).pack(side=tk.LEFT, padx=(0, 8))
        tk.Label(row_profile, text=self.t("webcam.motion_wait"), bg=self.color_surface, fg=self.color_text_muted).pack(side=tk.LEFT)
        combo_motion_wait = ttk.Combobox(row_profile, state="readonly", width=4, font=self.font_base, values=tuple(str(i) for i in range(1, 11)))
        combo_motion_wait.set("2")
        combo_motion_wait.pack(side=tk.LEFT, padx=(6, 0))

        row_rotate = tk.Frame(box, bg=self.color_surface)
        row_rotate.pack(fill=tk.X, pady=4)
        tk.Label(row_rotate, text=self.t("webcam.keep_files"), bg=self.color_surface, fg=self.color_text_muted).pack(side=tk.LEFT)
        combo_keep = ttk.Combobox(row_rotate, state="readonly", width=5, font=self.font_base, values=("0", "10", "25", "50", "100", "250", "500"))
        combo_keep.set("100")
        combo_keep.pack(side=tk.LEFT, padx=(8, 8))
        self.create_modern_btn(
            row_rotate,
            self.t("webcam.preflight"),
            lambda: self._webcam_run_preflight(combo_dev, entry_dir),
            self.color_btn_blue,
            width=10,
        ).pack(side=tk.LEFT)
        self.create_modern_btn(
            row_rotate,
            self.t("webcam.selftest"),
            lambda: self._webcam_selftest(combo_dev, combo_res, entry_fps, entry_dir, var_auto_exp, entry_exp, entry_gain, combo_pl),
            self.color_user,
            width=10,
        ).pack(side=tk.LEFT, padx=(6, 0))

        row_dur = tk.Frame(box, bg=self.color_surface)
        row_dur.pack(fill=tk.X, pady=4)
        tk.Label(row_dur, text=self.t("webcam.duration_sec"), bg=self.color_surface, fg=self.color_text_muted).pack(side=tk.LEFT)
        days_vals = [f"{i:02d}" for i in range(0, 32)]
        hour_vals = [f"{i:02d}" for i in range(0, 24)]
        min_sec_vals = [f"{i:02d}" for i in range(0, 60)]
        combo_dur_secs = ttk.Combobox(row_dur, state="readonly", width=4, font=self.font_base, values=min_sec_vals)
        combo_dur_mins = ttk.Combobox(row_dur, state="readonly", width=4, font=self.font_base, values=min_sec_vals)
        combo_dur_hours = ttk.Combobox(row_dur, state="readonly", width=4, font=self.font_base, values=hour_vals)
        combo_dur_days = ttk.Combobox(row_dur, state="readonly", width=4, font=self.font_base, values=days_vals)
        combo_dur_secs.set("00")
        combo_dur_mins.set("01")
        combo_dur_hours.set("00")
        combo_dur_days.set("00")
        combo_dur_secs.pack(side=tk.LEFT, padx=(8, 2))
        tk.Label(row_dur, text=self.t("webcam.seconds_short"), bg=self.color_surface, fg=self.color_text_muted).pack(side=tk.LEFT, padx=(0, 6))
        combo_dur_mins.pack(side=tk.LEFT, padx=(0, 2))
        tk.Label(row_dur, text=self.t("webcam.minutes_short"), bg=self.color_surface, fg=self.color_text_muted).pack(side=tk.LEFT, padx=(0, 6))
        combo_dur_hours.pack(side=tk.LEFT, padx=(0, 2))
        tk.Label(row_dur, text=self.t("webcam.hours_short"), bg=self.color_surface, fg=self.color_text_muted).pack(side=tk.LEFT, padx=(0, 6))
        combo_dur_days.pack(side=tk.LEFT, padx=(0, 2))
        tk.Label(row_dur, text=self.t("webcam.days_short"), bg=self.color_surface, fg=self.color_text_muted).pack(side=tk.LEFT)

        row_time = tk.Frame(box, bg=self.color_surface)
        row_time.pack(fill=tk.X, pady=4)
        tk.Label(row_time, text=self.t("webcam.schedule_time"), bg=self.color_surface, fg=self.color_text_muted).pack(side=tk.LEFT)
        hours = [f"{i:02d}" for i in range(24)]
        mins = [f"{i:02d}" for i in range(60)]
        combo_h = ttk.Combobox(row_time, state="readonly", width=4, font=self.font_base, values=hours)
        combo_m = ttk.Combobox(row_time, state="readonly", width=4, font=self.font_base, values=mins)
        combo_h.set(time.strftime("%H"))
        combo_m.set(time.strftime("%M"))
        combo_h.pack(side=tk.LEFT, padx=(8, 2))
        tk.Label(row_time, text=":", bg=self.color_surface, fg=self.color_text).pack(side=tk.LEFT)
        combo_m.pack(side=tk.LEFT, padx=(2, 8))

        row_path = tk.Frame(box, bg=self.color_surface)
        row_path.pack(fill=tk.X, pady=4)
        tk.Label(row_path, text=self.t("webcam.save_dir"), bg=self.color_surface, fg=self.color_text_muted).pack(side=tk.LEFT)
        entry_dir = tk.Entry(row_path, width=34, font=self.font_mono, bg=self.color_input_bg, fg=self.color_input_fg, insertbackground=self.color_input_fg, relief="flat", highlightbackground=self.color_border, highlightthickness=1)
        entry_dir.insert(0, "/volume1/webcam")
        entry_dir.pack(side=tk.LEFT, padx=(8, 8), ipady=3)
        self.create_modern_btn(row_path, self.t("webcam.browse"), lambda: self._webcam_pick_folder_dialog(entry_dir), self.color_btn_secondary, width=8).pack(side=tk.LEFT)

        actions = tk.Frame(box, bg=self.color_surface)
        actions.pack(fill=tk.X, pady=(10, 2))
        self.create_modern_btn(actions, self.t("webcam.preview_start"), lambda: self._webcam_preview_start(combo_dev, combo_res, entry_fps, preview_lbl, var_auto_exp, entry_exp, entry_gain, combo_pl), self.color_btn_blue).pack(side=tk.LEFT, padx=(0, 6))
        self.create_modern_btn(actions, self.t("webcam.preview_stop"), self._webcam_preview_stop, self.color_btn_secondary).pack(side=tk.LEFT, padx=(0, 6))
        self.create_modern_btn(actions, self.t("webcam.record_now"), lambda: self._webcam_record_now(combo_dev, combo_res, entry_fps, combo_dur_days, combo_dur_hours, combo_dur_mins, combo_dur_secs, entry_dir, var_auto_exp, entry_exp, entry_gain, combo_pl, combo_quality, var_motion, combo_motion_wait, combo_keep), self.color_user).pack(side=tk.LEFT, padx=(0, 6))
        self._register_danger_rounded(
            self.create_modern_btn(actions, self.t("webcam.schedule_save"), lambda: self._webcam_save_schedule(combo_dev, combo_res, entry_fps, combo_dur_days, combo_dur_hours, combo_dur_mins, combo_dur_secs, combo_h, combo_m, entry_dir, var_auto_exp, entry_exp, entry_gain, combo_pl, combo_quality, var_motion, combo_motion_wait, combo_keep), self.color_cron)
        ).pack(side=tk.LEFT)

        right_box = tk.Frame(right, bg=self.color_surface, highlightbackground=self.color_border, highlightthickness=1, padx=10, pady=10)
        right_box.pack(fill=tk.BOTH, expand=True)
        status_var = tk.StringVar(value=self.t("webcam.status_idle"))
        tk.Label(right_box, textvariable=status_var, bg=self.color_surface, fg=self.color_text_muted, anchor="w").pack(fill=tk.X, pady=(0, 6))
        tk.Label(right_box, text=self.t("webcam.live_preview"), bg=self.color_surface, fg=self.color_text, font=self.font_bold, anchor="w").pack(fill=tk.X)
        preview_lbl = tk.Label(right_box, text=self.t("webcam.no_frame"), bg="#0b1220", fg="#93c5fd", width=72, height=22, anchor="center")
        preview_lbl.pack(fill=tk.BOTH, expand=True, pady=(8, 8))
        log = scrolledtext.ScrolledText(right_box, height=8, bg=self.color_log_bg, fg=self.color_log_fg, insertbackground=self.color_log_fg, font=self.font_mono, relief="flat")
        log.pack(fill=tk.X)

        win._webcam_preview_label = preview_lbl
        win._webcam_log = log
        win._webcam_status_var = status_var
        win._webcam_preview_stop = threading.Event()
        win._webcam_preview_thread = None
        self._webcam_source_map = {}
        self._webcam_manual_rtsp: list[WebcamSource] = []

        self._webcam_scan_devices(combo_dev)
        self._webcam_check_dependencies()

        def _on_close():
            self._webcam_preview_stop()
            try:
                win.destroy()
            except Exception:
                pass
            self._webcam_win = None

        win.protocol("WM_DELETE_WINDOW", _on_close)

    def _webcam_log(self, msg: str):
        w = getattr(self, "_webcam_win", None)
        if w is None or not w.winfo_exists():
            return
        t = getattr(w, "_webcam_log", None)
        if t is None:
            return
        t.insert(tk.END, msg.rstrip() + "\n")
        t.see(tk.END)

    def _webcam_status(self, msg: str):
        w = getattr(self, "_webcam_win", None)
        if w is None or not w.winfo_exists():
            return
        sv = getattr(w, "_webcam_status_var", None)
        if sv is None:
            return
        try:
            sv.set(msg)
        except Exception:
            pass

    def _webcam_selected_source(self, combo_dev) -> WebcamSource | None:
        label = (combo_dev.get() or "").strip()
        mapping = getattr(self, "_webcam_source_map", {}) or {}
        return source_from_combo_label(label, mapping)

    def _webcam_make_ugos_client(self) -> UgosApiClient | None:
        if not hasattr(self, "_ugos_api_credentials"):
            return None
        host, user, pw = self._ugos_api_credentials()
        if not host or not user or not (pw or "").strip():
            return None
        opts = self._ugos_api_settings()
        return UgosApiClient(
            host=host,
            port=opts["port"],
            username=user,
            password=pw,
            use_https=opts["use_https"],
            verify_ssl=opts["verify_ssl"],
        )

    def _webcam_resolve_stream_url(self, src: WebcamSource | None) -> str:
        if src is None or src.kind != "ugos":
            return ""
        cached = str(src.meta.get("live_url") or "").strip()
        if cached:
            return cached
        client = self._webcam_make_ugos_client()
        if client is None:
            raise UgosApiError(self.t("webcam.ugos_api_missing"))
        ugos_id = src.meta.get("ugos_id")
        resp = client.fetch_surveillance_live_url(ugos_id, multi_screen=0)
        url = extract_live_url(resp)
        if not url:
            raise UgosApiError(self.t("webcam.stream_url_missing"))
        src.meta["live_url"] = url
        return url

    def _webcam_scan_usb_sources(self) -> list[WebcamSource]:
        out = self.run_ssh_cmd(usb_scan_shell(), True, update_status=False) or ""
        return parse_usb_scan_output(str(out))

    def _webcam_scan_ugos_sources(self) -> list[WebcamSource]:
        client = self._webcam_make_ugos_client()
        if client is None:
            return []
        try:
            resp = client.fetch_surveillance_cameras()
            return parse_ugos_cameras_response(resp)
        except UgosApiError as e:
            self._webcam_log(f"⚠️ {self.t('webcam.ugos_scan_failed')}: {e}")
            return []

    def _webcam_apply_source_list(self, combo_dev, sources: list[WebcamSource]) -> None:
        labels: list[str] = []
        mapping: dict[str, WebcamSource] = {}
        for src in sources:
            if src.label in mapping:
                continue
            labels.append(src.label)
            mapping[src.label] = src
        self._webcam_source_map = mapping
        combo_dev["values"] = labels
        if labels:
            combo_dev.set(labels[0])
            usb_n = sum(1 for s in sources if s.kind == "usb")
            ip_n = sum(1 for s in sources if s.kind == "ugos")
            rtsp_n = sum(1 for s in sources if s.kind == "rtsp")
            self._webcam_log(
                self.t("webcam.scan_summary").format(usb=usb_n, ip=ip_n, rtsp=rtsp_n, total=len(labels))
            )
        else:
            combo_dev.set("")
            self._webcam_log(f"⚠️ {self.t('webcam.no_devices')}")

    def _webcam_add_rtsp_source(self, combo_dev, entry_rtsp):
        src = make_rtsp_source((entry_rtsp.get() or "").strip())
        if src is None:
            messagebox.showwarning(self.t("webcam.title"), self.t("webcam.rtsp_invalid"), parent=getattr(self, "root", None))
            return
        manual = getattr(self, "_webcam_manual_rtsp", []) or []
        if not any(s.key == src.key for s in manual):
            manual.append(src)
        self._webcam_manual_rtsp = manual
        entry_rtsp.delete(0, tk.END)
        sources = self._webcam_scan_usb_sources() + self._webcam_scan_ugos_sources() + manual
        self._webcam_apply_source_list(combo_dev, sources)
        combo_dev.set(src.label)
        self._webcam_log(f"✅ {self.t('webcam.rtsp_added')}: {src.label}")

    def _webcam_scan_devices(self, combo_dev):
        self._webcam_log(self.t("webcam.scan_running"))

        def worker():
            usb = self._webcam_scan_usb_sources()
            ugos = self._webcam_scan_ugos_sources()
            manual = list(getattr(self, "_webcam_manual_rtsp", []) or [])
            sources = usb + ugos + manual

            def apply():
                self._webcam_apply_source_list(combo_dev, sources)

            self.root.after(0, apply)

        threading.Thread(target=worker, daemon=True).start()

    def _webcam_pick_folder_dialog(self, target_entry):
        start = (target_entry.get() or "").strip() or "/volume1"
        w = tk.Toplevel(self.root)
        w.title(self.t("webcam.pick_prompt"))
        w.geometry("640x420")
        w.configure(bg=self.color_surface_alt)
        w.transient(self.root)
        cur = tk.StringVar(value=start)
        tk.Label(w, textvariable=cur, bg=self.color_surface_alt, fg=self.color_text_muted, anchor="w").pack(fill=tk.X, padx=10, pady=(10, 4))
        lb_wrap = tk.Frame(w, bg=self.color_surface_alt)
        lb_wrap.pack(fill=tk.BOTH, expand=True, padx=10, pady=6)
        lb = tk.Listbox(lb_wrap, font=self.font_mono, bg=self.color_surface, fg=self.color_text, selectbackground=self.color_selected_bg, selectforeground=self.color_selected_fg)
        lb.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        ysb = ttk.Scrollbar(lb_wrap, orient="vertical", command=lb.yview)
        ysb.pack(side=tk.RIGHT, fill=tk.Y)
        lb.configure(yscrollcommand=ysb.set)

        def load_dir(path):
            p = path or "/"
            out = self.run_ssh_cmd(f"ls -1p {shlex.quote(p)} 2>/dev/null", True)
            lb.delete(0, tk.END)
            # At root level, show NAS volumes first to avoid confusion.
            if p == "/":
                vols = self.run_ssh_cmd("ls -1d /volume* 2>/dev/null", True)
                for v in (vols or "").splitlines():
                    vv = (v or "").strip()
                    if vv.startswith("/volume"):
                        lb.insert(tk.END, vv)
            if p not in ("/", ""):
                lb.insert(tk.END, "..")
            for line in (out or "").splitlines():
                n = (line or "").strip()
                if not n.endswith("/"):
                    continue
                name = n.rstrip("/")
                if p == "/":
                    # Hide system root folders and only expose NAS data volumes.
                    continue
                lb.insert(tk.END, name)
            cur.set(p)

        def open_sel(_e=None):
            sel = lb.curselection()
            if not sel:
                return
            name = lb.get(sel[0]).strip()
            p = cur.get().strip() or "/"
            if name == "..":
                np = posixpath.dirname(p.rstrip("/")) or "/"
            elif name.startswith("/"):
                np = name
            else:
                np = posixpath.join(p, name).replace("//", "/")
            load_dir(np)

        def choose_here():
            target_entry.delete(0, tk.END)
            target_entry.insert(0, cur.get().strip() or "/")
            w.destroy()

        btns = tk.Frame(w, bg=self.color_surface_alt)
        btns.pack(fill=tk.X, padx=10, pady=(0, 10))
        self.create_modern_btn(btns, self.t("webcam.open"), open_sel, self.color_btn_blue, width=8).pack(side=tk.LEFT, padx=(0, 6))
        self.create_modern_btn(btns, self.t("webcam.select_this"), choose_here, self.color_user, width=12).pack(side=tk.LEFT, padx=(0, 6))
        self.create_modern_btn(btns, self.t("docker.wizard.btn_close"), w.destroy, self.color_btn_secondary, width=8).pack(side=tk.RIGHT)

        lb.bind("<Double-1>", open_sel)
        # Always start at root so /volume* is immediately visible.
        load_dir("/")

    def _webcam_controls_from_ui(self, var_auto_exp, entry_exp, entry_gain, combo_pl):
        return {
            "auto_exposure": bool(var_auto_exp.get()),
            "exposure": (entry_exp.get() or "800").strip(),
            "gain": (entry_gain.get() or "40").strip(),
            "power_line": (combo_pl.get() or "50").strip(),
        }

    def _webcam_controls_cmd(self, dev: str, ctl: dict) -> str:
        qd = shlex.quote(dev)
        pl = "1" if str(ctl.get("power_line", "50")) == "50" else "2"
        parts = [f"v4l2-ctl -d {qd} -c power_line_frequency={pl}"]
        if ctl.get("auto_exposure"):
            parts.append(f"v4l2-ctl -d {qd} -c auto_exposure=3")
        else:
            exp = re.sub(r"[^0-9]", "", str(ctl.get("exposure", "800"))) or "800"
            gain = re.sub(r"[^0-9]", "", str(ctl.get("gain", "40"))) or "40"
            parts.append(f"v4l2-ctl -d {qd} -c auto_exposure=1")
            parts.append(f"v4l2-ctl -d {qd} -c exposure_time_absolute={exp}")
            parts.append(f"v4l2-ctl -d {qd} -c gain={gain}")
            parts.append(f"v4l2-ctl -d {qd} -c white_balance_automatic=0")
            parts.append(f"v4l2-ctl -d {qd} -c white_balance_temperature=4650")
        return " ; ".join(parts)

    def _webcam_duration_to_seconds(self, combo_days, combo_hours, combo_mins, combo_secs) -> str:
        try:
            d = int((combo_days.get() or "0").strip())
        except Exception:
            d = 0
        try:
            h = int((combo_hours.get() or "0").strip())
        except Exception:
            h = 0
        try:
            m = int((combo_mins.get() or "0").strip())
        except Exception:
            m = 0
        try:
            s = int((combo_secs.get() or "0").strip())
        except Exception:
            s = 0
        total = max(1, (d * 86400) + (h * 3600) + (m * 60) + s)
        return str(total)

    def _webcam_profile_codec_snippet(self, profile: str) -> str:
        p = (profile or "hq").strip().lower()
        if p == "space":
            return (
                "if /usr/bin/ffmpeg -hide_banner -encoders 2>/dev/null | grep -q 'libx265'; "
                "then CODEC='-c:v libx265 -preset medium -crf 28 -pix_fmt yuv420p'; "
                "elif /usr/bin/ffmpeg -hide_banner -encoders 2>/dev/null | grep -q 'libx264'; "
                "then CODEC='-c:v libx264 -preset medium -crf 24 -pix_fmt yuv420p'; "
                "else CODEC='-c:v mpeg4 -q:v 6'; fi"
            )
        if p == "compatible":
            return (
                "if /usr/bin/ffmpeg -hide_banner -encoders 2>/dev/null | grep -q 'libx264'; "
                "then CODEC='-c:v libx264 -preset veryfast -crf 23 -pix_fmt yuv420p'; "
                "else CODEC='-c:v mpeg4 -q:v 5'; fi"
            )
        return (
            "if /usr/bin/ffmpeg -hide_banner -encoders 2>/dev/null | grep -q 'libx264'; "
            "then CODEC='-c:v libx264 -preset slow -crf 18 -pix_fmt yuv420p'; "
            "else CODEC='-c:v mpeg4 -q:v 4'; fi"
        )

    def _webcam_secret_input(self, src: WebcamSource, stream_url: str, save_dir: str) -> str | None:
        """Stage an RTSP URL that contains a password into a mode-600 ffconcat file."""
        if src.kind == "usb":
            return None
        url = (stream_url or "").strip() or str(src.meta.get("url") or src.meta.get("rtsp_url") or "")
        if not stream_has_userinfo(url):
            return None
        folder = (save_dir or "/tmp").strip().rstrip("/") or "/tmp"
        path = folder + "/.ugna-stream.ffconcat"
        auth = self._ssh_auth_payload()
        ok, err = self._ssh_mgr.write_remote_file_user(
            self.entry_ip.get(),
            self.entry_user.get(),
            self._get_effective_ssh_password(),
            ffconcat_document(url).encode("utf-8"),
            path,
            chmod_mode="600",
            ssh_port=auth["ssh_port"],
            ssh_use_key=auth["ssh_use_key"],
            ssh_key_path=auth["ssh_key_path"],
            ssh_key_passphrase=auth["ssh_key_passphrase"],
        )
        if not ok:
            raise ValueError(err or "stream file")
        return ffmpeg_input_via_concat(path)

    def _webcam_preflight(self, src: WebcamSource, save_dir: str, *, stream_url: str = "") -> dict:
        try:
            staged = self._webcam_secret_input(src, stream_url, save_dir)
        except ValueError as exc:
            return {"ok_user": False, "ok_root": False, "msg": str(exc)}
        cmd = preflight_shell(src, save_dir, stream_url=stream_url, probe_input=staged or "")
        out = self.run_ssh_cmd(cmd, False, update_status=False) or ""
        out_root = self.run_ssh_cmd(cmd, True, update_status=False) or ""
        return parse_preflight_output(str(out), str(out_root), network=src.kind != "usb")

    def _webcam_run_preflight(self, combo_dev, entry_dir):
        src = self._webcam_selected_source(combo_dev)
        if src is None:
            messagebox.showwarning(self.t("webcam.title"), self.t("webcam.pick_device"))
            return
        save_dir = (entry_dir.get() or "/volume1/webcam").strip()
        stream_url = ""
        try:
            if src.kind == "ugos":
                self._webcam_log(self.t("webcam.resolving_stream"))
                stream_url = self._webcam_resolve_stream_url(src)
        except UgosApiError as e:
            self._webcam_status(self.t("webcam.status_preflight_fail"))
            self._webcam_log(f"❌ {e}")
            return
        pf = self._webcam_preflight(src, save_dir, stream_url=stream_url)
        if pf.get("ok_user"):
            self._webcam_status(self.t("webcam.status_preflight_ok"))
            self._webcam_log(f"✅ Preflight OK: {pf.get('msg','')}")
        elif pf.get("ok_root"):
            self._webcam_status(self.t("webcam.status_preflight_ok"))
            self._webcam_log(f"⚠️ Preflight: user has no write access, but root can write (scheduled jobs should work): {pf.get('msg','')}")
        else:
            self._webcam_status(self.t("webcam.status_preflight_fail"))
            self._webcam_log(f"❌ Preflight failed: {pf.get('msg','')}")

    def _webcam_selftest(self, combo_dev, combo_res, entry_fps, entry_dir, var_auto_exp, entry_exp, entry_gain, combo_pl):
        src = self._webcam_selected_source(combo_dev)
        if src is None:
            messagebox.showwarning(self.t("webcam.title"), self.t("webcam.pick_device"))
            return
        res = (combo_res.get() or "1280x720").strip()
        fps = (entry_fps.get() or "25").strip()
        save_dir = (entry_dir.get() or "/volume1/webcam").strip()
        stream_url = ""
        try:
            if src.kind == "ugos":
                self._webcam_log(self.t("webcam.resolving_stream"))
                stream_url = self._webcam_resolve_stream_url(src)
        except UgosApiError as e:
            self._webcam_status(self.t("webcam.status_selftest_fail"))
            self._webcam_log(f"❌ {e}")
            return
        pf = self._webcam_preflight(src, save_dir, stream_url=stream_url)
        if not (pf.get("ok_user") or pf.get("ok_root")):
            self._webcam_status(self.t("webcam.status_selftest_fail"))
            self._webcam_log(f"❌ Selftest preflight failed: {pf.get('msg','')}")
            return
        use_sudo = not bool(pf.get("ok_user")) and bool(pf.get("ok_root"))
        if use_sudo:
            self._webcam_log("ℹ️ Selftest uses root write access for target folder.")
        ctl = self._webcam_controls_from_ui(var_auto_exp, entry_exp, entry_gain, combo_pl)
        self._webcam_preview_stop()
        self._webcam_status(self.t("webcam.status_selftest_running"))
        self._webcam_log(f"🧪 Webcam selftest started: {src.label} @ {res} {fps}fps")

        qdir = shlex.quote(save_dir.rstrip("/"))
        qfps = shlex.quote(fps)
        pre = ""
        if is_usb_source(src):
            pre = self._webcam_controls_cmd(str(src.meta.get("dev") or ""), ctl) + " >/dev/null 2>&1 ; "
        try:
            staged = self._webcam_secret_input(src, stream_url, save_dir)
            ff_in = staged or build_ffmpeg_input(src, fps=fps, res=res, stream_url=stream_url)
        except ValueError as e:
            self._webcam_status(self.t("webcam.status_selftest_fail"))
            self._webcam_log(f"❌ {e}")
            return
        codec = self._webcam_profile_codec_snippet("compatible")
        test_cmd = (
            f"mkdir -p {qdir} && "
            f"{codec} && "
            f"TS=$(date +\\%Y\\%m\\%d_\\%H\\%M\\%S) && "
            f"OUT={qdir}/webcam_selftest_$TS.mp4 && "
            f"{pre}"
            f"/usr/bin/ffmpeg -hide_banner -loglevel error {ff_in} -t 3 $CODEC \"$OUT\"; RC=$?; "
            "if [ $RC -ne 0 ]; then echo '__SELFTEST_FAIL__record'; exit $RC; fi; "
            "SZ=$(wc -c < \"$OUT\" 2>/dev/null || echo 0); "
            "if [ \"$SZ\" -lt 50000 ]; then echo '__SELFTEST_FAIL__size'; exit 7; fi; "
            "echo \"__SELFTEST_OK__$OUT\""
        )

        def worker():
            out = self.run_ssh_cmd(test_cmd + " 2>&1", use_sudo, update_status=False)
            txt = str(out or "")
            ok_path = ""
            for line in txt.splitlines():
                if line.startswith("__SELFTEST_OK__"):
                    ok_path = line.replace("__SELFTEST_OK__", "", 1).strip()
                    break
            if ok_path:
                self.root.after(0, lambda p=ok_path: self._webcam_status(f"{self.t('webcam.status_selftest_ok')} {p}"))
                self.root.after(0, lambda p=ok_path: self._webcam_log(f"✅ Selftest OK: {p}"))
            else:
                self.root.after(0, lambda: self._webcam_status(self.t("webcam.status_selftest_fail")))
                self.root.after(0, lambda: self._webcam_log(txt or "❌ Selftest failed."))

        threading.Thread(target=worker, daemon=True).start()

    def _webcam_check_dependencies(self):
        out = self.run_ssh_cmd("command -v ffmpeg >/dev/null 2>&1 && echo FFMPEG=1 || echo FFMPEG=0; command -v v4l2-ctl >/dev/null 2>&1 && echo V4L2=1 || echo V4L2=0", True, update_status=False)
        ff = "FFMPEG=1" in out
        v4 = "V4L2=1" in out
        self._webcam_log(f"{'✅' if ff else '⚠️'} ffmpeg: {'ok' if ff else 'missing'}")
        self._webcam_log(f"{'✅' if v4 else '⚠️'} v4l2-ctl: {'ok' if v4 else 'missing'}")
        if not ff:
            self._webcam_log("❌ Recording needs ffmpeg installed on NAS.")
        if not v4:
            self._webcam_log("ℹ️ Camera controls need v4l-utils (v4l2-ctl).")

    def _webcam_install_tools(self):
        if not self._danger_gate():
            return
        if not messagebox.askyesno(self.t("webcam.title"), self.t("webcam.install_confirm")):
            return
        self._webcam_log("⏳ Installing webcam tools via apt-get (ffmpeg, v4l-utils)...")
        def worker():
            out = self.run_ssh_cmd("apt-get update && apt-get install -y ffmpeg v4l-utils", True, update_status=False)
            self.root.after(0, lambda: self._webcam_log(out or "(no output)"))
            self.root.after(0, self._webcam_check_dependencies)
        threading.Thread(target=worker, daemon=True).start()

    def _webcam_preview_stop(self):
        w = getattr(self, "_webcam_win", None)
        if w is None:
            return
        ev = getattr(w, "_webcam_preview_stop", None)
        if ev is not None:
            ev.set()
        th = getattr(w, "_webcam_preview_thread", None)
        if th is not None and th.is_alive():
            th.join(timeout=2.5)
        w._webcam_preview_thread = None
        lbl = getattr(w, "_webcam_preview_label", None)
        try:
            if lbl is not None and lbl.winfo_exists():
                lbl.configure(image="", text=self.t("webcam.no_frame"))
                lbl.image = None
        except Exception:
            pass
        self._webcam_log("⏹️ Live preview stopped.")

    def _webcam_preview_start(self, combo_dev, combo_res, entry_fps, preview_lbl, var_auto_exp, entry_exp, entry_gain, combo_pl):
        src = self._webcam_selected_source(combo_dev)
        if src is None:
            messagebox.showwarning(self.t("webcam.title"), self.t("webcam.pick_device"))
            return
        res = (combo_res.get() or "1280x720").strip()
        fps = (entry_fps.get() or "25").strip()
        ctl = self._webcam_controls_from_ui(var_auto_exp, entry_exp, entry_gain, combo_pl)
        stream_url = ""
        try:
            if src.kind == "ugos":
                self._webcam_log(self.t("webcam.resolving_stream"))
                stream_url = self._webcam_resolve_stream_url(src)
            staged = self._webcam_secret_input(src, stream_url, "/tmp")
            ff_in = staged or build_ffmpeg_input(src, fps=fps, res=res, stream_url=stream_url)
        except (UgosApiError, ValueError) as e:
            messagebox.showwarning(self.t("webcam.title"), str(e))
            return
        try:
            preview_host = self.entry_ip.get().strip()
            preview_connect = self._ssh_connect_kwargs(timeout=25, banner_timeout=45, auth_timeout=45)
        except Exception as e:
            messagebox.showwarning(self.t("webcam.title"), str(e))
            return
        if not preview_host:
            messagebox.showwarning(self.t("webcam.title"), self.t("dash.ssh_needed"))
            return
        self._webcam_preview_stop()
        w = getattr(self, "_webcam_win", None)
        if w is None:
            return
        w._webcam_preview_stop = threading.Event()
        stop_ev = w._webcam_preview_stop
        self._webcam_log(f"▶️ Live preview start: {src.label} @ {res} {fps}fps")
        usb_dev = str(src.meta.get("dev") or "") if is_usb_source(src) else ""

        def worker():
            pk = _paramiko()
            ssh = None
            while not stop_ev.is_set():
                if ssh is None:
                    ssh = pk.SSHClient()
                    self._prepare_ssh_client(ssh, preview_host, preview_connect.get("port"))
                    try:
                        ssh.connect(preview_host, **preview_connect)
                        self._ssh_transport_keepalive(ssh)
                    except Exception as e:
                        self.root.after(0, lambda m=str(e): self._webcam_log(f"⚠️ Preview error: {m}"))
                        try:
                            ssh.close()
                        except Exception:
                            pass
                        ssh = None
                        time.sleep(1.5)
                        continue
                try:
                    pre = ""
                    if usb_dev:
                        pre = self._webcam_controls_cmd(usb_dev, ctl) + " >/dev/null 2>&1 ; "
                    cmd = (
                        f"{pre}"
                        f"ffmpeg -hide_banner -loglevel error {ff_in} -frames:v 1 "
                        f"-f image2pipe -vcodec mjpeg -"
                    )
                    _stdin, stdout, _stderr = ssh.exec_command(cmd)
                    data = stdout.read()
                    if data:
                        def apply(frame_bytes=data):
                            try:
                                if not preview_lbl.winfo_exists():
                                    return
                                img = Image.open(io.BytesIO(frame_bytes))
                                img = img.resize((640, 360))
                                ph = ImageTk.PhotoImage(img)
                                preview_lbl.configure(image=ph, text="")
                                preview_lbl.image = ph
                            except Exception as e:
                                self._webcam_log(f"⚠️ Preview frame decode error: {e}")

                        self.root.after(0, apply)
                except Exception as e:
                    self.root.after(0, lambda m=str(e): self._webcam_log(f"⚠️ Preview error: {m}"))
                    try:
                        ssh.close()
                    except Exception:
                        pass
                    ssh = None
                    time.sleep(1.5)
                    continue
                time.sleep(0.8)
            try:
                if ssh is not None:
                    ssh.close()
            except Exception:
                pass

        t = threading.Thread(target=worker, daemon=True)
        w._webcam_preview_thread = t
        t.start()

    def _webcam_record_cmd(
        self,
        src: WebcamSource,
        res: str,
        fps: str,
        dur: str,
        save_dir: str,
        ctl: dict,
        quality_profile: str,
        motion_enabled: bool,
        motion_wait: str,
        keep_files: str,
        *,
        stream_url: str = "",
    ) -> str:
        qdir = shlex.quote(save_dir.rstrip("/"))
        qdur = shlex.quote(dur)
        staged = self._webcam_secret_input(src, stream_url, save_dir)
        ff_in = staged or build_ffmpeg_input(src, fps=fps, res=res, stream_url=stream_url)
        pre = ""
        if is_usb_source(src):
            pre = self._webcam_controls_cmd(str(src.meta.get("dev") or ""), ctl) + " >/dev/null 2>&1 ; "
        enc = self._webcam_profile_codec_snippet(quality_profile)
        mw = re.sub(r"[^0-9]", "", str(motion_wait or "2")) or "2"
        keep = re.sub(r"[^0-9]", "", str(keep_files or "0")) or "0"
        probe_in = build_ffmpeg_probe_input(src, stream_url=stream_url)
        motion = ""
        if motion_enabled:
            motion = (
                f"H1=$(/usr/bin/ffmpeg -hide_banner -loglevel error {probe_in} -frames:v 1 -f md5 - 2>/dev/null | awk -F= 'END{{print $2}}'); "
                f"sleep {shlex.quote(mw)}; "
                f"H2=$(/usr/bin/ffmpeg -hide_banner -loglevel error {probe_in} -frames:v 1 -f md5 - 2>/dev/null | awk -F= 'END{{print $2}}'); "
                "if [ -n \"$H1\" ] && [ \"$H1\" = \"$H2\" ]; then echo '__WEBCAM_NO_MOTION__'; exit 3; fi; "
            )
        return (
            f"mkdir -p {qdir} && "
            f"{enc} && "
            f"TS=$(date +\\%Y\\%m\\%d_\\%H\\%M\\%S) && "
            f"OUT={qdir}/webcam_$TS.mp4 && "
            f"{pre}"
            f"{motion}"
            f"/usr/bin/ffmpeg -hide_banner -loglevel error {ff_in} -t {qdur} $CODEC \"$OUT\"; RC=$?; "
            "if [ $RC -eq 0 ]; then echo \"__WEBCAM_OUT__$OUT\"; fi; "
            f"if [ $RC -eq 0 ] && [ {keep} -gt 0 ]; then (cd {qdir} && ls -1t webcam_*.mp4 2>/dev/null | tail -n +$(({keep}+1)) | xargs -r rm -f); fi; "
            "exit $RC"
        )

    def _webcam_record_now(self, combo_dev, combo_res, entry_fps, combo_dur_days, combo_dur_hours, combo_dur_mins, combo_dur_secs, entry_dir, var_auto_exp, entry_exp, entry_gain, combo_pl, combo_quality, var_motion, combo_motion_wait, combo_keep):
        src = self._webcam_selected_source(combo_dev)
        if src is None:
            messagebox.showwarning(self.t("webcam.title"), self.t("webcam.pick_device"))
            return
        res = (combo_res.get() or "1280x720").strip()
        fps = (entry_fps.get() or "25").strip()
        dur = self._webcam_duration_to_seconds(combo_dur_days, combo_dur_hours, combo_dur_mins, combo_dur_secs)
        save_dir = (entry_dir.get() or "/volume1/webcam").strip()
        quality_profile = (combo_quality.get() or "hq").strip()
        motion_enabled = bool(var_motion.get())
        motion_wait = (combo_motion_wait.get() or "2").strip()
        keep_files = (combo_keep.get() or "0").strip()
        stream_url = ""
        try:
            if src.kind == "ugos":
                self._webcam_log(self.t("webcam.resolving_stream"))
                stream_url = self._webcam_resolve_stream_url(src)
        except UgosApiError as e:
            self._webcam_status(self.t("webcam.status_preflight_fail"))
            self._webcam_log(f"❌ {e}")
            return
        pf = self._webcam_preflight(src, save_dir, stream_url=stream_url)
        if not pf.get("ok_user"):
            self._webcam_status(self.t("webcam.status_preflight_fail"))
            self._webcam_log(f"❌ Preflight failed: {pf.get('msg','')}")
            return
        ctl = self._webcam_controls_from_ui(var_auto_exp, entry_exp, entry_gain, combo_pl)
        cmd = self._webcam_record_cmd(
            src, res, fps, dur, save_dir, ctl, quality_profile, motion_enabled, motion_wait, keep_files, stream_url=stream_url
        )
        # Verhindert "Device or resource busy": Vorschau hält sonst /dev/videoX offen.
        self._webcam_preview_stop()
        self._webcam_status(self.t("webcam.status_recording"))
        self._webcam_log(f"🎬 Start recording now: {src.label} -> {save_dir}")
        rec_host = self.entry_ip.get().strip()
        rec_user = self.entry_user.get()
        rec_pw = self._get_effective_ssh_password()
        rec_auth = self._ssh_auth_payload()
        rec_mgr = nas_ssh.SSHManager()

        def worker():
            # Eigene SSH-Sitzung: die Aufnahme blockiert nicht die übrigen SSH-Befehle der Oberfläche.
            record_limit = 180
            try:
                record_limit = max(180, int(dur) + 120)
            except (TypeError, ValueError):
                record_limit = 180
            out = rec_mgr.run(
                rec_host,
                rec_user,
                rec_pw,
                "( " + cmd + " ) 2>&1",
                ssh_port=rec_auth["ssh_port"],
                ssh_use_key=rec_auth["ssh_use_key"],
                ssh_key_path=rec_auth["ssh_key_path"],
                ssh_key_passphrase=rec_auth["ssh_key_passphrase"],
                use_sudo=False,
                command_timeout=record_limit,
                set_status=None,
                status_connected="",
                status_failed="",
                error_message_fmt="{e}",
                timeout_message="timed out",
            )
            txt = str(out or "")
            out_file = ""
            for line in txt.splitlines():
                if line.startswith("__WEBCAM_OUT__"):
                    out_file = line.replace("__WEBCAM_OUT__", "", 1).strip()
                    break
            if "__WEBCAM_NO_MOTION__" in txt:
                self.root.after(0, lambda: self._webcam_status(self.t("webcam.status_no_motion")))
                self.root.after(0, lambda: self._webcam_log("ℹ️ No motion detected. Recording skipped."))
            elif out_file:
                self.root.after(0, lambda p=out_file: self._webcam_status(f"{self.t('webcam.status_last_file')} {p}"))
                self.root.after(0, lambda p=out_file: self._webcam_log(f"✅ Recording finished: {p}"))
            else:
                self.root.after(0, lambda: self._webcam_status(self.t("webcam.status_error")))
                self.root.after(0, lambda: self._webcam_log(txt or "❌ recording failed"))

        threading.Thread(target=worker, daemon=True).start()

    def _webcam_save_schedule(self, combo_dev, combo_res, entry_fps, combo_dur_days, combo_dur_hours, combo_dur_mins, combo_dur_secs, combo_h, combo_m, entry_dir, var_auto_exp, entry_exp, entry_gain, combo_pl, combo_quality, var_motion, combo_motion_wait, combo_keep):
        if not self._danger_gate():
            return
        src = self._webcam_selected_source(combo_dev)
        if src is None:
            messagebox.showwarning(self.t("webcam.title"), self.t("webcam.pick_device"))
            return
        if src.kind == "ugos":
            messagebox.showwarning(
                self.t("webcam.title"),
                self.t("webcam.schedule_ugos_unsupported"),
                parent=getattr(self, "root", None),
            )
            return
        res = (combo_res.get() or "1280x720").strip()
        fps = (entry_fps.get() or "25").strip()
        dur = self._webcam_duration_to_seconds(combo_dur_days, combo_dur_hours, combo_dur_mins, combo_dur_secs)
        save_dir = (entry_dir.get() or "/volume1/webcam").strip()
        quality_profile = (combo_quality.get() or "hq").strip()
        motion_enabled = bool(var_motion.get())
        motion_wait = (combo_motion_wait.get() or "2").strip()
        keep_files = (combo_keep.get() or "0").strip()
        stream_url = str(src.meta.get("url") or src.meta.get("rtsp_url") or "")
        pf = self._webcam_preflight(src, save_dir, stream_url=stream_url)
        if not pf.get("ok_root"):
            self._webcam_status(self.t("webcam.status_preflight_fail"))
            self._webcam_log(f"❌ Preflight failed: {pf.get('msg','')}")
            return
        ctl = self._webcam_controls_from_ui(var_auto_exp, entry_exp, entry_gain, combo_pl)
        h = (combo_h.get() or "00").strip()
        m = (combo_m.get() or "00").strip()
        cmd = self._webcam_record_cmd(
            src, res, fps, dur, save_dir, ctl, quality_profile, motion_enabled, motion_wait, keep_files, stream_url=stream_url
        )
        marker = "# Job (Webcam): webcam_record"
        cron_line = f"{m} {h} * * * root /bin/bash -lc {shlex.quote(cmd)}"
        try:
            curr = self._read_stable_cron_raw()
        except Exception:
            curr = None
        if curr is None:
            self._webcam_log("❌ Failed to read cron.")
            return
        cron_line = cron_line.replace("%", "\\%")
        lines = [l.rstrip() for l in curr.splitlines() if l.strip() and ("webcam_record" not in l and "Job (Webcam)" not in l)]
        lines.append(f"{marker}\n{cron_line}")
        content = "\n".join(lines)
        ok = False
        if hasattr(self, "write_root_file"):
            ok = bool(self.write_root_file(self.stable_cron_path, content))
        if ok:
            self._webcam_log(f"✅ Webcam schedule saved: {h}:{m} daily")
            self._webcam_status(self.t("webcam.status_schedule_saved"))
            self.set_status(f"Webcam schedule saved ({h}:{m})")
        else:
            self._webcam_log("❌ Failed to save webcam schedule.")

    def refresh_script_list(self, *, ssh_output=None, update_status=True):
        if ssh_output is None:
            res = self.run_ssh_cmd("ls /volume1/scripts/", update_status=update_status)
        else:
            res = ssh_output
        if nas_utils.looks_like_ssh_error_output(res or ""):
            return
        self.script_listbox.delete(0, tk.END)
        for f in res.splitlines():
            if f and "ls:" not in f:
                n = f.strip()
                if hasattr(self, "_script_notify_decorate_list_name"):
                    try:
                        n = self._script_notify_decorate_list_name(n)
                    except Exception:
                        pass
                self.script_listbox.insert(tk.END, f"  {n}")
        if hasattr(self, "_script_notify_update_scripts_overview_ui"):
            try:
                self._script_notify_update_scripts_overview_ui()
            except Exception:
                pass
