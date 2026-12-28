# -*- mode: python ; coding: utf-8 -*-
import os
import sys

# ImageMath is unused. Keep the affected Pillow implementation out of releases.
EXCLUDED_PIL_MODULES = ["PIL.ImageMath", "PIL._imagingmath", "_imagingmath"]

# Spec liegt unter packaging/ — Projektroot ist eine Ebene höher
PROJECT = os.path.abspath(os.path.join(SPECPATH, os.pardir))
MAIN = os.path.join(PROJECT, "ugreen_nas_admin.py")
ICON = os.path.join(PROJECT, "assets", "nas_icon.ico")
PNG = os.path.join(PROJECT, "assets", "nas_icon_app.png")
NAS_WATCH = os.path.join(PROJECT, "ugreen_app", "resources", "nas_central_watch.py")
NAS_DAILY = os.path.join(PROJECT, "ugreen_app", "resources", "nas_daily_report.py")
NAS_SB_RUNNER = os.path.join(PROJECT, "ugreen_app", "resources", "ugreen_scheduled_backup_runner.py")
README = os.path.join(PROJECT, "README.md")
CHANGELOG = os.path.join(PROJECT, "CHANGELOG.md")
MANUAL_DE_PDF = os.path.join(PROJECT, "docs", "HANDBUCH.pdf")
MANUAL_EN_PDF = os.path.join(PROJECT, "docs", "HANDBOOK_EN.pdf")
MANUAL_DE_MD = os.path.join(PROJECT, "docs", "HANDBUCH.md")
MANUAL_EN_MD = os.path.join(PROJECT, "docs", "HANDBOOK_EN.md")
PRO_FEATURES = os.path.join(PROJECT, "docs", "pro_features.html")
HANDBOOK_PAGE_INDEX = os.path.join(PROJECT, "docs", "handbook_page_index.json")

_DATAS = [
    (ICON, "."),
    (PNG, "."),
    (NAS_WATCH, "ugreen_app/resources"),
    (NAS_DAILY, "ugreen_app/resources"),
    (os.path.join(PROJECT, "ugreen_app", "resources", "ugreen_safe_extract.py"), "ugreen_app/resources"),
    (os.path.join(PROJECT, "ugreen_app", "resources", "ssh_profile_guard.py"), "ugreen_app/resources"),
]
if os.path.isfile(NAS_SB_RUNNER):
    _DATAS.append((NAS_SB_RUNNER, "ugreen_app/resources"))
if os.path.isfile(README):
    _DATAS.append((README, "."))
if os.path.isfile(CHANGELOG):
    _DATAS.append((CHANGELOG, "."))
if os.path.isfile(MANUAL_DE_PDF):
    _DATAS.append((MANUAL_DE_PDF, "."))
if os.path.isfile(MANUAL_EN_PDF):
    _DATAS.append((MANUAL_EN_PDF, "."))
if os.path.isfile(MANUAL_DE_MD):
    _DATAS.append((MANUAL_DE_MD, "."))
if os.path.isfile(MANUAL_EN_MD):
    _DATAS.append((MANUAL_EN_MD, "."))
if os.path.isfile(HANDBOOK_PAGE_INDEX):
    _DATAS.append((HANDBOOK_PAGE_INDEX, "."))
if os.path.isfile(PRO_FEATURES):
    _DATAS.append((PRO_FEATURES, "docs"))

_HIDDEN_KEYRING = ["keyring", "keyring.backends"]
if sys.platform == "darwin":
    _HIDDEN_KEYRING.append("keyring.backends.macOS")
else:
    _HIDDEN_KEYRING.append("keyring.backends.Windows")

a = Analysis(
    [MAIN],
    pathex=[PROJECT],
    binaries=[],
    datas=_DATAS,
    hiddenimports=[
        "ugreen_app",
        "ugreen_app._paramiko",
        "ugreen_app.nas_manager",
        "ugreen_app.mixin_safety_lock",
        "ugreen_app.mixin_theme_ui",
        "ugreen_app.mixin_tabs_setup",
        "ugreen_app.mixin_storage_acl_snap",
        "ugreen_app.mixin_config_telegram",
        "ugreen_app.keyring_helper",
        *_HIDDEN_KEYRING,
        "ugreen_app.mixin_scripts_docker_monitor",
        "ugreen_app.mixin_qnap_smb",
        *(["ugreen_app.win_smb_peer"] if sys.platform != "darwin" else []),
        "ugreen_app.mixin_explorer",
        "ugreen_app.transfer_filter",
        "ugreen_app.mixin_transfer",
        "ugreen_app.rounded_ui",
        "ugreen_app.i18n",
        "ugreen_app.i18n_backup_locales",
        "ugreen_app.i18n_supplement_devices_telegram",
        "PIL.Image",
        "PIL.ImageDraw",
        "PIL.ImageTk",
        "ugreen_app.mixin_login_track",
        "ugreen_app.mixin_nas_admin",
        "ugreen_app.resources.login_track_collect",
        "ugreen_app.i18n_supplement_login_track",
        "ugreen_app.i18n_supplement_nas_admin",
        "ugreen_app.mixin_nas_watch_deploy",
        "ugreen_app.docker_deploy_wizard",
        "ugreen_app.mixin_editor_cron",
        "ugreen_app.transfer_log",
        "ugreen_app.tooltip",
        "ugreen_app.mixin_update_check",
        "ugreen_app.update_check",
        "ugreen_app.ssh_host_keys",
        "ugreen_app.mixin_ugos_api",
        "ugreen_app.ugos_tls_certs",
        "ugreen_app.release_signing",
        "ugreen_app.ugos_api_client",
        "ugreen_app.mixin_migration_assistant",
        "ugreen_app.mixin_handbook_tab",
        "ugreen_app.mixin_pro_drawer",
        "ugreen_app.mixin_wishes",
        "ugreen_app.i18n_wishes",
        "ugreen_app.mixin_network_map",
        "ugreen_app.network_map_paths",
        "ugreen_app.network_map_store",
        "ugreen_app.network_map_draw",
        "ugreen_app.network_map_images",
        "ugreen_app.network_map_dialog",
        "ugreen_app.network_map_cable_dialog",
        "ugreen_app.mixin_runlevel_apps",
        "ugreen_app.runlevel_apps_scan",
        "ugreen_app.handbook_nav",
        "ugreen_app.docker_app_center_recipes",
        "cryptography",
        "cryptography.hazmat.primitives.asymmetric.padding",
        "cryptography.hazmat.primitives.serialization",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=EXCLUDED_PIL_MODULES,
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="UgreenNASAdmin",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=None if sys.platform == "darwin" else [ICON],
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="UgreenNASAdmin",
)

if sys.platform == "darwin":
    _ICNS = os.path.join(PROJECT, "assets", "nas_icon.icns")
    app = BUNDLE(
        coll,
        name="UgreenNASAdmin.app",
        icon=_ICNS if os.path.isfile(_ICNS) else None,
        bundle_identifier="local.ugreen.nasadmin",
        info_plist={
            "CFBundleName": "Ugreen NAS Admin",
            "CFBundleDisplayName": "Ugreen NAS Admin",
            "NSHighResolutionCapable": True,
        },
    )
