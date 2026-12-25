"""Every relative link and asset resolves inside the build; every catalog
and collection has its docs and navigation links (alternate, vcs, issues,
about); every collection states a licence with a license link."""
from __future__ import annotations

import json
import sys

from _common import HOSTED, docs, fail

NAV = {"alternate", "vcs", "issues", "about"}


def main() -> int:
    errors = []
    hosted = set()
    man = HOSTED / "manifest.json"
    if man.exists():
        hosted = {v["name"] for v in json.loads(man.read_text()).values() if isinstance(v, dict) and "name" in v}
    for p, d in docs():
        hrefs = [(l["href"], l["rel"]) for l in d.get("links", [])]
        hrefs += [(a["href"], "asset") for a in d.get("assets", {}).values()]
        for h, rel in hrefs:
            if "://" in h:
                continue
            t = (p.parent / h)
            if not t.exists():
                # A hosted COG copy is linked only where the matching
                # conversion output is on disk; elsewhere it is already
                # published and the build leaves it out of the tree.
                if t.name in hosted:
                    continue
                errors.append(f"{p}: {rel} {h} does not resolve")
        if d.get("type") in ("Catalog", "Collection"):
            rels = {l["rel"] for l in d["links"]}
            missing = NAV - rels
            if missing:
                errors.append(f"{p}: missing navigation links {sorted(missing)}")
            for name in ("README.md", "AGENTS.md"):
                if not (p.parent / name).exists():
                    errors.append(f"{p.parent}: no {name}")
            if "updated" not in d:
                errors.append(f"{p}: no updated")
        if d.get("type") == "Collection":
            if not d.get("license"):
                errors.append(f"{d['id']}: no license")
            if not any(l["rel"] == "license" for l in d["links"]):
                errors.append(f"{d['id']}: no license link")
    return fail(errors, "links")


if __name__ == "__main__":
    sys.exit(main())
