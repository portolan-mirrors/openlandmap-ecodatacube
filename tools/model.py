"""Normalise OpenGeoHub's two STAC catalogs into the shape this mirror publishes.

Pure functions over the harvested JSON (tools/fetch_upstream.py), the asset
probe (tools/probe_assets.py) and the checksum state (tools/checksums.py).
Nothing here reads the network. tools/sample.py, tools/thumbnails.py and
tools/build.py all start from ``load()``.

What changes on the way through, and why:

- Collection ids become ``olm-…`` / ``edc-…`` with dots turned into hyphens:
  Portolan ids are ``[a-z0-9_-]`` (PORTO-CORE-016), and nine ids exist in
  both catalogs.
- Footprints come from each COG's own header. Many OpenLandMap items state
  latitude before longitude.
- Assets that are missing upstream (HTTP 404), VRT mosaics typed as COGs,
  and links to third-party web pages typed as data are left out, and
  reported by the build.
- OpenGeoHub's ``file:checksum`` values do not match the bytes, so checksums
  come from tools/checksums.py; sizes come from the HEAD probe.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from rasterio.warp import transform_bounds

from config import EMPTY_LAYERS

COG = "image/tiff; application=geotiff; profile=cloud-optimized"
GEOTIFF = "image/tiff; application=geotiff"

SUBCATALOGS = {
    "openlandmap": {
        "prefix": "olm",
        "title": "OpenLandMap",
        "theme_field": "Theme",
        "browser": "https://stac.openlandmap.org",
    },
    "ecodatacube": {
        "prefix": "edc",
        "title": "EcoDataCube",
        "theme_field": "class",
        "browser": "https://stac.ecodatacube.eu",
    },
}

# The publisher's own topic field, as slug and title. OpenLandMap's `Theme`
# and EcoDataCube's `class` name these groups.
THEMES = {
    ("openlandmap", "Geology and Soils"): ("soils-geology", "Geology and soils"),
    ("openlandmap", "Land Cover and Land Use"): ("land-cover-use", "Land cover and land use"),
    ("openlandmap", "Elevation and Depth"): ("elevation", "Elevation and depth"),
    ("openlandmap", "Orthoimagery"): ("orthoimagery", "Orthoimagery"),
    ("openlandmap", "Spectral Reflectance"): ("spectral-reflectance", "Spectral reflectance"),
    ("openlandmap", "Population Distribution"): ("population", "Population distribution"),
    ("openlandmap", "Water"): ("water", "Water"),
    ("ecodatacube", "clm"): ("climate", "Climate"),
    ("ecodatacube", "soil"): ("soil", "Soil"),
    ("ecodatacube", "imagery"): ("imagery", "Imagery"),
    ("ecodatacube", "building mask"): ("building-mask", "Building mask"),
    ("ecodatacube", "air quality"): ("air-quality", "Air quality"),
    ("ecodatacube", "dtm"): ("terrain", "Digital terrain model"),
    ("ecodatacube", "lc"): ("land-cover", "Land cover"),
    ("ecodatacube", "veg"): ("vegetation", "Vegetation"),
}

CORINE_L1 = {
    "1": ("artificial", "CORINE 1: artificial surfaces"),
    "2": ("agricultural", "CORINE 2: agricultural areas"),
    "3": ("forest-seminatural", "CORINE 3: forest and semi-natural areas"),
    "4": ("wetlands", "CORINE 4: wetlands"),
    "5": ("water-bodies", "CORINE 5: water bodies"),
}

# Upstream "collections" that hold no OpenGeoHub raster: pointers to third-
# party portals or vector files. Out of scope for this raster mirror; the
# build reports them.
VECTOR_ONLY_THEME = "None"


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9_-]+", "-", s.lower().replace(".", "-")).strip("-")


def subgroups(src: str, uid: str, title: str, theme: str) -> list[tuple[str, str]]:
    """Levels below the theme, for themes with twenty or more collections
    (PORTO-CORE-078). Each split follows the publisher's own naming: the
    product family in the id, CORINE's level-1 classes, actual versus
    potential distributions, and the time step stated in the title."""
    t = title.lower()
    if src == "openlandmap" and theme == "Geology and Soils":
        if uid.startswith("geom_") or uid.startswith("hydro_"):
            return [("geomorphometry", "Geomorphometry (GEDTM30 and MERIT)")]
    if src == "openlandmap" and theme == "Land Cover and Land Use":
        if uid.startswith("biome"):
            return [("biomes", "Biomes (BIOME 6000)")]
        if uid.startswith("gpw_"):
            return [("global-pasture-watch", "Global Pasture Watch")]
    if src == "ecodatacube" and theme == "imagery":
        if "theilslopes" in uid:
            return [("trends", "Long-term trends")]
        if "bimonthly" in t:
            return [("bimonthly", "Bimonthly")]
        return [("yearly", "Yearly")]
    if src == "ecodatacube" and uid.startswith("lcv_landcover."):
        code = uid.split(".", 1)[1]
        corine = [("corine", "CORINE land cover (LUCAS and CORINE model)")]
        if code[:1] in CORINE_L1:
            return corine + [CORINE_L1[code[0]]]
        return corine
    if src == "ecodatacube" and theme == "lc" and uid.startswith("lcv_"):
        osm = [("osm-density", "OpenStreetMap densities")]
        if uid.startswith("lcv_building."):
            return osm + [("buildings", "Buildings")]
        return osm
    if src == "ecodatacube" and theme == "veg" and uid.startswith("veg_"):
        if uid.endswith("_anv.eml"):
            return [("actual", "Actual distribution of tree species")]
        if uid.endswith("_pnv.eml"):
            return [("potential", "Potential distribution of tree species")]
    return []


def theme_of(src: str, up: dict) -> str:
    theme = str(up.get(SUBCATALOGS[src]["theme_field"]))
    # EcoDataCube files the CORINE "continuous urban fabric" probability
    # under `veg`; its 42 sibling CORINE layers are under `lc`.
    if src == "ecodatacube" and up["id"] == "lcv_landcover.111":
        return "lc"
    return theme


def to_rfc3339(d: str | None, end: bool = False) -> str | None:
    if not d:
        return None
    if "T" in d:
        return d if d.endswith("Z") else d + "Z"
    return f"{d}T23:59:59Z" if end else f"{d}T00:00:00Z"


@dataclass
class Asset:
    key: str
    href: str
    kind: str  # data | sld | qml | thumbnail | preview
    upstream: dict
    probe: dict
    checksum: str | None = None
    # Set for a striped upstream GeoTIFF that this mirror re-hosts as a COG
    # (tools/convert.py): the manifest entry of the hosted copy.
    hosted: dict | None = None


@dataclass
class Item:
    id: str
    upstream: dict
    start: str
    end: str
    bbox: list[float]
    assets: list[Asset]
    proj: dict

    def data(self) -> list[Asset]:
        return [a for a in self.assets if a.kind == "data"]


@dataclass
class Coll:
    src: str
    uid: str
    id: str
    upstream: dict
    theme: str
    groups: list[tuple[str, str]]
    items: list[Item] = field(default_factory=list)
    main_key: str | None = None
    sld_href: str | None = None
    dropped: list[tuple[str, str]] = field(default_factory=list)

    @property
    def single_file(self) -> bool:
        return len(self.items) == 1 and len(self.items[0].data()) == 1

    def latest(self) -> Item:
        return max(self.items, key=lambda i: (i.start, i.id))

    def main_asset(self) -> Asset:
        it = self.latest()
        for a in it.data():
            if a.key == self.main_key:
                return a
        return it.data()[0]

    def bbox(self) -> list[float]:
        bs = [i.bbox for i in self.items]
        return [min(b[0] for b in bs), min(b[1] for b in bs), max(b[2] for b in bs), max(b[3] for b in bs)]


def multihash(entry: dict | None) -> str | None:
    if not entry:
        return None
    if "sha256" in entry:
        return "1220" + entry["sha256"]
    if "md5" in entry:
        return "d50110" + entry["md5"]
    return None


def asset_kind(key: str, a: dict) -> str | None:
    href = a["href"]
    roles = a.get("roles") or []
    if href.endswith(".vrt"):
        return None
    if href.endswith(".sld"):
        return "sld"
    if href.endswith(".qml"):
        return "qml"
    if "thumbnail" in roles:
        return "thumbnail"
    if not roles and href.endswith(".png"):
        return "preview"
    if "data" in roles and a.get("type") == COG:
        return "data"
    return None


def footprint(probe: dict) -> list[float] | None:
    t = probe.get("tif")
    if not t:
        return None
    b = t["bounds"]
    if t.get("epsg") != 4326:
        b = transform_bounds(t["crs"], "EPSG:4326", *b, densify_pts=21)
    return [max(-180.0, b[0]), max(-90.0, b[1]), min(180.0, b[2]), min(90.0, b[3])]


def is_empty_layer(c: Coll, layers: dict[str, str] = EMPTY_LAYERS) -> bool:
    """The collection is listed in EMPTY_LAYERS and every data file it has
    still carries the recorded ETag of the empty file."""
    etag = layers.get(c.id)
    data = [a for it in c.items for a in it.data()]
    return bool(etag and data and all(a.probe.get("etag") == etag for a in data))


def load(upstream: Path, probe_path: Path, checksums_path: Path, hosted_path: Path | None = None) -> list[Coll]:
    probe = {}
    for line in probe_path.read_text().splitlines():
        r = json.loads(line)
        probe[r["href"]] = r
    checks = json.loads(checksums_path.read_text()) if checksums_path.exists() else {}
    hosted = json.loads(hosted_path.read_text()) if hosted_path and hosted_path.exists() else {}
    colls: list[Coll] = []
    for src, meta in SUBCATALOGS.items():
        cat = json.loads((upstream / src / "catalog.json").read_text())
        for link in cat["links"]:
            if link["rel"] != "child":
                continue
            rel = link["href"].removeprefix("./")
            cdir = upstream / src / rel.rsplit("/", 1)[0]
            up = json.loads((upstream / src / rel).read_text())
            theme = theme_of(src, up)
            c = Coll(src=src, uid=up["id"], id=f"{meta['prefix']}-{slug(up['id'])}", upstream=up,
                     theme=theme, groups=[])
            if theme == VECTOR_ONLY_THEME:
                c.dropped.append(("collection", "vector or third-party pointer, no OpenGeoHub raster"))
                colls.append(c)
                continue
            c.groups = [THEMES[(src, theme)]] + subgroups(src, up["id"], up.get("title", ""), theme)
            for il in up["links"]:
                if il["rel"] != "item":
                    continue
                ui = json.loads((cdir / il["href"].removeprefix("./")).read_text())
                item = _item(c, ui, probe, checks, hosted)
                if item is not None:
                    c.items.append(item)
            c.items.sort(key=lambda i: (i.start, i.id))
            if is_empty_layer(c):
                c.items = []
                c.dropped.append(("collection", "every file holds only nodata (all years are one "
                                                "byte-identical file of 0s)"))
            colls.append(c)
    ids = [c.id for c in colls]
    assert len(ids) == len(set(ids)), "collection ids collide after slugging"
    return colls


def _item(c: Coll, ui: dict, probe: dict, checks: dict, hosted: dict) -> Item | None:
    assets: list[Asset] = []
    for key, a in ui["assets"].items():
        kind = asset_kind(key, a)
        href = a["href"]
        p = probe.get(href, {})
        if kind is None:
            if a.get("type") == COG and href.endswith(".vrt"):
                c.dropped.append((href, "VRT mosaic typed as a COG"))
            elif "data" in (a.get("roles") or []):
                c.dropped.append((href, "not a COG"))
            continue
        if p.get("status") != 200:
            c.dropped.append((href, f"HTTP {p.get('status')}"))
            continue
        if kind == "data" and "tif" not in p:
            c.dropped.append((href, "GeoTIFF header unreadable"))
            continue
        h = None
        if kind == "data" and not p.get("cog_valid"):
            h = hosted.get(href)
            if not h or h["etag"] != p.get("etag") or h["size"] != p.get("size"):
                c.dropped.append((href, "not a cloud-optimized GeoTIFF: " + "; ".join(p.get("cog_errors", []))[:200]))
                continue
        if kind == "data" and a.get("main"):
            c.main_key = key
        if kind == "sld" and c.sld_href is None:
            c.sld_href = href
        entry = checks.get(href)
        if entry and (entry["etag"] != p.get("etag") or entry["size"] != p.get("size")):
            entry = None
        assets.append(Asset(key=key, href=href, kind=kind, upstream=a, probe=p, checksum=multihash(entry), hosted=h))
    data = [a for a in assets if a.kind == "data"]
    if not data:
        c.dropped.append((ui["id"], "item has no readable COG"))
        return None
    boxes = [footprint(a.probe) for a in data]
    bbox = [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)]
    props = ui["properties"]
    start = to_rfc3339(props.get("start_datetime") or props.get("datetime"))
    end = to_rfc3339(props.get("end_datetime") or props.get("start_datetime"), end=True)
    t = data[0].probe["tif"]
    return Item(id=ui["id"], upstream=ui, start=start, end=end, bbox=[round(v, 6) for v in bbox],
                assets=assets, proj={"code": f"EPSG:{t['epsg']}" if t.get("epsg") else None})
