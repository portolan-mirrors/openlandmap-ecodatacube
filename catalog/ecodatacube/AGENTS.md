# EcoDataCube: agent guide

Sub-catalog: `https://data.source.coop/portolan-mirrors/openlandmap-ecodatacube/ecodatacube/catalog.json`. Upstream: `https://s3.eu-central-1.wasabisys.com/stac/odse/catalog.json`.

- European layers in EPSG:3035 (ETRS89-extended / LAEA Europe): metres, equal-area, so pixel areas can be summed directly. Reproject points from lon/lat before sampling (`rasterio.warp.transform`).
- Children are EcoDataCube's `class` values. Imagery splits into `yearly/`, `bimonthly/` and `trends/` (Theil-Sen slopes). Land cover splits into `corine/` (per-class probabilities from the CORINE-compatible LUCAS model, filed by CORINE level 1) and `osm-density/` (OpenStreetMap feature densities, with buildings in `buildings/`). Vegetation splits into `actual/` (`_anv`) and `potential/` (`_pnv`) tree species distributions.
- Files live on `s3.ecodatacube.eu` (SeaweedFS) and Wasabi. The 30 m Landsat files are several GB each (`file:size`): read windows.
- Probability and density layers store 0 to 100 (or 0 to 255) as uint8 with 0 as nodata in many of them: a missing value is not a zero probability. Check `bands[].nodata`.
- `edc-lcv_landcover-111` (continuous urban fabric) is filed upstream under vegetation; this mirror puts it with the other CORINE classes under land cover.
- Several upstream overviews are nearly empty or averaged (the WSF building mask, the class maps). Zoomed-out reads can miss data that full-resolution reads find; each collection's README says so where it applies.
