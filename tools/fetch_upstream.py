"""Mirror OpenGeoHub's two static STAC catalogs (JSON only) to a local folder.

Reads the OpenLandMap and EcoDataCube catalogs on Wasabi, then every
collection and every item they link. No COG bytes are read. Each document is
written under OUT/<source>/<path as on Wasabi>, and a state file records the
ETag and Last-Modified of every catalog and collection document, so a sync can
tell which collections changed without re-reading their items.

Usage: python tools/fetch_upstream.py OUT [--only SOURCE/COLLECTION ...]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urljoin

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from config import SOURCES, WORKERS  # noqa: E402

SESSION = requests.Session()
SESSION.headers["User-Agent"] = "portolan-mirror (+https://github.com/portolan-mirrors/openlandmap-ecodatacube)"


def get(url: str, tries: int = 5) -> requests.Response:
    for attempt in range(tries):
        try:
            r = SESSION.get(url, timeout=60)
            if r.status_code == 200:
                return r
            if r.status_code in (429, 500, 502, 503, 504):
                time.sleep(2 ** attempt)
                continue
            r.raise_for_status()
        except requests.HTTPError:
            raise
        except requests.RequestException:  # connection errors and timeouts
            time.sleep(2 ** attempt)
    raise RuntimeError(f"GET {url} failed after {tries} tries")


def save(out: Path, rel: str, r: requests.Response) -> dict:
    path = out / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(r.content)
    return r.json()


def stamp(r: requests.Response) -> dict:
    return {"etag": r.headers.get("ETag", "").strip('"'), "last_modified": r.headers.get("Last-Modified", "")}


def fetch_collection(out: Path, source: str, root_url: str, col_rel: str) -> dict:
    """Fetch one collection and all its items; return its state entry."""
    col_url = urljoin(root_url, col_rel)
    r = get(col_url)
    col = save(out, f"{source}/{col_rel}", r)
    entry = {"href": col_rel, **stamp(r), "items": 0}
    base = col_rel.rsplit("/", 1)[0] + "/"
    item_rels = [base + l["href"].removeprefix("./") for l in col["links"] if l["rel"] == "item"]
    for rel in item_rels:
        save(out, f"{source}/{rel}", get(urljoin(root_url, rel)))
    entry["items"] = len(item_rels)
    return entry


def sld_name(href: str) -> str:
    return hashlib.sha1(href.encode()).hexdigest()[:16] + ".sld"


def fetch_slds(out: Path, sources: list[str]) -> int:
    """Each distinct SLD the items link, to OUT/_sld/ (the build reads their
    colour maps). Refetched every run: there are fewer than 200, all small."""
    hrefs = set()
    for source in sources:
        for f in (out / source).glob("*/*/*.json"):
            for a in json.loads(f.read_text())["assets"].values():
                if a["href"].endswith(".sld"):
                    hrefs.add(a["href"])
    d = out / "_sld"
    d.mkdir(exist_ok=True)

    def one(h: str) -> None:
        try:
            (d / sld_name(h)).write_bytes(get(h).content)
        except requests.HTTPError:
            # Definitively missing (404, 403): that collection falls back to
            # this mirror's render, and an earlier copy is not reused.
            (d / sld_name(h)).unlink(missing_ok=True)
        except RuntimeError:
            # No answer: keep the copy from the last harvest. Without one,
            # fail, rather than publish this mirror's fallback as if the SLD
            # had no colour map.
            if not (d / sld_name(h)).exists():
                raise
            print(f"warn: no answer for {h}; keeping the last harvested copy", flush=True)

    with ThreadPoolExecutor(WORKERS) as pool:
        list(pool.map(one, sorted(hrefs)))
    return len(hrefs)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument("--only", nargs="*", default=None, help="SOURCE/COLLECTION_ID to refetch")
    args = ap.parse_args()
    out: Path = args.out
    out.mkdir(parents=True, exist_ok=True)
    state_path = out / "state.json"
    state = json.loads(state_path.read_text()) if state_path.exists() else {}

    for source, root_url in SOURCES.items():
        r = get(root_url)
        cat = save(out, f"{source}/catalog.json", r)
        children = [l["href"].removeprefix("./") for l in cat["links"] if l["rel"] == "child"]
        if args.only is not None:
            wanted = {o.split("/", 1)[1] for o in args.only if o.startswith(source + "/")}
            children = [c for c in children if c.split("/")[0] in wanted]
        src_state = state.setdefault(source, {"catalog": {}, "collections": {}})
        src_state["catalog"] = stamp(r)
        with ThreadPoolExecutor(WORKERS) as pool:
            entries = list(pool.map(lambda c: fetch_collection(out, source, root_url, c), children))
        if args.only is None:
            # A full fetch: collections no longer in the catalog leave the state.
            src_state["collections"] = {}
        for c, e in zip(children, entries):
            src_state["collections"][c.split("/")[0]] = e
        print(f"{source}: {len(entries)} collections, {sum(e['items'] for e in entries)} items", flush=True)

    print(f"SLDs: {fetch_slds(out, list(SOURCES))}", flush=True)
    state_path.write_text(json.dumps(state, indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
