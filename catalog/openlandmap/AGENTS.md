# OpenLandMap: agent guide

Sub-catalog: `https://data.source.coop/portolan-mirrors/openlandmap-ecodatacube/openlandmap/catalog.json`. Upstream: `https://s3.eu-central-1.wasabisys.com/stac/openlandmap/catalog.json`.

- Global layers in EPSG:4326 (degrees). Pixel area shrinks with latitude: reproject to an equal-area CRS before summing areas or averaging over regions.
- Children are OpenGeoHub's `Theme` values. Under soils and geology, the GEDTM30 terrain derivatives (`geom_*`, `hydro_*`) sit in `geomorphometry/`. Under land cover and land use, the BIOME 6000 layers sit in `biomes/` and the Global Pasture Watch layers in `global-pasture-watch/`.
- Files live on `s3.openlandmap.org` (MinIO) and `s3.opengeohub.org`; a few on Wasabi. The exception, as the [root guide](../AGENTS.md) says: OpenGeoHub's striped GeoTIFFs (bulk density, organic carbon stock, one texture class depth) are served by this mirror as lossless COG copies, under OpenGeoHub's asset key (role `data`) with a relative href; resolve it against the item's URL. The original is under `<key>-source` (role `source`). The 30 m global files are large, some of them hundreds of GB (check `file:size`): read windows, never whole files.
- The OpenLandMap-soildb property layers (`*_iso-*`) carry depth intervals, resolutions and statistics as separate asset keys of one item, for example `ph.h2o_iso.10390.2021.index_m_30m_b0cm..30cm` (mean, 30 m, 0 to 30 cm) and `..._p16_120m_b0cm..30cm` / `..._p84_120m_...` (the 16th and 84th percentile bounds at 120 m). Pick the key by depth, statistic and resolution.
- OpenLandMap's STAC writes many bboxes and footprints latitude first. This mirror's footprints come from the files; do not compare them with the upstream ones.
- The layers left out (vector datasets, links to external portals, files that return 404, the GLAD land cover change layers) are listed in [README.md](README.md).
