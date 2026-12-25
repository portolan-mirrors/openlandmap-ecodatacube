"""Probe every asset the upstream items link: HEAD for size and ETag, plus the
GeoTIFF header of every COG.

The build needs, per file, a byte size and a checksum (PTL-AST-003), and per
COG its grid, data type, nodata and overviews: OpenGeoHub's STAC states
neither the bands nor a correct footprint for many layers (several put
latitude first). Reading only the header costs one or two range requests per
COG, so the whole 234 TB archive is described without reading its pixels.

Results go to OUT (JSON Lines, one object per href). A rerun skips hrefs
already probed unless their ETag changed (--refresh) or they are new.

Usage: python tools/probe_assets.py UPSTREAM_DIR OUT.jsonl [--refresh]
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import rasterio
import requests
from rio_cogeo.cogeo import cog_validate

sys.path.insert(0, str(Path(__file__).resolve().parent))
from config import WORKERS  # noqa: E402

COG = "image/tiff; application=geotiff; profile=cloud-optimized"
GDAL_ENV = {
    "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR",
    "CPL_VSIL_CURL_ALLOWED_EXTENSIONS": ".tif",
    "GDAL_HTTP_MAX_RETRY": "5",
    "GDAL_HTTP_RETRY_DELAY": "2",
    "GDAL_INGESTED_BYTES_AT_OPEN": "65536",
}
_local = threading.local()


def session() -> requests.Session:
    if not hasattr(_local, "s"):
        _local.s = requests.Session()
        _local.s.headers["User-Agent"] = "portolan-mirror (+https://github.com/portolan-mirrors/openlandmap-ecodatacube)"
    return _local.s


def head(href: str) -> dict:
    for attempt in range(5):
        try:
            r = session().head(href, timeout=60, allow_redirects=True)
            if r.status_code in (429, 500, 502, 503, 504):
                time.sleep(2 ** attempt)
                continue
            return {
                "status": r.status_code,
                "size": int(r.headers["Content-Length"]) if "Content-Length" in r.headers else None,
                "etag": r.headers.get("ETag", "").strip('"'),
                "last_modified": r.headers.get("Last-Modified", ""),
            }
        except requests.RequestException:
            time.sleep(2 ** attempt)
    return {"status": None}


def tif_header(href: str) -> dict:
    with rasterio.Env(**GDAL_ENV):
        with rasterio.open(href) as ds:
            tags = ds.tags(1)
            return {
                "crs": ds.crs.to_string() if ds.crs else None,
                "epsg": ds.crs.to_epsg() if ds.crs else None,
                "shape": [ds.height, ds.width],
                "transform": list(ds.transform)[:6],
                "bounds": list(ds.bounds),
                "count": ds.count,
                "dtypes": list(ds.dtypes),
                "nodata": ds.nodata,
                "scales": list(ds.scales),
                "offsets": list(ds.offsets),
                "block": list(ds.block_shapes[0]),
                "overviews": ds.overviews(1),
                "layout": ds.tags(ns="IMAGE_STRUCTURE").get("LAYOUT"),
                "compression": ds.compression.value if ds.compression else None,
                "colorinterp": [c.name for c in ds.colorinterp],
                "has_colormap": _has_cmap(ds),
                "stats": {k: tags[k] for k in tags if k.startswith("STATISTICS_")},
            }


def _has_cmap(ds) -> bool:
    try:
        ds.colormap(1)
        return True
    except ValueError:
        return False


def probe(href: str, is_cog: bool, old: dict | None = None) -> dict:
    """HEAD the href; read the TIFF header only for a COG that is new or
    whose ETag or size changed (the old record's header is kept otherwise)."""
    rec = {"href": href, **head(href)}
    if (old and "tif" in old and old.get("etag") == rec.get("etag") and old.get("size") == rec.get("size")
            and rec.get("status") == 200):
        for k in ("tif", "cog_valid", "cog_errors"):
            if k in old:
                rec[k] = old[k]
        return rec
    if is_cog and rec.get("status") == 200:
        for attempt in range(3):
            try:
                rec["tif"] = tif_header(href)
                rec.pop("tif_error", None)
                break
            except Exception as e:  # noqa: BLE001 - recorded, reported by the build
                rec["tif_error"] = str(e)[:300]
                if attempt < 2:
                    time.sleep(10 * (attempt + 1))
        if "tif_error" in rec:
            return rec
        # GDAL tags only files its COG driver wrote; others get the full
        # rio-cogeo check (tiling, IFD order, overviews).
        if rec["tif"]["layout"] == "COG":
            rec["cog_valid"] = True
        else:
            with rasterio.Env(**GDAL_ENV):
                ok, errors, _warnings = cog_validate(href, quiet=True)
            rec["cog_valid"] = ok
            rec["cog_errors"] = errors[:5]
    return rec


def wanted(upstream: Path) -> dict[str, bool]:
    hrefs: dict[str, bool] = {}
    for f in upstream.glob("*/*/*/*.json"):
        for a in json.loads(f.read_text())["assets"].values():
            href = a["href"]
            if not href.startswith("http"):
                continue
            # VRT mosaics typed as COGs are dropped by the build on their
            # extension; reading their header can only fail.
            is_cog = a.get("type") == COG and not href.lower().endswith(".vrt")
            hrefs[href] = hrefs.get(href, False) or is_cog
    return hrefs


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("upstream", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--refresh", action="store_true", help="re-HEAD every href, re-read changed COGs")
    args = ap.parse_args()
    done: dict[str, dict] = {}
    if args.out.exists():
        for line in args.out.read_text().splitlines():
            rec = json.loads(line)
            done[rec["href"]] = rec
    todo = wanted(args.upstream)
    if not args.refresh:
        todo = {h: c for h, c in todo.items() if h not in done or done[h].get("status") != 200}
    print(f"probing {len(todo)} hrefs", flush=True)
    n = 0
    with ThreadPoolExecutor(WORKERS) as pool:
        futs = {pool.submit(probe, h, c, done.get(h)): h for h, c in todo.items()}
        inconclusive: list[str] = []
        for fut in as_completed(futs):
            rec = fut.result()
            old = done.get(rec["href"])
            # No answer to the HEAD: keep the last answered record (a 200
            # keeps the asset, a known 404 stays dropped). An href never
            # answered is left unrecorded
            # and fails the run, so neither a sync nor a rerun publishes a
            # catalog thinned by a passing outage. (A header read that fails
            # three times on a new or changed file is recorded; the build
            # drops the asset and lists it in dropped.json.)
            if rec.get("status") is None:
                if old and old.get("status") is not None:
                    print(f"warn: no answer from {rec['href']}; keeping the earlier record", flush=True)
                    rec = old
                else:
                    inconclusive.append(rec["href"])
                    done.pop(rec["href"], None)
                    n += 1
                    continue
            done[rec["href"]] = rec
            n += 1
            if n % 1000 == 0:
                print(f"  {n}/{len(todo)}", flush=True)
                args.out.write_text("".join(json.dumps(r) + "\n" for r in done.values()))
    args.out.write_text("".join(json.dumps(r) + "\n" for r in done.values()))
    bad = [r for r in done.values() if r.get("status") != 200 or "tif_error" in r]
    print(f"done: {len(done)} hrefs, {len(bad)} failed", flush=True)
    if inconclusive:
        print(f"{len(inconclusive)} href(s) never answered, e.g. {inconclusive[0]}; failing so nothing "
              "is published from an incomplete probe", flush=True)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
