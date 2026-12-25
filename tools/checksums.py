"""Compute file:checksum values for linked COGs that are cheap to hash.

OpenGeoHub's STAC states a `file:checksum` for every asset, but those values
are not digests of the bytes served (checked against MD5, SHA-1 and SHA-256
on files whose size matches), so the mirror cannot carry them.

What this script records instead, keyed by href, with the ETag and size it
was computed for:

- objects whose ETag is a plain MD5 (single-part uploads) need no read: the
  ETag is the MD5 of the bytes, and the build encodes it as a multihash;
- other objects up to --max-bytes are streamed once and hashed with SHA-256.

Larger multipart objects are left without a checksum, which core.md allows
for data a catalog links but does not host ("Omit a field if a valid value
is unavailable"). A changed ETag invalidates the entry, so a sync rehashes
only replaced files.

Usage: python tools/checksums.py PROBE.jsonl CHECKSUMS.json [--max-bytes N]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import requests

MD5 = re.compile(r"^[0-9a-f]{32}$")
DEFAULT_MAX = 1_000_000_000
WORKERS = 8
_local = threading.local()


def session() -> requests.Session:
    if not hasattr(_local, "s"):
        _local.s = requests.Session()
        _local.s.headers["User-Agent"] = "portolan-mirror (+https://github.com/portolan-mirrors/openlandmap-ecodatacube)"
    return _local.s


def sha256_of(href: str, size: int) -> str:
    for attempt in range(5):
        try:
            h = hashlib.sha256()
            n = 0
            with session().get(href, stream=True, timeout=120) as r:
                r.raise_for_status()
                for chunk in r.iter_content(8 << 20):
                    h.update(chunk)
                    n += len(chunk)
            if n != size:
                raise IOError(f"read {n} bytes, expected {size}")
            return h.hexdigest()
        except (requests.RequestException, IOError):
            time.sleep(5 * 2 ** attempt)
    raise RuntimeError(f"could not hash {href}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("probe", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--max-bytes", type=int, default=DEFAULT_MAX)
    args = ap.parse_args()
    state = json.loads(args.out.read_text()) if args.out.exists() else {}
    probe = [json.loads(l) for l in args.probe.read_text().splitlines()]
    todo = []
    for r in probe:
        if r.get("status") != 200 or not r.get("size"):
            continue
        href, etag, size = r["href"], r.get("etag", ""), r["size"]
        old = state.get(href)
        if old and old["etag"] == etag and old["size"] == size:
            continue
        if MD5.match(etag):
            state[href] = {"etag": etag, "size": size, "md5": etag}
        elif "tif" in r and size <= args.max_bytes:
            todo.append((href, etag, size))
        else:
            state.pop(href, None)
    total = sum(s for _h, _e, s in todo)
    print(f"hashing {len(todo)} files, {total / 1e9:.1f} GB", flush=True)
    done = 0
    t0 = time.time()
    with ThreadPoolExecutor(WORKERS) as pool:
        futs = {pool.submit(sha256_of, h, s): (h, e, s) for h, e, s in todo}
        for i, fut in enumerate(as_completed(futs), 1):
            h, e, s = futs[fut]
            try:
                state[h] = {"etag": e, "size": s, "sha256": fut.result()}
            except RuntimeError as err:
                print(f"warn: {err}", flush=True)
            done += s
            if i % 200 == 0:
                rate = done / (time.time() - t0) / 1e6
                print(f"  {i}/{len(todo)} files, {done / 1e9:.1f} GB, {rate:.0f} MB/s", flush=True)
                args.out.write_text(json.dumps(state, indent=0, sort_keys=True))
    args.out.write_text(json.dumps(state, indent=0, sort_keys=True))
    print(f"done: {len(state)} checksums", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
