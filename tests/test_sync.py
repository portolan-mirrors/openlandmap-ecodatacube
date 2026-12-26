"""Offline checks of the sync and publish logic, with HTTP stubbed:

- publish.stages() uploads data before documents, deeper catalogs before
  the root, and _sync/ last;
- an inconclusive HEAD keeps an asset's earlier probe record, and a new href
  with no answer fails the probe run;
- fetch_upstream drops collections that left the catalog, so the next
  upstream_changed() check settles to False;
- EMPTY_LAYERS drops a layer only while its files are the recorded empty
  file.
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

import _common
import fetch_upstream
import probe_assets
import publish
import sync

assert _common.ROOT


class Resp:
    def __init__(self, status=200, etag="e", body=None):
        self.status_code, self.headers = status, {"ETag": f'"{etag}"', "Content-Length": "10"}
        self.content = json.dumps(body or {}).encode()

    def json(self):
        return json.loads(self.content)

    def raise_for_status(self):
        pass


def check_stages(errors):
    up = [publish.Upload(Path(k), k, "x") for k in (
        "p/catalog.json", "p/a/catalog.json", "p/a/c/collection.json", "p/a/c/i/i.json",
        "p/a/c/thumbnail.png", "p/_sync/state.tar.gz", "p/a/c/README.md")]
    order = [u.key for s in publish.stages(up, "p/") for u in s]
    if order[0] != "p/a/c/thumbnail.png" or order[-1] != "p/_sync/state.tar.gz":
        errors.append(f"stage order: {order}")
    if order.index("p/a/catalog.json") > order.index("p/catalog.json"):
        errors.append("root before a child catalog")


def check_probe(errors):
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        up = d / "up" / "s" / "c" / "i"
        up.mkdir(parents=True)
        (up / "i.json").write_text(json.dumps({"assets": {
            "a": {"href": "https://h/a.png", "type": "image/png"}}}))
        out = d / "probe.jsonl"
        good = {"href": "https://h/a.png", "status": 200, "size": 10, "etag": "x"}
        out.write_text(json.dumps(good) + "\n")
        probe_assets.head = lambda href: {"status": None}
        sys.argv = ["probe_assets.py", str(d / "up"), str(out), "--refresh"]
        rc = probe_assets.main()
        rec = json.loads(out.read_text().splitlines()[0])
        if rc != 0 or rec.get("status") != 200:
            errors.append(f"inconclusive HEAD dropped a known asset: rc={rc} {rec}")
        (up / "i.json").write_text(json.dumps({"assets": {
            "b": {"href": "https://h/new.png", "type": "image/png"}}}))
        for run in (1, 2):  # a rerun during the same outage must fail too
            if probe_assets.main() != 1:
                errors.append(f"a new href with no answer did not fail probe run {run}")


def check_removed_collection(errors):
    with tempfile.TemporaryDirectory() as d:
        out = Path(d)
        cats = {"https://x/s/catalog.json": {"links": [{"rel": "child", "href": "./a/collection.json"}]},
                "https://x/s/a/collection.json": {"links": []}}
        fetch_upstream.SOURCES.clear()
        fetch_upstream.SOURCES["s"] = "https://x/s/catalog.json"
        fetch_upstream.get = lambda url, tries=5: Resp(body=cats[url])
        (out / "state.json").write_text(json.dumps({"s": {"catalog": {}, "collections": {
            "gone": {"href": "gone/collection.json", "etag": "e"}}}}))
        sys.argv = ["fetch_upstream.py", str(out)]
        fetch_upstream.main()
        state = json.loads((out / "state.json").read_text())
        if "gone" in state["s"]["collections"]:
            errors.append("a removed collection stayed in the state")
        sync.UPSTREAM = out

        class S:
            def head(self, url, timeout=60):
                return Resp(200 if url in cats else 404)
        sync.requests.Session = S
        import config
        config.SOURCES.clear()
        config.SOURCES["s"] = "https://x/s/catalog.json"
        if sync.upstream_changed():
            errors.append("upstream_changed() is True after the removal was processed")


def check_empty_layer(errors):
    """EMPTY_LAYERS drops a collection while every data file carries the
    recorded ETag, and keeps it once one file differs. Runs on copies of the
    harvested probe with the ETags set by the test, so it holds whatever
    upstream currently serves."""
    import model
    from config import EMPTY_LAYERS, HOSTED, UPSTREAM, WORK
    probe = WORK / "probe.jsonl"
    if not EMPTY_LAYERS:
        return
    if not probe.exists():
        errors.append("empty-layer check needs the harvested state (run tools/sync.py --pull-only)")
        return
    cid, etag = next(iter(EMPTY_LAYERS.items()))
    rest = (WORK / "checksums.json", HOSTED / "manifest.json")
    found = [c for c in model.load(UPSTREAM, probe, *rest) if c.id == cid]
    if not found:
        print(f"empty-layer check: {cid} is no longer upstream; skipped")
        return
    c = found[0]
    hrefs = set()
    for f in (UPSTREAM / c.src / c.uid).glob("*/*.json"):
        for a in json.loads(f.read_text())["assets"].values():
            if a["href"].endswith(".tif"):
                hrefs.add(a["href"])
    records = [json.loads(line) for line in probe.read_text().splitlines()]

    def load_with(changed: str | None):
        out = []
        for r in records:
            if r["href"] in hrefs:
                r = {**r, "etag": "replaced-upstream" if r["href"] == changed else etag}
            out.append(json.dumps(r))
        with tempfile.TemporaryDirectory() as d:
            p2 = Path(d) / "probe.jsonl"
            p2.write_text("\n".join(out) + "\n")
            return next(x for x in model.load(UPSTREAM, p2, *rest) if x.id == cid)

    if load_with(None).items:
        errors.append(f"{cid}: not dropped while every file carries the empty ETag")
    if not load_with(sorted(hrefs)[0]).items:
        errors.append(f"{cid}: still dropped after one file's ETag changed")


def main() -> int:
    errors: list[str] = []
    check_stages(errors)
    check_probe(errors)
    check_removed_collection(errors)
    check_empty_layer(errors)
    return _common.fail(errors, "sync logic")


if __name__ == "__main__":
    sys.exit(main())
