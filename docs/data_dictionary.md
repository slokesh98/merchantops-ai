# Synthetic merchant operations — data dictionary

## Dataset and purpose

The [bundled CSV](../data/synthetic/merchant_operations.csv) contains exactly **10,000 synthetic terminal merchant-operation requests**. It is an illustrative teaching dataset, not production data or an industry benchmark. No real merchant information was used.

- Generator version: **1.0** in [synthetic.py](../merchantops_ai/synthetic.py).
- Seed: **42**; receipt dates: **2026-09-01 through 2026-11-30**, inclusive, in UTC.
- Regions/countries, operations, error catalog and generation settings come from [business_rules.toml](../config/business_rules.toml).
- One row represents one distinct terminal request. Merchant identifiers may recur. A separately resubmitted request is counted separately; there is no attempt-level retry model.
- Modify requests can involve pre-existing merchants whose Create request is outside this dataset.

## CSV contract

Use UTF-8, optionally with a UTF-8 byte-order mark, a comma delimiter and a header. The generator writes LF line endings. All eleven columns below are required, although error fields must be empty for successful requests. Extra or duplicate headers are rejected. Header order may vary on ingestion; the returned data always uses the canonical order below.

| Column | CSV type | Meaning and accepted values |
| --- | --- | --- |
| `request_id` | String | Required unique request identifier, e.g. `REQ-000001`. Leading zeros are preserved. |
| `merchant_id` | String | Required synthetic merchant identifier. May repeat across requests. |
| `region` | String | Configured region; initially `NA`. The literal `NA` is not interpreted as missing data. |
| `country` | String | `US` or `CA`, belonging to the specified region. |
| `operation_type` | String | `CREATE` or `MODIFY`. |
| `channel` | String | `API`, `PORTAL` or `BATCH`. |
| `received_at` | ISO 8601 string | Request receipt timestamp, with explicit timezone. |
| `completed_at` | ISO 8601 string | Terminal outcome timestamp, not before receipt. Equal timestamps are allowed. |
| `status` | String | `SUCCESS` or `FAILED`; no pending state. |
| `error_code` | String | Blank for success; a configured code for failure. |
| `failure_stage` | String | Blank for success; must match the stage configured for the failure's error code. |

String values must not contain surrounding whitespace or control characters. The loader does not silently trim values, drop rows or repair invalid input.

### Timestamp rules

- Format: `YYYY-MM-DDTHH:MM:SS`, optionally followed by 1–9 fractional digits, then uppercase `Z` or an offset such as `-04:00`.
- Calendar dates and clock values must be valid. Naive timestamps without a timezone are rejected rather than guessed.
- The generator emits millisecond precision, for example `2026-09-01T00:16:25.142Z`.
- Ingestion preserves supported precision and normalizes to `datetime64[ns, UTC]`. Values outside Pandas' nanosecond timestamp range are rejected (for example year 9999).
- Receipt dates outside the sample's fixed interval are allowed in other valid datasets. Completion may cross midnight or the reporting-window boundary.

### Error catalog

| Error code | Category (derived by business rules) | Required failure stage |
| --- | --- | --- |
| `VALIDATION_ERROR` | `VALIDATION` | `VALIDATION` |
| `DUPLICATE_MERCHANT` | `BUSINESS_RULE` | `VALIDATION` |
| `DOWNSTREAM_TIMEOUT` | `DEPENDENCY` | `DOWNSTREAM` |
| `SERVICE_UNAVAILABLE` | `DEPENDENCY` | `DOWNSTREAM` |
| `INTERNAL_ERROR` | `SYSTEM` | `PROCESSING` |

These are fictional teaching codes, not codes copied from a proprietary platform. The configuration is authoritative if the catalog changes.

## Parsing, validation and return values

[load_csv](../merchantops_ai/ingestion.py) accepts a filesystem `Path`, bytes, or a binary stream. Stream reads start at the current cursor and continue until EOF or the configured byte limit plus one. Caller-provided streams are not closed. No uploaded data is saved by ingestion.

1. Bound input to **10 MiB (10,485,760 bytes)** by default.
2. Decode UTF-8 and parse CSV, checking the header and each record's field count.
3. Limit records to **100,000** by default.
4. Validate all values and relationships, including duplicate request IDs and available country/operation SLA configuration.
5. Return a new canonical DataFrame with UTC timestamp columns and string columns elsewhere, preserving empty error strings.

Ingestion returns only the base CSV columns; enrichment is a separate analytics step. Input DataFrames are not mutated. [validate_records](../merchantops_ai/validation.py) is a raw-input boundary; it does not accept already-normalized timestamps as if they were CSV strings.

Any invalid record rejects the entire dataset. `DatasetValidationError` reports at most **20 row/column issues**, together with the total issue count. Row numbers refer to logical CSV records, with the header as row 1; quoted multiline fields do not change this convention. Raw field values and arbitrary uploaded headers are not included in diagnostics.

A header-only file is a valid empty dataset. A zero-byte file, blank record, bad encoding, malformed CSV or unexpected column is an error. Validation enforces a structural contract; it does not determine whether externally supplied data is genuinely synthetic. Only synthetic inputs are permitted for this project.

## Derived analytics fields

[enrich_records](../merchantops_ai/rules.py) adds the following fields to a copy of the normalized, validated data. They are not columns in the input CSV and are never accepted as competing authoritative input calculations.

| Field | Type | Meaning |
| --- | --- | --- |
| `processing_latency_ms` | `float64` | Completion minus receipt in milliseconds, without display rounding |
| `sla_threshold_ms` | `int64` | Configured threshold for the row's country and operation |
| `sla_met` | `bool` | Exact elapsed nanoseconds are at or below the configured time threshold, independent of status |
| `error_category` | `string` | Configured category for a failed request; empty string for success |

The original row order and index are preserved. Existing derived fields on an in-memory frame are recomputed. Empty input returns the same derived columns with their declared types. Missing rules or invalid normalized values raise a meaningful error instead of substituting defaults.

[Shared filters](../merchantops_ai/filters.py) use inclusive UTC receipt dates, country, operation and status. [Analytics](../merchantops_ai/analytics.py) uses that selection for all metrics, including successful and failed requests in latency statistics; failure distributions use its failed subset. Empty selections have zero counts and undefined rates/latency, represented as `None` in KPI results, `NaN` in numeric summary cells and `null` in the command-line JSON. See [metric definitions and contracts](../ARCHITECTURE.md#metric-semantics) and [CLI commands](../README.md#review-the-analytics-in-terminal).

## Dashboard input and display

The [Milestone 4 dashboard](../merchantops_ai/ui.py) is implemented with verification in progress. It defaults to the bundled CSV and accepts files with the same eleven-column input contract—not enriched table columns. Choose a file and click **Use uploaded CSV** to activate it. The entire candidate must validate within the configured byte/row limits; rejected replacements leave the previous source active and visibly identify that retained dataset. A valid header-only upload is allowed and produces an empty state.

Active upload bytes remain in the current Streamlit session, are not saved to disk and are revalidated/re-enriched on each rerun. A successful upload activation or **Use bundled sample** resets shared filters to the active dataset. Empty categorical selections intentionally select no requests, rather than falling back to all rows.

Latency KPI cards and charts display **seconds**; trend/comparison tables, request tables and CLI reports retain **milliseconds**. Request timestamps are displayed in UTC. Undefined KPI rates/latencies display `N/A`; missing time-series values remain gaps. These are presentation choices only: raw timestamp precision, exact SLA comparisons and metric denominators are unchanged.

## Generation model

The model parameters below are teaching assumptions in generator version 1.0. The catalog and sample settings remain configuration-driven; behavioral distribution changes require updating and documenting the generator version.

| Aspect | Model |
| --- | --- |
| Country selection | Approximately 70% US, 30% CA |
| Operation selection | Approximately 60% Create, 40% Modify |
| Channels | Approximately 60% API, 25% Portal, 15% Batch |
| Daily volumes | Weekday weight 1.0, weekend weight 0.45; linear 20% growth across the configured interval |
| Volume spike | October 13–15, 2026: daily weight multiplied by 1.8 |
| Time of day | 70% of draws choose 14:00–21:59 UTC; remaining draws span the full day, including those hours |
| Ordinary failures | Create baseline 8%, Modify 4%; Canada adds 1 percentage point and Batch adds 1.5 percentage points |
| General latency | Lognormal, sigma 0.65; baseline median 9 seconds for Create, 4 seconds for Modify |
| General latency multipliers | Canada ×1.1, Portal ×1.1, Batch ×1.35; affected incident requests ×1.8 |
| Validation-stage failures | Uniform 150–2,500 ms, replacing the general latency draw |
| Dependency timeouts | Uniform 35–75 seconds, multiplied by 1.8 during an affected incident |
| Service unavailable | Uniform 500–20,000 ms, replacing the general latency draw |
| Duration limits | Rounded to milliseconds and bounded to 100–180,000 ms |

Incident windows use inclusive starts and exclusive ends:

- **API incident:** October 13 at 14:00 through October 15 at 22:00 UTC, affecting API requests.
- **Canada incident:** November 9 at 00:00 through November 11 at 00:00 UTC, affecting Canada requests.

Affected requests use a 35% failure probability and dependency-error selection weights multiplied by four. Baseline error weights are validation 35%, duplicate 15%, timeout 25%, unavailable 15%, internal 10%; conditional weighting means these are not promised observed proportions. Changing the sample dates may exclude these fixed 2026 incident windows.

Each country begins with 250 fictional existing merchant identifiers. Requests are generated in receipt-time order. A successful new Create identifier enters the Modify pool only once its completion time has passed. Duplicate-create rejections refer to an existing identifier. No full merchant lifecycle ledger is inferred or required by the generic CSV validator.

## Reproduction and overwrite protection

From the project root:

```bash
# Validate the supplied dataset without changing it.
uv run --locked python -m merchantops_ai.ingestion

# Generate a separate copy for comparison.
uv run --locked python -m merchantops_ai.synthetic --output /tmp/merchantops-copy.csv

# Explicitly replace the bundled dataset only when intended.
uv run --locked python -m merchantops_ai.synthetic --force
```

The generator refuses to overwrite an existing path unless `--force` is supplied. It validates the complete serialized CSV before touching the destination, writes a temporary file in the destination directory, then publishes atomically. Failed validation or publication preserves existing data. The default publication uses a same-filesystem hard link for no-clobber safety; explicit replacement uses an atomic rename.

Identical generator version, configuration, seed and locked environment reproduce identical bytes. Request IDs, sorting, UTF-8 encoding, timestamp precision and LF line endings are deterministic. The generator uses its own random-number instance and does not change global random state.

## Verified default output

Observed during data-milestone verification on December 19, 2026; these checks describe the bundled dataset, independently of any active dashboard filters:

| Check | Actual value |
| --- | --- |
| Records / unique request IDs | 10,000 / 10,000 |
| File size | 1,095,834 bytes |
| US / CA | 7,051 / 2,949 |
| Create / Modify | 5,938 / 4,062 |
| Success / Failed | 9,148 / 852 |
| Error coverage | All five configured codes present |
| Independent default regeneration | Byte-for-byte identical to the bundled CSV |

The first bundled record is:

```csv
request_id,merchant_id,region,country,operation_type,channel,received_at,completed_at,status,error_code,failure_stage
REQ-000001,MER-US-NEW-000001,NA,US,CREATE,API,2026-09-01T00:16:25.142Z,2026-09-01T00:16:43.781Z,SUCCESS,,
```
