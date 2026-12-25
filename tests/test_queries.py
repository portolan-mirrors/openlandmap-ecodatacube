"""The documented recipes return what the docs say.

Offline (default): each collection README's row count, run with DuckDB on
the local items.parquet. With --live: the same SQL against the published
URL, and the rasterio point read of every collection AGENTS.md, comparing
the printed value (a range read of OpenGeoHub's COG per collection).
"""
from __future__ import annotations

import re
import sys

import duckdb

from _common import BUILD, PUBLIC_BASE, docs, fail

COUNT = re.compile(r"The index holds (\d+) rows?")
PY = re.compile(r"```python\n(.*?)```", re.S)


def main() -> int:
    live = "--live" in sys.argv
    con = duckdb.connect()
    if live:
        con.execute("INSTALL httpfs; LOAD httpfs;")
    errors = []
    n = 0
    for p, c in docs("Collection"):
        readme = (p.parent / "README.md").read_text()
        m = COUNT.search(readme)
        if "items" in c["assets"]:
            if not m:
                errors.append(f"{c['id']}: README states no row count")
                continue
            rel = p.parent.relative_to(BUILD).as_posix()
            src = f"{PUBLIC_BASE}/{rel}/items.parquet" if live else str(p.parent / "items.parquet")
            got = con.execute(f"SELECT count(*) FROM read_parquet('{src}')").fetchone()[0]
            if got != int(m.group(1)):
                errors.append(f"{c['id']}: README says {m.group(1)} rows, query returns {got}")
            n += 1
        if live:
            code = PY.search((p.parent / "AGENTS.md").read_text())
            if code and "# " in code.group(1):
                body = code.group(1)
                want = body.rsplit("# ", 1)[1].strip()
                ns: dict = {}
                import contextlib
                import io
                buf = io.StringIO()
                try:
                    with contextlib.redirect_stdout(buf):
                        exec(body, ns)  # noqa: S102 - our own generated recipe
                except Exception as e:  # noqa: BLE001
                    errors.append(f"{c['id']}: recipe failed: {e}")
                    continue
                if buf.getvalue().strip() != want:
                    errors.append(f"{c['id']}: recipe printed {buf.getvalue().strip()!r}, docs say {want!r}")
    print(f"{n} documented counts checked{' live' if live else ''}")
    return fail(errors, "queries")


if __name__ == "__main__":
    sys.exit(main())
