# OpenLandMap and EcoDataCube

[Open in data browser](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/openlandmap-ecodatacube/catalog.json) · [Source repository](https://github.com/portolan-mirrors/openlandmap-ecodatacube) · [Report a problem](https://github.com/portolan-mirrors/openlandmap-ecodatacube/issues) · [Hosting page](https://source.coop/portolan-mirrors/openlandmap-ecodatacube)

A Portolan mirror of the two static STAC catalogs that the [OpenGeoHub Foundation](https://opengeohub.org) publishes on Wasabi:

- [OpenLandMap](openlandmap/README.md), which its STAC describes as global layers provided by OpenLandMap and maintained by OpenGeoHub ([upstream STAC](https://s3.eu-central-1.wasabisys.com/stac/openlandmap/catalog.json));
- [EcoDataCube](ecodatacube/README.md), which its STAC describes as "European-wide layers provided by EcoDataCube" ([upstream STAC](https://s3.eu-central-1.wasabisys.com/stac/odse/catalog.json)).

Modellers use both as covariate stacks: soil properties and classes, GEDTM30 terrain and its derivatives, land cover and land use, Landsat and MODIS indices, land surface temperature, water vapour, snow, CORINE-compatible land cover probabilities and European tree species distributions.

<!-- generated -->

## What this mirror adds

- **The data stays where it is.** Every `data` asset links OpenGeoHub's own COG on `s3.openlandmap.org`, `s3.opengeohub.org`, `s3.ecodatacube.eu` or Wasabi. Each of those hosts answers a cross-origin range request with `206 Partial Content` and `Access-Control-Allow-Origin: *`, so GDAL, rasterio and the data browser read windows of the files directly. The only bytes this mirror hosts are its metadata, the item indexes, the thumbnails, and lossless COG copies of the few upstream files that are striped GeoTIFFs.
- **Footprints from the files.** Item geometry comes from each COG's header. OpenGeoHub's STAC puts latitude first in many OpenLandMap footprints.
- **One licence per collection.** Each collection's `license` is the value OpenGeoHub states for that layer: mostly CC-BY-4.0 or CC-BY-SA-4.0, CC0-1.0 for the two HYDE layers, and the Copernicus data policy for three Copernicus Land Monitoring Service layers. Check it before you reuse a layer.
- **Renders in the publisher's colours.** The default render of each collection comes from the SLD that OpenGeoHub ships with the layer: a class table for class maps, and the SLD's colour ramp for continuous layers. Each collection README shows the table or the stops.
- **Item indexes.** Every collection with items has an `items.parquet` (stac-geoparquet), so DuckDB can list files by date without crawling JSON.

## Known limitations

- Some upstream layers are not here: vector datasets and links to third-party portals, layers whose files are missing upstream, and two UMD GLAD land cover layers whose 57 GB files are not cloud-optimized. Each sub-catalog README lists them with the reason.
- About half of the linked COGs carry no `file:checksum`. They are multipart uploads over 1 GB, so their ETag is not a digest, and the `file:checksum` values in OpenGeoHub's STAC do not match the bytes. The Portolan spec lets a catalog omit a checksum it cannot compute for data it does not host. Smaller files carry an SHA-256 this mirror computed by reading them, or the MD5 that a single-part ETag is.
- Several upstream class layers have overviews built by averaging, so zoomed out they show codes that are not classes. Their READMEs say so.

## How this mirror stays current

A weekly GitHub Actions job (`.github/workflows/sync.yml`) re-reads both upstream catalogs (about 6,700 small JSON files), probes only new or changed asset URLs with HEAD requests, hashes only new small files, rebuilds the catalog and publishes only the files whose bytes changed. When nothing changed upstream, nothing is published. Each collection's `updated` moves only when its content does. See the [repository README](https://github.com/portolan-mirrors/openlandmap-ecodatacube#how-this-mirror-stays-current).

## Contact

Portolan Mirrors, nissim@radiant.earth. Report problems with this mirror in the [issue tracker](https://github.com/portolan-mirrors/openlandmap-ecodatacube/issues). Questions about the data itself go to OpenGeoHub, whose contact each collection's upstream STAC names.
