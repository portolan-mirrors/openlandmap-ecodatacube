# OpenLandMap and EcoDataCube: agent guide

Root catalog: `https://data.source.coop/portolan-mirrors/openlandmap-ecodatacube/catalog.json`.

This is a Portolan mirror of OpenGeoHub's two static STAC catalogs. Data assets are COGs on OpenGeoHub's own servers (`s3.openlandmap.org`, `s3.opengeohub.org`, `s3.ecodatacube.eu`, `s3.eu-central-1.wasabisys.com`), linked in place, with one exception: the OpenLandMap files that are striped GeoTIFFs (bulk density, organic carbon stock, one texture class depth) have a lossless COG copy hosted in this mirror under OpenGeoHub's asset key (role `data`), with a relative href, and OpenGeoHub's original under `<key>-source` (role `source`). Resolve a relative href against the item's URL. Those hosts answer range requests with CORS, so read windows over HTTP; never download a whole file to read a few pixels. Check an asset's `file:size` first: some 30 m files are hundreds of gigabytes.

## Layout

```
catalog.json
├── openlandmap/<theme>/[<group>/]<collection>/   global layers, EPSG:4326
└── ecodatacube/<class>/[<group>/]<collection>/   European layers, EPSG:3035
```

- Collection ids start with `olm-` (OpenLandMap) or `edc-` (EcoDataCube), then OpenGeoHub's own layer id with dots as hyphens. `opengeohub:id` on each collection keeps the upstream id exactly.
- A collection that is a single COG carries it as a collection asset and has no items. Every other collection has items, one per period, and an `items.parquet` (stac-geoparquet) listing them. Collections with 20 or more items group them in period subcatalogs (`2000s/`, `2015/`); the parquet is the faster way in.
- Each collection directory has its own README.md (what the layer is, its files, its colours) and AGENTS.md (grid, a pixel-reading recipe, quirks).

## Find a layer

Walk `child` links, or read the sub-catalog READMEs, whose tables list every collection with its period, item count and licence. Keywords and titles are OpenGeoHub's.

## Query files by date

```sql
INSTALL httpfs; LOAD httpfs;
SELECT id, start_datetime, end_datetime
FROM read_parquet('https://data.source.coop/portolan-mirrors/openlandmap-ecodatacube/ecodatacube/imagery/yearly/edc-ndvi_glad-landsat-ard2-seasconv-m-yearly/items.parquet')
ORDER BY start_datetime;
```

Asset hrefs are in the `assets` struct, keyed by OpenGeoHub's asset keys (`assets."<key>".href`). Each collection README gives the exact query for its main asset.

## Read pixels

```python
import rasterio
from rasterio.warp import transform

# OpenLandMap soil pH in water, 0 cm (olm-ph-h2o_usda-4c1a2a)
href = "https://s3.openlandmap.org/arco/ph.h2o_usda.4c1a2a_m_250m_b0cm_19500101_20171231_go_epsg.4326_v0.2.tif"
lon, lat = 105.251, 40.55022
with rasterio.open(href) as ds:
    xs, ys = transform("EPSG:4326", ds.crs, [lon], [lat])
    value = next(ds.sample([(xs[0], ys[0])]))[0]
print(value)  # 81, that is pH 8.1
```

Each collection AGENTS.md has this recipe with its own href, a point that holds data, and the value it returns. Where the one full-resolution window read around the sample point held no data (some sparse EcoDataCube layers), its recipe prints the file's grid instead.

## Values are stored values

- Most layers store scaled integers. Matching OpenGeoHub's SLDs to the sampled values shows, for example, pH x 10 (EcoDataCube pH in water), bulk density in g/cm³ x 100, MODIS EVI x 10,000 and ERA5 air temperature in 0.1 °C; each collection README says which factor its render uses. The COG headers carry no scale or offset. The upstream STAC states some units (`opengeohub:unit`, and the README's "OpenGeoHub's STAC also states"); the layer's DOI record gives the rest. Do not report a stored value as a physical one without the scale.
- Nodata is per file (`bands[].nodata`): often 255, 32767, -32768 or 0. For many probability and density layers, 0 is nodata, not "zero probability".
- Class layers (land cover, soil classes, geomorphons, texture) store codes. The collection README's class table maps codes to names and colours. Their upstream overviews were often built by averaging, so codes read from an overview can be non-classes: read class layers at full resolution.

## Licences differ

Each collection's `license` is the value OpenGeoHub states for that layer: CC-BY-4.0, CC-BY-SA-4.0 or CC0-1.0, or `other` with a `license` link for the Copernicus Land Monitoring Service layers. Check the collection, not this root, before reuse, and cite the DOI (`sci:doi`, the `cite-as` link) where there is one.

## Known issues

- Upstream `file:checksum` values do not match the bytes, so this mirror drops them. Files of 1 GB or less carry a SHA-256 this mirror computed, or the MD5 that a single-part ETag is. Larger files carry `file:size` only.
- Some upstream layers are not mirrored: vector datasets, links to third-party portals, layers whose files return 404 or hold only nodata, the UMD GLAD land cover change layers, which are not cloud-optimized, and assets that are VRT mosaics. The sub-catalog READMEs list them.
- OpenLandMap's own STAC gives many footprints latitude first. This mirror's footprints come from the COG headers.
- Some OpenLandMap files are striped GeoTIFFs. This mirror hosts lossless COG copies of them and keeps the originals as `source` assets.

## Problems

Report problems with this mirror at https://github.com/portolan-mirrors/openlandmap-ecodatacube/issues. Questions about the data go to OpenGeoHub.
