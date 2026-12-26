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
    """is_empty_layer holds only while every data file of a listed
    collection carries the recorded ETag (synthetic collections, no state)."""
    import model

    def coll(cid, etags):
        items = [model.Item(id=f"i{k}", upstream={}, start="2000", end="2000", bbox=[0, 0, 1, 1], proj={},
                            assets=[model.Asset(key="d", href=f"https://h/{k}.tif", kind="data", upstream={},
                                                probe={"etag": e})])
                 for k, e in enumerate(etags)]
        return model.Coll(src="s", uid=cid, id=cid, upstream={}, theme="t", groups=[], items=items)

    layers = {"x-empty": "E"}
    cases = [(coll("x-empty", ["E", "E"]), True, "every file carries the empty ETag"),
             (coll("x-empty", ["E", "F"]), False, "one file was replaced"),
             (coll("x-empty", []), False, "no data files"),
             (coll("x-other", ["E", "E"]), False, "not listed")]
    for c, want, why in cases:
        if model.is_empty_layer(c, layers) != want:
            errors.append(f"is_empty_layer is {not want} when {why}")


def main() -> int:
    errors: list[str] = []
    check_stages(errors)
    check_probe(errors)
    check_removed_collection(errors)
    check_empty_layer(errors)
    return _common.fail(errors, "sync logic")


if __name__ == "__main__":
    sys.exit(main())
