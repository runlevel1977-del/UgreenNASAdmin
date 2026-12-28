# -*- coding: utf-8 -*-
"""Speichern und Laden der Netzwerkkarte ohne Zugangsdaten."""

from __future__ import annotations

import json
import hashlib
import os
import tempfile
import uuid
from pathlib import Path
from typing import Any

from ugreen_app.network_map_paths import network_file

DEVICE_KINDS = ("nas", "router", "switch", "pc")
KIND_LABELS = {
    "nas": "NAS",
    "router": "Router",
    "switch": "Switch",
    "pc": "PC",
}
CREDENTIAL_KEYS = (
    "login_user",
    "login_password",
    "ssh_port",
    "web_user",
    "web_password",
    "users",
    "notes",
    "volumes",
    "volumes_at",
    "password",
    "username",
)


def new_id() -> str:
    """Erzeugt eine kurze eindeutige ID.

    Returns:
        Hex-ID ohne Bindestriche.
    """
    return uuid.uuid4().hex


def empty_network() -> dict[str, Any]:
    """Leeres Netzwerk-Dokument.

    Returns:
        Dict mit Version, Geräten und Kabeln.
    """
    return {"version": 1, "devices": [], "cables": []}


def _as_float(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def strip_credentials(raw: dict[str, Any]) -> dict[str, Any]:
    """Entfernt Login- und Geheimfelder aus einem Geräte-Rohsatz.

    Args:
        raw: Beliebige Gerätedaten.

    Returns:
        Kopie ohne Zugangsdaten.
    """
    cleaned = dict(raw)
    for key in CREDENTIAL_KEYS:
        cleaned.pop(key, None)
    return cleaned


def normalize_device(raw: dict[str, Any], index: int) -> dict[str, Any] | None:
    """Prüft und ergänzt einen Geräte-Eintrag ohne Zugangsdaten.

    Args:
        raw: Rohdaten aus der JSON-Datei.
        index: Laufende Nummer für die Startposition.

    Returns:
        Bereinigtes Gerät oder ``None``, wenn der Eintrag unbrauchbar ist.
    """
    if not isinstance(raw, dict):
        return None
    raw = strip_credentials(raw)
    kind = str(raw.get("kind") or "pc").strip().lower()
    if kind not in DEVICE_KINDS:
        kind = "pc"
    name = str(raw.get("name") or "").strip()
    if not name:
        name = KIND_LABELS[kind]
    device_id = str(raw.get("id") or "").strip() or new_id()
    col = index % 4
    row = index // 4
    return {
        "id": device_id,
        "kind": kind,
        "name": name,
        "model": str(raw.get("model") or "").strip(),
        "ip": str(raw.get("ip") or "").strip(),
        "x": _as_float(raw.get("x"), 80.0 + col * 200.0),
        "y": _as_float(raw.get("y"), 80.0 + row * 220.0),
        "image": str(raw.get("image") or "").strip(),
    }


def normalize_cable(raw: dict[str, Any], device_ids: set[str]) -> dict[str, Any] | None:
    """Prüft ein Kabel zwischen zwei vorhandenen Geräten.

    Args:
        raw: Rohdaten aus der JSON-Datei.
        device_ids: IDs der gültigen Geräte.

    Returns:
        Bereinigtes Kabel oder ``None``.
    """
    if not isinstance(raw, dict):
        return None
    end_a = str(raw.get("a") or "").strip()
    end_b = str(raw.get("b") or "").strip()
    if not end_a or not end_b or end_a == end_b:
        return None
    if end_a not in device_ids or end_b not in device_ids:
        return None
    pair = tuple(sorted((end_a, end_b)))
    ips: dict[str, str] = {}
    if isinstance(raw.get("ips"), dict):
        raw_ips = raw.get("ips") or {}
        ips = {
            pair[0]: str(raw_ips.get(pair[0]) or "").strip(),
            pair[1]: str(raw_ips.get(pair[1]) or "").strip(),
        }
    return {
        "id": str(raw.get("id") or "").strip() or new_id(),
        "a": pair[0],
        "b": pair[1],
        "ips": ips,
    }


def normalize_network(raw: Any) -> dict[str, Any]:
    """Bringt ein geladenes Dokument in die aktuelle Form ohne Zugangsdaten.

    Args:
        raw: Beliebige JSON-Daten.

    Returns:
        Gültiges Netzwerk-Dokument.
    """
    data = empty_network()
    if not isinstance(raw, dict):
        return data
    devices: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    raw_devices = raw.get("devices") or []
    if not isinstance(raw_devices, list):
        raw_devices = []
    for index, item in enumerate(raw_devices):
        device = normalize_device(item, index)
        if device is None:
            continue
        if device["id"] in seen_ids:
            device["id"] = new_id()
        seen_ids.add(device["id"])
        devices.append(device)
    cables: list[dict[str, Any]] = []
    seen_pairs: set[tuple[str, str]] = set()
    raw_cables = raw.get("cables") or []
    if not isinstance(raw_cables, list):
        raw_cables = []
    for item in raw_cables:
        cable = normalize_cable(item, seen_ids)
        if cable is None:
            continue
        pair = (cable["a"], cable["b"])
        if pair in seen_pairs:
            continue
        seen_pairs.add(pair)
        cables.append(cable)
    data["devices"] = devices
    data["cables"] = cables
    fill_missing_cable_ips(data)
    return data


def fill_missing_cable_ips(data: dict[str, Any]) -> None:
    """Übernimmt die Geräte-IP, solange am Kabelende noch keine eigene IP steht.

    Args:
        data: Netzwerk-Dokument.
    """
    devices = {str(item.get("id")): item for item in data.get("devices") or []}
    for cable in data.get("cables") or []:
        ips = cable.setdefault("ips", {})
        for end in (str(cable.get("a") or ""), str(cable.get("b") or "")):
            if end and end not in ips:
                ips[end] = str((devices.get(end) or {}).get("ip") or "").strip()
            elif end:
                ips[end] = str(ips.get(end) or "").strip()


def quarantine_network_file(path: Path) -> Path | None:
    """Legt eine unlesbare Kartendatei zur Seite, damit sie nicht überschrieben wird.

    Args:
        path: Beschädigte oder unlesbare Datei.

    Returns:
        Pfad der Sicherung oder ``None``, wenn das Verschieben scheitert.
    """
    backup = path.with_name(path.name + ".unreadable")
    try:
        if backup.exists():
            backup.unlink()
        path.replace(backup)
        return backup
    except OSError:
        return None


def load_network_state(path: Path | None = None) -> tuple[dict[str, Any], bool]:
    """Lädt die Karte und meldet, ob die Datei gelesen werden konnte.

    Args:
        path: Optionale Datei, sonst ``network_map.json``.

    Returns:
        Paar aus Dokument und ``True``, wenn die Datei fehlte oder lesbar war.
        Bei einem Lesefehler ist das Dokument leer und der zweite Wert ``False``.
    """
    target = path or network_file()
    if not target.exists():
        return empty_network(), True
    try:
        text = target.read_text(encoding="utf-8")
        raw = json.loads(text)
        if (not isinstance(raw, dict) or raw.get("version", 1) != 1
                or not isinstance(raw.get("devices"), list)
                or not isinstance(raw.get("cables", []), list)
                or any(not isinstance(item, dict) for item in raw["devices"])
                or any(not isinstance(item, dict) for item in raw.get("cables", []))):
            return empty_network(), False
        normalized = normalize_network(raw)
        ids = [str(item.get("id") or "").strip() for item in raw["devices"]]
        if (len(normalized["devices"]) != len(raw["devices"])
                or len(normalized["cables"]) != len(raw.get("cables", []))
                or len([value for value in ids if value]) != len({value for value in ids if value})):
            return empty_network(), False
        return normalized, True
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, TypeError, ValueError):
        quarantine_network_file(target)
        return empty_network(), False


def load_network(path: Path | None = None) -> dict[str, Any]:
    """Lädt die gespeicherte Karte.

    Args:
        path: Optionale Datei, sonst ``network_map.json``.

    Returns:
        Netzwerk-Dokument. Fehlt die Datei oder ist sie unlesbar, ist das Netz leer.
    """
    data, _ok = load_network_state(path)
    return data


def network_fingerprint(path: Path | None = None) -> str:
    """Fingerprint the exact stored bytes, including the absent-file state."""
    target = path or network_file()
    try:
        return hashlib.sha256(target.read_bytes()).hexdigest()
    except FileNotFoundError:
        return "missing"


def save_network(data: dict[str, Any], path: Path | None = None, *, expected_fingerprint: str | None = None) -> None:
    """Speichert die Karte ohne Zugangsdaten über eine Zwischendatei.

    Args:
        data: Netzwerk-Dokument.
        path: Optionale Datei, sonst ``network_map.json``.
    """
    target = path or network_file()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = normalize_network(data)
    lock = target.with_name(target.name + ".lock")
    lock_fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    tmp: str | None = None
    try:
        os.close(lock_fd)
        if expected_fingerprint is not None and network_fingerprint(target) != expected_fingerprint:
            raise OSError("Network map changed on disk; reload before saving")
        fd, tmp = tempfile.mkstemp(prefix=target.name + ".", suffix=".tmp", dir=target.parent)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        os.replace(tmp, target)
    finally:
        if tmp is not None:
            try:
                os.unlink(tmp)
            except FileNotFoundError:
                pass
        lock.unlink()


def find_device(data: dict[str, Any], device_id: str) -> dict[str, Any] | None:
    """Sucht ein Gerät anhand der ID.

    Args:
        data: Netzwerk-Dokument.
        device_id: Geräte-ID.

    Returns:
        Gerät oder ``None``.
    """
    for device in data.get("devices") or []:
        if device.get("id") == device_id:
            return device
    return None


def cable_exists(data: dict[str, Any], end_a: str, end_b: str) -> bool:
    """Prüft, ob zwei Geräte schon verbunden sind.

    Args:
        data: Netzwerk-Dokument.
        end_a: Erstes Gerät.
        end_b: Zweites Gerät.

    Returns:
        True, wenn das Kabel schon existiert.
    """
    pair = tuple(sorted((end_a, end_b)))
    for cable in data.get("cables") or []:
        if (cable.get("a"), cable.get("b")) == pair:
            return True
    return False


def add_cable(data: dict[str, Any], end_a: str, end_b: str) -> dict[str, Any] | None:
    """Legt ein Kabel an, falls beide Geräte existieren und noch frei sind.

    Args:
        data: Netzwerk-Dokument.
        end_a: Erstes Gerät.
        end_b: Zweites Gerät.

    Returns:
        Neues Kabel oder ``None``.
    """
    if end_a == end_b:
        return None
    ids = {str(item.get("id")) for item in data.get("devices") or []}
    if end_a not in ids or end_b not in ids:
        return None
    if cable_exists(data, end_a, end_b):
        return None
    pair = tuple(sorted((end_a, end_b)))
    devices = {str(item.get("id")): item for item in data.get("devices") or []}
    cable = {
        "id": new_id(),
        "a": pair[0],
        "b": pair[1],
        "ips": {
            pair[0]: str((devices.get(pair[0]) or {}).get("ip") or "").strip(),
            pair[1]: str((devices.get(pair[1]) or {}).get("ip") or "").strip(),
        },
    }
    data.setdefault("cables", []).append(cable)
    return cable


def find_cable(data: dict[str, Any], cable_id: str) -> dict[str, Any] | None:
    """Sucht ein Kabel anhand der ID.

    Args:
        data: Netzwerk-Dokument.
        cable_id: Kabel-ID.

    Returns:
        Kabel oder ``None``.
    """
    for cable in data.get("cables") or []:
        if cable.get("id") == cable_id:
            return cable
    return None


def cable_ip(cable: dict[str, Any], device_id: str) -> str:
    """Liest die IP eines Geräts an diesem Kabel.

    Args:
        cable: Kabel-Eintrag.
        device_id: Gerät an einem Ende.

    Returns:
        IP-Adresse oder leerer String.
    """
    ips = cable.get("ips") if isinstance(cable.get("ips"), dict) else {}
    return str(ips.get(device_id) or "").strip()


def set_cable_ip(cable: dict[str, Any], device_id: str, ip_addr: str) -> None:
    """Setzt die IP eines Geräts an diesem Kabel.

    Args:
        cable: Kabel-Eintrag.
        device_id: Gerät an einem Ende.
        ip_addr: Neue IP-Adresse.
    """
    cable.setdefault("ips", {})
    cable["ips"][device_id] = (ip_addr or "").strip()


def remove_device(data: dict[str, Any], device_id: str) -> None:
    """Entfernt ein Gerät und alle Kabel daran.

    Args:
        data: Netzwerk-Dokument.
        device_id: Geräte-ID.
    """
    data["devices"] = [
        item for item in data.get("devices") or [] if item.get("id") != device_id
    ]
    data["cables"] = [
        item
        for item in data.get("cables") or []
        if item.get("a") != device_id and item.get("b") != device_id
    ]


def remove_cable(data: dict[str, Any], cable_id: str) -> None:
    """Entfernt ein Kabel.

    Args:
        data: Netzwerk-Dokument.
        cable_id: Kabel-ID.
    """
    data["cables"] = [
        item for item in data.get("cables") or [] if item.get("id") != cable_id
    ]
