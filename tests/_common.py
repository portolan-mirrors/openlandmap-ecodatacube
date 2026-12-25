"""Shared helpers for the gates: where the build is, and its documents."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
from config import BUILD, HOSTED, PUBLIC_BASE  # noqa: E402

__all__ = ["BUILD", "HOSTED", "PUBLIC_BASE", "ROOT", "docs", "fail"]


def docs(kind: str | None = None):
    """(path, document) for every STAC JSON document in the build."""
    for p in sorted(BUILD.rglob("*.json")):
        if "_sync" in p.parts:
            continue
        d = json.loads(p.read_text())
        if kind is None or d.get("type") == kind:
            yield p, d


def fail(errors: list[str], what: str) -> int:
    for e in errors[:50]:
        print("  " + e)
    if len(errors) > 50:
        print(f"  ... and {len(errors) - 50} more")
    print(f"{what}: {'FAIL' if errors else 'ok'} ({len(errors)} problem(s))")
    return 1 if errors else 0
