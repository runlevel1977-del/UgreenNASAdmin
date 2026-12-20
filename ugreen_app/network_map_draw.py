# -*- coding: utf-8 -*-
"""Weiche, grüne Netzwerkkabel mit fließenden Datenpunkten."""

from __future__ import annotations

import math

from PIL import Image, ImageDraw

CABLE_GREEN = (34, 197, 94, 255)
CABLE_GLOW = (16, 185, 129, 80)
CABLE_SELECTED = (134, 239, 172, 255)
FLOW_DOT = (220, 252, 231, 240)
SCALE = 3
PAD = 18


def render_cable(
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    phase: float,
    selected: bool = False,
) -> tuple[Image.Image, int, int]:
    """Zeichnet ein geglättetes Kabel mit wandernden Lichtpunkten.

    Args:
        x1: Start-X auf der Karte.
        y1: Start-Y auf der Karte.
        x2: Ende-X auf der Karte.
        y2: Ende-Y auf der Karte.
        phase: Laufphase zwischen 0 und 1.
        selected: True hebt das Kabel hervor.

    Returns:
        Bild sowie die linke obere Ecke zum Platzieren auf der Karte.
    """
    left = int(math.floor(min(x1, x2) - PAD))
    top = int(math.floor(min(y1, y2) - PAD))
    right = int(math.ceil(max(x1, x2) + PAD))
    bottom = int(math.ceil(max(y1, y2) + PAD))
    width = max(1, right - left)
    height = max(1, bottom - top)
    image = Image.new("RGBA", (width * SCALE, height * SCALE), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    sx1 = (x1 - left) * SCALE
    sy1 = (y1 - top) * SCALE
    sx2 = (x2 - left) * SCALE
    sy2 = (y2 - top) * SCALE
    core = CABLE_SELECTED if selected else CABLE_GREEN
    draw.line((sx1, sy1, sx2, sy2), fill=CABLE_GLOW, width=11 * SCALE)
    draw.line((sx1, sy1, sx2, sy2), fill=core, width=4 * SCALE)
    length = math.hypot(sx2 - sx1, sy2 - sy1)
    if length > 1:
        count = max(3, int(length / (26 * SCALE)))
        radius = 3.1 * SCALE
        for index in range(count):
            travel = (index / count + phase) % 1.0
            px = sx1 + (sx2 - sx1) * travel
            py = sy1 + (sy2 - sy1) * travel
            draw.ellipse(
                (px - radius, py - radius, px + radius, py + radius),
                fill=FLOW_DOT,
            )
    smooth = image.resize((width, height), Image.Resampling.LANCZOS)
    return smooth, left, top


def cable_flow_points(
    x1: float, y1: float, x2: float, y2: float, phase: float
) -> list[tuple[float, float]]:
    """Liefert die wandernden Lichtpunkte auf einem Kabel.

    Args:
        x1: Start-X.
        y1: Start-Y.
        x2: Ende-X.
        y2: Ende-Y.
        phase: Laufphase zwischen 0 und 1.

    Returns:
        Mittelpunkte der Lichtpunkte.
    """
    length = math.hypot(x2 - x1, y2 - y1)
    if length <= 1:
        return []
    count = max(3, int(length / 26.0))
    points: list[tuple[float, float]] = []
    for index in range(count):
        travel = (index / count + phase) % 1.0
        points.append((x1 + (x2 - x1) * travel, y1 + (y2 - y1) * travel))
    return points
