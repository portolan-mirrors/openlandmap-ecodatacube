# OpenLandMap and EcoDataCube

[Open in data browser](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/openlandmap-ecodatacube/catalog.json) · [Source repository](https://github.com/portolan-mirrors/openlandmap-ecodatacube) · [Report a problem](https://github.com/portolan-mirrors/openlandmap-ecodatacube/issues) · [Hosting page](https://source.coop/portolan-mirrors/openlandmap-ecodatacube)

A Portolan mirror of the two static STAC catalogs that the [OpenGeoHub Foundation](https://opengeohub.org) publishes on Wasabi:

- [OpenLandMap](openlandmap/README.md), which its STAC describes as global layers provided by OpenLandMap and maintained by OpenGeoHub ([upstream STAC](https://s3.eu-central-1.wasabisys.com/stac/openlandmap/catalog.json));
- [EcoDataCube](ecodatacube/README.md), which its STAC describes as "European-wide layers provided by EcoDataCube" ([upstream STAC](https://s3.eu-central-1.wasabisys.com/stac/odse/catalog.json)).

Between them they cover soil properties and classes, GEDTM30 terrain and its derivatives, land cover and land use, Landsat and MODIS indices, land surface temperature, water vapour, snow, CORINE-compatible land cover probabilities and European tree species distributions.

<!-- generated -->

## What this mirror adds

- **The data stays where it is, with one exception.** Almost every `data` asset links OpenGeoHub's own COG on `s3.openlandmap.org`, `s3.opengeohub.org`, `s3.ecodatacube.eu` or Wasabi. Each of those hosts answers a cross-origin range request with `206 Partial Content` and `Access-Control-Allow-Origin: *`, so GDAL, rasterio and the data browser read windows of the files directly. The exception: the upstream files that are striped GeoTIFFs (OpenLandMap bulk density, organic carbon stock and one texture class depth) cannot be read by window, so the item's asset under OpenGeoHub's asset key (role `data`) is a lossless COG copy hosted here, with a relative href, and OpenGeoHub's original is under `<key>-source` (role `source`). Beyond those copies, this mirror hosts only metadata, item indexes and thumbnails.
- **Footprints from the files.** Item geometry comes from each COG's header. OpenGeoHub's STAC puts latitude first in many OpenLandMap footprints.
- **One licence per collection.** Each collection's `license` is the value OpenGeoHub states for that layer: mostly CC-BY-4.0 or CC-BY-SA-4.0, CC0-1.0 for the HYDE land use layers, and `other`, linked to the Copernicus data policy, for the Copernicus Land Monitoring Service layers. Check it before you reuse a layer.
- **Renders in the publisher's colours, mostly.** Default renders generally use the SLD that OpenGeoHub ships with the layer: a class table for class maps, and the SLD's colour ramp for continuous layers. Each collection README shows the table or the stops. Some layers depart from the SLD, for example the World Settlement Footprint, whose SLD paints 255 white and whose render paints it dark red; [the list below](#where-a-default-render-departs-from-the-sld) names each one.
- **Item indexes.** Every collection with items has an `items.parquet` (stac-geoparquet), so DuckDB can list files by date without crawling JSON.

## Known limitations

- Some upstream layers are not here: vector datasets and links to third-party portals, layers whose files are missing upstream or hold only nodata, and the UMD GLAD land cover change layers, whose files are not cloud-optimized. Each sub-catalog README lists them with the reason.
- Linked COGs over 1 GB that were uploaded in parts carry no `file:checksum`: their ETag is not a digest, this mirror does not download them, and the `file:checksum` values in OpenGeoHub's STAC do not match the bytes. rashid reports each as a PTL-AST-003 warning. Smaller files carry an SHA-256 this mirror computed by reading them, or the MD5 that a single-part ETag is.
- Several upstream class layers have overviews built by averaging, so zoomed out they show codes that are not classes. Their READMEs say so.

## How this mirror stays current

A weekly GitHub Actions job (`.github/workflows/sync.yml`) re-reads both upstream catalogs, probes only new or changed asset URLs with HEAD requests, hashes only new small files, rebuilds the catalog and publishes only the files whose bytes changed. When nothing changed upstream, nothing is published. Each collection's `updated` moves only when its content does. See the [repository README](https://github.com/portolan-mirrors/openlandmap-ecodatacube#how-this-mirror-stays-current).

## Contact

Portolan Mirrors, nissim@radiant.earth. Report problems with this mirror in the [issue tracker](https://github.com/portolan-mirrors/openlandmap-ecodatacube/issues). Questions about the data itself go to OpenGeoHub, whose contact each collection's upstream STAC names.
