"""Framed 3:2 thumbnails: each collection's default render over a light basemap.

The picture is the collection's sample (tools/sample.py) painted with its
default render by renders.paint, the same lookup the data browser applies,
over Esri's World Light Gray Canvas.

Two cases get a regional frame read at full resolution instead of the whole
extent from the COG's overviews:

- class layers whose upstream overviews were built by averaging, so most
  zoomed-out pixels hold codes that are not classes (painted share of valid
  pixels below 90 %);
- sparse layers that leave under 2 % of the frame painted.

The region is a window eight native pixels per thumbnail pixel wide, centred
on the busiest block of the sample. thumbs.json records each thumbnail's
frame and inputs so an unchanged collection is not redrawn.

Usage: python tools/thumbnails.py SAMPLES OUT_DIR --renders RENDERS.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import rasterio
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import frames  # noqa: E402
import renders  # noqa: E402
from config import THUMB_EXTENT  # noqa: E402

BASEMAP = """<GDAL_WMS><Service name="TMS"><ServerUrl>https://services.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/${z}/${y}/${x}</ServerUrl></Service>
<DataWindow><UpperLeftX>-20037508.34</UpperLeftX><UpperLeftY>20037508.34</UpperLeftY><LowerRightX>20037508.34</LowerRightX><LowerRightY>-20037508.34</LowerRightY><TileLevel>15</TileLevel><TileCountX>1</TileCountX><TileCountY>1</TileCountY><YOrigin>top</YOrigin></DataWindow>
<Projection>EPSG:3857</Projection><BlockSizeX>256</BlockSizeX><BlockSizeY>256</BlockSizeY><BandsCount>3</BandsCount><UserAgent>portolan-mirrors-openlandmap-ecodatacube</UserAgent></GDAL_WMS>"""
# Bump when the drawing code changes, so every thumbnail is redrawn.
DRAW_VERSION = 2
MIN_FRAME_COVER = 0.02
# Below this contrast (renders.contrast) the extent picture reads as one
# flat colour, and a regional window is tried.
MIN_CONTRAST = 0.15
MIN_VALID_PAINTED = 0.9
REGION_RATIO = 8


def read(path: Path) -> tuple[np.ndarray, np.ndarray]:
    with rasterio.open(path) as ds:
        arr = ds.read(1)
        if ds.count > 1:  # -dstalpha
            valid = ds.read(ds.count) > 0
        else:
            m = ds.read_masks(1)
            valid = m > 0
    return arr, valid


def basemap(fr: list[float], cache: Path) -> np.ndarray:
    key = hashlib.sha1(json.dumps([round(v, 1) for v in fr]).encode()).hexdigest()[:16]
    out = cache / f"{key}.tif"
    if not out.exists():
        cache.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory() as tmp:
            xml = Path(tmp) / "basemap.xml"
            xml.write_text(BASEMAP)
            subprocess.run(["gdalwarp", "-q", "-overwrite", "-te", *map(str, fr),
                            "-ts", str(frames.WIDTH), str(frames.HEIGHT), "-r", "bilinear",
                            str(xml), str(out)], check=True, timeout=600)
    with rasterio.open(out) as ds:
        return ds.read()[:3].transpose(1, 2, 0)


def native_res_m(meta: dict) -> float:
    t = meta["tif"]
    res = abs(t["transform"][0])
    if t.get("epsg") == 4326:
        return res * 111_320
    return res


def busiest_block(render: dict, arr: np.ndarray, valid: np.ndarray, fr: list[float],
                  by_spread: bool = False) -> tuple[float, float]:
    """Web Mercator centre of the 60 x 60 pixel block of the sample with the
    most painted pixels (class layers: the most distinct classes; with
    by_spread, ramps: the widest spread of values)."""
    rgba = renders.paint(render, arr, valid)
    painted = rgba[..., 3] > 0
    best, best_xy = -1.0, (0, 0)
    for r0 in range(0, arr.shape[0] - 59, 30):
        for c0 in range(0, arr.shape[1] - 59, 30):
            p = painted[r0:r0 + 60, c0:c0 + 60]
            if not p.any():
                continue
            block = arr[r0:r0 + 60, c0:c0 + 60][p]
            if "_legend" in render:
                # Several classes, and a block the classes fill: a window
                # of one class or of half-empty edge reads poorly.
                score = min(len(np.unique(block)), 8) * p.mean() ** 2
            elif by_spread:
                score = float(np.std(block.astype(np.float64))) * min(p.mean(), 0.5)
            else:
                score = p.mean()
            if score > best:
                best, best_xy = score, (r0 + 30, c0 + 30)
    if best < 0:  # nothing painted: fall back to valid pixels
        rows, cols = np.nonzero(valid)
        if len(rows) == 0:
            return (fr[0] + fr[2]) / 2, (fr[1] + fr[3]) / 2
        best_xy = (int(np.median(rows)), int(np.median(cols)))
    r, c = best_xy
    x = fr[0] + (c + 0.5) / arr.shape[1] * (fr[2] - fr[0])
    y = fr[3] - (r + 0.5) / arr.shape[0] * (fr[3] - fr[1])
    return x, y


def regional(src: str, meta: dict, center: tuple[float, float], tmp: Path,
             ratio: float = REGION_RATIO) -> tuple[list[float], Path]:
    # Width in Web Mercator metres: REGION_RATIO native pixels per output
    # pixel, inflated by 1/cos(lat) because Mercator metres stretch.
    lat = math.degrees(2 * math.atan(math.exp(center[1] / frames.R)) - math.pi / 2)
    w = frames.WIDTH * ratio * native_res_m(meta) / max(math.cos(math.radians(lat)), 0.2)
    h = w / frames.ASPECT
    fr = [center[0] - w / 2, center[1] - h / 2, center[0] + w / 2, center[1] + h / 2]
    out = tmp / f"regional-{center[0]:.0f}-{center[1]:.0f}-{ratio:g}.tif"
    nodata = meta["tif"].get("nodata")
    cmd = ["gdalwarp", "-q", "-overwrite", "-t_srs", "EPSG:3857", "-te", *map(str, fr),
           "-ts", str(frames.WIDTH), str(frames.HEIGHT), "-r", "near", "-ovr", "NONE",
           "--config", "GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR"]
    cmd += ["-dstnodata", str(nodata)] if nodata is not None else ["-dstalpha"]
    subprocess.run(cmd + [src, str(out)], check=True, timeout=1800)
    return fr, out


def extent_max(src: str, meta: dict, fr: list[float], tmp: Path) -> Path:
    """The whole frame again, each thumbnail pixel the maximum of the source
    pixels under it: scattered features (harbours, burnt areas) survive."""
    out = tmp / "extent-max.tif"
    nodata = meta["tif"].get("nodata")
    cmd = ["gdalwarp", "-q", "-overwrite", "-t_srs", "EPSG:3857", "-te", *map(str, fr),
           "-ts", str(frames.WIDTH), str(frames.HEIGHT), "-r", "max",
           "--config", "GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR"]
    cmd += ["-dstnodata", str(nodata)] if nodata is not None else ["-dstalpha"]
    subprocess.run(cmd + [src, str(out)], check=True, timeout=3600)
    return out


def dilate(rgba: np.ndarray) -> np.ndarray:
    """Grow painted pixels by one pixel each way (3 x 3), so isolated
    features read at thumbnail size."""
    out = rgba.copy()
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            sh = np.roll(np.roll(rgba, dy, axis=0), dx, axis=1)
            take = (out[..., 3] == 0) & (sh[..., 3] > 0)
            out[take] = sh[take]
    return out


def draw(cid: str, render: dict, samples: Path, out_dir: Path, cache: Path) -> dict:
    meta = json.loads((samples / f"{cid}.json").read_text())
    arr, valid = read(samples / f"{cid}.tif")
    fr = meta["frame"]
    frame_cover, valid_painted = renders.coverage(render, arr, valid)
    mode = "extent"
    with tempfile.TemporaryDirectory() as tmpd:
        tmp = Path(tmpd)
        cst = renders.contrast(render, arr, valid)
        flat = cst < MIN_CONTRAST and frame_cover >= MIN_FRAME_COVER
        needs_region = cid not in THUMB_EXTENT and (frame_cover < MIN_FRAME_COVER or flat
                        or ("_legend" in render and valid_painted < MIN_VALID_PAINTED))
        if needs_region:
            # Candidate windows: around the busiest block of the overview
            # sample, and around the sample's probe point (a pixel known to
            # hold data at full resolution), the latter also closer in for
            # layers of scattered features. The window that paints the most
            # wins, and only if it paints more than the whole extent does.
            cands = [(busiest_block(render, arr, valid, fr, by_spread=flat), REGION_RATIO)]
            pt = meta.get("point")
            if pt:
                x, y = frames.merc(pt["lon"], pt["lat"])
                cands += [((x, y), REGION_RATIO), ((x, y), 2)]
            for center, ratio in cands:
                rfr, path = regional(meta["src"], meta, center, tmp, ratio)
                rarr, rvalid = read(path)
                rcover, rpainted = renders.coverage(render, rarr, rvalid)
                if flat:
                    # A flat overview: take a window that varies more and
                    # still fills at least half the frame.
                    rc = renders.contrast(render, rarr, rvalid)
                    better = rc > cst * 1.5 and rcover >= 0.5
                    if better:
                        cst = rc
                else:
                    better = rcover > frame_cover
                    if better and "_legend" in render:
                        # A class window must not be one flat class (a sea
                        # of water, one soil group) where the extent is not.
                        better = renders.contrast(render, rarr, rvalid) >= MIN_CONTRAST
                if better:
                    fr, arr, valid, frame_cover, valid_painted = rfr, rarr, rvalid, rcover, rpainted
                    mode = "regional"
        sparse = False
        if frame_cover < MIN_FRAME_COVER and "_legend" not in render and cid not in THUMB_EXTENT:
            # Still nearly empty: a layer of scattered features. Show the
            # whole extent with a maximum filter and grown pixels.
            fr = meta["frame"]
            arr, valid = read(extent_max(meta["src"], meta, fr, tmp))
            frame_cover, valid_painted = renders.coverage(render, arr, valid)
            mode, sparse = "extent-max", True
        rgba = renders.paint(render, arr, valid)
        if sparse:
            rgba = dilate(rgba)
        rgba = rgba.astype(np.float32)
    base = basemap(fr, cache).astype(np.float32)
    alpha = rgba[..., 3:4] / 255
    img = base * (1 - alpha) + rgba[..., :3] * alpha
    out = out_dir / f"{cid}.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    im = Image.fromarray(img.astype(np.uint8))
    if frame_cover == 0:
        # Nothing to draw: say so on the image rather than show a bare map.
        from PIL import ImageDraw, ImageFont
        d = ImageDraw.Draw(im)
        font = ImageFont.load_default(size=26)
        text = "No valid pixels found in this layer's overviews"
        w = d.textlength(text, font=font)
        d.rectangle([(frames.WIDTH - w) / 2 - 14, frames.HEIGHT / 2 - 26, (frames.WIDTH + w) / 2 + 14,
                     frames.HEIGHT / 2 + 26], fill=(255, 255, 255))
        d.text(((frames.WIDTH - w) / 2, frames.HEIGHT / 2 - 15), text, fill=(60, 60, 60), font=font)
    im.save(out, optimize=True)
    return {"mode": mode, "frame": [round(v, 1) for v in fr], "frame_cover": round(frame_cover, 3),
            "valid_painted": None if math.isnan(valid_painted) else round(valid_painted, 3)}


def render_digest(render: dict) -> str:
    return hashlib.sha256(json.dumps(render, sort_keys=True).encode()).hexdigest()[:16]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("samples", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--renders", type=Path, required=True, help="id -> default render, from build.py --renders-only")
    ap.add_argument("--cache", type=Path, default=None)
    ap.add_argument("--only", nargs="*")
    args = ap.parse_args()
    cache = args.cache or args.samples / "_basemaps"
    rs = json.loads(args.renders.read_text())
    state_path = args.out / "thumbs.json"
    state = json.loads(state_path.read_text()) if state_path.exists() else {}
    for cid, render in sorted(rs.items()):
        if args.only and cid not in args.only:
            continue
        meta = args.samples / f"{cid}.json"
        if not meta.exists():
            print(f"{cid}: no sample yet (tools/sample.py)", flush=True)
            continue
        smeta = json.loads(meta.read_text())
        smeta.pop("src", None)  # machine-specific for hosted copies; the tag says what changed
        key = {"render": render_digest(render), "sample": smeta, "draw": DRAW_VERSION,
               "extent_only": cid in THUMB_EXTENT}
        if state.get(cid, {}).get("key") == key and (args.out / f"{cid}.png").exists():
            continue
        try:
            info = draw(cid, render, args.samples, args.out, cache)
        except Exception as e:  # noqa: BLE001 - reported; the build then lacks this thumbnail
            print(f"{cid}: FAILED {e}", flush=True)
            continue
        state[cid] = {"key": key, **info}
        print(cid, info, flush=True)
        state_path.write_text(json.dumps(state, indent=1, sort_keys=True))
    state_path.write_text(json.dumps(state, indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
