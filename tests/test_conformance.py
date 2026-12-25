"""rashid on the local build: no error-severity finding outside ACCEPTED.

The data and hosting checks (--data, --live) are left out: the data is
230 TB on OpenGeoHub's servers. docs/conformance.md explains the warnings.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys

from _common import BUILD, fail

ACCEPTED: set[str] = set()  # each needs a row in docs/conformance.md
RANGE = ((0, 5, 2), (0, 6, 0))


def main() -> int:
    exe = shutil.which("rashid")
    if not exe:
        print("rashid is not installed: pip install 'rashid>=0.5.2,<0.6.0'")
        return 1
    out = subprocess.run([exe, "--version"], capture_output=True, text=True).stdout
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", out)
    ver = tuple(int(x) for x in m.groups()) if m else (0, 0, 0)
    if not (RANGE[0] <= ver < RANGE[1]):
        print(f"rashid {ver} is outside {RANGE}")
        return 1
    r = subprocess.run([exe, "check", str(BUILD), "--schema", "--extensions", "--no-data", "--no-live", "--json"],
                       capture_output=True, text=True)
    try:
        report = json.loads(r.stdout)
    except json.JSONDecodeError:
        print(r.stdout[-2000:], r.stderr[-2000:])
        return 1
    errors = [f"{f['rule_id']} {f['path']}: {f['message'][:160]}" for f in report["findings"]
              if f["severity"] == "error" and f["rule_id"] not in ACCEPTED]
    by_rule = {x["rule_id"]: x["count"] for x in report["summary"]["by_rule"] if x["severity"] == "warning"}
    print(f"rashid {'.'.join(map(str, ver))}: {report['files_checked']} files, warnings {by_rule}")
    return fail(errors, "conformance")


if __name__ == "__main__":
    sys.exit(main())
