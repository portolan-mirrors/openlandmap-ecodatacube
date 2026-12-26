"""Generate the published catalog (build/catalog/) from the harvest.

Inputs, all produced by the other tools and none of them in git:

- the harvested STAC JSON and SLDs (UPSTREAM, tools/fetch_upstream.py);
- the asset probe and checksums (WORK/probe.jsonl, WORK/checksums.json);
- the hosted COG copies of striped files (HOSTED, tools/convert.py);
- the samples and thumbnails (WORK/samples, WORK/thumbs).

Plus the hand-written docs under catalog/. Run twice: once with
--renders-only (writes WORK/renders.json for tools/thumbnails.py), then in
full. The full run rebuilds build/catalog/ from scratch.

`updated` on a collection moves only when its content changes:
WORK/updated.json keeps a digest and timestamp per collection.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import re
import shutil
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import rasterio

sys.path.insert(0, str(Path(__file__).resolve().parent))
import docs  # noqa: E402
import indexes  # noqa: E402
import model  # noqa: E402
import renders as rnd  # noqa: E402
import sld  # noqa: E402
from config import BUILD, CATALOG, CONTACT, HOSTED, PUBLIC_BASE, REPO, SOURCE_COOP, SOURCES, UPSTREAM, WORK, browser_url  # noqa: E402
from fetch_upstream import sld_name  # noqa: E402

STAC = "1.1.0"
EXT = {
    "portolan": "https://schemas.portolan-sdi.org/portolan/v0.3.0/schema.json",
    "file": "https://stac-extensions.github.io/file/v2.1.0/schema.json",
    "item_assets": "https://stac-extensions.github.io/item-assets/v1.0.0/schema.json",
    "proj": "https://stac-extensions.github.io/projection/v2.0.0/schema.json",
    "raster": "https://stac-extensions.github.io/raster/v2.0.0/schema.json",
    "render": "https://stac-extensions.github.io/render/v2.0.0/schema.json",
    "sci": "https://stac-extensions.github.io/scientific/v1.0.0/schema.json",
    "contacts": "https://stac-extensions.github.io/contacts/v1.0.0/schema.json",
}
COG = model.COG
PARQUET = "application/vnd.apache.parquet"
SLD_TYPE = "application/vnd.ogc.sld+xml"
PERIOD_THRESHOLD = 20
MAX_SIBLING_RENDERS = 12

HOST = {
    "name": "Portolan Mirrors",
    "roles": ["host"],
    "url": SOURCE_COOP,
    "email": CONTACT,
    "description": ("Maintains this catalog: STAC metadata, item indexes, renders, thumbnails and docs. "
                    "OpenGeoHub's COGs stay on its own servers and are linked in place, except lossless COG "
                    "copies of a few striped GeoTIFFs, which this mirror hosts."),
}
CONTACTS = [{"name": "Portolan Mirrors", "organization": "Portolan Mirrors", "roles": ["host", "maintainer"],
             "emails": [{"value": CONTACT}]}]
# OpenGeoHub's provider short names, spelled out from the URL each one carries.
PROVIDER_NAMES = {
    "opengeohub": "OpenGeoHub Foundation",
    "lp_daac": "NASA Land Processes DAAC (LP DAAC)",
    "copernicus": "Copernicus Programme",
    "esa_cci": "ESA Climate Change Initiative",
    "clms": "Copernicus Land Monitoring Service",
    "hk_geog": "Department of Geography, The University of Hong Kong",
    "dlr_eoc": "DLR Earth Observation Center",
    "yamazaki_lab": "Global Hydrodynamics Lab (Yamazaki Lab)",
    "iiasa": "International Institute for Applied Systems Analysis (IIASA)",
    "dans_arch": "DANS Data Station Archaeology",
    "umd_glad": "Global Land Analysis and Discovery (GLAD), University of Maryland",
    "jrc": "European Commission Joint Research Centre",
    "alos_eorc": "JAXA Earth Observation Research Center (ALOS)",
    "global_pasture_watch": "Global Pasture Watch (Land & Carbon Lab)",
    "kit_meteo": "Institute of Meteorology and Climate Research, KIT",
    "china_scie": "Liu Liangyun's group, University of Chinese Academy of Sciences",
    "cnr_irpi": "CNR Research Institute for Geo-Hydrological Protection (IRPI)",
    "china_agri": "China Agricultural University",
}
SPDX_FIX = {"CC0 1.0": "CC0-1.0"}
LICENSE_URLS = {
    "CC-BY-4.0": "https://creativecommons.org/licenses/by/4.0/",
    "CC-BY-SA-4.0": "https://creativecommons.org/licenses/by-sa/4.0/",
    "CC0-1.0": "https://creativecommons.org/publicdomain/zero/1.0/",
}
COPERNICUS_POLICY = "https://eur-lex.europa.eu/eli/reg_del/2013/1159/oj"


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def file_fields(path: Path) -> dict:
    return {"file:size": path.stat().st_size, "file:checksum": "1220" + sha256_file(path)}


def write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=1, ensure_ascii=False) + "\n")


def link(rel: str, href: str, typ: str = "application/json", title: str | None = None) -> dict:
    out = {"rel": rel, "href": href, "type": typ}
    if title:
        out["title"] = title
    return out


def nav_links(public_json: str) -> list[dict]:
    return [
        link("alternate", browser_url(public_json), "text/html", "Open in the Portolan data browser"),
        link("vcs", REPO, "text/html", "Source repository"),
        link("issues", REPO + "/issues", "text/html", "Report a problem"),
        link("about", SOURCE_COOP, "text/html", "Hosting page on Source Cooperative"),
    ]


def doc_links() -> list[dict]:
    return [link("describedby", "./README.md", "text/markdown", "README"),
            link("agents", "./AGENTS.md", "text/markdown", "Agent guide")]


# --- renders ----------------------------------------------------------------

def sample_values(cid: str) -> tuple[np.ndarray | None, dict | None]:
    tif, meta = WORK / "samples" / f"{cid}.tif", WORK / "samples" / f"{cid}.json"
    if not tif.exists():
        return None, None
    with rasterio.open(tif) as ds:
        arr = ds.read(1)
        valid = (ds.read(ds.count) > 0) if ds.count > 1 else (ds.read_masks(1) > 0)
    return arr[valid], json.loads(meta.read_text())


def data_keys(c: model.Coll) -> dict[str, model.Asset]:
    """Every data asset key in the collection, with one example asset each,
    the main key first."""
    keys: dict[str, model.Asset] = {}
    for it in c.items:
        for a in it.data():
            keys.setdefault(a.key, a)
    main = c.main_asset().key
    return {main: keys[main], **{k: v for k, v in keys.items() if k != main}}


def render_name(key: str) -> str:
    return model.slug(key)[:60]


def collection_renders(c: model.Coll) -> tuple[dict, dict | None]:
    """All renders of a collection (name -> render with private keys), and
    the default one. Sibling assets of the main one share its colour map when
    they share its data type, which holds for OpenGeoHub's per-depth and
    per-quantile files of one variable."""
    keys = data_keys(c)
    main_key, main = next(iter(keys.items()))
    t = main.probe["tif"]
    values, _meta = sample_values(c.id)
    text = None
    if c.sld_href:
        p = UPSTREAM / "_sld" / sld_name(c.sld_href)
        text = p.read_text(errors="replace") if p.exists() else None
    title = c.upstream.get("title", c.id)
    default = rnd.choose(text, main_key, title, t["dtypes"][0], t.get("nodata"), values)
    if default is None:
        return {}, None
    out = {"default": default}
    # Per-file renders for siblings only when there are few: a layer with
    # hundreds of per-class files would carry hundreds of colour tables.
    siblings = list(keys.items())[1:] if len(keys) <= MAX_SIBLING_RENDERS else []
    for k, a in siblings:
        at = a.probe["tif"]
        if at["dtypes"][0] != t["dtypes"][0] or at.get("nodata") != t.get("nodata"):
            continue
        r = copy.deepcopy(default)
        r["assets"] = [k]
        r["title"] = f"{k} (colours of the default render)"
        out[render_name(k)] = r
    return out, default


# --- assets -----------------------------------------------------------------

def resolution_m(t: dict) -> float:
    res = abs(t["transform"][0])
    return round(res * 111_320, 1) if t.get("epsg") == 4326 else round(res, 2)


def band_of(t: dict) -> dict:
    b = {"data_type": t["dtypes"][0]}
    nd = t.get("nodata")
    if nd is not None:
        if nd != nd:
            b["nodata"] = "nan"
        elif t["dtypes"][0].startswith("float") or not float(nd).is_integer():
            b["nodata"] = float(nd)
        else:
            b["nodata"] = int(nd)
    b["raster:spatial_resolution"] = resolution_m(t)
    sc = (t.get("scales") or [1.0])[0]
    off = (t.get("offsets") or [0.0])[0]
    if sc not in (None, 1.0) or off not in (None, 0.0):
        b["raster:scale"] = sc
        b["raster:offset"] = off
    return b


def proj_of(t: dict) -> dict:
    out = {"proj:shape": t["shape"], "proj:transform": [round(v, 12) for v in t["transform"]]}
    out["proj:code"] = f"EPSG:{t['epsg']}" if t.get("epsg") else None
    if out["proj:code"] is None:
        out.pop("proj:code")
        out["proj:wkt2"] = t["crs"]
    return out


def file_meta(size: int | None, checksum: str | None) -> dict:
    out = {}
    if size:
        out["file:size"] = int(size)
    if checksum:
        out["file:checksum"] = checksum
    return out


def data_asset(a: model.Asset, rel_dir: str) -> tuple[dict, dict | None]:
    """The data asset, and for a hosted copy also the upstream `source`."""
    t = a.probe["tif"]
    host = a.href.split("/")[2]
    base = {"type": COG, "roles": ["data"], "title": a.key,
            "description": (f"OpenGeoHub's COG on {host}, linked in place: {t['dtypes'][0]}, "
                            f"{t['shape'][1]} x {t['shape'][0]} pixels."),
            "bands": [band_of(t)], **proj_of(t)}
    if a.hosted:
        name = a.hosted["name"]
        asset = {**base, "href": f"./{name}",
                 "description": ("A lossless COG copy this mirror hosts: OpenGeoHub's file is a striped GeoTIFF, "
                                 "which a browser cannot read by window. Same grid, data type and values; see the `"
                                 + a.key + "-source` asset for the original."),
                 **file_meta(a.hosted["hosted_size"], "1220" + a.hosted["sha256"])}
        src = {"href": a.href, "type": model.GEOTIFF, "roles": ["source"],
               "title": f"{a.key}: OpenGeoHub's original (striped GeoTIFF)",
               "description": f"The file as OpenGeoHub serves it on {host}, from which the COG copy was made.",
               **file_meta(a.probe.get("size"), a.checksum)}
        return asset, src
    return {**base, "href": a.href, **file_meta(a.probe.get("size"), a.checksum)}, None


def png_asset(a: model.Asset) -> dict:
    title = ("OpenGeoHub's thumbnail of this item" if a.kind == "thumbnail"
             else f"OpenGeoHub's preview of {a.key.removesuffix('_preview')}")
    return {"href": a.href, "type": "image/png", "roles": ["thumbnail"], "title": title,
            "description": "A PNG that OpenGeoHub publishes with the layer, linked in place.",
            **file_meta(a.probe.get("size"), a.checksum)}


def style_file_asset(a: model.Asset) -> dict:
    if a.kind == "sld":
        return {"href": a.href, "type": SLD_TYPE, "roles": ["metadata"],
                "title": "OpenGeoHub's Styled Layer Descriptor (SLD)",
                "description": ("The publisher's colour map for the layer; the collection README's Default render "
                                "says how closely this mirror's render follows it."),
                **file_meta(a.probe.get("size"), a.checksum)}
    return {"href": a.href, "type": "application/xml", "roles": ["metadata"],
            "title": "OpenGeoHub's QGIS layer style (QML)",
            "description": "The publisher's QGIS style for the layer, linked in place.",
            **file_meta(a.probe.get("size"), a.checksum)}


# --- tree -------------------------------------------------------------------

def period_of(item: model.Item, unit: str) -> str:
    y = int(item.start[:4])
    if unit == "year":
        return str(y)
    if unit == "decade":
        return f"{y // 10 * 10}s"
    return f"{y // 100 * 100}-{y // 100 * 100 + 99}"


def period_unit(items: list[model.Item]) -> str | None:
    """The coarsest period (century, decade, year) that keeps each period
    under twenty items (PORTO-CORE-078), or None when no grouping is needed."""
    if len(items) < PERIOD_THRESHOLD:
        return None
    for unit in ("century", "decade", "year"):
        counts = defaultdict(int)
        for it in items:
            counts[period_of(it, unit)] += 1
        if max(counts.values()) < PERIOD_THRESHOLD:
            return unit
    return "year"


def ancestors_rel(depth: int) -> str:
    return "../" * depth


class Tree:
    def __init__(self) -> None:
        self.catalogs: dict[str, dict] = {}  # rel dir -> catalog node info
        self.reports: list[str] = []


def clean_text(s: str) -> str:
    return s.replace("\ufb01", "fi").replace("\ufb02", "fl").strip()


def build_item(c: model.Coll, it: model.Item, item_dir_rel: str, depth: int, parent_rel: str,
               coll_rel: str, renders_all: dict) -> dict:
    assets: dict = {}
    for a in it.assets:
        if a.kind == "data":
            asset, src = data_asset(a, item_dir_rel)
            assets[a.key] = asset
            if src:
                assets[a.key + "-source"] = src
        elif a.kind in ("thumbnail", "preview"):
            assets[a.key] = png_asset(a)
    props = {"title": f"{clean_text(c.upstream.get('title', c.id))}, {it.start[:10]} to {it.end[:10]}",
             "datetime": None, "start_datetime": it.start, "end_datetime": it.end}
    up = it.upstream["properties"]
    gsd = up.get("gsd")
    try:
        if gsd not in (None, ""):
            props["gsd"] = float(gsd)
    except ValueError:
        pass
    for k in ("platform", "instruments", "constellation"):
        v = up.get(k)
        if isinstance(v, list):
            v = [x for x in v if isinstance(x, str) and x.strip()]
        if v:
            props[k] = v
    # Items carry the default render only; the collection lists them all.
    item_renders = {n: sld.public(r) for n, r in renders_all.items()
                    if n == "default" and r["assets"][0] in assets}
    exts = [EXT["file"], EXT["proj"], EXT["raster"]]
    if item_renders:
        props["renders"] = item_renders
        exts.append(EXT["render"])
    b = it.bbox
    return {
        "type": "Feature",
        "stac_version": STAC,
        "stac_extensions": exts,
        "id": it.id,
        "geometry": {"type": "Polygon", "coordinates": [[[b[0], b[1]], [b[2], b[1]], [b[2], b[3]], [b[0], b[3]], [b[0], b[1]]]]},
        "bbox": b,
        "properties": props,
        "links": [
            link("root", ancestors_rel(depth) + "catalog.json"),
            link("parent", parent_rel),
            link("collection", coll_rel),
        ],
        "assets": assets,
        "collection": c.id,
    }


def provider_list(c: model.Coll) -> list[dict]:
    out = []
    for p in c.upstream.get("providers", []):
        roles = sorted({r.strip().replace("licenser", "licensor") for r in p.get("roles", [])} - {"host"})
        if not roles:
            continue
        name = PROVIDER_NAMES.get(p["name"], p["name"])
        entry = {"name": name, "roles": roles}
        if p.get("url"):
            entry["url"] = p["url"].replace("http://opengeohub.org", "https://opengeohub.org")
        if p["name"] == "opengeohub":
            entry["description"] = ("Publishes the layer in its STAC catalog and serves the COGs from its "
                                    "own object stores.")
        out.append(entry)
    if not any("producer" in p["roles"] for p in out):
        for p in out:
            if p["name"] == "OpenGeoHub Foundation":
                p["roles"] = sorted(set(p["roles"]) | {"producer"})
    return out + [HOST]


def license_of(c: model.Coll) -> tuple[str, dict, str]:
    raw = c.upstream.get("license", "")
    lic = SPDX_FIX.get(raw, raw)
    if lic.startswith("Copernicus"):
        return "other", link("license", COPERNICUS_POLICY, "text/html",
                             "Copernicus data and information policy, Regulation (EU) No 1159/2013"), raw
    url = LICENSE_URLS.get(lic, f"https://spdx.org/licenses/{lic}.html")
    return lic, link("license", url, "text/html", lic), raw


def doi_url(d: str | None) -> str | None:
    if not d:
        return None
    d = d.strip()
    if d.startswith("10."):
        return "https://doi.org/" + d
    return d if d.startswith("http") else None


def digest(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()


def build_collection(c: model.Coll, rel_dir: str, depth: int, renders_all: dict, default: dict | None,
                     thumbs: dict, updated_state: dict, siblings: dict) -> dict:
    cdir = BUILD / rel_dir
    cdir.mkdir(parents=True, exist_ok=True)
    public = f"{PUBLIC_BASE}/{rel_dir}/collection.json"
    lic, lic_link, raw_lic = license_of(c)
    up = c.upstream
    title = clean_text(up.get("title", c.id))
    unit = period_unit(c.items) if not c.single_file else None
    item_links, built_items = [], []
    period_children: dict[str, list[model.Item]] = defaultdict(list)
    latest = c.latest()
    c.latest_rel = (f"{period_of(latest, unit)}/" if unit else "") + latest.id
    if not c.single_file:
        for it in c.items:
            if unit:
                period_children[period_of(it, unit)].append(it)
            else:
                period_children[""].append(it)
    links = [link("root", ancestors_rel(depth) + "catalog.json"), link("parent", "../catalog.json"),
             link("self", public), *doc_links()]
    via = SOURCES_BROWSER[c.src] + f"/{c.uid}/collection.json"
    links += [link("via", via, "text/html", f"{c.src_title} STAC browser page"),
              link("canonical", SOURCES[c.src].rsplit("/", 1)[0] + f"/{c.uid}/collection.json",
                   "application/json", f"{c.src_title} STAC collection (upstream)"),
              lic_link]
    d = doi_url(up.get("doi"))
    if d:
        links.append(link("cite-as", d, "text/html", "Dataset DOI"))
    links += nav_links(public)

    assets: dict = {}
    if c.single_file:
        a = c.items[0].data()[0]
        asset, src = data_asset(a, rel_dir)
        assets[a.key] = asset
        if src:
            assets[a.key + "-source"] = src
            _link_hosted(a, cdir)
    else:
        for p, its in sorted(period_children.items()):
            for it in its:
                if p:
                    item_rel_dir = f"{p}/{it.id}"
                    idepth, parent_rel, coll_rel = depth + 2, "../catalog.json", "../../collection.json"
                else:
                    item_rel_dir = it.id
                    idepth, parent_rel, coll_rel = depth + 1, "../collection.json", "../collection.json"
                item = build_item(c, it, f"{rel_dir}/{item_rel_dir}", idepth, parent_rel, coll_rel, renders_all)
                for a in it.data():
                    if a.hosted:
                        _link_hosted(a, cdir / item_rel_dir)
                write_json(cdir / item_rel_dir / f"{it.id}.json", item)
                built_items.append((f"{rel_dir}/{item_rel_dir}/{it.id}.json", item))
                if not p:
                    item_links.append(link("item", f"./{it.id}/{it.id}.json", "application/geo+json", item["properties"]["title"]))
            if p:
                build_period(c, title, p, its, cdir / p, f"{rel_dir}/{p}", depth + 1)
                item_links.append(link("child", f"./{p}/catalog.json", "application/json", f"{title}, {p}"))
    links += item_links

    first = c.items[0]
    for a in first.assets:
        if a.kind in ("sld", "qml"):
            assets[a.kind] = style_file_asset(a)
    if c.single_file:
        for a in first.assets:
            if a.kind in ("thumbnail", "preview"):
                assets["opengeohub-" + a.key] = png_asset(a)
    if built_items:
        pf = indexes.write_items_parquet(cdir / "items.parquet", built_items)
        assets["items"] = {"href": "./items.parquet", "type": PARQUET, "roles": ["collection-mirror"],
                           "title": "Item index (stac-geoparquet)",
                           "description": "Every item of this collection as one stac-geoparquet row, links absolute.",
                           "table:row_count": pf.metadata.num_rows,
                           **file_fields(cdir / "items.parquet")}
    th = WORK / "thumbs" / f"{c.id}.png"
    if th.exists():
        shutil.copyfile(th, cdir / "thumbnail.png")
        tinfo = thumbs.get(c.id, {})
        hint = docs.sample_hint(c)
        if hint:
            what = ("a full-resolution window centred on " + ", ".join(f"{v:g}" for v in hint)
                    + " (lon, lat), not the whole extent")
        elif tinfo.get("mode") == "regional":
            what = "a regional window read at full resolution, not the whole extent"
        elif tinfo.get("mode") == "extent-max":
            what = ("the whole extent, with the maximum value under each thumbnail pixel and each drawn pixel "
                    "grown by one, so sparse features show")
        else:
            what = "the whole extent, read from the COG's overviews"
        assets["thumbnail"] = {"href": "./thumbnail.png", "type": "image/png", "roles": ["thumbnail"],
                               "title": f"{title}: default render over a light basemap",
                               "description": f"A 3:2 preview of the default render: {what}.",
                               **file_fields(cdir / "thumbnail.png")}

    bbox = c.bbox()
    starts, ends = [i.start for i in c.items], [i.end for i in c.items]
    keys = data_keys(c)
    item_assets = {}
    if not c.single_file:
        for k, a in keys.items():
            t = a.probe["tif"]
            item_assets[k] = {"type": COG, "roles": ["data"], "title": k,
                              "description": (
                                  "One COG per item: a lossless COG copy hosted by this mirror (relative href), "
                                  f"with OpenGeoHub's striped original under `{k}-source`." if a.hosted else
                                  f"One COG per item on {a.href.split('/')[2]}, linked in place."),
                              "bands": [band_of(t)]}
    summaries = {"proj:code": sorted({f"EPSG:{a.probe['tif']['epsg']}" for it in c.items for a in it.data()})}
    gsds = sorted({resolution_m(a.probe["tif"]) for it in c.items for a in it.data()})
    summaries["gsd"] = gsds
    coll = {
        "type": "Collection",
        "stac_version": STAC,
        "stac_extensions": [EXT["portolan"], EXT["contacts"], EXT["file"], EXT["item_assets"], EXT["proj"],
                            EXT["raster"]],
        "id": c.id,
        "title": title,
        "description": docs.collection_description(c, title),
        "keywords": sorted({k.strip() for k in up.get("keywords", []) if k and k.strip()} | {c.src_title}),
        "license": lic,
        "providers": provider_list(c),
        "contacts": CONTACTS,
        "extent": {"spatial": {"bbox": [bbox]},
                   "temporal": {"interval": [[min(starts), max(ends)]]}},
        "summaries": summaries,
        "opengeohub:id": c.uid,
    }
    for k_up, k_out in (("version", "opengeohub:version"), ("layer_unit", "opengeohub:unit")):
        if up.get(k_up):
            coll[k_out] = up[k_up]
    if raw_lic != lic:
        coll["opengeohub:license"] = raw_lic
    if d and "doi.org/" in d and re.match(r"^10\.[0-9a-zA-Z]{4,}/\S+$", d.split("doi.org/", 1)[1]):
        coll["sci:doi"] = d.split("doi.org/", 1)[1]
    if up.get("citation"):
        coll["sci:citation"] = clean_text(up["citation"])
    if item_assets:
        coll["item_assets"] = item_assets
    else:
        coll["stac_extensions"].remove(EXT["item_assets"])
    if renders_all:
        coll["renders"] = {n: sld.public(r) for n, r in renders_all.items()}
        coll["stac_extensions"].append(EXT["render"])
    if "sci:doi" in coll or "sci:citation" in coll:
        coll["stac_extensions"].append(EXT["sci"])
    coll["links"] = links
    coll["assets"] = assets
    # `updated` moves only when the content does (PORTO-CORE-057).
    # The item index's bytes depend on the parquet writer's version, and the
    # items are hashed themselves, so its size and checksum are left out.
    stable = copy.deepcopy(coll)
    if "items" in stable["assets"]:
        stable["assets"]["items"].pop("file:size", None)
        stable["assets"]["items"].pop("file:checksum", None)
    dg = digest(stable) + digest([i for _p, i in built_items])
    prev = updated_state.get(c.id)
    coll["updated"] = prev["updated"] if prev and prev["digest"] == dg else now()
    updated_state[c.id] = {"digest": dg, "updated": coll["updated"]}
    write_json(cdir / "collection.json", coll)
    docs.write_collection_docs(c, coll, cdir, rel_dir, unit, period_children, default, thumbs.get(c.id, {}),
                               siblings)
    return coll


_verified: dict[str, bool] = {}


def _hosted_matches(src: Path, entry: dict) -> bool:
    """The local copy is the one the manifest describes (size, then SHA-256)."""
    key = str(src)
    if key not in _verified:
        ok = src.is_file() and src.stat().st_size == entry["hosted_size"]
        if ok:
            h = hashlib.sha256()
            with src.open("rb") as f:
                for b in iter(lambda: f.read(16 << 20), b""):
                    h.update(b)
            ok = h.hexdigest() == entry["sha256"]
        _verified[key] = ok
    return _verified[key]


def _link_hosted(a: model.Asset, d: Path) -> None:
    """Link the local hosted copy into the tree for publish.py, but only when
    it is the copy the manifest describes. Otherwise (absent, as on CI, or
    stale on a build machine) nothing is linked, publish.py uploads nothing
    and the published copy stays."""
    d.mkdir(parents=True, exist_ok=True)
    dst = d / a.hosted["name"]
    if dst.exists() or dst.is_symlink():
        dst.unlink()
    src = HOSTED / a.hosted["name"]
    if not _hosted_matches(src, a.hosted):
        if src.exists():
            print(f"warn: {src} does not match its manifest entry; not linked, the published copy stays", flush=True)
        return
    dst.symlink_to(src)


def build_period(c: model.Coll, title: str, p: str, its: list[model.Item], pdir: Path, rel: str, depth: int) -> None:
    public = f"{PUBLIC_BASE}/{rel}/catalog.json"
    cat = {
        "type": "Catalog", "stac_version": STAC, "stac_extensions": [EXT["portolan"]],
        "id": f"{c.id}-{p}", "title": f"{title}, {p}",
        "description": docs.period_description(title, p, its),
        "links": [link("root", ancestors_rel(depth) + "catalog.json"), link("parent", "../collection.json"),
                  link("self", public), *doc_links(), *nav_links(public)]
                 + [link("item", f"./{it.id}/{it.id}.json", "application/geo+json",
                         f"{title}, {it.start[:10]} to {it.end[:10]}") for it in its],
    }
    write_json(pdir / "catalog.json", cat)
    docs.write_period_docs(c, title, p, its, pdir)


SOURCES_BROWSER = {k: v["browser"] for k, v in model.SUBCATALOGS.items()}


def build_catalog_node(rel: str, depth: int, cid: str, title: str, description: str,
                       children: list[tuple[str, str, str]]) -> None:
    """A catalog; children are (href, type, title)."""
    public = f"{PUBLIC_BASE}/{rel + '/' if rel else ''}catalog.json"
    links = []
    if depth:
        links += [link("root", ancestors_rel(depth) + "catalog.json"), link("parent", "../catalog.json")]
    else:
        links += [link("root", "./catalog.json")]
    links += [link("self", public), *doc_links(), *nav_links(public)]
    if depth == 0:
        links.append(link("icon", "./icon.png", "image/png", "Catalog logo"))
    links += [link("child", h, "application/json", t) for h, _k, t in children]
    cat = {"type": "Catalog", "stac_version": STAC, "stac_extensions": [EXT["portolan"]],
           "id": cid, "title": title, "description": description, "links": links}
    write_json(BUILD / rel / "catalog.json", cat)


def stamp_catalogs() -> None:
    """Give every catalog an `updated` (PTL-PRO-003): the latest `updated`
    of its children, or for a period subcatalog its collection's. Deepest
    first, so a parent sees its children's stamps."""
    paths = sorted(BUILD.rglob("catalog.json"), key=lambda p: len(p.parts), reverse=True)
    for p in paths:
        cat = json.loads(p.read_text())
        stamps = []
        for l in cat["links"]:
            if l["rel"] == "child":
                stamps.append(json.loads((p.parent / l["href"]).resolve().read_text()).get("updated"))
        if not any(stamps):
            parent = next(l for l in cat["links"] if l["rel"] == "parent")
            stamps = [json.loads((p.parent / parent["href"]).resolve().read_text()).get("updated")]
        cat["updated"] = max(s for s in stamps if s)
        write_json(p, cat)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--renders-only", action="store_true")
    args = ap.parse_args()
    colls = model.load(UPSTREAM, WORK / "probe.jsonl", WORK / "checksums.json", HOSTED / "manifest.json")
    for c in colls:
        c.src_title = model.SUBCATALOGS[c.src]["title"]
    live = [c for c in colls if c.items]
    all_renders, defaults = {}, {}
    for c in live:
        all_renders[c.id], defaults[c.id] = collection_renders(c)
        c.default_render = defaults[c.id]  # read by the descriptions and the root README
    if args.renders_only:
        (WORK / "renders.json").write_text(json.dumps({k: v for k, v in defaults.items() if v}, indent=0))
        print(f"renders for {sum(1 for v in defaults.values() if v)} of {len(live)} collections")
        return 0

    thumbs_path = WORK / "thumbs" / "thumbs.json"
    thumbs = json.loads(thumbs_path.read_text()) if thumbs_path.exists() else {}
    updated_path = WORK / "updated.json"
    updated_state = json.loads(updated_path.read_text()) if updated_path.exists() else {}
    if BUILD.exists():
        shutil.rmtree(BUILD)
    BUILD.mkdir(parents=True)

    # Index the tree: path tuple -> collections.
    by_uid = defaultdict(list)
    for c in live:
        by_uid[c.uid].append(c)
    nodes: dict[tuple, dict] = defaultdict(lambda: {"colls": [], "subs": {}})
    titles: dict[tuple, str] = {}
    for c in live:
        path = (c.src,)
        titles[path] = c.src_title
        for slug_, ttl in c.groups:
            path = path + (slug_,)
            titles[path] = ttl
        nodes[path]["colls"].append(c)
        c.rel_dir = "/".join(path) + "/" + c.id
        for i in range(1, len(path)):
            nodes[path[:i]]["subs"][path[i]] = titles[path[: i + 1]]
    built: dict[str, dict] = {}
    for path, node in list(nodes.items()):
        rel = "/".join(path)
        depth = len(path)
        for c in sorted(node["colls"], key=lambda x: x.id):
            siblings = {"same_uid": [o for o in by_uid[c.uid] if o is not c], "group": node["colls"]}
            built[c.id] = build_collection(c, f"{rel}/{c.id}", depth + 1, all_renders[c.id], defaults[c.id],
                                           thumbs, updated_state, siblings)
    # Catalog nodes, deepest first so docs can count descendants.
    for path in sorted(nodes, key=len, reverse=True):
        node = nodes[path]
        rel = "/".join(path)
        depth = len(path)
        if depth == 1:
            continue
        children = [(f"./{s}/catalog.json", "catalog", t) for s, t in sorted(node["subs"].items())]
        children += [(f"./{c.id}/collection.json", "collection", built[c.id]["title"])
                     for c in sorted(node["colls"], key=lambda x: x.id)]
        cid = "-".join(path)
        ttl = titles[path]
        desc = docs.group_description(path, ttl, node, built, nodes)
        build_catalog_node(rel, depth, cid, ttl, desc, children)
        docs.write_group_docs(path, ttl, node, built, nodes, BUILD / rel, rel)
    for src, meta in model.SUBCATALOGS.items():
        node = nodes[(src,)]
        children = [(f"./{s}/catalog.json", "catalog", t) for s, t in sorted(node["subs"].items())]
        build_catalog_node(src, 1, src, meta["title"], docs.subcatalog_description(src), children)
        docs.write_subcatalog_docs(src, node, built, nodes, BUILD / src, colls)
    build_catalog_node("", 0, "openlandmap-ecodatacube", "OpenLandMap and EcoDataCube",
                       docs.root_description(), [(f"./{s}/catalog.json", "catalog", m["title"])
                                                  for s, m in model.SUBCATALOGS.items()])
    docs.write_root_docs(BUILD, built, colls)
    stamp_catalogs()
    shutil.copyfile(CATALOG / "icon.png", BUILD / "icon.png") if (CATALOG / "icon.png").exists() else None
    updated_path.write_text(json.dumps(updated_state, indent=0, sort_keys=True))
    report = docs.dropped_report(colls)
    (WORK / "dropped.json").write_text(json.dumps(report, indent=1))
    print(f"built {len(built)} collections, {sum(len(c.items) for c in live)} items")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
