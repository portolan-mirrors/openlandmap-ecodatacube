"""Rewrite the few striped upstream GeoTIFFs as COGs this mirror hosts.

Twelve OpenLandMap 250 m layers (bulk density, organic carbon stock and one
texture-class depth) are striped GeoTIFFs: one row per strip, so a reader
must fetch whole rows of a 172,800-pixel-wide image. Portolan admits a plain
GeoTIFF only as a `source` (PORTO-FMT-002), so the mirror hosts a lossless
COG copy of each and keeps the upstream file as the item's `source` asset.

Each output keeps the input's data type, nodata and grid, DEFLATE with a
predictor, 512-pixel tiles and internal overviews (nearest for classes,
average otherwise), and embedded band statistics. A manifest records the
input's ETag and size and the CONVERT_VERSION of the options, so a rerun
converts only files that are new or changed upstream. A copy made with older
options is rebuilt only with --rebuild (about 30 GB of downloads), which a
maintainer runs on a build machine before publishing the copies and state;
the weekly job never passes it. README.md, "Rebuild and publish", gives the
procedure.

Usage: python tools/convert.py PROBE.jsonl SRC_DIR OUT_DIR [--rebuild]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import requests

HOSTED_PREFIX = "hosted"


def striped(probe_path: Path) -> list[dict]:
    out = []
    for line in probe_path.read_text().splitlines():
        r = json.loads(line)
        t = r.get("tif")
        if t and t["layout"] != "COG" and t["block"][0] == 1:
            out.append(r)
    return out


def out_name(href: str) -> str:
    return href.rsplit("/", 1)[1]


# Bump when the gdal_translate options change. A bump marks existing copies
# outdated; only a run with --rebuild rebuilds them (2: embedded statistics).
CONVERT_VERSION = 2


def is_classes(href: str) -> bool:
    # OpenGeoHub's file names carry the variable type: `_c_` marks classes.
    return "_c_" in href or "texture.class" in href


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(8 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("probe", type=Path)
    ap.add_argument("src", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--rebuild", action="store_true",
                    help="also rebuild copies made with older conversion options")
    args = ap.parse_args()
    args.src.mkdir(parents=True, exist_ok=True)
    args.out.mkdir(parents=True, exist_ok=True)
    man_path = args.out / "manifest.json"
    man = json.loads(man_path.read_text()) if man_path.exists() else {}
    for r in striped(args.probe):
        href = r["href"]
        name = out_name(href)
        dst = args.out / name
        old = man.get(href)
        # The manifest is the record of what is published: the copy itself
        # is in the bucket, not on a CI runner, so an unchanged upstream file
        # is converted again only with --rebuild after CONVERT_VERSION moves.
        if old and old["etag"] == r["etag"] and old["size"] == r["size"]:
            if old.get("version") == CONVERT_VERSION:
                continue
            if not args.rebuild:
                print(f"notice: {name} was made with older options; keeping it (run with --rebuild "
                      "on a build machine)", flush=True)
                continue
        src = args.src / name
        if not src.exists() or src.stat().st_size != r["size"]:
            print(f"download {href}", flush=True)
            with requests.get(href, stream=True, timeout=120) as resp:
                resp.raise_for_status()
                with src.open("wb") as f:
                    for chunk in resp.iter_content(16 << 20):
                        f.write(chunk)
        resampling = "NEAREST" if is_classes(href) else "AVERAGE"
        tmp = dst.with_suffix(".tmp.tif")
        subprocess.run([
            # -stats embeds min/max/mean/stddev and valid percent (PTL-DAT-009, -010).
            "gdal_translate", "-q", "-stats", "-of", "COG",
            "-co", "COMPRESS=DEFLATE", "-co", "PREDICTOR=2", "-co", "LEVEL=6",
            "-co", "BLOCKSIZE=512", "-co", f"RESAMPLING={resampling}",
            "-co", "OVERVIEWS=IGNORE_EXISTING", "-co", "NUM_THREADS=8",
            "-co", "BIGTIFF=IF_SAFER",
            str(src), str(tmp),
        ], check=True)
        tmp.rename(dst)
        man[href] = {"etag": r["etag"], "size": r["size"], "name": name, "version": CONVERT_VERSION,
                     "hosted_size": dst.stat().st_size, "sha256": sha256_file(dst)}
        man_path.write_text(json.dumps(man, indent=1, sort_keys=True))
        src.unlink()
        print(f"converted {name}: {dst.stat().st_size / 1e9:.2f} GB", flush=True)
    man_path.write_text(json.dumps(man, indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
