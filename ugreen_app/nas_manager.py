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
from ugreen_app.mixin_safety_lock import MixinSafetyLock
from ugreen_app.mixin_theme_ui import MixinThemeUI
from ugreen_app.mixin_tabs_setup import MixinTabsSetup
from ugreen_app.mixin_login_track import MixinLoginTrack
from ugreen_app.mixin_nas_admin import MixinNasAdmin
from ugreen_app.mixin_storage_acl_snap import MixinStorageAclSnap
from ugreen_app.mixin_config_telegram import MixinConfigTelegram
from ugreen_app.mixin_scripts_docker_monitor import MixinScriptsDockerMonitor
from ugreen_app.mixin_nas_watch_deploy import MixinNasWatchDeploy
from ugreen_app.mixin_qnap_smb import MixinQnapSmb
from ugreen_app.mixin_explorer import MixinExplorer
from ugreen_app.mixin_transfer import MixinTransfer
from ugreen_app.mixin_editor_cron import MixinEditorCron
from ugreen_app.mixin_update_check import MixinUpdateCheck
from ugreen_app.mixin_ugos_api import MixinUgosApi
from ugreen_app.mixin_migration_assistant import MixinMigrationAssistant
from ugreen_app.mixin_handbook_tab import MixinHandbookTab
from ugreen_app.mixin_runlevel_apps import MixinRunlevelApps
from ugreen_app.mixin_pro_drawer import MixinProDrawer
from ugreen_app.mixin_wishes import MixinWishes
from ugreen_app.mixin_network_map import MixinNetworkMap
from ugreen_app.i18n import cron_mappings_for_lang, translate

__version__ = "23.8.93"

class NASManager(
    MixinSafetyLock,
    MixinThemeUI,
    MixinNetworkMap,
    MixinTabsSetup,
    MixinLoginTrack,
    MixinNasAdmin,
    MixinStorageAclSnap,
    MixinConfigTelegram,
    MixinScriptsDockerMonitor,
    MixinNasWatchDeploy,
    MixinQnapSmb,
    MixinExplorer,
    MixinTransfer,
    MixinEditorCron,
    MixinUpdateCheck,
    MixinUgosApi,
    MixinMigrationAssistant,
    MixinHandbookTab,
    MixinRunlevelApps,
    MixinProDrawer,
    MixinWishes,
):
    def __init__(self, root):
        self.root = root
        self._ssh_tls = threading.local()
        self._app_version = __version__
        self.ui_lang = self._load_ui_lang_from_disk()
        self.stable_cron_path = "/etc/cron.d/papa_jobs"
        # Aus ``/etc/os-release`` (PRETTY_NAME, OS_VERSION, OS_IS_BETA) — gesetzt bei Refresh/Dashboard.
        self._nas_release_info: dict[str, object] = {}
        
        # Bessere Darstellung unter Windows (HiDPI)
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass

        # Fenster-Setup (breiter = Header-Felder + Sidebar + Hauptbereich ohne Abschneiden)
        self.base_width = 1680
        self.drawer_width = 640
        self.height = 1100
        self.root.minsize(920, 560)
        self.scheduler_expanded = False
        self.is_monitoring = False
        self._dash_live_lock = threading.Lock()
        self.current_theme = "light"
        self.apply_theme_palette()
        self._setup_app_icons()

        # Typografie
        self.font_base = ('Segoe UI', 10)
        self.font_bold = ('Segoe UI', 10, 'bold')
        self.font_head = ('Segoe UI', 13, 'bold')
        self.font_mono = ('Consolas', 10)

        self.cron_mappings = cron_mappings_for_lang(self.ui_lang)

        self.telegram_stop_event = threading.Event()
        self.telegram_thread = None
        self._telegram_cooldown = {}
        self._ssh_mgr = nas_ssh.SSHManager()
        self._nas_dir_fetch_seq = 0

        try:
            nas_ssh.set_host_keys_store_path(
                os.path.join(self._app_data_dir(), "ssh_known_hosts.json")
            )
        except Exception:
            pass
        try:
            from ugreen_app import ugos_tls_certs

            ugos_tls_certs.set_store_path(
                os.path.join(self._app_data_dir(), "ugos_tls_certs.json")
            )
            ugos_tls_certs.set_cert_confirm_callback(self._confirm_tls_cert_sync)
        except Exception:
            pass
        try:
            from ugreen_app import ssh_host_keys

            ssh_host_keys.set_host_key_confirm_callback(self._confirm_ssh_host_key_sync)
        except Exception:
            pass

        self._init_danger_lock_state()
        self.setup_ui()
        from ugreen_app.secret_settings import migrate_settings_directory
        failed_settings = migrate_settings_directory(self._app_data_dir())
        if failed_settings:
            messagebox.showwarning(
                self.t("settings.title"),
                self.t("settings.vault_migration_failed", files=", ".join(failed_settings)),
                parent=self.root,
            )
        self._load_connection_config()
        self._apply_main_window_geometry(initial=True)
        self._finalize_installer_ui_lang_hint()
        self.root.after(250, self._probe_ssh_connection_async)
        self.root.protocol("WM_DELETE_WINDOW", self._on_app_close)
        self.root.after(1500, self.telegram_restart_monitor)
        self._schedule_update_check_delayed()

    def t(self, key, **kwargs):
        return translate(self.ui_lang, key, **kwargs)

    def _confirm_ssh_host_key_sync(self, host: str, port: int, fingerprint: str) -> bool:
        return self._confirm_peer_identity_sync("ssh.host_key", host, port, fingerprint)

    def _confirm_tls_cert_sync(self, host: str, port: int, fingerprint: str) -> bool:
        return self._confirm_peer_identity_sync("tls.cert", host, port, fingerprint)

    def _confirm_peer_identity_sync(self, kind: str, host: str, port: int, fingerprint: str) -> bool:
        """Block until the user accepts/rejects an unknown SSH host key (thread-safe)."""
        import threading
        from tkinter import messagebox

        result: dict[str, bool] = {"ok": False}
        done = threading.Event()

        def ask() -> None:
            if done.is_set():
                return
            try:
                result["ok"] = bool(
                    messagebox.askyesno(
                        self.t(kind + "_title"),
                        self.t(
                            kind + "_confirm",
                            host=host,
                            port=port,
                            fp=fingerprint,
                        ),
                        parent=getattr(self, "root", None),
                        default="no",
                    )
                )
            except Exception:
                result["ok"] = False
            finally:
                done.set()

        try:
            if threading.current_thread() is threading.main_thread():
                ask()
            else:
                self.root.after(0, ask)
                if not done.wait(timeout=300):
                    done.set()
                    return False
        except Exception:
            return False
        return bool(result.get("ok"))
