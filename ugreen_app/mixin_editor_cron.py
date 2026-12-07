# -*- coding: utf-8 -*-
"""Auto-generiert von tools/split_ugreen_manager.py — Mixin für NASManager."""
from __future__ import annotations

import os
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
import urllib.request
import urllib.parse

import nas_ssh
import nas_utils
from ugreen_app._paramiko import _paramiko
from ugreen_app.script_commands import script_path, docker_script_commands

class MixinEditorCron:
    def _script_path_for_action(self, filename, *, for_cron=False):
        try:
            if nas_utils.safe_script_basename(filename) != filename:
                raise ValueError(self.t("scripts.unsafe_filename", name=filename))
            return script_path(filename, for_cron=for_cron)
        except ValueError as exc:
            messagebox.showerror(self.t("msg.save_error"), str(exc))
            return None

    @staticmethod
    def _sanitize_stable_cron_text(text: str) -> str:
        """Entfernt Zeilen wie `[sudo] password for …` (stderr von sudo -S oder einmal falsch mitgespeichert)."""
        if not (text or "").strip():
            return text or ""
        lines = []
        for line in text.splitlines():
            if line.strip().lower().startswith("[sudo]"):
                continue
            lines.append(line)
        return "\n".join(lines)

    def _read_stable_cron_text(self):
        read = self.run_ssh_cmd_ex(f"cat {shlex.quote(self.stable_cron_path)}", True)
        out = read.output or ""
        if getattr(read, "ok", False):
            return self._sanitize_stable_cron_text(out)
        if "no such file" in out.lower():
            return ""
        self.log(f"Cron nicht geschrieben: {self.stable_cron_path} konnte nicht gelesen werden.")
        return None

    def load_selected_script(self, event):
        sel = self.script_listbox.curselection()
        if sel:
            fn = self.script_listbox.get(sel[0]).strip()
            if hasattr(self, "_script_notify_clean_list_name"):
                fn = self._script_notify_clean_list_name(fn)
            path = self._script_path_for_action(fn)
            if path is None:
                return
            if hasattr(self, "_script_notify_update_scripts_overview_ui"):
                try:
                    self._script_notify_update_scripts_overview_ui()
                except Exception:
                    pass
            self.entry_filename.delete(0, tk.END)
            self.entry_filename.insert(0, fn)
            
            res = self.run_ssh_cmd_ex(f"cat -- {shlex.quote(path)}")
            if not getattr(res, "ok", False):
                messagebox.showerror(self.t("msg.save_error"), (res.output or "").strip() or self.t("ssh.error"))
                return
            self._editor_remote_path = path
            self.text_editor.delete("1.0", tk.END)
            self.text_editor.insert("1.0", res.output or "")
            self.sync_scheduler(fn)

    def sync_scheduler(self, script_name):
        self.lbl_target_script.config(text=f"Ziel-Skript: {script_name}", fg=self.color_user)
        res = self._read_stable_cron_raw()
        found = False
        if res is None:
            return

        for line in res.splitlines():
            if self._cron_line_mentions_script(line, script_name) and not line.strip().startswith("#"):
                p = line.split()
                if len(p) >= 5:
                    for i, k in enumerate(["Minute", "Stunde", "Tag", "Monat", "Wochentag"]):
                        display_text = self.get_display_val(k, p[i])
                        self.cron_fields[k].set(display_text)
                    
                    self.var_first_week.set("-le 7" in line)
                    found = True
                    break
                    
        if not found:
            for k, f in self.cron_fields.items(): 
                f.set(list(self.cron_mappings[k].keys())[0])
            self.var_first_week.set(False)
            
        self.update_human_text()

    def explorer_load_to_editor(self):
        sel = self.tree.selection()
        if not sel: return
        item_id = sel[0]
        path = self.get_full_path(item_id)
        
        if self._explorer_type("folder") in self.tree.item(item_id, "values") or self._explorer_type("drive") in self.tree.item(item_id, "values"):
            return
            
        res = self.run_ssh_cmd_ex(f"cat {shlex.quote(path)}", True)
        if not getattr(res, "ok", False):
            messagebox.showerror(self.t("msg.save_error"), (res.output or "").strip() or self.t("ssh.error"))
            return
        self.notebook.select(1)
        self.entry_filename.delete(0, tk.END)
        self.entry_filename.insert(0, os.path.basename(path))
        self._editor_remote_path = path
        self.text_editor.delete("1.0", tk.END)
        self.text_editor.insert("1.0", res.output or "")
        self.sync_scheduler(os.path.basename(path))

    def explorer_fix_perms_manual(self):
        if not self._danger_gate():
            return
        sel = self.tree.selection()
        if sel:
            paths = [self.get_full_path(x) for x in sel]
            failed = []
            for idx, path in enumerate(paths, start=1):
                if not nas_utils.remote_user_tree_allowed(path):
                    failed.append(path)
                    continue
                res = self.run_ssh_cmd_ex(f"chmod -R 755 {shlex.quote(path)}", True)
                if not getattr(res, "ok", False):
                    failed.append(path)
                    continue
                self.set_status(self.t("msg.editor_cron_perms", idx=idx, total=len(paths), path=path))
                self.log(f"🛡️ Rechte 755 gesetzt für: {path}")
            if failed:
                messagebox.showerror(self.t("msg.save_error"), "Rechte nicht geändert:\n" + "\n".join(failed[:8]))
            else:
                self.set_status(self.t("msg.editor_cron_done", n=len(paths)))

    def save_script(self, as_root):
        if not self._danger_gate():
            return
        fn = self.entry_filename.get().strip()
        if not fn:
            messagebox.showwarning(self.t("msg.save_error"), self.t("msg.editor_save_no_fn"))
            return
        content = self.text_editor.get("1.0", tk.END).strip()
        
        if fn == "STABLE_TASKS":
            if not self.write_root_file(self.stable_cron_path, content):
                return
            self.log("✅ Zeitplan (Roh) gespeichert.")
        else:
            loaded = str(getattr(self, "_editor_remote_path", "") or "")
            loaded_ok = (
                loaded.startswith("/")
                and posixpath.basename(loaded) == fn
                and ".." not in loaded.split("/")
            )
            path = loaded if loaded_ok else self._script_path_for_action(fn)
            if path is None:
                return
            if as_root:
                if not self.write_root_file(path, content):
                    return
            else:
                data = content.encode("utf-8")
                ok, err = self._ssh_mgr.write_remote_file_user(
                    self.entry_ip.get(),
                    self.entry_user.get(),
                    self._get_effective_ssh_password(),
                    data,
                    path,
                    **self._ssh_auth_payload(),
                )
                if not ok:
                    messagebox.showerror(self.t("msg.save_error"), self.t("msg.editor_save_user", err=err))
                    return
            self.log(f"💾 Gespeichert: {fn}")
            self.refresh_script_list()

    def _read_stable_cron_raw(self) -> str | None:
        """Cron-Datei lesen. None heißt SSH-Fehler — der Text darf nie als neue Datei gelten."""
        path = shlex.quote(
            str(getattr(self, "stable_cron_path", "/etc/cron.d/papa_jobs") or "/etc/cron.d/papa_jobs")
        )
        result = self.run_ssh_cmd_ex(
            f"if [ -f {path} ]; then /bin/cat -- {path}; else printf ''; fi",
            True,
            update_status=False,
        )
        if not getattr(result, "ok", False):
            return None
        text = result.output or ""
        if hasattr(self, "_sanitize_stable_cron_text"):
            text = self._sanitize_stable_cron_text(text)
        return text

    @staticmethod
    def _cron_line_mentions_script(line: str, script_name: str) -> bool:
        """Dateiname nur als eigenes Wort, damit test.sh nicht in mytest.sh trifft."""
        name = (script_name or "").strip()
        if not name:
            return False
        return re.search(
            r"(^|[^A-Za-z0-9_.-])" + re.escape(name) + r"([^A-Za-z0-9_.-]|$)",
            line or "",
        ) is not None

    def _remote_file_mode(self, target_path: str) -> str:
        """Bestehendes Recht behalten. Neue Dateien: 600 für Punktdateien, sonst 644."""
        path = (target_path or "").strip()
        quoted = shlex.quote(path)
        result = self.run_ssh_cmd_ex(f"stat -c %a -- {quoted}", True, update_status=False)
        if getattr(result, "ok", False):
            mode = (result.output or "").strip()
            if re.fullmatch(r"[0-7]{3,4}", mode):
                return mode[-3:]
        base = posixpath.basename(path)
        if base.startswith("."):
            return "600"
        return "644"

    def write_root_file(self, target_path, content):
        if not self._danger_gate():
            return False
        data = (content + "\n").encode("utf-8")
        mode = self._remote_file_mode(target_path)
        cron_path = str(getattr(self, "stable_cron_path", "") or "").strip()
        if cron_path and target_path.strip() == cron_path and "://" in content and "@" in content:
            mode = "600"
        ok, err = self._ssh_mgr.write_remote_file_sudo(
            self.entry_ip.get(),
            self.entry_user.get(),
            self._get_effective_ssh_password(),
            data,
            target_path.strip(),
            chmod_mode=mode,
            **self._ssh_auth_payload(),
        )
        if not ok:
            self.log(f"❌ Fehler beim Schreiben: {err}")
            return False
        try:
            if str(target_path or "").strip() == str(getattr(self, "stable_cron_path", "") or "").strip():
                self._cron_postcheck_after_save()
        except Exception:
            pass
        return True

    def add_to_stable_cron(self):
        if not self._danger_gate():
            return
        fn = self.entry_filename.get().strip()
        if not fn or fn == "STABLE_TASKS": return
        script_path = self._script_path_for_action(fn, for_cron=True)
        if script_path is None:
            return
        
        v = [self.get_cron_val(k, self.cron_fields[k].get()) for k in ["Minute", "Stunde", "Tag", "Monat", "Wochentag"]]
        if not nas_utils.validate_cron_fields(v):
            messagebox.showerror(self.t("msg.save_error"), self.t("scripts.unsafe_cron"))
            return
        if fn.lower().endswith(".py"):
            cmd = f"/usr/bin/python3 {shlex.quote(script_path)}"
        else:
            cmd = f"/bin/bash {shlex.quote(script_path)}"
        if hasattr(self, "ensure_script_notify_runner_on_nas"):
            ok_run, err_run = self.ensure_script_notify_runner_on_nas()
            if not ok_run:
                self.log(f"⚠️ Script-Notify-Runner konnte nicht auf NAS aktualisiert werden: {err_run}")
                return
        runner = "/var/lib/ugreen-nas-admin/ugreen_script_notify_runner.py"
        cmd = f"/usr/bin/python3 {shlex.quote(runner)} --script-name {shlex.quote(fn)} -- {cmd}"

        if self.var_first_week.get():
            cmd = f"[ $(date +\\%d) -le 7 ] && {cmd}"

        new_line = f"{' '.join(v)} root {cmd}"
        curr = self._read_stable_cron_text()
        if curr is None:
            return
        lines = [l.strip() for l in curr.splitlines() if l.strip() and not nas_utils.cron_line_targets_script(l, fn)]
        lines.append(f"# Job (Host): {fn}\n{new_line}")
        
        if self.write_root_file(self.stable_cron_path, "\n".join(lines)):
            self.log(f"✅ Zeitplan (Host) gespeichert.")
            self._cron_postcheck_after_save()
            self.root.after(500, lambda: self.sync_scheduler(fn))

    def add_to_docker_cron(self):
        if not self._danger_gate():
            return
        fn = self.entry_filename.get().strip()
        if not fn or fn == "STABLE_TASKS": return
        if self._script_path_for_action(fn, for_cron=True) is None:
            return
        
        v = [self.get_cron_val(k, self.cron_fields[k].get()) for k in ["Minute", "Stunde", "Tag", "Monat", "Wochentag"]]
        if not nas_utils.validate_cron_fields(v):
            messagebox.showerror(self.t("msg.save_error"), self.t("scripts.unsafe_cron"))
            return
        
        remove_cmd, run_cmd = docker_script_commands(fn, scheduled=True)
        cmd = shlex.join(["/bin/bash", "-lc", f"{remove_cmd}; {run_cmd}"])
        if hasattr(self, "ensure_script_notify_runner_on_nas"):
            ok_run, err_run = self.ensure_script_notify_runner_on_nas()
            if not ok_run:
                self.log(f"⚠️ Script-Notify-Runner konnte nicht auf NAS aktualisiert werden: {err_run}")
                return
        runner = "/var/lib/ugreen-nas-admin/ugreen_script_notify_runner.py"
        cmd = f"/usr/bin/python3 {shlex.quote(runner)} --script-name {shlex.quote(fn)} -- {cmd}"
        
        if self.var_first_week.get(): 
            cmd = f"[ $(date +\\%d) -le 7 ] && {cmd}"
            
        new_line = f"{' '.join(v)} root {cmd}"
        curr = self._read_stable_cron_text()
        if curr is None:
            return
        lines = [l.strip() for l in curr.splitlines() if l.strip() and not nas_utils.cron_line_targets_script(l, fn)]
        lines.append(f"# Job (Docker): {fn}\n{new_line}")
        
        if self.write_root_file(self.stable_cron_path, "\n".join(lines)):
            self.log(f"✅ Zeitplan (Docker) Umgebung gespeichert.")
            self._cron_postcheck_after_save()
            self.root.after(500, lambda: self.sync_scheduler(fn))

    def _cron_postcheck_after_save(self) -> None:
        """Schneller Check nach Cron-Save: cron-Dienst aktiv + Datei lesbar."""
        cmd = (
            "ACT=$(systemctl is-active cron 2>/dev/null || service cron status 2>/dev/null || echo unknown); "
            f"OKF=$(test -r {shlex.quote(self.stable_cron_path)} && echo yes || echo no); "
            f"echo '__UG_CRONCHK__ active='\"$ACT\"' file='\"$OKF\"; "
            f"head -n 2 {shlex.quote(self.stable_cron_path)} 2>/dev/null || true"
        )
        out = str(self.run_ssh_cmd(cmd, True, update_status=False) or "").strip()
        if "__UG_CRONCHK__" in out:
            self.log(f"ℹ️ Cron-Postcheck: {out.splitlines()[0]}")
        else:
            self.log(f"⚠️ Cron-Postcheck unklar: {(out or 'keine Ausgabe')[:200]}")

    def _insert_script_template(self, text: str):
        if not hasattr(self, "text_editor"):
            return
        try:
            self.text_editor.insert(tk.INSERT, text)
        except tk.TclError:
            pass

    def insert_backup_template_rsync(self):
        if self.ui_lang == "en":
            body = (
                "#!/bin/bash\n"
                "# rsync backup — adjust SRC/DST\n"
                "set -euo pipefail\n"
                'SRC="/volume1/data/"\n'
                'DST="/volume2/backup/data/"\n'
                'rsync -aHAX --delete --numeric-ids "$SRC" "$DST"\n'
                'echo "rsync done"\n'
            )
        else:
            body = (
                "#!/bin/bash\n"
                "# rsync-Backup — SRC/DST anpassen\n"
                "set -euo pipefail\n"
                'SRC="/volume1/wichtig/"\n'
                'DST="/volume2/backup/wichtig/"\n'
                'rsync -aHAX --delete --numeric-ids "$SRC" "$DST"\n'
                'echo "rsync fertig"\n'
            )
        self._insert_script_template(body)

    def insert_backup_template_restic(self):
        if self.ui_lang == "en":
            body = (
                "#!/bin/bash\n"
                "# restic — set password & repo; install restic on NAS if needed\n"
                "set -euo pipefail\n"
                'export RESTIC_PASSWORD="change-me"\n'
                'RESTIC_REPOSITORY="/volume2/restic-repo"\n'
                "restic -r \"$RESTIC_REPOSITORY\" backup /volume1/data\n"
            )
        else:
            body = (
                "#!/bin/bash\n"
                "# restic — Passwort & Repo setzen; restic ggf. auf dem NAS installieren\n"
                "set -euo pipefail\n"
                'export RESTIC_PASSWORD="hier-aendern"\n'
                'RESTIC_REPOSITORY="/volume2/restic-repo"\n'
                "restic -r \"$RESTIC_REPOSITORY\" backup /volume1/wichtig\n"
            )
        self._insert_script_template(body)

    def insert_backup_template_rclone(self):
        if self.ui_lang == "en":
            body = (
                "#!/bin/bash\n"
                "# rclone — run: rclone config (remote name, credentials)\n"
                "set -euo pipefail\n"
                "rclone sync /volume1/data remote:bucket/path --progress\n"
            )
        else:
            body = (
                "#!/bin/bash\n"
                "# rclone — vorher: rclone config (Remote-Name, Zugangsdaten)\n"
                "set -euo pipefail\n"
                "rclone sync /volume1/wichtig remote:bucket/pfad --progress\n"
            )
        self._insert_script_template(body)
