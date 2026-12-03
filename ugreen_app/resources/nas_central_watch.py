#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Ugreen NAS — zentraler Wächter (läuft auf dem NAS, z. B. per cron).
Nur Python-Standardbibliothek. Konfiguration: JSON (Pfad siehe unten).

Prüft optional: Speicher (/volume*), RAID (mdstat), Temperatur, Docker,
systemd failed units, fehlgeschlagene SSH-Logins (journalctl/auth.log).
Benachrichtigung: Telegram und/oder E-Mail.

Einmaliger Test:  python3 /var/lib/ugreen-nas-admin/ugreen_watch.py --once
SMTP nur testen:   python3 /var/lib/ugreen-nas-admin/ugreen_watch.py --smtp-test  (notify_channel: email oder both)
Cron (Beispiel):  */5 * * * * /usr/bin/python3 /var/lib/ugreen-nas-admin/ugreen_watch.py >>/tmp/ugreen_watch.log 2>&1
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import shlex
import socket
import smtplib
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from email.mime.text import MIMEText
from typing import Any

DEFAULT_CONFIG = "/var/lib/ugreen-nas-admin/ugreen_watch_config.json"
DEFAULT_STATE = "/var/lib/ugreen-nas-admin/ugreen_watch_state.json"


def _lang(cfg: dict[str, Any]) -> str:
    v = str(cfg.get("message_lang") or "de").strip().lower()
    return "en" if v.startswith("en") else "de"


def _tr(cfg: dict[str, Any], de: str, en: str) -> str:
    return en if _lang(cfg) == "en" else de


def _read_json(path: str) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _write_json(path: str, data: dict[str, Any]) -> None:
    d = os.path.dirname(path)
    if d and not os.path.isdir(d):
        os.makedirs(d, mode=0o755, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, path)


def _run(cmd: str, timeout: int = 60) -> tuple[int, str]:
    try:
        p = subprocess.run(
            cmd,
            shell=True,
            capture_output=True,
            text=True,
            timeout=timeout,
            executable="/bin/bash",
        )
        out = (p.stdout or "") + (p.stderr or "")
        return p.returncode, out
    except subprocess.TimeoutExpired:
        return 124, "timeout"
    except Exception as e:
        return 1, str(e)


def _hostname() -> str:
    code, out = _run("hostname 2>/dev/null", 10)
    line = (out or "").strip().splitlines()
    return (line[0] if line else "NAS")[:120]


def _parse_volume_usage(df_out: str) -> list[tuple[str, int]]:
    rows: list[tuple[str, int]] = []
    for line in df_out.splitlines()[1:]:
        parts = line.split()
        if len(parts) < 6:
            continue
        mount = parts[-1]
        cap = parts[-2]
        if not cap.endswith("%"):
            continue
        try:
            pct = int(cap.rstrip("%"))
        except ValueError:
            continue
        if "/volume" in mount or mount.startswith("/volume"):
            rows.append((mount, pct))
    return rows


def _raid_suspicious(mdstat: str) -> tuple[bool, str]:
    if not mdstat.strip():
        return False, ""
    low = mdstat.lower()
    if "degraded" in low or "fault" in low or "failed" in low:
        return True, mdstat[:900]
    for line in mdstat.splitlines():
        if "[" in line and "]" in line and ("active" in line or "raid" in line.lower() or line.strip().startswith("md")):
            try:
                a = line.index("[")
                b = line.index("]", a)
                bracket = line[a : b + 1]
            except ValueError:
                continue
            if "_" in bracket and "bitmap" not in line.lower():
                return True, mdstat[:900]
    return False, ""


def _max_temp_c(sensor_out: str) -> float:
    mx = 0.0
    for line in sensor_out.splitlines():
        s = line.strip()
        if not s.isdigit():
            continue
        v = int(s)
        if v > 2000:
            v = v / 1000.0
        elif v > 200:
            v = v / 10.0
        mx = max(mx, float(v))
    return mx


def _parse_fan_rpms(raw: str) -> list[tuple[str, int]]:
    """UGOS it86: 'sysfan1 speed:482'; hwmon fallback: 'fan1_input 482'."""
    out: list[tuple[str, int]] = []
    for ln in (raw or "").splitlines():
        s = (ln or "").strip()
        if not s:
            continue
        m = re.search(r"([A-Za-z0-9._-]+)\s+speed:(\d+)", s)
        if m:
            out.append((m.group(1), int(m.group(2))))
            continue
        parts = s.split()
        if len(parts) >= 2 and parts[0].startswith("fan") and parts[1].isdigit():
            out.append((parts[0], int(parts[1])))
    return out


def _send_telegram(
    token: str,
    chat_id: str,
    text: str,
    *,
    parse_mode: str | None = None,
) -> tuple[bool, str]:
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload: dict[str, str] = {"chat_id": chat_id, "text": text[:4096]}
    if parse_mode:
        payload["parse_mode"] = parse_mode
        payload["disable_web_page_preview"] = "true"
    body = urllib.parse.urlencode(payload).encode("utf-8")
    req = urllib.request.Request(url, data=body, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            if resp.status != 200:
                return False, f"Telegram HTTP {resp.status}"
            try:
                j = json.loads(raw)
                if not j.get("ok"):
                    return False, "Telegram API rejected the request"
            except json.JSONDecodeError:
                pass
            return True, ""
    except urllib.error.HTTPError as e:
        try:
            return False, f"Telegram HTTP {e.code}"
        except Exception:
            return False, type(e).__name__
    except Exception as e:
        return False, type(e).__name__


def _sanitize_email_subject(text: str, max_len: int = 900) -> str:
    """Eine Zeile ohne CR/LF — sonst schlägt smtplib mit 'folded header contains newline' fehl."""
    s = (text or "").replace("\r\n", " ").replace("\n", " ").replace("\r", " ")
    return " ".join(s.split())[:max_len]


def _send_email(cfg: dict[str, Any], subject: str, body: str) -> tuple[bool, str]:
    host = (cfg.get("smtp_host") or "").strip()
    port = int(cfg.get("smtp_port") or 587)
    user = (cfg.get("smtp_user") or "").strip()
    password = str(cfg.get("smtp_password") or "")
    mail_from = (cfg.get("smtp_from") or "").strip()
    mail_to = (cfg.get("smtp_to") or "").strip()
    use_ssl = bool(cfg.get("smtp_ssl", False))
    use_tls = bool(cfg.get("smtp_tls", True))
    if (user or password) and not (use_ssl or use_tls):
        return False, "SMTP-Zugangsdaten erfordern SSL oder STARTTLS."
    if not host or not mail_from or not mail_to:
        return False, "smtp_host/from/to missing"
    msg = MIMEText(body, "plain", "utf-8")
    msg["Subject"] = _sanitize_email_subject(subject)
    msg["From"] = mail_from
    msg["To"] = mail_to
    try:
        try:
            socket.getaddrinfo(host, port, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP)
        except OSError as e:
            return (
                False,
                _tr(
                    cfg,
                    f"{e} — SMTP-Hostname nicht auflösbar (NAS: DNS/Internet prüfen) oder "
                    f"numerische IP als SMTP-Host eintragen.",
                    f"{e} — Cannot resolve SMTP host (check NAS DNS/Internet) or use the SMTP server IP.",
                ),
            )
        ctx = ssl.create_default_context()
        if use_ssl:
            with smtplib.SMTP_SSL(host, port, timeout=45, context=ctx) as s:
                if user:
                    s.login(user, password)
                s.sendmail(mail_from, [mail_to], msg.as_string())
        elif use_tls:
            with smtplib.SMTP(host, port, timeout=45) as s:
                s.starttls(context=ctx)
                if user:
                    s.login(user, password)
                s.sendmail(mail_from, [mail_to], msg.as_string())
        else:
            with smtplib.SMTP(host, port, timeout=45) as s:
                if user:
                    s.login(user, password)
                s.sendmail(mail_from, [mail_to], msg.as_string())
        return True, ""
    except Exception as e:
        return False, type(e).__name__


def _notify(cfg: dict[str, Any], host: str, lines: list[str]) -> bool:
    plain = f"{'='*40}\n{host}\n" + "\n".join(lines)
    tg_text, tg_mode = _format_notify_telegram(cfg, host, lines)
    alert_word = _tr(cfg, "Alarm", "Alert")
    first = (lines[0] if lines else alert_word).splitlines()
    first_snip = (first[0] if first else alert_word)[:120]
    tag = _tr(cfg, "NAS-Wächter", "NAS watch")
    subject = _sanitize_email_subject(f"[{tag}] {host}: {first_snip}")
    ch = (cfg.get("notify_channel") or "telegram").strip().lower()
    if ch not in ("telegram", "email", "both"):
        ch = "telegram"
    sent = False
    if ch in ("telegram", "both"):
        tok = (cfg.get("bot_token") or "").strip()
        cid = str(cfg.get("chat_id") or "").strip()
        if tok and cid:
            ok, err = _send_telegram(tok, cid, tg_text, parse_mode=tg_mode)
            if ok:
                sent = True
            elif tg_mode == "HTML":
                ok2, err2 = _send_telegram(tok, cid, plain[:4000], parse_mode=None)
                if ok2:
                    sent = True
                else:
                    print(f"telegram failed: {err} / fallback: {err2}", file=sys.stderr)
            else:
                print(f"telegram failed: {err}", file=sys.stderr)
        elif ch != "both":
            print("telegram: token/chat_id missing", file=sys.stderr)
    if ch in ("email", "both"):
        ok, err = _send_email(cfg, subject, plain)
        if ok:
            sent = True
        else:
            print(f"email failed: {err}", file=sys.stderr)
    return sent


def _cooldown_ok(state: dict[str, Any], key: str, cool: int) -> bool:
    now = time.time()
    last = float(state.get(key, 0) or 0)
    return now - last >= cool


def _cooldown_mark(state: dict[str, Any], key: str) -> None:
    state[key] = time.time()


def _docker_exited_and_bad(status: str) -> bool:
    s = status.lower()
    if "up" in s and "exited" not in s:
        if "unhealthy" in s:
            return True
        return False
    if "exited" in s or "dead" in s:
        return True
    if "restarting" in s:
        return True
    return False


def _grep_fail_count(text: str) -> int:
    if not text.strip():
        return 0
    n = 0
    for line in text.splitlines():
        s = line.lower()
        if any(
            x in s
            for x in (
                "failed password",
                "invalid user",
                "failed publickey",
                "authentication failure",
            )
        ):
            n += 1
    return n


def _ssh_failed_login_count(window_min: int) -> int:
    """Fehlgeschlagene SSH-Logins im Zeitraum: journalctl (ssh/sshd), sonst nur wenn kein journalctl: auth.log-Tail."""
    w = max(5, min(24 * 60, int(window_min)))
    _, has_j = _run("command -v journalctl 2>/dev/null", 5)
    if (has_j or "").strip():
        _, jout = _run(
            f"journalctl -u ssh -u sshd --since \"-{w}min\" --no-pager -o cat 2>/dev/null",
            60,
        )
        return _grep_fail_count(jout)
    _, aout = _run("tail -n 1200 /var/log/auth.log 2>/dev/null", 30)
    lines = [ln for ln in (aout or "").splitlines() if "sshd" in ln.lower()]
    return _grep_fail_count("\n".join(lines))


def _he(s: str) -> str:
    return html.escape(str(s or ""), quote=False)


def _svc_state(name: str) -> tuple[str, str]:
    _, a = _run(f"systemctl is-active {shlex.quote(name)} 2>/dev/null || echo unknown", 10)
    _, e = _run(f"systemctl is-enabled {shlex.quote(name)} 2>/dev/null || echo unknown", 10)
    a0 = ((a or "").strip().split() or ["unknown"])[0]
    e0 = ((e or "").strip().split() or ["unknown"])[0]
    return a0, e0


def _alert_icon(msg: str) -> str:
    m = (msg or "").lower()
    if "docker" in m or "container" in m:
        return "🐳"
    if "ups" in m or "nut" in m:
        return "🔋"
    if "raid" in m or "mdstat" in m:
        return "💽"
    if "speicher" in m or "storage" in m or "disk" in m:
        return "💾"
    if "smb" in m or "nfs" in m or "datei" in m or "file" in m:
        return "📂"
    if "smart" in m:
        return "🛡"
    if "temperatur" in m or "temperature" in m or "fan" in m or "lüfter" in m:
        return "🌡"
    if "ssh" in m or "login" in m:
        return "🔐"
    if "ugos" in m:
        return "🧩"
    if "timer" in m or "wartung" in m or "maintenance" in m:
        return "🕒"
    if "network" in m or "netz" in m:
        return "🌐"
    return "⚠️"


def _format_alert_block_html(msg: str) -> str:
    raw = (msg or "").strip()
    if not raw:
        return ""
    parts = raw.split("\n", 1)
    title = parts[0].strip().rstrip(":")
    body = parts[1].strip() if len(parts) > 1 else ""
    icon = _alert_icon(title)
    out = f"{icon} <b>{_he(title)}</b>"
    if body:
        bullets: list[str] = []
        for ln in body.splitlines():
            s = ln.strip()
            if not s or s == "unknown":
                continue
            if re.match(r"^unknown\s+enabled=", s):
                continue
            if s.endswith(" enabled=disabled") and "active=inactive" in s:
                continue
            bullets.append(_he(s))
        if bullets:
            out += "\n" + "\n".join(f"   • {b}" for b in bullets[:8])
    return out


def _format_notify_telegram(cfg: dict[str, Any], host: str, alerts: list[str]) -> tuple[str, str | None]:
    use_html = cfg.get("telegram_html", True)
    if use_html is False or str(cfg.get("telegram_style") or "").lower() == "plain":
        text = f"{'='*40}\n{host}\n" + "\n".join(alerts)
        return text[:4000], None
    ts = time.strftime("%d.%m.%Y %H:%M")
    head = _tr(cfg, "🚨 NAS-Wächter", "🚨 NAS watch")
    lines = [
        f"<b>{_he(head)} · {_he(host)}</b>",
        f"🕐 {_he(ts)} · {len(alerts)} {_tr(cfg, 'Hinweis(e)', 'notice(s)')}",
        "",
    ]
    for msg in alerts:
        block = _format_alert_block_html(msg)
        if block:
            lines.append(block)
            lines.append("")
    return "\n".join(lines).strip()[:3900], "HTML"


def _ignored(name: str, patterns: list[str]) -> bool:
    n = name.strip()
    for p in patterns:
        p = (p or "").strip()
        if p and p in n:
            return True
    return False


def run_checks(cfg: dict[str, Any], state: dict[str, Any], *, force_notify: bool) -> None:
    cool = max(60, int(cfg.get("cooldown_sec", 3600)))
    host = _hostname()
    alerts: list[str] = []
    pending_keys: list[str] = []

    def emit(key: str, msg: str) -> None:
        if force_notify or _cooldown_ok(state, key, cool):
            alerts.append(msg)
            if not force_notify:
                pending_keys.append(key)

    if cfg.get("check_disk", True):
        code, df = _run("df -P 2>/dev/null", 60)
        warn = int(cfg.get("disk_warn_percent", 85))
        crit = int(cfg.get("disk_crit_percent", 95))
        if code != 0 and not df.strip():
            emit("disk_fail", _tr(cfg, "df konnte nicht gelesen werden.", "Could not read df output."))
        for mount, pct in _parse_volume_usage(df):
            if pct >= crit:
                emit(
                    f"diskcrit_{mount}",
                    _tr(cfg, f"Speicher KRITISCH: {mount} {pct}%", f"Storage CRITICAL: {mount} {pct}%"),
                )
            elif pct >= warn:
                emit(
                    f"diskwarn_{mount}",
                    _tr(
                        cfg,
                        f"Speicher Warnung: {mount} {pct}% (Schwelle {warn}%)",
                        f"Storage warning: {mount} {pct}% (threshold {warn}%)",
                    ),
                )

    if cfg.get("check_raid", True):
        _, md = _run("cat /proc/mdstat 2>/dev/null", 15)
        bad, snip = _raid_suspicious(md)
        if bad:
            emit(
                "raid",
                _tr(cfg, "RAID/mdstat auffällig:\n", "RAID/mdstat suspicious:\n") + snip,
            )
        md_start_a, _md_start_e = _svc_state("mdcheck_start.service")
        md_cont_a, _md_cont_e = _svc_state("mdcheck_continue.service")
        if md_start_a in ("failed", "unknown") or md_cont_a in ("failed", "unknown"):
            emit(
                "raid_mdcheck",
                _tr(
                    cfg,
                    f"RAID-mdcheck Dienste auffällig: mdcheck_start={md_start_a}, mdcheck_continue={md_cont_a}",
                    f"RAID mdcheck services look wrong: mdcheck_start={md_start_a}, mdcheck_continue={md_cont_a}",
                ),
            )

    if cfg.get("check_network_ready", True):
        n_a, n_e = _svc_state("systemd-networkd-wait-online.service")
        if n_a in ("failed", "unknown"):
            emit(
                "network_ready",
                _tr(
                    cfg,
                    f"Network-Ready Dienst auffällig: active={n_a} enabled={n_e}",
                    f"Network-ready service looks wrong: active={n_a} enabled={n_e}",
                ),
            )

    if cfg.get("check_temp", True):
        _, sens = _run(
            "sh -c 'for z in /sys/class/thermal/thermal_zone*/temp; do [ -r \"$z\" ] && cat \"$z\"; done' 2>/dev/null",
            15,
        )
        tmax = _max_temp_c(sens)
        tlim = float(cfg.get("temp_warn_c", 80))
        if tmax >= tlim:
            emit(
                "temp",
                _tr(
                    cfg,
                    f"Temperatur-Warnung: ca. {tmax:.1f}°C (Schwelle {tlim:.0f}°C)",
                    f"Temperature warning: ~{tmax:.1f}°C (threshold {tlim:.0f}°C)",
                ),
            )

    if cfg.get("check_fan", True):
        fmin = max(0, int(cfg.get("fan_min_rpm", 200)))
        _, fan_raw = _run(
            "sudo -n cat /proc/it86/fan 2>/dev/null || cat /proc/it86/fan 2>/dev/null || "
            "for f in /sys/class/hwmon/hwmon*/fan*_input; do "
            '[ -r "$f" ] && echo "$(basename "$f") $(cat "$f")"; done 2>/dev/null',
            15,
        )
        rpms = _parse_fan_rpms(fan_raw)
        if not rpms:
            emit(
                "fan_unread",
                _tr(cfg, "Lüfter: RPM nicht lesbar (it86/hwmon).", "Fan: could not read RPM (it86/hwmon)."),
            )
        elif fmin > 0:
            lowest = min(r for _n, r in rpms)
            if lowest <= fmin:
                emit(
                    "fan_low",
                    _tr(
                        cfg,
                        f"Lüfter-Warnung: niedrigste Drehzahl {lowest} RPM (Schwelle {fmin}).",
                        f"Fan warning: lowest speed {lowest} RPM (threshold {fmin}).",
                    ),
                )

    if cfg.get("check_systemd_failed", False):
        _, failed = _run(
            "systemctl --failed --no-legend --plain 2>/dev/null | "
            "grep -E 'failed|not-found' | "
            "grep -viE 'hdmi-action|[[:space:]]run-r[0-9a-f]+\\.service|^run-r[0-9a-f]+\\.service|session-[0-9]+\\.scope' | "
            "head -40",
            20,
        )
        if failed.strip() and "0 loaded units listed" not in failed and "0 loaded" not in failed.lower():
            if "failed" in failed.lower() or "not-found" in failed.lower():
                emit(
                    "systemd",
                    _tr(cfg, "systemctl --failed (Auszug):\n", "systemctl --failed (excerpt):\n")
                    + failed.strip()[:800],
                )

    if cfg.get("check_ups", True):
        ups_bad: list[str] = []
        for s in ("nut-monitor.service", "nut-server.service"):
            a, e = _svc_state(s)
            if e in ("enabled", "static") and a != "active":
                ups_bad.append(f"{s}: {a} (enabled={e})")
        if ups_bad:
            emit(
                "ups_services",
                _tr(cfg, "UPS/NUT:\n", "UPS/NUT:\n") + "\n".join(ups_bad),
            )

    if cfg.get("check_ugos_core_services", True):
        _, svc = _run(
            "for s in storage_serv snapshot_serv docker_serv ugbus syncbackup_serv; do "
            "A=$(systemctl is-active ${s}.service 2>/dev/null || echo unknown); "
            "E=$(systemctl is-enabled ${s}.service 2>/dev/null || echo unknown); "
            "echo \"$s active=$A enabled=$E\"; "
            "done",
            20,
        )
        bad = []
        for ln in (svc or "").splitlines():
            s = ln.strip().lower()
            if not s:
                continue
            if "active=active" not in s:
                bad.append(ln.strip())
        if bad:
            emit(
                "ugos_core_services",
                _tr(cfg, "UGOS-Core-Services auffällig:\n", "UGOS core services not healthy:\n")
                + "\n".join(bad[:12]),
            )

    if cfg.get("check_file_services", True):
        bad_fs: list[str] = []
        smb_a, smb_e = _svc_state("smbd.service")
        if smb_a != "active":
            bad_fs.append(f"smbd: {smb_a} (enabled={smb_e})")
        for s in ("nfs-server.service", "wsdd2.service"):
            a, e = _svc_state(s)
            if e in ("enabled", "static") and a not in ("active",):
                bad_fs.append(f"{s}: {a} (enabled={e})")
        if bad_fs:
            emit(
                "file_services",
                _tr(cfg, "Dateidienste:\n", "File services:\n") + "\n".join(bad_fs),
            )

    if cfg.get("check_maintenance_timers", True):
        bad_timers: list[str] = []
        for t in (
            "fstrim.timer",
            "sysstat-collect.timer",
            "sysstat-summary.timer",
            "logrotate.timer",
            "dpkg-db-backup.timer",
        ):
            a, e = _svc_state(t)
            if e in ("disabled", "masked", "unknown") or a == "failed":
                bad_timers.append(f"{t}: active={a} enabled={e}")
        if bad_timers:
            emit(
                "maintenance_timers",
                _tr(cfg, "Wartungs-Timer auffällig:\n", "Maintenance timers look wrong:\n") + "\n".join(bad_timers),
            )

    if cfg.get("check_smart", True):
        sm_a, sm_e = _svc_state("smartmontools.service")
        if sm_e in ("enabled", "static") and sm_a != "active":
            emit(
                "smart_daemon",
                _tr(
                    cfg,
                    f"SMART-Dienst: smartmontools {sm_a} (enabled={sm_e})",
                    f"SMART daemon: smartmontools {sm_a} (enabled={sm_e})",
                ),
            )

    if cfg.get("check_login_failures", False):
        win_m = max(5, min(1440, int(cfg.get("login_fail_window_min", 30))))
        need = max(1, min(500, int(cfg.get("login_fail_min_count", 3))))
        n = _ssh_failed_login_count(win_m)
        if n >= need:
            emit(
                "ssh_logins",
                _tr(
                    cfg,
                    f"Fehlgeschlagene SSH-Logins: {n}x in den letzten {win_m} Min. (Schwelle {need}).",
                    f"Failed SSH logins: {n} in the last {win_m} min (threshold {need}).",
                ),
            )

    if cfg.get("check_docker", True):
        code, dinfo = _run("docker info 2>/dev/null", 45)
        if code != 0 or not dinfo.strip():
            code2, dinfo2 = _run("sudo -n docker info 2>/dev/null", 45)
            if code2 == 0 and dinfo2.strip():
                code, dinfo = code2, dinfo2
        if code != 0 or not dinfo.strip():
            d_a, _d_e = _svc_state("docker.service")
            ds_a, _ds_e = _svc_state("docker_serv.service")
            if ds_a == "unknown":
                ds_a, _ds_e = _svc_state("docker_serv")
            if d_a in ("active", "activating") or ds_a in ("active", "activating"):
                # UGOS/Dockhand: Daemon läuft, SSH-User oft ohne docker-Gruppe.
                pass
            else:
                emit(
                    "docker_daemon",
                    _tr(
                        cfg,
                        "Docker antwortet nicht (docker info fehlgeschlagen).",
                        "Docker not responding (docker info failed).",
                    ),
                )
        else:
            d_a, _d_e = _svc_state("docker.service")
            c_a, _c_e = _svc_state("containerd.service")
            if d_a not in ("active", "activating", "unknown") or c_a not in (
                "active",
                "activating",
                "unknown",
            ):
                if d_a not in ("active", "activating") and c_a not in ("active", "activating"):
                    emit(
                        "docker_runtime",
                        _tr(
                            cfg,
                            f"Docker Runtime auffällig: dockerd={d_a}, containerd={c_a}",
                            f"Docker runtime looks wrong: dockerd={d_a}, containerd={c_a}",
                        ),
                    )
            _, ps = _run(
                "docker ps -a --no-trunc --format '{{.Names}}\\t{{.Status}}' 2>/dev/null || "
                "sudo -n docker ps -a --no-trunc --format '{{.Names}}\\t{{.Status}}' 2>/dev/null",
                90,
            )
            ignore = list(cfg.get("docker_ignore_patterns") or [])
            require = [x.strip() for x in (cfg.get("require_containers") or []) if x.strip()]
            bad_lines: list[str] = []
            if ps.strip():
                for line in ps.splitlines():
                    if "\t" not in line:
                        continue
                    name, status = line.split("\t", 1)
                    name = name.strip()
                    if _ignored(name, ignore):
                        continue
                    if _docker_exited_and_bad(status):
                        bad_lines.append(f"  {name}: {status.strip()}")
            if bad_lines:
                emit(
                    "docker_containers",
                    _tr(cfg, "Docker-Container:\n", "Docker containers:\n") + "\n".join(bad_lines[:40]),
                )
            if require:
                _, running = _run(
                    "docker ps --format '{{.Names}}' 2>/dev/null || "
                    "sudo -n docker ps --format '{{.Names}}' 2>/dev/null",
                    45,
                )
                run_set = {x.strip() for x in running.splitlines() if x.strip()}
                missing = [r for r in require if r not in run_set]
                if missing:
                    emit(
                        "docker_require",
                        _tr(cfg, "Erwartete laufende Container fehlen:\n  ", "Expected running containers missing:\n  ")
                        + "\n  ".join(missing[:30]),
                    )

            restart_names = [x.strip() for x in (cfg.get("docker_auto_restart_names") or []) if x.strip()]
            if restart_names:
                rst_cool = max(300, int(cfg.get("docker_restart_cooldown_sec", 3600)))
                for nm in restart_names:
                    qn = shlex.quote(nm)
                    _, st_raw = _run(
                        "docker inspect -f '{{.State.Status}}' " + qn + " 2>/dev/null || "
                        "sudo -n docker inspect -f '{{.State.Status}}' " + qn + " 2>/dev/null",
                        45,
                    )
                    st = (st_raw or "").strip()
                    if st in ("exited", "dead"):
                        key = f"autorst_{nm}"
                        if force_notify or _cooldown_ok(state, key, rst_cool):
                            rc, out = _run(
                                "docker start " + qn + " 2>&1 || sudo -n docker start " + qn + " 2>&1",
                                120,
                            )
                            if rc == 0:
                                if not force_notify:
                                    _cooldown_mark(state, key)
                            else:
                                emit(
                                    f"docker_autostart_fail_{nm}",
                                    _tr(cfg, f"docker start {nm} fehlgeschlagen:\n", f"docker start {nm} failed:\n")
                                    + out[:500],
                                )

    if alerts and _notify(cfg, host, alerts):
        for key in pending_keys:
            _cooldown_mark(state, key)


def _run_smtp_test(cfg_path: str) -> int:
    if not os.path.isfile(cfg_path):
        print(f"config missing: {cfg_path}", file=sys.stderr)
        return 2
    try:
        cfg = _read_json(cfg_path)
    except Exception as e:
        print(f"config read error: {e}", file=sys.stderr)
        return 2
    ch = (cfg.get("notify_channel") or "").strip().lower()
    if ch not in ("email", "both"):
        print(
            _tr(cfg, "smtp-test: notify_channel muss 'email' oder 'both' sein.", "smtp-test: notify_channel must be 'email' or 'both'."),
            file=sys.stderr,
        )
        return 2
    hn = _hostname()
    tag = _tr(cfg, "NAS-Wächter", "NAS watch")
    subj = f"[{tag}] SMTP-Test ({hn})"
    body = (
        _tr(cfg, f"SMTP-Test vom NAS war erfolgreich.\n\n", f"SMTP test from NAS succeeded.\n\n")
        + _tr(cfg, f"Hostname: {hn}\n", f"Hostname: {hn}\n")
        + _tr(cfg, f"Zeit: {time.strftime('%Y-%m-%d %H:%M:%S')}\n", f"Time: {time.strftime('%Y-%m-%d %H:%M:%S')}\n")
    )
    ok, err = _send_email(cfg, subj, body)
    if ok:
        print(_tr(cfg, "smtp-test: OK (E-Mail wurde versucht zu senden)", "smtp-test: OK (attempted to send email)"))
        return 0
    print(
        _tr(cfg, f"smtp-test: FEHLGESCHLAGEN: {err}", f"smtp-test: FAILED: {err}"),
        file=sys.stderr,
    )
    return 1


def main() -> int:
    ap = argparse.ArgumentParser(description="NAS central watch | NAS-Zentral-Wächter")
    ap.add_argument("--config", default=os.environ.get("UGREEN_WATCH_CONFIG", DEFAULT_CONFIG))
    ap.add_argument("--state", default=os.environ.get("UGREEN_WATCH_STATE", DEFAULT_STATE))
    ap.add_argument(
        "--once",
        action="store_true",
        help="One run, ignore cooldowns for new alerts | Ein Lauf, Cooldowns ignorieren für neue Alerts",
    )
    ap.add_argument(
        "--smtp-test",
        action="store_true",
        help="SMTP test only (one test email; channel email or both) | Nur SMTP testen (notify_channel email oder both)",
    )
    args = ap.parse_args()
    cfg_path = args.config
    state_path = args.state
    if args.smtp_test:
        return _run_smtp_test(cfg_path)
    if not os.path.isfile(cfg_path):
        print(f"config missing: {cfg_path}", file=sys.stderr)
        return 2
    try:
        cfg = _read_json(cfg_path)
    except Exception as e:
        print(f"config read error: {e}", file=sys.stderr)
        return 2
    if not cfg.get("enabled", True):
        return 0
    state: dict[str, Any] = {}
    if os.path.isfile(state_path):
        try:
            state = _read_json(state_path)
        except Exception:
            state = {}
    ts = state.setdefault("ts", {})
    if not isinstance(ts, dict):
        ts = {}
        state["ts"] = ts

    class _CooldownMap:
        __slots__ = ("_d",)

        def __init__(self, d: dict[str, Any]) -> None:
            self._d = d

        def get(self, key: str, default: Any = None) -> Any:
            return self._d.get(key, default)

        def __setitem__(self, key: str, value: Any) -> None:
            self._d[key] = value

    try:
        run_checks(cfg, _CooldownMap(ts), force_notify=bool(args.once))
    finally:
        try:
            _write_json(state_path, state)
        except Exception as e:
            print(f"{_tr(cfg, 'State-Datei-Schreibfehler', 'State file write error')}: {e}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
