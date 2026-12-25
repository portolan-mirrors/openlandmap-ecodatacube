"""Each collection's items.parquet: its item JSON as stac-geoparquet rows.

The mirror is derived from the items (PORTO-FMT-040 to 042): one row per
item, links and relative asset hrefs made absolute so a row resolves from
anywhere.
"""
from __future__ import annotations

import copy
import sys
from pathlib import Path
from urllib.parse import urljoin

import pyarrow.parquet as pq
from stac_geoparquet.arrow import parse_stac_items_to_arrow, to_parquet

sys.path.insert(0, str(Path(__file__).resolve().parent))
from config import PUBLIC_BASE  # noqa: E402


def absolute_links(rel_path: str, item: dict) -> dict:
    base = f"{PUBLIC_BASE}/{rel_path}"
    out = copy.deepcopy(item)
    for l in out["links"]:
        if "://" not in l["href"]:
            l["href"] = urljoin(base, l["href"])
    for a in out["assets"].values():
        if "://" not in a["href"]:
            a["href"] = urljoin(base, a["href"])
    return out


def write_items_parquet(path: Path, built: list[tuple[str, dict]]) -> pq.ParquetFile:
    table = parse_stac_items_to_arrow([absolute_links(p, i) for p, i in built])
    path.parent.mkdir(parents=True, exist_ok=True)
    to_parquet(table, path)
    pf = pq.ParquetFile(path)
    if pf.metadata.num_rows != len(built):
        raise SystemExit(f"{path}: {pf.metadata.num_rows} rows for {len(built)} items")
    return pf
