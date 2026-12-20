# -*- coding: utf-8 -*-
"""Pfade der Netzwerkkarte im App-Datenordner."""

from __future__ import annotations

from pathlib import Path

_DATA_ROOT: Path | None = None


def set_data_root(path: str | Path) -> None:
    """Setzt den Ordner, in dem Karte, Bilder und Katalog liegen.

    Args:
        path: App-Datenordner von Ugreen NAS Admin.
    """
    global _DATA_ROOT
    _DATA_ROOT = Path(path)


def data_root() -> Path:
    """Liefert den gesetzten Datenordner.

    Returns:
        Absoluter Datenordner.

    Raises:
        RuntimeError: Wenn der Ordner noch nicht gesetzt wurde.
    """
    if _DATA_ROOT is None:
        raise RuntimeError("Netzwerkkarten-Datenordner ist nicht gesetzt")
    return _DATA_ROOT


def network_file() -> Path:
    """Pfad der gespeicherten Karte ohne Zugangsdaten.

    Returns:
        Datei ``network_map.json``.
    """
    return data_root() / "network_map.json"


def images_dir() -> Path:
    """Ordner der Gerätesymbole.

    Returns:
        Vorhandener Ordner ``network_map_bilder``.
    """
    path = data_root() / "network_map_bilder"
    path.mkdir(parents=True, exist_ok=True)
    return path


def catalog_cache_file() -> Path:
    """Zwischenspeicher des öffentlichen UGREEN-Katalogs.

    Returns:
        Datei ``network_map_katalog.json``.
    """
    return data_root() / "network_map_katalog.json"
