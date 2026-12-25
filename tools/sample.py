"""Warp each collection's representative COG into its thumbnail frame.

For every collection, the main asset of its latest item is warped with
gdalwarp into the collection's 3:2 Web Mercator frame (tools/frames.py) at
720 x 480 pixels. GDAL reads the COG's internal overview nearest that size,
so a 30 m global layer costs a few megabytes, not its full resolution.

The result (a small GeoTIFF of raw pixel values) feeds two things: the
thumbnail (tools/thumbnails.py) and the value statistics the build uses to
check that a style's stops sit where the data is.

A sample is redone only when its source href, ETag or frame changes
(``SAMPLES/<id>.json`` records them).

Usage: python tools/sample.py UPSTREAM PROBE CHECKSUMS HOSTED SAMPLES [--only ID ...]
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import rasterio
from rasterio.warp import transform
from rasterio.windows import Window

sys.path.insert(0, str(Path(__file__).resolve().parent))
import frames  # noqa: E402
from config import SAMPLE_HINTS  # noqa: E402
import model  # noqa: E402

WORKERS = 8


def source_of(c: model.Coll, hosted_dir: Path) -> tuple[str, str]:
    a = c.main_asset()
    if a.hosted:
        return str(hosted_dir / a.hosted["name"]), a.hosted["sha256"]
    return "/vsicurl/" + a.href, a.probe.get("etag", "")


def sample(c: model.Coll, out: Path, hosted_dir: Path) -> str:
    src, tag = source_of(c, hosted_dir)
    fr = frames.frame(c.bbox())
    t = c.main_asset().probe["tif"]
    meta = {"src": src, "tag": tag, "frame": [round(v, 2) for v in fr],
            "tif": {"transform": t["transform"], "epsg": t.get("epsg"), "nodata": t.get("nodata"),
                    "dtype": t["dtypes"][0]}}
    mpath, tpath = out / f"{c.id}.json", out / f"{c.id}.tif"
    if mpath.exists() and tpath.exists():
        old = json.loads(mpath.read_text())
        # The source path differs between machines (a hosted copy is local
        # only where it was converted); the tag (ETag or SHA-256) is what
        # says the file changed.
        skip = {"src", "point", "resampling", "hint"} | ({"frame"} if "hint" in old else set())
        if {k: v for k, v in old.items() if k not in skip} == {k: v for k, v in meta.items() if k not in skip}:
            return "cached"
    nodata = t.get("nodata")
    cmd = ["gdalwarp", "-q", "-overwrite", "-t_srs", "EPSG:3857",
           "-te", *map(str, fr), "-ts", str(frames.WIDTH), str(frames.HEIGHT),
           "-r", "near", "-of", "GTiff", "-co", "COMPRESS=DEFLATE",
           "--config", "GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR",
           "--config", "GDAL_HTTP_MAX_RETRY", "5", "--config", "GDAL_HTTP_RETRY_DELAY", "3"]
    if nodata is not None:
        cmd += ["-dstnodata", str(nodata)]
    else:
        cmd += ["-dstalpha"]
    subprocess.run(cmd + [src, str(tpath)], check=True, timeout=1800)
    if not has_valid(tpath) and c.id in SAMPLE_HINTS:
        fr = hinted_frame(SAMPLE_HINTS[c.id], t)
        meta["frame"] = [round(v, 2) for v in fr]
        meta["hint"] = list(SAMPLE_HINTS[c.id])
        i = cmd.index("-te")
        cmd = cmd[: i + 1] + [str(v) for v in fr] + cmd[i + 5:] + ["-ovr", "NONE"]
        subprocess.run(cmd + [src, str(tpath)], check=True, timeout=1800)
    if not has_valid(tpath):
        # Nearest sampling of a sparse layer (a building mask) can miss every
        # feature; the maximum under each sample pixel does not.
        i = cmd.index("near")
        subprocess.run(cmd[:i] + ["max"] + cmd[i + 1:] + [src, str(tpath)], check=True, timeout=3600)
        meta["resampling"] = "max"
    pt = probe_point(tpath, fr)
    if pt is not None:
        meta["point"] = point_value(src, t, pt)
    mpath.write_text(json.dumps(meta))
    return "warped"


def hinted_frame(lonlat: tuple[float, float], t: dict) -> list[float]:
    """A 3:2 Web Mercator frame around lonlat at 8 native pixels per sample
    pixel (as tools/thumbnails.py draws regional windows)."""
    import math
    x, y = frames.merc(*lonlat)
    res = abs(t["transform"][0]) * (111_320 if t.get("epsg") == 4326 else 1)
    w = frames.WIDTH * 8 * res / max(math.cos(math.radians(lonlat[1])), 0.2)
    h = w * frames.HEIGHT / frames.WIDTH
    return [x - w / 2, y - h / 2, x + w / 2, y + h / 2]


def has_valid(tpath: Path) -> bool:
    with rasterio.open(tpath) as ds:
        return bool((ds.read_masks(ds.count) > 0).any() if ds.count == 1 else (ds.read(ds.count) > 0).any())


def probe_point(tpath: Path, fr: list[float]) -> tuple[float, float] | None:
    """A lon/lat inside the data: the valid sample pixel nearest the middle
    of the 60 x 60 block with the most valid pixels. The documented recipe
    reads the full-resolution value there."""
    with rasterio.open(tpath) as ds:
        valid = (ds.read(ds.count) > 0) if ds.count > 1 else (ds.read_masks(1) > 0)
    best, rc = 0, None
    for r0 in range(0, valid.shape[0] - 59, 30):
        for c0 in range(0, valid.shape[1] - 59, 30):
            n = int(valid[r0:r0 + 60, c0:c0 + 60].sum())
            if n > best:
                best, rc = n, (r0 + 30, c0 + 30)
    if rc is None:
        return None
    rows, cols = np.nonzero(valid)
    i = int(np.argmin((rows - rc[0]) ** 2 + (cols - rc[1]) ** 2))
    r, c = rows[i], cols[i]
    x = fr[0] + (c + 0.5) / valid.shape[1] * (fr[2] - fr[0])
    y = fr[3] - (r + 0.5) / valid.shape[0] * (fr[3] - fr[1])
    lon, lat = transform("EPSG:3857", "EPSG:4326", [x], [y])
    return round(lon[0], 4), round(lat[0], 4)


def point_value(src: str, t: dict, pt: tuple[float, float]) -> dict | None:
    """The full-resolution pixel nearest pt that holds data, its lon/lat and
    stored value. Reads one 256 x 256 window, so a sparse layer whose
    overview pixel was data but whose native pixel is not still gets a point."""
    with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR"):
        with rasterio.open(src) as ds:
            xs, ys = transform("EPSG:4326", ds.crs, [pt[0]], [pt[1]])
            r, c = ds.index(xs[0], ys[0])
            win = Window(max(0, c - 128), max(0, r - 128), 256, 256).intersection(
                Window(0, 0, ds.width, ds.height))
            a = ds.read(1, window=win, masked=True)
            rows, cols = np.nonzero(~np.ma.getmaskarray(a))
            if len(rows) == 0:
                return None
            k = int(np.argmin((rows + win.row_off - r) ** 2 + (cols + win.col_off - c) ** 2))
            rr, cc = int(rows[k] + win.row_off), int(cols[k] + win.col_off)
            x, y = ds.xy(rr, cc)
            lon, lat = transform(ds.crs, "EPSG:4326", [x], [y])
            return {"lon": round(lon[0], 5), "lat": round(lat[0], 5), "value": a[rows[k], cols[k]].item(),
                    # What print() shows for the NumPy scalar the recipe reads.
                    "printed": str(a.data[rows[k], cols[k]])}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("upstream", type=Path)
    ap.add_argument("probe", type=Path)
    ap.add_argument("checksums", type=Path)
    ap.add_argument("hosted", type=Path, help="tools/convert.py output dir (manifest.json inside)")
    ap.add_argument("out", type=Path)
    ap.add_argument("--only", nargs="*")
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    colls = [c for c in model.load(args.upstream, args.probe, args.checksums, args.hosted / "manifest.json") if c.items]
    if args.only:
        colls = [c for c in colls if c.id in args.only]

    def run(c):
        try:
            return c.id, sample(c, args.out, args.hosted)
        except Exception as e:  # noqa: BLE001 - reported, the build then has no thumbnail for it
            return c.id, f"FAILED {e}"

    with ThreadPoolExecutor(WORKERS) as pool:
        for cid, status in pool.map(run, colls):
            if status != "cached":
                print(cid, status, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
