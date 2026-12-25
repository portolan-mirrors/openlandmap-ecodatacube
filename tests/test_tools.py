"""Unit checks of the render logic on small, fixed inputs."""
from __future__ import annotations

import sys

import numpy as np

import _common
import sld

assert _common.ROOT  # importing _common puts tools/ on the path


def main() -> int:
    errors = []
    ramp = {"type": "ramp", "entries": [
        {"quantity": 4.0, "color": "#FF0000", "opacity": 1.0, "label": "4"},
        {"quantity": 8.5, "color": "#0000FF", "opacity": 1.0, "label": "8.5"}]}
    # pH stored x 10: the SLD's 4 to 8.5 must be scaled to 40 to 85.
    r = sld.render_for(ramp, "ph", "pH", "uint8", 255, np.arange(40, 86, dtype=np.uint8))
    if r["_factor"] != 10 or r["_stops"][0]["value"] != 40:
        errors.append(f"pH x 10 not detected: {r['_factor']}")
    # Skewed probabilities near zero keep the SLD as written.
    probs = np.concatenate([np.ones(900), np.arange(1, 100)]).astype(np.uint8)
    pr = {"type": "ramp", "entries": [
        {"quantity": 10.0, "color": "#FFFFFF", "opacity": 1.0, "label": ""},
        {"quantity": 90.0, "color": "#006400", "opacity": 1.0, "label": ""}]}
    if sld.render_for(pr, "p", "p", "uint8", 0, probs)["_factor"] != 1:
        errors.append("skewed probabilities were rescaled")
    classes = {"type": "values", "entries": [
        {"quantity": 0.0, "color": "#FFFFFF", "opacity": 1.0, "label": "Filled value (0)"},
        {"quantity": 10.0, "color": "#FFFF64", "opacity": 1.0, "label": "Cropland"}]}
    c = sld.render_for(classes, "lc", "lc", "uint8", None, np.array([0, 10]))
    if "0" in c["colormap"] or "10" not in c["colormap"]:
        errors.append(f"fill class not transparent: {c['colormap']}")
    for e in errors:
        print("  " + e)
    print(f"tools: {'FAIL' if errors else 'ok'}")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
