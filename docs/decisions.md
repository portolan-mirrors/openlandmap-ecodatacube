# Decisions

## One catalog, two sub-catalogs

portolan-data#183 asked for OpenLandMap and EcoDataCube together. They share a publisher, hosts, SLD conventions and collection shape, so one catalog with an `openlandmap/` and an `ecodatacube/` sub-catalog keeps one sync and one set of tools. Children under each follow the publisher's own grouping field (`Theme` in OpenLandMap, `class` in EcoDataCube), split further only where a theme holds a family of 10 or more layers (geomorphometry, biomes, Global Pasture Watch, CORINE classes, OSM densities, imagery cadences, actual and potential vegetation), so no catalog lists 20 or more collections.

## Link in place

Every host that serves the COGs answered `curl -sI -H 'Origin: https://example.org' -H 'Range: bytes=0-15'` with 206 and `Access-Control-Allow-Origin: *` (probed on 2026-12-25, data COGs on all four hosts and the STAC JSON on Wasabi). The data, 232 TB, is not copied.

## What is left out

- **Vector and pointer collections** (8 in OpenLandMap). They hold FlatGeobuf or Parquet files or point to third-party portals. A Portolan vector collection needs GeoParquet and PMTiles; the GEDI L2A file alone is 146 GB, and the OBIS Parquet's host sends no CORS headers. They belong in their own mirror.
- **The UMD GLAD land cover change layers** (`lc_glad.glcluc`, `lc_glad.glcluc.change`). Their six 57 GB files are tiled with overviews, but their IFDs follow the data, so a browser must read past the whole file to open them, and rio-cogeo rejects them. Rewriting them would add about 340 GB to this mirror's hosting, over the 100 GB a mirror may add without sign-off.
- **`edc-soilsuite`**: every file returns 404.
- **`edc-lcv_landcover-334`** (burnt areas): its 20 yearly files are one 38 MB file (one SHA-256), every pixel of its 1:64 overview is 0, its nodata, and full-resolution windows held no data; the sibling CORINE classes are about 1 GB a year. `EMPTY_LAYERS` in `tools/config.py` keys the omission to that file's ETag, so the layer returns when OpenGeoHub replaces the files.
- **VRT assets** typed as COGs (the Landsat GLAD RGB and other composites) and **assets that return 404**.

## Striped files are hosted as COGs

Twelve OpenLandMap files (bulk density, organic carbon stock, one texture class depth) are striped GeoTIFFs (one row per block) that a browser cannot read by window. `tools/convert.py` rewrites them losslessly (DEFLATE, predictor 2, 512 blocks, nearest overviews for classes, average for continuous) and the catalog hosts the copy, with the original kept as a `source` asset. 24.5 GB.

## Checksums

OpenGeoHub's `file:checksum` values do not match the files (MD5 and SHA-256 of COGs, QMLs and SLDs all differ), and its `file:size` disagreed with the served size on 1,687 assets. The mirror drops both and uses the servers' sizes, single-part ETags as MD5s, and SHA-256 of files of 1 GB or less. See [conformance.md](conformance.md).

## Renders follow the SLD

Each layer's default render comes from its SLD. Class SLDs become value tables (codes the SLD names as fill or nodata draw transparent). Ramp SLDs become value tables over the stored values when the data type allows, with the SLD's quantities multiplied by the power of ten that matches the stored data (pH 4.1 to 8.5 against stored 41 to 85); a factor is applied only when the data is more than three times the SLD's range, never below it, because many layers are skewed towards zero. Where a table is impossible (int32, wide int16 ranges, floats), the render uses the browser's nearest named ramp. SLDs that are plain black-to-white ramps over 0 to 255 get a grey stretch over the sampled values instead. Each collection README states which of these applies.

## Licences as stated

Each collection's `license` is OpenGeoHub's value, mapped to SPDX where it was not (`CC0 1.0`). The Copernicus layers state "Copernicus" terms, so they are `other` with a link to Regulation (EU) No 1159/2013. portolan-data#183 asked to check the licence of EcoDataCube's CHELSA precipitation collection: OpenGeoHub's STAC states CC-BY-SA-4.0, and the mirror copies that. Whether it matches the licence of the CHELSA source data is a question for OpenGeoHub, not something this mirror changes.
