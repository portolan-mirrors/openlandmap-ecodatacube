"""README.md and AGENTS.md for every catalog, collection and period.

Collection docs are generated from OpenGeoHub's metadata, the asset probe and
the sample; nothing in them is typed by hand. The root and the two
sub-catalogs take their prose from catalog/ (hand-written) and get their
tables generated at the `<!-- generated -->` marker.

Each count in a generated document comes from the build, and the documented
queries return it, so a reader (or tests/test_queries.py) can check it.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import model  # noqa: E402
from config import CATALOG, PUBLIC_BASE, REPO, SOURCE_COOP, SOURCES, browser_url  # noqa: E402

BARE_URL = re.compile(r"(?<![(<\[])\b(https?://[^\s)<>\]]+[^\s)<>\].,;:])")
MARKER = "<!-- generated -->"


def linkify(text: str) -> str:
    """Bare URLs as markdown links, so the data browser renders them."""
    def rep(m: re.Match) -> str:
        url = m.group(1)
        return f"[{url.split('//', 1)[1].split('/', 1)[0]}]({url})"
    return BARE_URL.sub(rep, text)


def nav_line(public_json: str) -> str:
    return (f"[Open in data browser]({browser_url(public_json)}) · [Source repository]({REPO}) · "
            f"[Report a problem]({REPO}/issues) · [Hosting page]({SOURCE_COOP})")


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text.rstrip() + "\n")


def period_span(c: model.Coll) -> str:
    s, e = min(i.start for i in c.items)[:10], max(i.end for i in c.items)[:10]
    return f"{s} to {e}"


# --- collections ------------------------------------------------------------

def collection_description(c: model.Coll, title: str) -> str:
    up = linkify(model_clean(c.upstream.get("description", "")))
    n = len(c.items)
    what = ("one COG, carried as a collection asset" if c.single_file
            else f"1 item, the period {period_span(c)}" if n == 1
            else f"{n} items, one per period, {period_span(c)}")
    data = [a for it in c.items for a in it.data()]
    n_hosted = sum(1 for a in data if a.hosted)
    if not n_hosted:
        where = "The COGs stay on OpenGeoHub's servers and are linked in place"
    else:
        which = "All data assets are" if n_hosted == len(data) else f"{n_hosted} of {len(data)} data assets {'is' if n_hosted == 1 else 'are'}"
        rest = "" if n_hosted == len(data) else ", and the other data assets are linked in place"
        where = (f"{which} {'a lossless COG copy' if n_hosted == 1 else 'lossless COG copies'} hosted by this mirror, because OpenGeoHub's files are striped "
                 f"GeoTIFFs; each original is kept as a `source` asset{rest}")
    d = getattr(c, "default_render", None) or {}
    if d.get("_source") == "fallback":
        render = "a render chosen by this mirror, not OpenGeoHub's SLD (the README's Default render says why)"
    elif d.get("_form") == "named":
        render = "a render with the named ramp nearest OpenGeoHub's colours"
    elif d:
        render = "a render in OpenGeoHub's own colours"
    else:
        render = "no render"
    return (f"{up}\n\n**In this mirror.** {c.src_title}'s layer `{c.uid}`, {what}. {where}; this catalog adds "
            f"footprints read from the files, {'' if c.single_file else 'a stac-geoparquet item index and '}{render}. "
            f"Recipes and quirks are in [AGENTS.md](AGENTS.md).")


def model_clean(s: str) -> str:
    return s.replace("\ufb01", "fi").replace("\ufb02", "fl").strip()


def asset_rows(c: model.Coll) -> list[str]:
    seen = {}
    for it in c.items:
        for a in it.data():
            if a.key not in seen:
                seen[a.key] = (a, 0)
            seen[a.key] = (seen[a.key][0], seen[a.key][1] + 1)
    rows = ["| Asset key | Files | Data type | Nodata | Pixel size | CRS |", "|---|---|---|---|---|---|"]
    for k, (a, n) in seen.items():
        t = a.probe["tif"]
        res = abs(t["transform"][0])
        px = f"{res:.6g}°" if t.get("epsg") == 4326 else f"{res:.6g} m"
        rows.append(f"| `{k}` | {n} | {t['dtypes'][0]} | {t.get('nodata')} | {px} | EPSG:{t.get('epsg')} |")
    return rows


def render_section(default: dict | None, c: model.Coll) -> list[str]:
    if not default:
        return ["No render: neither OpenGeoHub's SLD nor the sampled values give a usable colour map."]
    out = []
    src = default.get("_source")
    sld = f"[OpenGeoHub's SLD]({c.sld_href})" if c.sld_href else "OpenGeoHub's SLD"
    if default["_kind"] == "classes" and src == "fallback":
        v = default["_legend"][0]["value"]
        out.append(f"{sld} draws this layer from black to white, so its one data value, {v}, would be white "
                   f"on a light map. The default render draws `{default['assets'][0]}` value {v} in dark red "
                   "instead; every other value is nodata.")
        return out
    if default["_kind"] == "classes":
        out.append(f"The default render draws `{default['assets'][0]}` with the classes and colours of {sld}. "
                   "Codes not in this table draw transparent.")
        out += ["", "| Code | Class | Colour |", "|---|---|---|"]
        out += [f"| {e['value']} | {e['label'].replace('|', '/')} | `{e['color']}` |" for e in default["_legend"]]
        for e in default.get("_transparent_classes") or []:
            out.append(f"| {e['value']} | {e['label'].replace('|', '/')} | transparent |")
        uns = default.get("_unstyled_values") or []
        if uns:
            out += ["", f"The overview sample also holds codes the SLD does not list: {', '.join(uns)}. They draw "
                    "transparent. Codes between classes are what averaging produces when overviews are built, "
                    "so read the data at full resolution before treating one as a class."]
        return out
    stops = default["_stops"]
    if src == "fallback":
        out.append(f"{sld} has no colour map for this layer beyond a plain grey ramp, so the default render "
                   f"stretches grey (or viridis) over the 2nd to 98th percentile of the sampled values, "
                   f"{stops[0]['value']:g} to {stops[-1]['value']:g}.")
    else:
        f = default.get("_factor", 1)
        scaled = "" if f == 1 else (f" The SLD's quantities are multiplied by {f:g} to meet the stored values, "
                                    "which the sample shows are scaled integers.")
        out.append(f"The default render draws `{default['assets'][0]}` with the colour ramp of {sld}: "
                   f"{len(stops)} stops from {stops[0]['value']:g} to {stops[-1]['value']:g} in stored values."
                   + scaled)
        if len(stops) <= 12:
            out += ["", "| Stored value | Colour |", "|---|---|"]
            out += [f"| {s['value']:g} | `{s['color']}` |" for s in stops]
    form = default.get("_form")
    if src == "fallback":
        if form == "named":
            lo, hi = default["rescale"][0]
            out += ["", f"This mirror chose the render, not the publisher: the browser's `viridis` ramp with `rescale` "
                    f"{lo:g} to {hi:g}, because the data type allows no value table of a grey ramp that wide."]
        else:
            out += ["", "This mirror chose the render, not the publisher: a grey value table that runs from dark "
                    "to light between those stored values. Values below and above them take the end colours."]
            if default.get("_table_range"):
                a, b = default["_table_range"]
                out[-1] += f" The table lists the values {a} to {b}; others draw transparent."
        return out
    if default.get("_transparent_values"):
        out += ["", "Stored values the SLD makes fully transparent stay transparent: "
                + ", ".join(f"{v:g}" for v in default["_transparent_values"]) + "."]
    if form == "table" and default.get("_table_range"):
        a, b = default["_table_range"]
        out += ["", f"The render's `colormap` is a value table from {a} to {b}, each value with the ramp's colour, "
                "so clients that read a value table draw the publisher's ramp exactly. Stored values outside "
                "that range, about 1% of the sample, draw transparent."]
    elif form == "table":
        out += ["", "The render's `colormap` lists every integer value the data type can hold, each with the "
                "ramp's colour, so clients that read a value table draw the publisher's ramp exactly."]
    elif form == "named":
        lo, hi = default["rescale"][0]
        dt = (default.get("_dtype") or "")
        why = ("the data is floating point, which a value table cannot cover" if dt.startswith("float")
               else "the stored values span too many integers for a value table")
        out += ["", f"The render uses the browser's `{default['colormap_name']}` ramp, the named ramp nearest "
                f"the SLD's colours, because {why}. It is an approximation of the SLD, not a copy."]
        if default.get("_rescaled_to_data"):
            out.append(f"Its `rescale` is {lo:g} to {hi:g}, the 2nd to 98th percentile of the sampled values, "
                       "because the data fills under a quarter of the SLD's domain and the full domain would draw "
                       "one colour.")
        else:
            out.append(f"Its `rescale` is the SLD's domain, {lo:g} to {hi:g}.")
    return out


def first_lines(c: model.Coll) -> tuple[str, str | None, dict | None]:
    a = c.main_asset()
    href = f"{PUBLIC_BASE}/{c.rel_dir}/{a.hosted['name']}" if a.hosted and c.single_file else (
        f"{PUBLIC_BASE}/{c.rel_dir}/{c.latest_rel}/{a.hosted['name']}" if a.hosted else a.href)
    return a.key, href, a.probe["tif"]


def python_recipe(c: model.Coll, sample_meta: dict | None) -> list[str]:
    key, href, t = first_lines(c)
    pt = (sample_meta or {}).get("point")
    lines = ["```python", "import rasterio", "from rasterio.warp import transform", "",
             f'href = "{href}"']
    if pt:
        lines += [f"lon, lat = {pt['lon']}, {pt['lat']}",
                  "with rasterio.open(href) as ds:",
                  '    xs, ys = transform("EPSG:4326", ds.crs, [lon], [lat])',
                  "    value = next(ds.sample([(xs[0], ys[0])]))[0]",
                  f"print(value)  # {pt.get('printed', pt['value'])}", "```"]
        intro = (f"Read one stored value of `{key}` in the latest period at {pt['lon']}, {pt['lat']} "
                 "with a range read (GDAL fetches the header and one tile):")
    else:
        lines += ["with rasterio.open(href) as ds:",
                  "    print(ds.crs, ds.res, ds.dtypes[0], ds.nodata)", "```"]
        intro = f"Open `{key}` of the latest period and print its grid:"
    return [intro, "", *lines]


def sql_recipe(c: model.Coll) -> list[str]:
    if c.single_file:
        return []
    key = c.main_asset().key
    url = f"{PUBLIC_BASE}/{c.rel_dir}/items.parquet"
    n = len(c.items)
    return ["List the periods and the file of each, newest first, from the item index:", "",
            "```sql", "INSTALL httpfs; LOAD httpfs;",
            f"SELECT id, start_datetime, end_datetime, assets.\"{key}\".href AS href",
            f"FROM read_parquet('{url}')", "ORDER BY start_datetime DESC", "LIMIT 3;", "```", "",
            f"The index holds {n} row{'s' if n != 1 else ''}, one per item:", "",
            "```sql", f"SELECT count(*) AS items FROM read_parquet('{url}');", "```"]


def sample_hint(c: model.Coll):
    from config import SAMPLE_HINTS
    return SAMPLE_HINTS.get(c.id)


def known_issues(c: model.Coll, default: dict | None, thumb: dict) -> list[str]:
    out = []
    nosum = sum(1 for it in c.items for a in it.data() if not a.checksum and not a.hosted)
    total = sum(len(it.data()) for it in c.items)
    if nosum:
        out.append(f"{nosum} of {total} data files carry no `file:checksum`: they are multipart uploads over 1 GB "
                   "whose ETag is not a digest, and OpenGeoHub's own checksums do not match the bytes. "
                   "`file:size` is the served size.")
    ub = c.upstream.get("extent", {}).get("spatial", {}).get("bbox", [[0, 0, 0, 0]])[0]
    if len(ub) == 4 and (abs(ub[1]) > 90 or abs(ub[3]) > 90 or ub[0] > ub[2]):
        out.append("OpenGeoHub's STAC states this layer's bbox and footprints latitude first; "
                   "this mirror's footprints come from the COG headers instead.")
    drops = [(h, r) for h, r in c.dropped]
    if drops:
        reasons = {}
        for _h, r in drops:
            reasons[r.split(":")[0]] = reasons.get(r.split(":")[0], 0) + 1
        out.append("Left out: " + "; ".join(f"{n} asset{'s' if n != 1 else ''} ({r})" for r, n in reasons.items())
                   + ". The build's report lists each href.")
    if default and default.get("_kind") == "classes" and default.get("_unstyled_values"):
        out.append("The upstream overviews of this class layer hold codes the SLD does not list, so zoomed out "
                   "the map can show gaps. Read class values at full resolution.")
    if thumb.get("mode") == "regional":
        out.append("At its full extent the layer reads as one flat colour or is nearly empty, so the thumbnail "
                   "shows a regional window read at full resolution.")
    elif thumb.get("mode") == "extent-max":
        out.append("The layer is a scatter of small features. Its thumbnail takes the maximum value under each "
                   "thumbnail pixel and grows each drawn pixel by one, so the features show at that size.")
    if thumb and thumb.get("frame_cover") == 0:
        out.append("No valid pixel was found in this layer's overviews, nor in full-resolution windows read "
                   "while building this mirror: the file may hold no data. Its thumbnail says so.")
    if sample_hint(c):
        out.append("The upstream overviews hold almost no data (a few dozen pixels at the coarsest level), so "
                   "zoomed out the map is empty and the data shows only near full resolution. The thumbnail is "
                   "a full-resolution window centred on " + ", ".join(f"{v:g}" for v in sample_hint(c)) + ".")
    if any(a.hosted for it in c.items for a in it.data()):
        out.append("OpenGeoHub's file is a striped GeoTIFF, so this mirror hosts a lossless COG copy "
                   "(`tools/convert.py`) and keeps the original as the `-source` asset.")
    return out


def upstream_statements(c: model.Coll) -> list[str]:
    up = c.upstream
    out = []
    for k, label in (("layer_unit", "Unit"), ("scale factor", "Scale factor"), ("version", "Version"),
                     ("expression_json", "Value expression"), ("date_offset", "Date offset"),
                     ("spatial_coverage", "Spatial coverage"), ("var", "Variable")):
        v = up.get(k)
        if v not in (None, "", []):
            v = " ".join(str(v).split())
            out.append(f"- {label}: `{v}`")
    return out


def write_collection_docs(c: model.Coll, coll: dict, cdir: Path, rel_dir: str, unit: str | None,
                          periods: dict, default: dict | None, thumb: dict, siblings: dict) -> None:
    import json
    from config import WORK
    sm = WORK / "samples" / f"{c.id}.json"
    sample_meta = json.loads(sm.read_text()) if sm.exists() else None
    public = f"{PUBLIC_BASE}/{rel_dir}/collection.json"
    title = coll["title"]
    lic = coll["license"]
    lic_text = lic if lic != "other" else coll.get("opengeohub:license", "other")
    producers = ", ".join(p["name"] for p in coll["providers"] if "producer" in p["roles"]) or "not stated"
    n = len(c.items)
    layout = ("a single COG at collection level" if c.single_file else
              f"{n} item{'s' if n != 1 else ''}" + (f", grouped by {unit} in {len(periods)} subcatalogs" if unit else ""))
    doi = next((l["href"] for l in coll["links"] if l["rel"] == "cite-as"), None)
    b = coll["extent"]["spatial"]["bbox"][0]
    readme = [f"# {title}", "", nav_line(public), "", linkify(model_clean(c.upstream.get("description", ""))), "",
              "## At a glance", "",
              "| | |", "|---|---|",
              f"| Upstream layer | `{c.uid}` in [{c.src_title}'s STAC]({SOURCES[c.src]}) |",
              f"| Producers | {producers} |",
              f"| Licence | {lic_text} (as OpenGeoHub states it) |",
              f"| Period | {period_span(c)} |",
              f"| Layout | {layout} |",
              f"| Footprint | {b[0]:.2f}, {b[1]:.2f} to {b[2]:.2f}, {b[3]:.2f} (lon, lat) |"]
    if doi:
        readme.append(f"| DOI | [{doi.split('doi.org/')[-1]}]({doi}) |")
    if coll.get("sci:citation"):
        readme.append(f"| Citation | {coll['sci:citation'].replace('|', '/')} |")
    readme += ["", "## Files", "", *asset_rows(c), ""]
    stated = upstream_statements(c)
    if stated:
        readme += ["OpenGeoHub's STAC also states:", "", *stated, ""]
    readme += ["## Default render", "", *render_section(default, c), "",
               "## Quickstart", ""]
    if (sample_meta or {}).get("point"):
        pixel_pointer = "To read pixel values, use the range-read recipe in [AGENTS.md](AGENTS.md#recipes)."
    elif sample_meta and "point" in sample_meta:
        pixel_pointer = ("The layer is sparse: the one full-resolution window read around its sample point held "
                         "no data, so the recipe in [AGENTS.md](AGENTS.md#recipes) opens the COG and prints its "
                         "grid rather than a pixel value.")
    else:
        pixel_pointer = ("No pixel value was sampled for this layer, so the recipe in [AGENTS.md](AGENTS.md#recipes) "
                         "opens the COG and prints its grid rather than a pixel value.")
    sql = sql_recipe(c)
    if sql:
        readme += [*sql, "", pixel_pointer, ""]
    else:
        readme += ["This layer is one COG, carried as a collection asset, with no item index. " + pixel_pointer, ""]
    issues = known_issues(c, default, thumb)
    readme += ["## Known limitations", ""] + ([f"- {i}" for i in issues] or ["- None found beyond those in the "
                                                                          "sub-catalog's AGENTS.md."]) + [""]
    readme += ["## Provenance", "",
               f"Harvested from OpenGeoHub's static STAC on Wasabi ([collection.json]"
               f"({SOURCES[c.src].rsplit('/', 1)[0]}/{c.uid}/collection.json)) by `tools/fetch_upstream.py`; "
               "the build (`tools/build.py`) reads each COG's header for its grid and footprint, and the "
               "SLD for the render. Agent guide: [AGENTS.md](AGENTS.md)."]
    write(cdir / "README.md", "\n".join(readme))

    # AGENTS.md: what an agent needs that the JSON does not say outright.
    key, href, t = first_lines(c)
    epsg = t.get("epsg")
    crs_note = ("EPSG:4326, degrees: a pixel's ground area shrinks with latitude, so reproject to an equal-area "
                "CRS before summing areas." if epsg == 4326 else
                f"EPSG:{epsg} (ETRS89 / LAEA Europe, metres, equal-area): areas can be summed directly; "
                "reproject only to overlay with lon/lat data." if epsg == 3035 else f"EPSG:{epsg}.")
    agents = [f"# {c.id}: agent guide", "",
              f"`{title}`. Collection JSON: `{public}`."]
    if not c.single_file:
        agents.append(f"Item index: `{PUBLIC_BASE}/{rel_dir}/items.parquet` (one row per item).")
    agents += ["", "## Grid and values", "",
               f"- CRS: {crs_note}",
               f"- Main asset `{key}`: {t['dtypes'][0]}, nodata `{t.get('nodata')}`, {t['shape'][1]} x "
               f"{t['shape'][0]} pixels, origin ({t['transform'][2]:.6g}, {t['transform'][5]:.6g}).",
               "- Pixel values are stored values. Apply any scale OpenGeoHub states (README, \"Files\") "
               "before reporting physical units; the COG headers carry no scale or offset."]
    if unit:
        agents.append(f"- Items are grouped by {unit}: walk the `child` links, or query the item index instead.")
    agents += ["", "## Recipes", "", *python_recipe(c, sample_meta), ""]
    if sql:
        agents += ["To list the files by date from the item index, use the DuckDB queries in "
                   "[README.md](README.md#quickstart).", ""]
    rel = []
    for o in siblings.get("same_uid", []):
        rel.append(f"- `{o.id}` ({o.src_title}): the same layer id in the other sub-catalog, "
                   f"[{o.rel_dir}/collection.json]({PUBLIC_BASE}/{o.rel_dir}/collection.json).")
    # The closest variants first: the longest shared id prefix (the same
    # layer under other scenarios or statistics), then the group's order.
    others = [o for o in siblings.get("group", []) if o is not c]
    grp = sorted(others, key=lambda o: -len(os.path.commonprefix([o.id, c.id])))[:4]
    for o in grp:
        rel.append(f"- `{o.id}`: {model_clean(o.upstream.get('title', o.id))}.")
    if rel:
        agents += ["## Related collections", "", *rel, ""]
    if issues:
        agents += ["## Quirks", "", *[f"- {i}" for i in issues], ""]
    write(cdir / "AGENTS.md", "\n".join(agents))


# --- periods ----------------------------------------------------------------

def period_description(title: str, p: str, its: list) -> str:
    return (f"The {p} of [{title}](../collection.json): {len(its)} item{'s' if len(its) != 1 else ''}, "
            f"{its[0].start[:10]} to {its[-1].end[:10]}.")


def write_period_docs(c: model.Coll, title: str, p: str, its: list, pdir: Path) -> None:
    rows = [f"- `{it.id}`: {it.start[:10]} to {it.end[:10]}, {len(it.data())} data file"
            f"{'s' if len(it.data()) != 1 else ''}" for it in its]
    public = f"{PUBLIC_BASE}/{c.rel_dir}/{p}/catalog.json"
    write(pdir / "README.md", "\n".join([f"# {title}, {p}", "", nav_line(public), "",
                                          period_description(title, p, its), "", *rows, "",
                                          "The collection's [README](../README.md) describes the layer."]))
    write(pdir / "AGENTS.md", "\n".join([
        f"# {c.id}, {p}: agent guide", "",
        f"{len(its)} items of `{c.id}` from {its[0].start[:4]} to {its[-1].end[:4]}. Each item links its COGs on "
        "OpenGeoHub's servers. To find files by date, query the collection's "
        f"[item index]({PUBLIC_BASE}/{c.rel_dir}/items.parquet) rather than walking this subcatalog; "
        "the by-date queries are in the collection's [README.md](../README.md#quickstart), and the pixel "
        "recipe in its [AGENTS.md](../AGENTS.md#recipes)."]))


# --- groups, sub-catalogs, root --------------------------------------------

def count_below(path: tuple, nodes: dict) -> int:
    return sum(len(n["colls"]) for p, n in nodes.items() if p[: len(path)] == path)


def group_description(path: tuple, ttl: str, node: dict, built: dict, nodes: dict) -> str:
    n = count_below(path, nodes)
    src = model.SUBCATALOGS[path[0]]["title"]
    return (f"{src} layers filed under {ttl.lower() if ttl[0].isupper() and not ttl.startswith('CORINE') else ttl}"
            f" ({n} collection{'s' if n != 1 else ''}). The grouping follows the publisher's own topic field "
            f"and product names; see [README.md](README.md).")


def child_table(path: tuple, node: dict, built: dict, nodes: dict, rel: str) -> list[str]:
    out = []
    if node["subs"]:
        out += ["| Subcatalog | Collections |", "|---|---|"]
        for s, t in sorted(node["subs"].items()):
            pj = f"{PUBLIC_BASE}/{rel}/{s}/catalog.json"
            out.append(f"| [{t}]({browser_url(pj)}) ([docs]({s}/README.md)) | {count_below(path + (s,), nodes)} |")
        out.append("")
    if node["colls"]:
        out += ["| Collection | Title | Period | Items | Licence |", "|---|---|---|---|---|"]
        for c in sorted(node["colls"], key=lambda x: x.id):
            coll = built[c.id]
            pj = f"{PUBLIC_BASE}/{rel}/{c.id}/collection.json"
            n = "1 file" if c.single_file else str(len(c.items))
            out.append(f"| [`{c.id}`]({browser_url(pj)}) ([docs]({c.id}/README.md)) | {coll['title'].replace('|', '/')} "
                       f"| {period_span(c)} | {n} | {coll.get('opengeohub:license', coll['license'])} |")
    return out


def write_group_docs(path: tuple, ttl: str, node: dict, built: dict, nodes: dict, gdir: Path, rel: str) -> None:
    public = f"{PUBLIC_BASE}/{rel}/catalog.json"
    src = model.SUBCATALOGS[path[0]]["title"]
    write(gdir / "README.md", "\n".join([f"# {src}: {ttl}", "", nav_line(public), "",
                                         group_description(path, ttl, node, built, nodes), "",
                                         *child_table(path, node, built, nodes, rel)]))
    ids = [c.id for c in node["colls"]]
    lines = [f"# {src}: {ttl}, agent guide", "",
             f"Catalog: `{public}`."]
    if ids:
        epsg = sorted({f"EPSG:{a.probe['tif']['epsg']}" for c in node["colls"] for it in c.items for a in it.data()})
        lics = sorted({built[i].get("opengeohub:license", built[i]["license"]) for i in ids})
        lines += ["", f"Collections here: {', '.join(f'`{i}`' for i in sorted(ids))}.",
                  f"CRS of their files: {', '.join(epsg)}. Licences: {', '.join(lics)}; check each collection's "
                  "`license`, they differ.", "",
                  "Every collection has its own AGENTS.md with a recipe that opens its COG over HTTP and reads "
                  "one pixel, or prints the grid where no pixel value was sampled."]
    if node["subs"]:
        lines += ["", "Subcatalogs: " + ", ".join(f"[{t}]({s}/AGENTS.md)" for s, t in sorted(node["subs"].items())) + "."]
    write(gdir / "AGENTS.md", "\n".join(lines))


def subcatalog_description(src: str) -> str:
    return (CATALOG / src / "description.md").read_text().strip()


def inject(template: Path, generated: list[str]) -> str:
    text = template.read_text()
    if MARKER not in text:
        raise SystemExit(f"{template}: no {MARKER} marker")
    return text.replace(MARKER, "\n".join(generated))


def excluded_table(colls: list, src: str | None = None) -> list[str]:
    rows = ["| Upstream layer | Why it is not here |", "|---|---|"]
    for c in colls:
        if c.items or (src and c.src != src):
            continue
        reasons = sorted({r.split(":")[0] for _h, r in c.dropped})
        rows.append(f"| `{c.src}/{c.uid}` | {'; '.join(reasons)} |")
    return rows


def write_subcatalog_docs(src: str, node: dict, built: dict, nodes: dict, sdir: Path, colls: list) -> None:
    rel = src
    gen = [*child_table((src,), node, built, nodes, rel), "", "Upstream layers this mirror does not carry:", "",
           *excluded_table(colls, src)]
    write(sdir / "README.md", inject(CATALOG / src / "README.md", gen))
    write(sdir / "AGENTS.md", (CATALOG / src / "AGENTS.md").read_text())


def root_description() -> str:
    return (CATALOG / "description.md").read_text().strip()


def render_departures(live: list) -> list[str]:
    """Where a default render is not a copy of OpenGeoHub's SLD, generated
    from the renders themselves so the list cannot drift."""
    def link(c):
        return f"[`{c.id}`]({c.rel_dir}/README.md#default-render)"
    chosen = [c for c in live if (getattr(c, "default_render", None) or {}).get("_source") == "fallback"]
    named = [c for c in live if (getattr(c, "default_render", None) or {}).get("_form") == "named"
             and c not in chosen]
    none = [c for c in live if getattr(c, "default_render", None) is None]
    out = ["## Where a default render departs from the SLD", "",
           "Most default renders reproduce OpenGeoHub's SLD, as a class table or a value table of "
           "the SLD's ramp. These do not, and each collection README says why under \"Default render\":", ""]
    if chosen:
        out.append(f"- **Chosen by this mirror** ({len(chosen)}): the SLD has no usable colour map (an RGB "
                   "channel selection or a plain grey ramp) or paints the data white on a light map, so the render is a grey stretch, `viridis` or a single dark-red value: "
                   + ", ".join(link(c) for c in chosen) + ".")
    if named:
        out.append(f"- **Nearest named ramp** ({len(named)}): the stored values cannot be listed in a value table, "
                   "so the render uses the browser ramp nearest the SLD's colours: "
                   + ", ".join(link(c) for c in named) + ".")
    if none:
        out.append(f"- **No render** ({len(none)}): " + ", ".join(link(c) for c in none) + ".")
    return out


def write_root_docs(build: Path, built: dict, colls: list) -> None:
    live = [c for c in colls if c.items]
    by_src = {s: [c for c in live if c.src == s] for s in model.SUBCATALOGS}
    gen = ["| Sub-catalog | Collections | Items |", "|---|---|---|"]
    for s, m in model.SUBCATALOGS.items():
        pj = f"{PUBLIC_BASE}/{s}/catalog.json"
        gen.append(f"| [{m['title']}]({browser_url(pj)}) ([docs]({s}/README.md)) | {len(by_src[s])} | "
                   f"{sum(len(c.items) for c in by_src[s])} |")
    gen += ["", *render_departures(live)]
    write(build / "README.md", inject(CATALOG / "README.md", gen))
    write(build / "AGENTS.md", (CATALOG / "AGENTS.md").read_text())


def dropped_report(colls: list) -> dict:
    return {c.id: [{"href": h, "reason": r} for h, r in c.dropped] for c in colls if c.dropped}
