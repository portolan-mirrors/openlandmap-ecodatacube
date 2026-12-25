"""3:2 Web Mercator frames for thumbnails, from a collection's bbox."""

from __future__ import annotations

import math

R = 6378137.0
MAX_LAT = 84.0
ASPECT = 1.5  # width / height, the browser card's shape
WIDTH, HEIGHT = 720, 480


def merc(lon: float, lat: float) -> tuple[float, float]:
    lat = max(-MAX_LAT, min(MAX_LAT, lat))
    return R * math.radians(lon), R * math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))


def frame(bbox: list[float]) -> list[float]:
    """[xmin, ymin, xmax, ymax] in EPSG:3857, 3:2, around bbox (lon/lat).

    A frame wider than the world is cropped in height instead, so global
    layers lose a sliver of the polar regions rather than gaining blank
    margins beyond the antimeridian.
    """
    x0, y0 = merc(bbox[0], bbox[1])
    x1, y1 = merc(bbox[2], bbox[3])
    pad = 0.03
    w, h = (x1 - x0) * (1 + pad), (y1 - y0) * (1 + pad)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    world = 2 * math.pi * R
    if w / h < ASPECT:
        w = h * ASPECT
    else:
        h = w / ASPECT
    if w > world:
        w = world
        h = w / ASPECT
        cx = 0.0
    return [cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2]
