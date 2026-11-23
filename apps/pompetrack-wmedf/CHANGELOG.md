# Changelog

## 0.2.1 — 2026-11-23

- Reworked `POST /v1/decode` to return a self-contained `application/zip` archive.
- Made the API request-scoped and stateless: inputs and exports live in a temporary
  directory that is deleted after the response; removed `/output` persistence.
- Added `header.json`, `summary.json`, `signals.csv`, `signals.parquet` (when the
  Parquet engine is available), `events.json`/`events.csv`, `statistic.json`,
  `manifest.json` and `README.txt` to the archive as applicable.
- Added per-file and total request size limits, extension checks, chunked upload
  writes, a single-decode concurrency limit, no-store response headers and
  `/readyz`.
- Added K3s manifests for a ClusterIP Service, non-root Deployment, tokenless
  ServiceAccount, read-only root filesystem, resource limits, temporary `emptyDir`,
  NetworkPolicy and Istio AuthorizationPolicy.
- Replaced the previous Docker image with a multi-stage runtime image; removed the
  Docker Compose file because the target deployment is K3s.
- Added TestClient API tests and K3s deployment documentation.

## 0.2.0 — 2026-11-23

- Recovered the embedded `FileDescriptorProto` for `statistic.proto` from the
  supplied vendor `MCC.P32StatisticReader.dll` (prismaTS DCM 6.3.0 binary set).
- Added the reconstructed proto2 schema at `schemas/statistic.proto` and
  documented its provenance and SHA-256.
- Added schema-driven names, types and cardinalities for `StatisticFile`,
  `StatisticInfobox`, `StatisticExchange`, `StatisticsPerProgram` and
  `EventStatistics`.
- Decoded the `StatisticInfobox.Parameter` JSON string into `configuration_json`
  while preserving the original value.
- Added named representations of program statistics and nested event counters;
  retained unknown fields and raw numeric IDs.
- Corrected the previous field-17 Ti/T hypothesis: the vendor descriptor names
  field 17 `exspirationTime`.
- Updated the histogram catalog: field names are now vendor-confirmed, while
  axes/units remain empirical or unresolved. The schema's cardinality, rather
  than array length alone, identifies repeated histogram fields.
- Added synthetic tests for packed/unpacked repeated fields, infobox parsing,
  and named nested counters; updated three-session reference validation.

### Evidence and limits

- Validated across the supplied reference sessions dated 2026-10-27,
  2026-10-28 and 2026-11-01.
- Vendor field names/numbers/types/cardinalities are descriptor-confirmed.
- Histogram bounds, physical units and aggregation rules are not in that
  descriptor and are not claimed as recovered.
- Associations from four `EventStatistics` counters to XML event IDs remain
  empirical cross-checks, not schema declarations.

## 0.1.9 and earlier

See the prior release notes and validation documents.
