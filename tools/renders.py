"""Choose each collection's render and paint pixels the way the browser will.

``choose`` picks the render for one asset from OpenGeoHub's SLD (tools/sld.py)
and the sampled values (tools/sample.py). ``paint`` applies a render to an
array exactly as portolan-browser's src/utils/renders.js does: a value
table is looked up by pixel value (a value missing from it is transparent),
and a named ramp is rescaled to 0..255 and looked up in that ramp. The
thumbnails use ``paint``, so a thumbnail shows what the data browser draws.
"""

from __future__ import annotations

import math

import numpy as np

import sld


def is_plain_grey(cmap: dict) -> bool:
    ents = cmap["entries"]
    return len(ents) == 2 and {e["color"] for e in ents} == {"#000000", "#FFFFFF"}


def choose(sld_text: str | None, key: str, title: str, dtype: str, nodata, values) -> dict | None:
    if sld_text:
        try:
            cmap = sld.parse(sld_text)
        except Exception:  # noqa: BLE001 - a malformed SLD falls back
            cmap = {"type": None, "entries": []}
        if cmap["entries"] and not is_plain_grey(cmap):
            r = sld.render_for(cmap, key, title, dtype, nodata, values)
            if r:
                r["_source"] = "sld"
                return r
    r = sld.fallback_render(key, title, dtype, nodata, values)
    if r:
        r["_source"] = "fallback"
    return r


def ramp_lut(name: str) -> np.ndarray:
    stops = sld.NAMED[name]
    lut = np.zeros((256, 3), dtype=np.uint8)
    for i in range(256):
        lut[i] = sld.interp(stops, i / 255)
    return lut


def paint(render: dict, arr: np.ndarray, valid: np.ndarray) -> np.ndarray:
    """RGBA (H, W, 4) uint8 for `arr` under `render`; invalid pixels clear."""
    out = np.zeros(arr.shape + (4,), dtype=np.uint8)
    nd = render.get("nodata")
    ok = valid.copy()
    if nd == "nan":
        ok &= ~np.isnan(arr)
    elif nd is not None:
        ok &= arr != nd
    if "colormap" in render:
        cm = render["colormap"]
        keys = np.array([int(k) for k in cm], dtype=np.int64)
        cols = np.array([cm[k] for k in cm], dtype=np.uint8)
        a = np.where(ok, arr, 0)
        ai = np.rint(a).astype(np.int64)
        order = np.argsort(keys)
        keys, cols = keys[order], cols[order]
        idx = np.searchsorted(keys, ai)
        idx = np.clip(idx, 0, len(keys) - 1)
        hit = ok & (keys[idx] == ai)
        out[hit] = cols[idx[hit]]
        return out
    lo, hi = render["rescale"][0]
    lut = ramp_lut(render["colormap_name"])
    t = np.clip((np.where(ok, arr, lo).astype(np.float64) - lo) / ((hi - lo) or 1), 0, 1)
    i = np.rint(t * 255).astype(np.int64)
    out[..., :3] = lut[i]
    out[..., 3] = np.where(ok, 255, 0)
    return out


def coverage(render: dict, arr: np.ndarray, valid: np.ndarray) -> tuple[float, float]:
    """Share of the frame that is painted, and share of valid pixels painted
    (below 1 when a value table misses values, e.g. averaged class overviews)."""
    rgba = paint(render, arr, valid)
    painted = rgba[..., 3] > 0
    nvalid = int(valid.sum())
    return float(painted.mean()), (float(painted.sum()) / nvalid if nvalid else math.nan)


def contrast(render: dict, arr: np.ndarray, valid: np.ndarray) -> float:
    """How much a picture varies, 0 to 1. Classes: the share of painted
    pixels outside the dominant class. Ramps: the 2nd to 98th percentile
    span of painted values as a share of the ramp's span."""
    rgba = paint(render, arr, valid)
    painted = rgba[..., 3] > 0
    vals = arr[painted]
    if vals.size == 0:
        return 0.0
    if "_legend" in render:
        _u, counts = np.unique(vals, return_counts=True)
        return float(1 - counts.max() / vals.size)
    stops = render.get("_stops") or []
    if len(stops) < 2:
        return 1.0
    span = abs(stops[-1]["value"] - stops[0]["value"]) or 1.0
    p2, p98 = np.percentile(vals.astype(np.float64), [2, 98])
    return float(min(1.0, (p98 - p2) / span))
