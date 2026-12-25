"""Every collection with items has an items.parquet whose rows are its
items (PORTO-FMT-040 to 042). A single-file collection, which carries its one
COG as a collection asset and has no items, is exempt."""
from __future__ import annotations

import sys

import pyarrow.parquet as pq

from _common import docs, fail


def item_ids(cdir, coll) -> set[str]:
    ids = set()
    for l in coll["links"]:
        if l["rel"] == "item":
            ids.add(l["href"].rsplit("/", 1)[-1].removesuffix(".json"))
    for sub in cdir.glob("*/catalog.json"):
        import json
        for l in json.loads(sub.read_text())["links"]:
            if l["rel"] == "item":
                ids.add(l["href"].rsplit("/", 1)[-1].removesuffix(".json"))
    return ids


def main() -> int:
    errors = []
    n = exempt = 0
    for p, c in docs("Collection"):
        ids = item_ids(p.parent, c)
        if not ids:
            data = [a for a in c["assets"].values() if "data" in a.get("roles", [])]
            if len(data) < 1:
                errors.append(f"{c['id']}: no items and no collection-level data asset")
            exempt += 1
            continue
        a = c["assets"].get("items")
        if not a or a.get("type") != "application/vnd.apache.parquet":
            errors.append(f"{c['id']}: {len(ids)} items but no items.parquet asset")
            continue
        t = pq.read_table(p.parent / a["href"], columns=["id"])
        rows = set(t.column("id").to_pylist())
        if rows != ids:
            errors.append(f"{c['id']}: items.parquet rows differ from items ({len(rows)} vs {len(ids)})")
        if a.get("table:row_count") != len(ids):
            errors.append(f"{c['id']}: table:row_count {a.get('table:row_count')} != {len(ids)}")
        n += 1
    print(f"{n} item indexes, {exempt} single-file collections exempt")
    return fail(errors, "item indexes")


if __name__ == "__main__":
    sys.exit(main())
