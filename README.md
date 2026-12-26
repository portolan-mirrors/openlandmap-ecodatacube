# OpenLandMap and EcoDataCube: a Portolan mirror

A [Portolan](https://www.portolan-sdi.org/) catalog of the two static STAC catalogs that the [OpenGeoHub Foundation](https://opengeohub.org) publishes on Wasabi: [OpenLandMap](https://s3.eu-central-1.wasabisys.com/stac/openlandmap/catalog.json) (global soil, terrain, land cover, vegetation and climate layers) and [EcoDataCube](https://s3.eu-central-1.wasabisys.com/stac/odse/catalog.json) (the same kinds of layer for continental Europe). Each collection keeps the licence OpenGeoHub states for it.

- Catalog: <https://data.source.coop/portolan-mirrors/openlandmap-ecodatacube/catalog.json>
- Browse: <https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/openlandmap-ecodatacube/catalog.json>
- Source Cooperative: <https://source.coop/portolan-mirrors/openlandmap-ecodatacube>
- Tracking issue: portolan-sdi/portolan-data#183
- Contact: nissim@radiant.earth

## What is mirrored

At the 2026-12-25 harvest the two upstream catalogs list 264 collections (104 OpenLandMap, 160 EcoDataCube). This mirror carries 252 of them, with 6,394 items; 51 are single COGs carried as collection assets. The other 12 are listed, with the reason, in each sub-catalog README:

- 8 OpenLandMap collections that hold vector files or point to third-party portals, not rasters (GEDI L2A, FLUXNET, OBIS and others);
- `edc-soilsuite`, whose every file returns 404;
- `edc-lcv_landcover-334`, whose 20 yearly files are one file holding only nodata;
- the two UMD GLAD land cover change collections, whose 57 GB files are tiled but not cloud-optimized (their IFDs sit at the end of the file). Rewriting them would mean hosting about 340 GB.

Inside the mirrored collections, 588 asset references to VRT mosaics (typed as COGs upstream) and 90 that return 404 are left out. Each build lists every one in `dropped.json` in its work directory.

**Linked in place.** Every `data` asset links OpenGeoHub's COG on `s3.openlandmap.org`, `s3.opengeohub.org`, `s3.ecodatacube.eu` or Wasabi, about 15,800 files and 232 TB. Each host answered a cross-origin range request with `206 Partial Content` and `Access-Control-Allow-Origin: *`, so GDAL, DuckDB and the data browser read windows directly. The mirror hosts only metadata, item indexes, thumbnails, and lossless COG copies of 12 striped OpenLandMap GeoTIFFs (24.5 GB, `tools/convert.py`), whose originals stay linked as `source` assets.

What the mirror adds over OpenGeoHub's STAC:

- footprints and grids read from each COG header (OpenLandMap's STAC gives many footprints latitude first);
- `items.parquet` (stac-geoparquet) for every collection with items;
- a render per collection in OpenGeoHub's own SLD colours, as a value table where the data type allows, and a 3:2 thumbnail painted from it;
- `file:size` from the servers, and `file:checksum` where it is cheap to compute (single-part ETags are MD5s; files of 1 GB or less are hashed). OpenGeoHub's own checksums and many of its sizes do not match the bytes;
- SPDX licence ids (`CC0 1.0` becomes `CC0-1.0`; the Copernicus layers are `other` with a link to the Copernicus data policy);
- README.md and AGENTS.md at every level, with a DuckDB query and a pixel-reading recipe per collection.

## Layout

```
catalog/            hand-written: root and sub-catalog README.md, AGENTS.md,
                    description.md, the root icon
tools/              fetch, probe, checksum, convert, sample, render, thumbnail,
                    build, sync and publish tools
tests/              the gates (rashid, links, item indexes, documented queries)
build/catalog/      generated: the published catalog (gitignored)
```

`build/catalog/` is the publish boundary (`publish_dir` in `catalog.publish.yaml`). Besides the catalog it holds `_sync/state.tar.gz`: the upstream harvest, the asset probe, checksums, hosted-copy manifest, samples, thumbnails and `updated` records the build used. Nothing links it; CI and the sync start from it.

## Rebuild and publish

```bash
PY=.venv/bin/python   # uv venv .venv && uv pip install -r requirements.txt
U=/scratch/work/openlandmap-ecodatacube/upstream W=~/openlandmap-ecodatacube/work H=/scratch/work/openlandmap-ecodatacube/hosted
env -u AWS_PROFILE $PY tools/sync.py --pull-only                 # start from the published state (skip only if none exists)
env -u AWS_PROFILE $PY tools/fetch_upstream.py $U                 # the STAC JSON and SLDs
env -u AWS_PROFILE $PY tools/probe_assets.py $U $W/probe.jsonl --refresh   # HEAD every asset, read new or changed COG headers
env -u AWS_PROFILE $PY tools/checksums.py $W/probe.jsonl $W/checksums.json
env -u AWS_PROFILE $PY tools/convert.py $W/probe.jsonl /scratch/work/openlandmap-ecodatacube/striped $H
env -u AWS_PROFILE $PY tools/sample.py $U $W/probe.jsonl $W/checksums.json $H $W/samples
$PY tools/build.py --renders-only
$PY tools/thumbnails.py $W/samples $W/thumbs --renders $W/renders.json --cache $W/basemaps   # then look at them
$PY tools/sync.py --local        # build, and write the state archive the sync and CI start from
$PY tests/run_all.py
```

Publish the result with `tools/publish.py` (below), so the published state matches the published catalog: `tools/build.py` alone builds the catalog but not `_sync/state.tar.gz`. A plain `tools/sync.py` first replaces the local state with the published one. `tools/build.py` links a hosted copy into the tree only when the file on disk matches its manifest entry (size and SHA-256); a missing or stale copy is left out, so the published copy stays.

To apply changed conversion options (a new `CONVERT_VERSION` in `tools/convert.py`), run the chain above with `tools/convert.py ... --rebuild` on a build machine, which downloads about 30 GB, then `tools/sync.py --local`, the tests and the publish. Check that the manifest in `build/catalog/_sync/state.tar.gz` shows the new version for every copy before publishing.

`tools/sync.py` runs the same chain, and `tools/sync.py --pull-only` instead fetches the published state and builds from it. The directories default to the paths above and move with `MIRROR_WORK`, `MIRROR_UPSTREAM` and `MIRROR_HOSTED`. The tools need GDAL 3.8 or newer with its CLI tools (`gdalwarp`, `gdal_translate`) and rashid (in `requirements.txt`).

CI publishes with the org OIDC role. A maintainer publishes by hand through the Source Cooperative gateway with the `source-coop-proxy` profile (its `credential_process` is `source-coop creds`; never export the credentials into the shell):

```bash
export PUBLISH_WRITE_PREFIX=s3://portolan-mirrors/openlandmap-ecodatacube
export PUBLISH_ENDPOINT_URL=https://data.source.coop
AWS_PROFILE=source-coop-proxy $PY tools/publish.py            # dry run
AWS_PROFILE=source-coop-proxy $PY tools/publish.py --confirm
```

## How this mirror stays current

OpenGeoHub's catalogs are static files that change a few times a year, when a layer is added or a version replaced. `.github/workflows/sync.yml` runs every Monday at 03:41 UTC, with no person or agent in the loop:

1. **Check.** `tools/sync.py` pulls `_sync/state.tar.gz` over public HTTPS, then sends HEAD requests for both upstream catalogs and every collection document (about 270 requests). When no ETag moved, it prints `changed=false` and the sync job ends without publishing.
2. **Refresh.** Otherwise it re-reads both catalogs and their items (about 6,700 small JSON files), HEADs every asset, and reads the TIFF header only of a COG that is new or whose ETag or size changed. It hashes only new or changed files of 1 GB or less, converts only new or changed striped files (a change to the conversion options is applied by hand with `tools/convert.py --rebuild`, as "Rebuild and publish" says), and re-samples and redraws thumbnails only where the file or its render changed.
3. **Build and gate.** `tools/build.py` regenerates `build/catalog/`. A collection's `updated` moves only when its content does (a digest per collection in the state). `tests/run_all.py` must pass, rashid included.
4. **Publish.** `tools/publish.py` compares every file with the bucket (size and MD5 against the ETag) and uploads only what changed, data before documents, the state archive last. It never deletes. An unchanged upstream yields byte-identical files, so nothing is uploaded.
5. **Verify.** After every successful sync, changed or not, a second job builds from the published state and runs `tests/test_queries.py --live`: every SQL and Python block of every published AGENTS.md and README.md, as written, against the published catalog and OpenGeoHub's COGs.

`publish.yml` publishes the same way when a change to `catalog/` or `tools/` lands on main, building from the published state. `workflow_dispatch` on `sync.yml` with `force` re-reads upstream even when no collection changed, for example after OpenGeoHub replaces a file in place under the same name. All writes use the `source-coop-portolan-mirrors` OIDC role; the repository holds no secrets.

## Licence

The tooling in this repository is licensed under the Apache License 2.0 ([LICENSE](LICENSE)). The data keeps OpenGeoHub's licences, per collection.
