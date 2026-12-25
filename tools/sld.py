"""Read OpenGeoHub's SLD colour maps and turn them into STAC renders.

Every OpenLandMap and EcoDataCube layer ships an SLD (and a QML) next to its
COGs. The SLD's ColorMap is the publisher's own cartography: either a class
table (type="values", or untyped entries with text labels) or a ramp of
explicit stops (type="ramp" or "intervals", or untyped numeric entries).

The render extension's schema wants ``colormap`` to be an object keyed by
pixel value, which both portolan-browser and titiler read as a class table.
So:

- a categorical layer gets the SLD's classes as that object, colours as the
  SLD states them, plus a legend of the labels;
- a continuous layer with integer pixels whose values fit in 1,024 entries
  (every uint8 layer, and narrower int16 ones) gets the SLD ramp interpolated
  onto every integer the data can take (values beyond the ramp's ends take
  the end colour), which reproduces the publisher's stops exactly in any
  client that reads the object form;
- any other continuous layer gets ``rescale`` from the SLD's first and last
  stop and the named ramp nearest to the SLD's colours.
"""

from __future__ import annotations

import math
import re

import numpy as np
import xml.etree.ElementTree as ET

# portolan-browser knows these ramps by name (src/utils/renders.js).
NAMED = {
    "viridis": [(0.0, (68, 1, 84)), (0.25, (59, 82, 139)), (0.5, (33, 145, 140)),
                (0.75, (94, 201, 98)), (1.0, (253, 231, 37))],
    "magma": [(0.0, (0, 0, 4)), (0.25, (81, 18, 124)), (0.5, (183, 55, 121)),
              (0.75, (252, 137, 97)), (1.0, (252, 253, 191))],
    "ylgn": [(0.0, (255, 255, 229)), (0.5, (120, 198, 121)), (1.0, (0, 104, 55))],
    "rdylgn": [(0.0, (215, 25, 28)), (0.7, (254, 195, 121)), (0.8, (243, 250, 187)),
               (0.9, (207, 236, 176)), (1.0, (51, 160, 44))],
}
MAX_ENTRIES = 1024
NODATA_LABEL = re.compile(r"^\s*(filled value|fill value|no ?data|nodata|no data value)\b", re.I)
INT_TYPES = {"uint8", "int8", "uint16", "int16", "uint32", "int32"}
NUMERIC_LABEL = re.compile(r"^\s*[<>]?=?\s*-?[\d.,]+\s*(-\s*-?[\d.,]+)?\s*%?\s*[<>]?\s*$")


def hex_rgb(h: str) -> tuple[int, int, int]:
    h = h.strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def rgb_hex(c) -> str:
    return "#%02X%02X%02X" % tuple(int(v) for v in c[:3])


def parse(text: str) -> dict:
    """The first ColorMap of an SLD: its type and entries, in document order."""
    root = ET.fromstring(text)
    for el in root.iter():
        if el.tag.rsplit("}", 1)[-1] != "ColorMap":
            continue
        entries = []
        for e in el:
            if e.tag.rsplit("}", 1)[-1] != "ColorMapEntry":
                continue
            q = e.get("quantity")
            if q is None or e.get("color") is None:
                continue
            entries.append({
                "quantity": float(q.replace(",", ".")),
                "color": rgb_hex(hex_rgb(e.get("color"))),
                "opacity": float(e.get("opacity", "1") or 1),
                "label": (e.get("label") or "").strip(),
            })
        return {"type": (el.get("type") or "").strip() or None, "entries": entries}
    return {"type": None, "entries": []}


def is_categorical(cmap: dict) -> bool:
    if cmap["type"] == "values":
        return True
    if cmap["type"] == "intervals":
        return False
    # OpenGeoHub also writes class tables as type="ramp" (HILDA+, GLC_FCS30D)
    # or untyped: text labels on integer quantities mark those.
    ents = cmap["entries"]
    texty = [e for e in ents if e["label"] and not NUMERIC_LABEL.match(e["label"])]
    ints = all(float(e["quantity"]).is_integer() for e in ents)
    return ints and len(texty) >= max(2, len(ents) // 2)


def interp(stops: list[tuple[float, tuple]], v: float) -> tuple[int, int, int]:
    if v <= stops[0][0]:
        return tuple(stops[0][1])
    for (q0, c0), (q1, c1) in zip(stops, stops[1:]):
        if q0 <= v <= q1:
            f = 0.0 if q1 == q0 else (v - q0) / (q1 - q0)
            return tuple(round(a + (b - a) * f) for a, b in zip(c0, c1))
    return tuple(stops[-1][1])


def nearest_named(stops_rgb: list[tuple], values=None) -> str:
    """The browser ramp that, stretched linearly over the SLD's domain, draws
    colours closest to the SLD's own. With sampled values the error is
    measured at their quantiles, so the colours a map actually shows count
    (a light-tailed SLD such as night lights is judged where the data is);
    without, at evenly spaced points of the domain."""
    lo, hi = stops_rgb[0][0], stops_rgb[-1][0]
    span = (hi - lo) or 1.0
    if values is not None and len(values):
        pts = np.clip(np.quantile(np.asarray(values, dtype=np.float64), np.linspace(0, 1, 41)), lo, hi)
    else:
        pts = np.linspace(lo, hi, 41)
    best, best_d = "viridis", math.inf
    for name, ramp in NAMED.items():
        d = 0.0
        for v in pts:
            r = interp(ramp, (v - lo) / span)
            c = interp(stops_rgb, v)
            d += sum((a - b) ** 2 for a, b in zip(r, c))
        if d < best_d:
            best, best_d = name, d
    return best


def valid_nodata(nodata, dtype: str):
    if nodata is None:
        return None
    if isinstance(nodata, float) and math.isnan(nodata):
        return "nan"
    if dtype.startswith("float") or not float(nodata).is_integer():
        return float(nodata)
    return int(nodata)


DTYPE_RANGE = {"uint8": (0, 255), "int8": (-128, 127), "uint16": (0, 65535), "int16": (-32768, 32767),
               "uint32": (0, 2**32 - 1), "int32": (-2**31, 2**31 - 1)}
# The SLD's numbers are sometimes in physical units (pH 4.1 to 8.5) while the
# pixels are scaled integers (pH x 10). The factor that puts the most sampled
# pixels inside the SLD's domain is the one the publisher's ramp was meant for.
FACTORS = (1, 10, 100, 1000, 10000)


def _share(lo: float, hi: float, values) -> float:
    a, b = sorted((lo, hi))
    pad = (b - a) * 0.05
    return float(((values >= a - pad) & (values <= b + pad)).mean())


def best_factor(lo: float, hi: float, values, dtype: str | None = None) -> tuple[float, float]:
    """The factor f to apply to the SLD's domain [lo, hi], and the share of
    sampled values inside [lo*f, hi*f].

    OpenGeoHub's SLDs often state physical units (pH 4.1 to 8.5) while the
    COG stores scaled integers (pH x 10). The SLD is kept as written unless
    the data's amplitude (the larger of |p2| and |p98| of the sample) is more
    than three times the domain's (stored values scaled up). It is never
    scaled down: many layers are skewed (probabilities, night lights mostly
    near zero), so data far below the domain is the data, not the scale. When rescaling, the
    factor whose domain amplitude is nearest the data's wins, among those
    that keep the domain within the data type's range.
    """
    if values is None or len(values) == 0:
        return 1, 0.0
    p2, p98 = (float(x) for x in np.percentile(values, [2, 98]))
    amp_data = max(abs(p2), abs(p98))
    amp_dom = max(abs(lo), abs(hi))
    if amp_data == 0 or amp_dom == 0 or amp_data <= amp_dom * 3:
        return 1, _share(lo, hi, values)
    limit = max(abs(v) for v in DTYPE_RANGE[dtype]) * 1.5 if dtype in DTYPE_RANGE else math.inf
    ok = [f for f in FACTORS if amp_dom * f <= limit] or [1]
    f = min(ok, key=lambda f: abs(math.log(amp_dom * f / amp_data)))
    return f, _share(lo * f, hi * f, values)


def render_for(cmap: dict, asset_key: str, title: str, dtype: str, nodata, values=None) -> dict | None:
    """A render object for one asset, or None when the SLD has no usable entries.

    `values` are valid pixel values sampled from the asset (tools/sample.py);
    they place the SLD's stops on the stored values and widen a value table
    to cover the data.
    """
    ents = sorted(cmap["entries"], key=lambda e: e["quantity"])
    nd = valid_nodata(nodata, dtype)
    render: dict = {"title": title, "assets": [asset_key], "_dtype": dtype}
    if nd is not None:
        render["nodata"] = nd
    if is_categorical(cmap):
        # The SLD sometimes lists nodata as a class (e.g. 255 in white); a
        # render leaves nodata transparent instead.
        ents = [e for e in ents if e["opacity"] > 0 and e["quantity"] != nd]
        # A class the SLD names as fill or nodata ("Filled value (0)") is
        # drawn transparent, like nodata: in white it hides the basemap.
        blank = [e for e in ents if NODATA_LABEL.match(e["label"] or "")]
        ents = [e for e in ents if e not in blank]
        if blank:
            render["_transparent_classes"] = [{"value": int(e["quantity"]), "label": e["label"]} for e in blank]
        if not ents:
            return None
        render["colormap"] = {str(int(e["quantity"])): [*hex_rgb(e["color"]), 255] for e in ents}
        render["resampling"] = "nearest"
        render["_legend"] = [{"value": int(e["quantity"]), "color": e["color"],
                              "label": e["label"] or str(int(e["quantity"]))} for e in ents]
        render["_kind"] = "classes"
        if values is not None and len(values):
            known = {str(int(e["quantity"])) for e in cmap["entries"]}
            seen = {str(int(v)) for v in set(values.astype("int64").tolist())}
            render["_unstyled_values"] = sorted(seen - known, key=int)[:20]
        return render
    # A ramp's nodata entry (pH's 255 labelled NODATA) is not a colour stop,
    # and a value the SLD makes fully transparent (water occurrence 0) stays
    # transparent in the value table.
    clear = {e["quantity"] for e in ents if e["opacity"] == 0}
    ents = [e for e in ents if e["opacity"] > 0 and e["quantity"] != nd
            and not NODATA_LABEL.match(e["label"] or "")]
    if not ents:
        return None
    stops: dict[float, tuple] = {}
    for e in ents:
        stops[e["quantity"]] = hex_rgb(e["color"])
    lo, hi = min(stops), max(stops)
    if hi == lo:
        return None
    f, share = best_factor(lo, hi, values, dtype)
    sstops = sorted((q * f, c) for q, c in stops.items())
    lo, hi = sstops[0][0], sstops[-1][0]
    sclear = {q * f for q in clear}
    if sclear:
        render["_transparent_values"] = sorted(sclear)
    render["_kind"] = "ramp"
    render["_factor"] = f
    render["_share_in_domain"] = round(share, 3)
    render["_stops"] = [{"value": round(q, 6), "color": rgb_hex(c)} for q, c in sstops]
    if dtype in DTYPE_RANGE:
        dmin, dmax = DTYPE_RANGE[dtype]
        if dmax - dmin + 1 <= MAX_ENTRIES:
            a, b = dmin, dmax
        else:
            # The SLD's domain widened to the bulk of the data (1st to 99th
            # percentile); values outside the table draw transparent. When
            # that is still too wide, the domain alone, if it holds 90% of
            # the sampled values.
            has = values is not None and len(values)
            p1, p99 = ((float(x) for x in np.percentile(values, [1, 99])) if has else (lo, hi))
            a = max(dmin, math.floor(min(lo, p1)))
            b = min(dmax, math.ceil(max(hi, p99)))
            if b - a + 1 > MAX_ENTRIES and share >= 0.9:
                a, b = max(dmin, math.floor(lo)), min(dmax, math.ceil(hi))
            render["_table_range"] = [int(a), int(b)]
        if b - a + 1 <= MAX_ENTRIES:
            render["colormap"] = {str(v): [*interp(sstops, v), 255] for v in range(int(a), int(b) + 1)
                                  if v != nd and v not in sclear}
            render["resampling"] = "nearest"
            render["_form"] = "table"
            return render
    render.pop("_table_range", None)
    render["colormap_name"] = nearest_named(sstops, values)
    r_lo, r_hi = lo, hi
    if values is not None and len(values):
        # A named ramp only approximates the SLD's colours. When the data
        # fills under a quarter of the SLD's domain (elevation in a domain to
        # 2,500 m, night lights to 750), stretch the ramp over the data's 2nd
        # to 98th percentile inside the domain, so the map is not one colour.
        p2, p98 = (float(x) for x in np.percentile(values, [2, 98]))
        if p98 > p2 and (min(hi, p98) - max(lo, p2)) < 0.25 * (hi - lo):
            r_lo, r_hi = max(lo, p2), min(hi, p98)
            if r_hi > r_lo:
                render["_rescaled_to_data"] = True
            else:
                r_lo, r_hi = lo, hi
    render["rescale"] = [[round(r_lo, 6), round(r_hi, 6)]]
    render["_form"] = "named"
    return render


def fallback_render(asset_key: str, title: str, dtype: str, nodata, values) -> dict | None:
    """For a layer whose SLD has no usable colour map (an RGB channel
    selection, or a grey 0-255 ramp that leaves real data black): a grey
    ramp over the sampled 2nd to 98th percentiles, as a value table where the
    dtype allows, else as viridis with that rescale."""
    if values is None or len(values) == 0:
        return None
    lo, hi = (float(x) for x in np.percentile(values, [2, 98]))
    if hi <= lo:
        # One value (a binary mask whose other value is nodata): draw it as
        # a single dark-red class, which reads over a light basemap where the
        # SLD's white would not.
        if dtype not in INT_TYPES:
            return None
        v = int(round(lo))
        return {"title": title, "assets": [asset_key], **({"nodata": valid_nodata(nodata, dtype)}
                                                         if nodata is not None else {}),
                "colormap": {str(v): [178, 24, 43, 255]}, "resampling": "nearest",
                "_kind": "classes", "_legend": [{"value": v, "label": f"value {v}", "color": "#B2182B"}],
                "_unstyled_values": [], "_fallback": True}
    if dtype in INT_TYPES:
        lo, hi = math.floor(lo), math.ceil(hi)
    cmap = {"type": "ramp", "entries": [
        {"quantity": lo, "color": "#1A1A1A", "opacity": 1.0, "label": ""},
        {"quantity": hi, "color": "#F5F5F5", "opacity": 1.0, "label": ""}]}
    r = render_for(cmap, asset_key, title, dtype, nodata, values)
    if r and r.get("_form") == "named":
        r["colormap_name"] = "viridis"
    if r:
        r["_fallback"] = True
    return r


def public(render: dict) -> dict:
    """The render without the build's private keys."""
    return {k: v for k, v in render.items() if not k.startswith("_")}
