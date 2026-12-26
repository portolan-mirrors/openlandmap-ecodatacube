"""The documented recipes return what the docs say.

Offline (default): each collection README's row count, run with DuckDB on
the local items.parquet. With --live: the same counts against the published
URL, then every SQL and Python block of every AGENTS.md and README.md as written (root,
sub-catalogs, groups, collections, periods): SQL must return a row, and a
recipe that states its printed value must print it.
"""
from __future__ import annotations

import re
import sys

import duckdb

from _common import BUILD, PUBLIC_BASE, docs, fail

COUNT = re.compile(r"The index holds (\d+) rows?")
PY = re.compile(r"```python\n(.*?)```", re.S)


SQL = re.compile(r"```sql\n(.*?)```", re.S)
STATED = re.compile(r"print\(value\)\s+#\s*([^,\s]+)")


def run_guides(con, errors: list[str]) -> None:
    """Every SQL and Python block of every published AGENTS.md and README.md, as written:
    SQL must run and return a row; Python must run, and where it states the
    printed value (`print(value)  # 81`), print exactly that."""
    import contextlib
    import io
    ns_sql = ns_py = 0
    for g in sorted([*BUILD.rglob("AGENTS.md"), *BUILD.rglob("README.md")]):
        rel = g.relative_to(BUILD).as_posix()
        text = g.read_text()
        for q in SQL.findall(text):
            q = "\n".join(line for line in q.splitlines() if not line.startswith(("INSTALL ", "LOAD ")))
            q = q.replace("INSTALL httpfs; LOAD httpfs;", "")
            try:
                rows = con.execute(q).fetchall()
            except Exception as e:  # noqa: BLE001
                errors.append(f"{rel}: SQL failed: {str(e)[:200]}")
                continue
            if not rows:
                errors.append(f"{rel}: SQL returned no rows")
            ns_sql += 1
        for body in PY.findall(text):
            buf = io.StringIO()
            try:
                with contextlib.redirect_stdout(buf):
                    exec(body, {})  # noqa: S102 - our own generated recipe
            except Exception as e:  # noqa: BLE001
                errors.append(f"{rel}: recipe failed: {str(e)[:200]}")
                continue
            ns_py += 1
            m = STATED.search(body)
            if m and buf.getvalue().strip() != m.group(1):
                errors.append(f"{rel}: recipe printed {buf.getvalue().strip()!r}, docs say {m.group(1)!r}")
    print(f"{ns_sql} SQL blocks and {ns_py} Python blocks ran live")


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
    print(f"{n} documented counts checked{' live' if live else ''}")
    if live:
        run_guides(con, errors)
    return fail(errors, "queries")


if __name__ == "__main__":
    sys.exit(main())
