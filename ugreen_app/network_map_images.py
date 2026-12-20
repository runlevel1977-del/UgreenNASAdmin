# -*- coding: utf-8 -*-
"""Gerätebilder aus dem Internet holen und lokal als Symbol speichern."""

from __future__ import annotations

import html
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from ugreen_app.network_map_paths import catalog_cache_file, data_root, images_dir

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)
UGREEN_CATALOG_URLS = (
    "https://api.ugnas.com/api/device/v2/sa/model/series",
    "https://api-us.ugnas.com/api/device/v2/sa/model/series",
)
MAX_DOWNLOAD_BYTES = 8 * 1024 * 1024
CATALOG_MAX_AGE_SEC = 7 * 24 * 3600
KIND_COLORS = {
    "nas": ((16, 185, 129), (6, 78, 59)),
    "router": ((56, 189, 248), (12, 74, 110)),
    "switch": ((251, 191, 36), (120, 53, 15)),
    "pc": ((167, 139, 250), (76, 29, 149)),
}


def http_get(url: str, timeout: float = 15.0, accept: str = "*/*") -> bytes:
    """Lädt eine URL und begrenzt die Größe.

    Args:
        url: Zieladresse.
        timeout: Wartezeit in Sekunden.
        accept: Accept-Header.

    Returns:
        Rohbytes der Antwort.

    Raises:
        urllib.error.URLError: Wenn der Abruf scheitert.
        ValueError: Wenn die Antwort zu groß ist.
    """
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": accept,
            "Accept-Language": "de-DE,de;q=0.9,en;q=0.8",
        },
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload = response.read(MAX_DOWNLOAD_BYTES + 1)
    if len(payload) > MAX_DOWNLOAD_BYTES:
        raise ValueError("Antwort ist zu groß")
    return payload


def normalize_model(text: str) -> str:
    """Vereinheitlicht Modellnamen für den Vergleich.

    Args:
        text: Freitext wie ``UGREEN DXP4800``.

    Returns:
        Kleinbuchstaben ohne Leerzeichen und Sonderzeichen.
    """
    value = (text or "").casefold()
    for token in ("ugreen", "nasync", "nas"):
        value = value.replace(token, " ")
    value = value.replace("+", "plus")
    return re.sub(r"[^a-z0-9]+", "", value)


def looks_like_ugreen(text: str) -> bool:
    """Erkennt typische UGREEN-NAS-Bezeichnungen.

    Args:
        text: Modell- oder Suchtext.

    Returns:
        True, wenn der Text nach einem UGREEN-Gerät aussieht.
    """
    value = (text or "").casefold()
    markers = ("ugreen", "nasync", "dxp", "dx4", "dh2", "dh4", "idx", "ha100")
    return any(marker in value for marker in markers)


def parse_ugreen_catalog(payload: dict[str, Any]) -> list[dict[str, str]]:
    """Liest Modellname und Bild-URL aus der UGREEN-Katalogantwort.

    Args:
        payload: JSON der Katalog-API.

    Returns:
        Liste mit ``model`` und ``url``.
    """
    models: list[dict[str, str]] = []
    data = payload.get("data")
    if not isinstance(data, dict):
        return models
    for items in data.values():
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            model = str(item.get("model") or "").strip()
            extras = item.get("extDTOS") or []
            url = ""
            if extras and isinstance(extras[0], dict):
                url = str(extras[0].get("url") or "").strip()
            if model and url:
                models.append({"model": model, "url": url})
    return models


def match_ugreen_model(
    query: str, models: list[dict[str, str]]
) -> dict[str, str] | None:
    """Findet das passendste UGREEN-Modell zum eingetragenen Typ.

    Args:
        query: Nutzereingabe, z. B. ``UGREEN DXP4800``.
        models: Katalogeinträge.

    Returns:
        Bester Treffer oder ``None``.
    """
    needle = normalize_model(query)
    if not needle:
        return None
    scored: list[tuple[int, dict[str, str]]] = []
    for item in models:
        key = normalize_model(item.get("model") or "")
        if not key:
            continue
        if key == needle:
            scored.append((1000 + len(key), item))
        elif key in needle:
            scored.append((500 + len(key), item))
        elif needle in key:
            scored.append((100 + len(needle), item))
    if not scored:
        return None
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return scored[0][1]


def load_ugreen_catalog(force: bool = False) -> list[dict[str, str]]:
    """Lädt den UGREEN-Katalog, bevorzugt aus dem lokalen Zwischenspeicher.

    Args:
        force: True ignoriert den Cache.

    Returns:
        Modellliste. Bei Netzfehlern eine leere Liste oder der alte Cache.
    """
    cache_path = catalog_cache_file()
    cached: list[dict[str, str]] = []
    if cache_path.exists():
        try:
            raw = json.loads(cache_path.read_text(encoding="utf-8"))
            cached = list(raw.get("models") or [])
            age = time.time() - float(raw.get("saved_at") or 0)
            if cached and not force and age < CATALOG_MAX_AGE_SEC:
                return cached
        except (OSError, json.JSONDecodeError, TypeError, ValueError):
            cached = []
    for url in UGREEN_CATALOG_URLS:
        try:
            payload = json.loads(http_get(url, accept="application/json").decode("utf-8"))
            models = parse_ugreen_catalog(payload)
            if models:
                cache_path.write_text(
                    json.dumps(
                        {"saved_at": time.time(), "models": models},
                        ensure_ascii=False,
                        indent=2,
                    )
                    + "\n",
                    encoding="utf-8",
                )
                return models
        except (OSError, urllib.error.URLError, json.JSONDecodeError, ValueError):
            continue
    return cached


def distinctive_tokens(query: str) -> list[str]:
    """Liefert Modellteile, an denen ein Bildtreffer erkannt wird.

    Args:
        query: Eingabe wie ``QNAP TS-653A``.

    Returns:
        Token-Liste, bevorzugt Teile mit Ziffern.
    """
    parts = re.findall(r"[a-z0-9]+", (query or "").casefold())
    tokens: list[str] = []
    for part in parts:
        if any(char.isdigit() for char in part) and part not in tokens:
            tokens.append(part)
    if len(parts) >= 2:
        joined = "".join(parts[-2:])
        if any(char.isdigit() for char in joined) and joined not in tokens:
            tokens.append(joined)
    if not tokens:
        for part in parts:
            if len(part) >= 5 and part not in tokens:
                tokens.append(part)
    return tokens


def result_matches_query(query: str, title: str, url: str) -> bool:
    """Prüft, ob Titel oder Adresse zum eingetragenen Modell passen.

    Args:
        query: Nutzereingabe.
        title: Treffer-Titel.
        url: Bild- oder Seitenadresse.

    Returns:
        True, wenn ein kennzeichnendes Modellteil vorkommt.
    """
    tokens = distinctive_tokens(query)
    if not tokens:
        return True
    haystack = re.sub(r"[^a-z0-9]+", "", f"{title} {url}".casefold())
    return any(token in haystack for token in tokens)


def parse_bing_image_results(page: str) -> list[dict[str, str]]:
    """Liest Bild-URL und Titel aus der Bing-Bildersuche.

    Args:
        page: HTML der asynchronen oder normalen Suchseite.

    Returns:
        Treffer mit ``url``, ``title`` und ``source``.
    """
    text = html.unescape(page or "")
    results: list[dict[str, str]] = []
    seen: set[str] = set()
    for match in re.finditer(r'(?:^|\s)m="(\{.*?\})"', text):
        try:
            payload = json.loads(match.group(1))
        except json.JSONDecodeError:
            continue
        url = str(payload.get("murl") or "").strip()
        title = str(payload.get("t") or "").strip()
        if not url or url in seen:
            continue
        lower = url.lower()
        if lower.endswith(".svg") or lower.startswith("data:"):
            continue
        seen.add(url)
        results.append({"url": url, "title": title, "source": "search"})
    if results:
        return results
    found = re.findall(r'"murl"\s*:\s*"(https?://[^"]+)"', text)
    for raw in found:
        url = raw.replace("\\/", "/")
        if url in seen:
            continue
        seen.add(url)
        results.append({"url": url, "title": "", "source": "search"})
    return results


def search_bing_images(query: str, limit: int = 12) -> list[dict[str, str]]:
    """Sucht Produktbilder unabhängig vom Hersteller.

    Args:
        query: Suchtext.
        limit: Maximale Trefferzahl.

    Returns:
        Kandidaten mit ``url``, ``title`` und ``source``.
    """
    search = urllib.parse.urlencode(
        {
            "q": query,
            "first": "0",
            "count": str(max(limit, 10)),
            "scenario": "ImageBasicHover",
        }
    )
    page = http_get(
        "https://www.bing.com/images/async?" + search,
        accept="text/html",
    ).decode("utf-8", "replace")
    return parse_bing_image_results(page)[:limit]


def extract_og_image(page: str) -> str:
    """Liest das Vorschaubild einer Produktseite.

    Args:
        page: HTML der Seite.

    Returns:
        Bild-URL oder leerer String.
    """
    patterns = (
        r'<meta[^>]+(?:property|name)=["\']og:image["\'][^>]+content=["\']([^"\']+)',
        r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:property|name)=["\']og:image["\']',
    )
    for pattern in patterns:
        match = re.search(pattern, page or "", flags=re.I)
        if match:
            return html.unescape(match.group(1).strip())
    return ""


def qnap_product_slug(query: str) -> str:
    """Bildet aus einer QNAP-Eingabe den Produkt-Slug.

    Args:
        query: z. B. ``QNAP TS-653A``.

    Returns:
        Slug wie ``ts-653a`` oder leerer String.
    """
    text = (query or "").casefold().replace("qnap", " ")
    match = re.search(
        r"\b((?:ts|tvs|tbs|hs|ts-)[- ]?[a-z]*\d[a-z0-9-]*)\b",
        text,
    )
    if not match:
        return ""
    slug = match.group(1).replace(" ", "-")
    slug = re.sub(r"-{2,}", "-", slug)
    if not slug.startswith(("ts", "tvs", "tbs", "hs")):
        return ""
    if "-" not in slug:
        slug = re.sub(r"^(tvs|tbs|ts|hs)", r"\1-", slug)
    return slug


def lookup_qnap_image(query: str) -> dict[str, str] | None:
    """Holt das offizielle Produktfoto von der QNAP-Seite, falls erkennbar.

    Args:
        query: Modelltext.

    Returns:
        Kandidat oder ``None``.
    """
    slug = qnap_product_slug(query)
    if not slug:
        return None
    for url in (
        f"https://www.qnap.com/en/product/{slug}",
        f"https://www.qnap.com/de-de/product/{slug}",
    ):
        try:
            page = http_get(url, accept="text/html").decode("utf-8", "replace")
        except (OSError, urllib.error.URLError, ValueError):
            continue
        image_url = extract_og_image(page)
        if image_url:
            return {
                "url": image_url,
                "title": "QNAP " + slug.upper(),
                "source": "QNAP",
            }
    return None


def search_device_images(query: str, kind: str) -> list[dict[str, str]]:
    """Sucht Gerätebilder automatisch für beliebige Hersteller und Modelle.

    Args:
        query: Modell oder Typ, z. B. ``UGREEN DXP4800`` oder ``QNAP TS-653A``.
        kind: ``nas``, ``router``, ``switch`` oder ``pc``.

    Returns:
        Gefilterte Kandidatenliste, kann leer sein.
    """
    text = (query or "").strip()
    if not text:
        return []
    candidates: list[dict[str, str]] = []
    seen: set[str] = set()

    def add_candidate(item: dict[str, str] | None) -> None:
        if not item:
            return
        url = item.get("url") or ""
        if not url or url in seen:
            return
        seen.add(url)
        candidates.append(item)

    if kind == "nas" or looks_like_ugreen(text):
        match = match_ugreen_model(text, load_ugreen_catalog())
        if match:
            add_candidate(
                {
                    "url": match["url"],
                    "title": "UGREEN " + match["model"],
                    "source": "UGREEN",
                }
            )
    if "qnap" in text.casefold() or qnap_product_slug(text):
        add_candidate(lookup_qnap_image(text))

    queries = [text]
    kind_hint = {"nas": "NAS", "router": "Router", "switch": "Switch", "pc": "PC"}.get(
        kind, ""
    )
    if kind_hint and kind_hint.casefold() not in text.casefold():
        queries.append(f"{text} {kind_hint}")

    for search_text in queries:
        try:
            hits = search_bing_images(search_text)
        except (OSError, urllib.error.URLError, ValueError):
            continue
        matched = [
            item
            for item in hits
            if result_matches_query(text, item.get("title") or "", item.get("url") or "")
        ]
        for item in matched or hits:
            add_candidate(item)
        if len(candidates) >= 6:
            break
    return candidates


def download_first_symbol(
    candidates: list[dict[str, str]], stem: str
) -> tuple[str, dict[str, str]] | None:
    """Lädt den ersten brauchbaren Bildtreffer und speichert ihn als Symbol.

    Args:
        candidates: Suchtreffer in bevorzugter Reihenfolge.
        stem: Dateiname ohne Endung.

    Returns:
        Paar aus Relativpfad und verwendetem Treffer, sonst ``None``.
    """
    for item in candidates:
        url = item.get("url") or ""
        if not url:
            continue
        try:
            payload = http_get(url, timeout=18.0, accept="image/*,*/*")
            image = open_image_bytes(payload)
        except (OSError, urllib.error.URLError, ValueError):
            continue
        if image.width < 64 or image.height < 64:
            continue
        return save_symbol(image, stem), item
    return None


def open_image_bytes(payload: bytes) -> Image.Image:
    """Öffnet Bildbytes und wandelt sie nach RGBA.

    Args:
        payload: Dateiinhalt.

    Returns:
        Pillow-Bild.

    Raises:
        OSError: Wenn die Bytes kein Bild sind.
    """
    image = Image.open(BytesIO(payload))
    image.load()
    return image.convert("RGBA")


def fit_symbol(image: Image.Image, size: int = 256) -> Image.Image:
    """Skaliert ein Bild proportional in ein quadratisches Symbol.

    Args:
        image: Quellbild.
        size: Kantenlänge.

    Returns:
        Quadratisches RGBA-Bild mit transparentem Rand.
    """
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    fitted = image.copy()
    fitted.thumbnail((size, size), Image.Resampling.LANCZOS)
    left = (size - fitted.width) // 2
    top = (size - fitted.height) // 2
    canvas.paste(fitted, (left, top), fitted)
    return canvas


def save_symbol(image: Image.Image, stem: str) -> str:
    """Speichert ein Symbol unter ``network_map_bilder``.

    Args:
        image: Fertiges Symbol.
        stem: Dateiname ohne Endung.

    Returns:
        Relativer Pfad, z. B. ``network_map_bilder/abc.png``.
    """
    safe = re.sub(r"[^a-zA-Z0-9_-]+", "", stem) or "geraet"
    path = images_dir() / f"{safe}.png"
    fit_symbol(image).save(path, format="PNG")
    return f"network_map_bilder/{path.name}"


def download_symbol(url: str, stem: str) -> str:
    """Lädt ein Bild und speichert es als Gerätesymbol.

    Args:
        url: Bildadresse.
        stem: Dateiname ohne Endung.

    Returns:
        Relativer Pfad.
    """
    payload = http_get(url, timeout=18.0, accept="image/*,*/*")
    return save_symbol(open_image_bytes(payload), stem)


def import_local_symbol(source: Path, stem: str) -> str:
    """Übernimmt eine lokale Bilddatei als Symbol.

    Args:
        source: Gewählte Datei.
        stem: Dateiname ohne Endung.

    Returns:
        Relativer Pfad.
    """
    with Image.open(source) as image:
        image.load()
        converted = image.convert("RGBA")
    return save_symbol(converted, stem)


@lru_cache(maxsize=16)
def map_font(size: int) -> ImageFont.ImageFont:
    """Lädt eine lesbare Schrift für Karten und Ersatzsymbole.

    Args:
        size: Schriftgröße in Pixeln.

    Returns:
        TrueType-Schrift oder die Standardschrift in der gewünschten Größe.
    """
    candidates = (
        "segoeui.ttf",
        "arial.ttf",
        "calibri.ttf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/Library/Fonts/Arial.ttf",
        "/System/Library/Fonts/SFNS.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    )
    for name in candidates:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _font(size: int) -> ImageFont.ImageFont:
    return map_font(size)


def fallback_symbol(kind: str, label: str = "") -> Image.Image:
    """Zeichnet ein einfaches Ersatzsymbol, wenn kein Foto gefunden wurde.

    Args:
        kind: ``nas``, ``router``, ``switch`` oder ``pc``.
        label: Kurzer Text auf dem Symbol.

    Returns:
        RGBA-Bild 256x256.
    """
    fill, dark = KIND_COLORS.get(kind, KIND_COLORS["pc"])
    image = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((18, 18, 238, 238), radius=36, fill=dark + (255,))
    if kind == "nas":
        draw.rounded_rectangle((58, 48, 198, 208), radius=16, fill=fill + (255,))
        for top in (68, 108, 148):
            draw.rounded_rectangle((74, top, 182, top + 28), radius=6, fill=dark + (255,))
            draw.ellipse((160, top + 8, 174, top + 22), fill=fill + (255,))
    elif kind == "router":
        draw.rounded_rectangle((48, 118, 208, 188), radius=14, fill=fill + (255,))
        draw.rectangle((78, 58, 90, 122), fill=fill + (255,))
        draw.rectangle((166, 58, 178, 122), fill=fill + (255,))
        draw.ellipse((70, 46, 98, 74), fill=fill + (255,))
        draw.ellipse((158, 46, 186, 74), fill=fill + (255,))
        for x in (78, 108, 138, 168):
            draw.ellipse((x, 142, x + 14, 156), fill=dark + (255,))
    elif kind == "switch":
        draw.rounded_rectangle((40, 88, 216, 176), radius=12, fill=fill + (255,))
        for row, top in enumerate((104, 136)):
            for col in range(8):
                left = 54 + col * 20
                draw.rounded_rectangle(
                    (left, top, left + 14, top + 18),
                    radius=3,
                    fill=dark + (255,),
                )
                if row == 0 and col < 3:
                    draw.ellipse((left + 4, top + 5, left + 10, top + 11), fill=fill + (255,))
    else:
        draw.rounded_rectangle((48, 52, 208, 168), radius=12, fill=fill + (255,))
        draw.rectangle((70, 70, 186, 150), fill=dark + (255,))
        draw.rectangle((112, 168, 144, 188), fill=fill + (255,))
        draw.rounded_rectangle((78, 188, 178, 206), radius=6, fill=fill + (255,))
    text = (label or kind.upper())[:10]
    font = _font(22)
    bbox = draw.textbbox((0, 0), text, font=font)
    width = bbox[2] - bbox[0]
    draw.text(((256 - width) / 2, 214), text, font=font, fill=(248, 250, 252, 255))
    return image


def resolve_image_path(relative: str) -> Path | None:
    """Wandelt den gespeicherten Relativpfad in eine vorhandene Datei.

    Args:
        relative: Wert aus dem Gerät, z. B. ``network_map_bilder/abc.png``.

    Returns:
        Absoluter Pfad oder ``None``.
    """
    if not relative:
        return None
    path = data_root() / relative
    if path.is_file():
        return path
    fallback = images_dir() / Path(relative).name
    if fallback.is_file():
        return fallback
    return None


def load_device_symbol(relative: str, kind: str, label: str) -> Image.Image:
    """Lädt das gespeicherte Symbol oder zeichnet den Ersatz.

    Args:
        relative: Relativer Bildpfad.
        kind: Geräteart.
        label: Text für das Ersatzsymbol.

    Returns:
        RGBA-Symbol.
    """
    path = resolve_image_path(relative)
    if path is not None:
        try:
            with Image.open(path) as image:
                image.load()
                return fit_symbol(image.convert("RGBA"))
        except (OSError, ValueError, Image.DecompressionBombError):
            pass
    return fallback_symbol(kind, label)


def delete_device_image(device_id: str) -> None:
    """Löscht das gespeicherte Symbol eines Geräts, falls vorhanden.

    Args:
        device_id: Geräte-ID, zugleich Dateiname ohne Endung.
    """
    safe = re.sub(r"[^a-zA-Z0-9_-]+", "", device_id or "")
    if not safe:
        return
    path = images_dir() / f"{safe}.png"
    try:
        if path.is_file():
            path.unlink()
    except OSError:
        return


def copy_device_image(source_stem: str, target_stem: str) -> str:
    """Kopiert ein Dialog-Vorschaubild auf den endgültigen Gerätenamen.

    Args:
        source_stem: Dateiname der Vorschau ohne Endung.
        target_stem: Dateiname des Geräts ohne Endung.

    Returns:
        Relativer Pfad des Zielbilds oder leerer String.
    """
    source_safe = re.sub(r"[^a-zA-Z0-9_-]+", "", source_stem) or "geraet"
    target_safe = re.sub(r"[^a-zA-Z0-9_-]+", "", target_stem) or "geraet"
    source = images_dir() / f"{source_safe}.png"
    target = images_dir() / f"{target_safe}.png"
    if not source.is_file():
        return ""
    try:
        target.write_bytes(source.read_bytes())
    except OSError:
        return ""
    return f"network_map_bilder/{target.name}"
