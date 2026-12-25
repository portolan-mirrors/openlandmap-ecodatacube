# Portolan Conformance

Conformance means passing [rashid](https://github.com/portolan-sdi/rashid), not claiming to conform, so it runs in CI:

```bash
python3 tests/test_conformance.py
```

That gate fails on any error-severity finding whose rule is not listed below. A known deviation with an issue number is a debt someone can pay off. A silently widened allow-list is a false claim about what this catalog conforms to.

## The rashid version floor

The gate needs rashid `>=0.5.2,<0.6.0`, the range in `requirements.txt`. It fails outside that range and when rashid is absent. Review new rules before you raise the bounds.

## Accepted deviations

None at error severity.

## Warnings that remain

- **PTL-DAT-006, item indexes not spatially ordered** (with `--data-scope local`, on about ten time-series collections). Every item of these collections covers the same extent (one global or one European grid per date), so no row order or row grouping can make a spatial window read less of the file. The rule's fix, a Hilbert sort, does not change the result. The indexes are small (under 1 MB) and are read by date.

- **PTL-AST-003, no `file:checksum` on large linked COGs.** The `file:checksum` values in OpenGeoHub's STAC do not match the bytes (checked by hashing data COGs, QMLs and SLDs), so this mirror does not copy them. It computes checksums itself where that is cheap: a single-part ETag is the file's MD5 (checked on every host), and files of 1 GB or less without one are hashed once (`tools/checksums.py`). Multipart files over 1 GB, nearly all of the 232 TB linked, carry `file:size` only. The Portolan spec (core.md) makes the fields optional and says to omit a field when a valid value is unavailable for data a catalog does not host; reading every large file once would move about 230 TB from OpenGeoHub's servers.
