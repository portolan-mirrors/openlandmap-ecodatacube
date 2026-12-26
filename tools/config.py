"""Shared settings for the OpenLandMap + EcoDataCube mirror tools."""

import os
from pathlib import Path

SLUG = "openlandmap-ecodatacube"
PUBLIC_BASE = f"https://data.source.coop/portolan-mirrors/{SLUG}"
SOURCE_COOP = f"https://source.coop/portolan-mirrors/{SLUG}"
REPO = f"https://github.com/portolan-mirrors/{SLUG}"
BROWSER = "https://browser.portolan-sdi.org/#/external/"
CONTACT = "nissim@radiant.earth"

# OpenGeoHub's static STAC catalogs on Wasabi, keyed by the sub-catalog name
# this mirror gives them.
SOURCES = {
    "openlandmap": "https://s3.eu-central-1.wasabisys.com/stac/openlandmap/catalog.json",
    "ecodatacube": "https://s3.eu-central-1.wasabisys.com/stac/odse/catalog.json",
}

# Parallel HTTP workers for Wasabi and OpenGeoHub's S3 hosts (brief: ~16 max).
WORKERS = 16

ROOT = Path(__file__).resolve().parent.parent
# Hand-written inputs: root/sub-catalog/group README.md and AGENTS.md.
CATALOG = ROOT / "catalog"
BUILD = ROOT / "build" / "catalog"
# Working state outside git (harvest, probe, checksums, samples, thumbnails).
# CI pulls it from the bucket's _sync/ prefix (tools/sync.py).
# Each can be moved with an environment variable (CI uses a temp dir).
WORK = Path(os.environ.get("MIRROR_WORK", Path.home() / SLUG / "work"))
UPSTREAM = Path(os.environ.get("MIRROR_UPSTREAM", Path("/scratch/work") / SLUG / "upstream"))
HOSTED = Path(os.environ.get("MIRROR_HOSTED", Path("/scratch/work") / SLUG / "hosted"))


def browser_url(public_json_url: str) -> str:
    return BROWSER + public_json_url.removeprefix("https://")

# Layers whose upstream overviews hold almost no data (the building mask's
# coarsest overviews have 26 non-zero pixels in 1.1 million), so a sample of
# the whole extent finds nothing to draw or colour. Their sample and
# thumbnail are a full-resolution window around this lon/lat instead.
SAMPLE_HINTS = {
    "edc-building-mask_wsf": (2.35, 48.86),  # Paris
}

# Thumbnails kept at the whole extent although tools/thumbnails.py would
# pick a regional window: for these the regional windows read as one flat
# class (checked by eye on the contact sheet).
THUMB_EXTENT = {"olm-grtgroup_usda-soiltax"}

# Layers left out because every file holds only nodata, keyed to the ETag
# that all of their data files share. Checked 2026-12-26 for
# edc-lcv_landcover-334: its 20 yearly files are one 38 MB file (one
# SHA-256), every pixel of its 1:64 overview is 0 (nodata), and sampled
# full-resolution windows held no data; the sibling CORINE classes are
# about 1 GB a year. When OpenGeoHub replaces the files, their ETag changes
# and the collection is built again.
EMPTY_LAYERS = {"edc-lcv_landcover-334": "a4400bab8296e00f9f57e5fbcba00555-10"}
