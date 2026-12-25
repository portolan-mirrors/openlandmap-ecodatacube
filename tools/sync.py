"""Bring the mirror up to date with OpenGeoHub's catalogs, then build.

    python tools/sync.py --pull-only   # build from the published state (upstream is read only to redraw a changed thumbnail)
    python tools/sync.py               # pull, re-read upstream, rebuild what changed

The working state (the harvested STAC JSON, the asset probe, the checksums,
the hosted-copy manifest, the samples and thumbnails, and each collection's
`updated` record) lives outside git. Each publish carries it to the bucket as
one deterministic archive, `_sync/state.tar.gz`, and the next run starts
from it over public HTTPS, so CI needs no credentials to build.

A run first HEADs both catalogs and every collection document; when no
ETag moved it prints `changed=false` and stops (about 270 small requests).
Otherwise, or with --force:

1. re-reads both upstream catalogs (about 6,700 small JSON documents);
2. HEADs every asset href, and reads the TIFF header only of a COG that is new
   or whose ETag or size changed (tools/probe_assets.py);
3. hashes only new or changed COGs of 1 GB or less (tools/checksums.py);
4. converts only new or changed striped GeoTIFFs (tools/convert.py);
5. re-samples and redraws thumbnails only where the file or render changed;
6. rebuilds build/catalog/ and writes the new state archive into it.

tools/publish.py then uploads only files whose bytes changed. When nothing
changed upstream, the build is byte-identical and nothing is uploaded.
"""

from __future__ import annotations

import argparse
import gzip
import io
import os
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from config import BUILD, HOSTED, PUBLIC_BASE, UPSTREAM, WORK  # noqa: E402

TOOLS = Path(__file__).resolve().parent
STATE_URL = f"{PUBLIC_BASE}/_sync/state.tar.gz"
# What the archive holds, as (archive prefix, local directory, members).
# Members are files or directories under the local directory.
PARTS = [
    ("work", WORK, ["probe.jsonl", "checksums.json", "updated.json", "samples", "thumbs"]),
    ("upstream", UPSTREAM, ["state.json", "openlandmap", "ecodatacube", "_sld"]),
    ("hosted", HOSTED, ["manifest.json"]),
]


def run(*args: str) -> None:
    print("+", " ".join(args), flush=True)
    subprocess.run([sys.executable, *args], check=True)


def pull() -> bool:
    r = requests.get(STATE_URL, timeout=300)
    if r.status_code == 404:
        print(f"no published state at {STATE_URL}; starting empty")
        return False
    r.raise_for_status()
    with tarfile.open(fileobj=io.BytesIO(r.content), mode="r:gz") as tar:
        for m in tar.getmembers():
            top, _, rest = m.name.partition("/")
            dest = {p: d for p, d, _ in PARTS}.get(top)
            if dest is None or not rest or ".." in Path(rest).parts or not (m.isfile() or m.isdir()):
                continue
            target = dest / rest
            if m.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(tar.extractfile(m).read())
    print(f"pulled {len(r.content) / 1e6:.1f} MB of state")
    return True


def files_of(base: Path, members: list[str]) -> list[Path]:
    out = []
    for m in members:
        p = base / m
        if p.is_file():
            out.append(p)
        elif p.is_dir():
            out += sorted(q for q in p.rglob("*") if q.is_file())
    return out


def write_state(dest: Path) -> None:
    """A byte-stable archive: sorted members, zero mtimes and owners, and a
    gzip header without a timestamp, so unchanged state publishes nothing."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.PAX_FORMAT) as tar:
        for prefix, base, members in PARTS:
            for p in files_of(base, members):
                info = tarfile.TarInfo(f"{prefix}/{p.relative_to(base).as_posix()}")
                data = p.read_bytes()
                info.size, info.mtime, info.mode = len(data), 0, 0o644
                tar.addfile(info, io.BytesIO(data))
    with open(dest, "wb") as f, gzip.GzipFile(fileobj=f, mode="wb", mtime=0, filename="") as gz:
        gz.write(buf.getvalue())


def upstream_changed() -> bool:
    """True when either upstream catalog or any collection document has a
    new ETag (HEAD requests only: 2 catalogs and about 270 collections).
    OpenGeoHub's STAC is static, so a new or changed item changes its
    collection's item links and so its ETag."""
    import json
    from urllib.parse import urljoin
    from config import SOURCES
    path = UPSTREAM / "state.json"
    if not path.exists():
        return True
    state = json.loads(path.read_text())
    s = requests.Session()
    for source, url in SOURCES.items():
        old = state.get(source, {})
        r = s.head(url, timeout=60)
        if r.headers.get("ETag", "").strip('"') != old.get("catalog", {}).get("etag"):
            print(f"{source}: catalog changed")
            return True
        for cid, e in old.get("collections", {}).items():
            r = s.head(urljoin(url, e["href"]), timeout=60)
            if r.status_code != 200 or r.headers.get("ETag", "").strip('"') != e.get("etag"):
                print(f"{source}/{cid}: collection changed")
                return True
    return False


def update() -> None:
    probe, sums = WORK / "probe.jsonl", WORK / "checksums.json"
    run(str(TOOLS / "fetch_upstream.py"), str(UPSTREAM))
    run(str(TOOLS / "probe_assets.py"), str(UPSTREAM), str(probe), "--refresh")
    run(str(TOOLS / "checksums.py"), str(probe), str(sums))
    src = Path(os.environ.get("MIRROR_DOWNLOADS", HOSTED.parent / "striped"))
    run(str(TOOLS / "convert.py"), str(probe), str(src), str(HOSTED))
    shutil.rmtree(src, ignore_errors=True)
    run(str(TOOLS / "sample.py"), str(UPSTREAM), str(probe), str(sums), str(HOSTED), str(WORK / "samples"))
    redraw()


def redraw() -> None:
    run(str(TOOLS / "build.py"), "--renders-only")
    run(str(TOOLS / "thumbnails.py"), str(WORK / "samples"), str(WORK / "thumbs"),
        "--renders", str(WORK / "renders.json"), "--cache", str(WORK / "basemaps"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pull-only", action="store_true", help="build from the published state; upstream is read only to redraw thumbnails whose render changed")
    ap.add_argument("--no-pull", action="store_true", help="use the local state as it is")
    ap.add_argument("--force", action="store_true",
                    help="re-read upstream even when no catalog or collection ETag moved (re-HEADs every asset)")
    ap.add_argument("--local", action="store_true",
                    help="build from the local state as it is (after the manual chain, or convert.py --rebuild): "
                         "redraw changed thumbnails, build, and write the state archive; reads nothing published")
    args = ap.parse_args()
    if args.local:
        args.no_pull = args.pull_only = True
    for d in (WORK, UPSTREAM, HOSTED):
        d.mkdir(parents=True, exist_ok=True)
    if not args.no_pull:
        pull()
    if args.pull_only:
        # Redraw any thumbnail whose render or drawing code changed in this
        # checkout (a tools/ change merged); unchanged ones are kept.
        redraw()
    else:
        if not args.force and not upstream_changed():
            # The last line is read by sync.yml.
            print("changed=false")
            return 0
        update()
    run(str(TOOLS / "build.py"))
    write_state(BUILD / "_sync" / "state.tar.gz")
    print("changed=true")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
