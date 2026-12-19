# MerchantOps AI — architecture

## Scope and implementation status

MerchantOps AI starts as a **single local Python application** for analyzing synthetic Merchant Create and Merchant Modify request records in the US and Canada. It does not create or modify merchant profiles.

Milestone 1 establishes configuration and a thin Streamlit entry point. Milestone 2 adds reproducible generation, bounded CSV ingestion and record validation. Milestone 3 implements derived business fields, shared filters, eight KPIs and analytical summaries, also exposed through a command-line report. **The explicitly approved Milestone 4 connects these components to an interactive Streamlit dashboard with Plotly charts and session-local uploads; verification is in progress.** Milestone 5 remains unapproved. Consult the [development log](docs/development_log.md) for actual progress and verification.

## Architecture and flow

```mermaid
flowchart TD
    Generator["Seeded synthetic generator"] --> Bundled["Bundled CSV: 10,000 records"]
    Bundled --> Ingestion["CSV ingestion"]
    Upload["Uploaded synthetic CSV"] --> Ingestion
    Ingestion --> Validation["Schema and record validation"]
    Validation --> Valid{"Valid?"}
    Valid -- No --> Errors["Actionable errors; upload not activated"]
    Valid -- Yes --> Rules["Derive latency, error category and SLA result"]
    Rules --> Filters["Shared filters applied once"]
    Filters --> Analytics["Deterministic KPIs and grouped summaries"]
    Filters --> Details["Records and failure investigation"]
    Analytics --> Charts["Plotly charts"]
    Analytics --> UI["Streamlit dashboard"]
    Charts --> UI
    Details --> UI
    Config["Business configuration"] -.-> Generator
    Config -.-> Validation
    Config -.-> Rules
    Tests["Pytest"] -. verifies .-> Validation
    Tests -. verifies .-> Rules
    Tests -. verifies .-> Filters
    Tests -. verifies .-> Analytics
```

Downloadable copies: [SVG diagram](docs/diagrams/merchantops-ai-architecture.svg) and [Mermaid source](docs/diagrams/merchantops-ai-architecture.mmd).

Every metric, chart and record view uses the same selected dataset. Failure views use the failed subset of that selection; they never secretly ignore the status filter.

## Module responsibilities

The flat `merchantops_ai` package avoids distribution/build-backend machinery that this application does not need. Application startup stays in [app.py](app.py), with presentation in [merchantops_ai/ui.py](merchantops_ai/ui.py).

| Module | Responsibility | Delivery |
| --- | --- | --- |
| [config.py](merchantops_ai/config.py) | Read TOML and validate configured values; no Streamlit dependency | Foundation |
| [ui.py](merchantops_ai/ui.py) | Session-local dataset activation, shared filter widgets, KPI cards, tabs and tables | Implemented: dashboard milestone; verification in progress |
| [synthetic.py](merchantops_ai/synthetic.py) | Seeded generation conforming to the data contract | Implemented: data milestone |
| [ingestion.py](merchantops_ai/ingestion.py) | Bounded CSV parsing and validation-only CLI | Implemented: data milestone |
| [validation.py](merchantops_ai/validation.py) | Enforce schema, types and cross-field consistency | Implemented: data milestone |
| [rules.py](merchantops_ai/rules.py) | Derive latency, error category, applicable SLA threshold and compliance | Implemented: analytics milestone |
| [filters.py](merchantops_ai/filters.py) | Select records using one shared filter definition | Implemented: analytics milestone |
| [analytics.py](merchantops_ai/analytics.py) | Calculate KPIs and time, comparison and failure summaries | Implemented: analytics milestone |
| [analytics_cli.py](merchantops_ai/analytics_cli.py) | Orchestrate validation, rules, one shared selection and JSON reporting | Implemented: analytics milestone |
| [charts.py](merchantops_ai/charts.py) | Build Plotly figures from prepared summaries without filtering or business calculations | Implemented: dashboard milestone; verification in progress |

UI imports application logic; deterministic logic must not import Streamlit. Functions should take explicit inputs, avoid mutating their source data and produce independently testable results. No generic plugin system, abstract repository layer or microservices are needed.

## Configuration

[config/business_rules.toml](config/business_rules.toml) is the executable source of truth for supported regions/countries, operations, channels, statuses, error mappings, SLA thresholds, generation settings and upload limits. Read it with Python's standard-library TOML support rather than introducing a parsing framework.

- Region: `NA`; countries: `US`, `CA`.
- Operations: `CREATE`, `MODIFY`; channels: `API`, `PORTAL`, `BATCH`.
- Statuses: `SUCCESS`, `FAILED`.
- Initial SLA thresholds, per country and operation: Create 30,000 ms; Modify 15,000 ms.
- Initial upload limits: 10 MiB (10,485,760 bytes) and 100,000 records.
- Bundled sample generation: 10,000 records, seed 42, receipt dates September 1–November 30, 2026.

Invalid or missing configuration must fail with a meaningful error. Never silently substitute an arbitrary SLA. A configuration change may alter results, so Phase 1 reports evaluate against the loaded rules; historical SLA-policy versioning is deferred.

## Implemented dataset contract

See the [data dictionary](docs/data_dictionary.md) for precise formats and generation assumptions, and the [bundled CSV](data/synthetic/merchant_operations.csv) for the actual sample.

**One row = one unique terminal operation request.** Merchant IDs may repeat. Separate resubmissions count as separate requests, not attempts grouped into a business journey. Modify may refer to a merchant created before the reporting window.

| Column | Contract |
| --- | --- |
| `request_id` | Required unique synthetic string |
| `merchant_id` | Required synthetic string; repeatable |
| `region` | Configured region; initially `NA` |
| `country` | Configured country consistent with region |
| `operation_type` | Configured operation |
| `channel` | Configured source channel |
| `received_at` | Timezone-aware ISO 8601 receipt timestamp |
| `completed_at` | Timezone-aware completion timestamp, not before receipt |
| `status` | `SUCCESS` or `FAILED` |
| `error_code` | Configured code required for failure; blank for success |
| `failure_stage` | Configured stage required for failure; blank for success |

Normalize timestamps to UTC. Preserve string IDs and the literal `NA` region code rather than allowing CSV missing-value inference to reinterpret them.

Derive latency, error category, applicable SLA threshold and compliance from timestamps and configuration. Do not accept competing CSV columns as authoritative calculations.

The generator uses deterministic identifiers, ordering and timestamp precision. Identical seed, configuration, generator version and locked environment reproduce identical output, verified by a separate default regeneration. Simulated volume variations, long-tail latency and incident windows are teaching scenarios, not measurements of real merchant systems.

Before writing a CSV, the generator validates its fully serialized bytes through the same ingestion path used by other inputs. A same-directory temporary file is atomically published only after validation succeeds. Existing files are protected unless replacement is explicitly requested. This keeps the producer and consumer on the same data contract.

## Metric semantics

Let `N` be the number of validated records remaining after all shared filters.

| Metric | Definition |
| --- | --- |
| Total requests | `N` |
| Successful requests | Selected records with `SUCCESS` |
| Failed requests | Selected records with `FAILED` |
| Success rate | Successful / `N` × 100 |
| Failure rate | Failed / `N` × 100 |
| Processing latency | Completion timestamp minus receipt timestamp |
| Average latency | Arithmetic mean across all selected requests |
| P95 latency | 95th percentile with linear interpolation |
| Processing-time SLA compliance | Requests with latency ≤ applicable threshold / `N` × 100 |

**SLA compliance is status-independent.** A fast failed request can meet the processing-time SLA while remaining failed. A slow successful request can breach it. Thresholds are illustrative, not contractual, and cover technical request processing rather than the entire onboarding/KYC journey.

Additional conventions:

- Include both success and failure records in latency calculations.
- Use receipt-time cohorts for every date filter and trend, including SLA and latency.
- Calendar date filters compare UTC receipt dates inclusively, including the entire selected final day without constructing a next-day timestamp.
- Reporting weeks start Monday; identify partial weeks.
- Recompute aggregate rates and percentiles from underlying records, not averages of daily statistics.
- Calculate before rounding; round only for display.
- Empty results: counts are zero; rates and latency statistics are undefined and displayed as `N/A`.
- No-volume dates may have zero count, but not artificial zero latency or 100% SLA compliance.
- A success-only selection naturally yields a 100% success rate when nonempty. Display the selection clearly.

## Implemented analytics contracts

The [analytics CLI](merchantops_ai/analytics_cli.py) runs `load_csv → enrich_records → apply_filters → calculate_kpis / summaries`. Filtering happens once; summary functions receive the same enriched selection and never silently apply additional date filters.

- [Business rules](merchantops_ai/rules.py) accept normalized UTC records and return a copy with four derived columns. Latency is floating-point milliseconds without display rounding. SLA compares exact integer nanoseconds to the configured threshold, so a request one nanosecond over the threshold breaches even if its displayed duration rounds down. Existing derived columns are overwritten rather than trusted.
- [FilterSpec and apply_filters](merchantops_ai/filters.py) accept calendar-date bounds and tuples of countries, operations and statuses. `None` means unrestricted; an empty categorical tuple selects no records. Unsupported selections and reversed date ranges are errors. Source data, index and ordering are preserved.
- [calculate_kpis](merchantops_ai/analytics.py) returns an immutable eight-field result. Empty counts are zero; empty rates/latency are `None`. Percentages use a 0–100 scale. [summarize_by](merchantops_ai/analytics.py) calculates each country or operation's metrics from its underlying rows, not from daily averages.
- [error_distribution](merchantops_ai/analytics.py) uses only failures within the shared selection. Code/category/stage shares divide by selected failures, not by all selected requests. Success-only and empty selections return typed empty tables.
- [time_summary](merchantops_ai/analytics.py) returns daily or Monday–Sunday weekly buckets with a partial-week flag. Supplied bounds must contain all selected rows; otherwise it raises an error rather than changing the selection. Without bounds it infers the selected receipt-date extent. Empty input with both bounds yields zero-count buckets; without both bounds it has no inferable interval and returns an empty table. Empty numeric summary values are `NaN`, serialized as JSON `null` by the CLI and intended for `N/A` display.
- The CLI supplies the full source receipt-date extent for omitted calendar bounds, so categorical filters do not shorten the reporting calendar. A one-sided date selection wholly outside that extent produces an empty time table because the other bound cannot be inferred consistently. JSON includes the filter selection, units and SLA definition. Errors produce no partial report.

See [terminal usage](README.md#review-the-analytics-in-terminal) for runnable commands. These functions remain independent of Streamlit; the Milestone 4 dashboard reuses them without changing their metric semantics.

## Interactive dashboard flow

[render_app](merchantops_ai/ui.py) loads configuration and presents source controls before resolving the active dataset. It revalidates that dataset, derives business fields, reads one [FilterSpec](merchantops_ai/filters.py) from the sidebar and calls [apply_filters](merchantops_ai/filters.py) once. Eight KPI cards and all four tabs consume the resulting selection:

- **Overview:** daily/weekly volume, success/failure counts, mean/P95 latency and processing-time SLA charts, plus expandable trend data. Weekly hover details label partial boundary weeks.
- **Comparisons:** country and operation summaries, with a choice of request volume, success rate, P95 latency or SLA compliance.
- **Failure investigation:** the selected failed subset, charts by error code/category/stage and a failure table. Success-only selection produces no failures; the UI never overrides the status filter.
- **Request records:** every selected request, sorted by most recent receipt, including derived fields.

The sidebar's date range covers the active dataset's receipt-date extent. Header-only data uses the configured sample interval for an empty reporting calendar. An incomplete date range prompts for both endpoints and stops before analytics. Clearing any category list deliberately selects nothing. Dataset activation/restoration and the explicit reset button restore default filters.

[Chart builders](merchantops_ai/charts.py) take prepared summaries, not raw records. They only handle presentation: milliseconds become seconds for latency axes and hover text, undefined values remain gaps, and empty comparison/failure inputs have explicit empty-state figures. KPI cards also display latency in seconds. Summary and request tables retain labeled millisecond values; all displayed timestamps are UTC. Empty KPI counts are zero and undefined rates/latencies are `N/A`.

## Upload and error-handling design

The dashboard accepts a candidate through its CSV picker, but only **Use uploaded CSV** activates it. [Upload activation](merchantops_ai/ui.py) validates the entire candidate and derives business fields before replacing session state; it never drops invalid rows or accepts a partial file. A successful activation stores the source basename and bytes in the current Streamlit session and resets shared filters. No upload is written to disk. **Use bundled sample** removes the active-upload selection and restores default filters.

On every rerun, active bytes are revalidated and enriched using the currently loaded configuration. This favors consistent current-policy results over caching at the approved local dataset scale. The uploader uses the configured size cap rounded up to whole MiB for the widget, while ingestion enforces the exact byte and row limits. The backend continues to accept file paths, bytes and binary streams outside the UI.

Implemented validation covers missing/duplicate/unexpected headers, malformed CSV, unsupported encoding, required values, unique request IDs, configured categories, timezone-aware timestamps, time order, status/error consistency and complete SLA coverage. Unexpected columns are rejected with schema guidance. A valid header-only dataset produces an intentional empty state; a zero-byte file produces an error. Binary streams are read until EOF or the aggregate byte limit, not assumed complete after one read.

Errors include at most 20 row/column diagnostics and the total issue count, without echoing raw cell values. Row numbers are logical CSV records (header = 1). A rejected upload leaves the previous active dataset and filters unchanged; the UI reports rejection and explicitly identifies the retained source and record count. If the active dataset itself fails revalidation, no analytics are rendered and the UI offers recovery through a valid upload or the bundled sample. Logs contain event summaries, not raw uploaded records.

## Verification strategy

Use Pytest for meaningful behavior: configuration failures first, then data-contract checks, repeatable generation, filter composition, hand-calculated KPIs, threshold/date boundaries and empty results. Use tiny fixtures with independently known answers rather than asserting implementation details.

The verified Milestone 3 automated baseline is 179 tests; this does not establish that the changed Milestone 4 UI is verified. Dashboard verification is in progress and covers shared filter propagation, empty states, upload activation/rejection/recovery, chart semantics and browser interactions. Record actual commands and outcomes in the development log; do not claim successful verification before running it. Final handoff remains Milestone 5 work and needs separate approval.

## Decisions, trade-offs and extensibility

- **One application:** Streamlit accelerates analytics delivery; transactional workflows may later need a different UI and persistence architecture.
- **CSV and Pandas:** appropriate for this teaching dataset, not a high-volume event platform or durable system of record.
- **Configuration-driven rules:** avoid scattering country lists and thresholds through UI code. New workflows may still need code or schema changes.
- **No premature AI framework:** later LLMs or agents can consume validated records and call tested analytical functions. They must not replace deterministic KPI arithmetic.
- **Independent expansion:** geography and lifecycle operations can evolve separately from prompts, retrieval, tool calling and evaluations.
- **Explicit limitations:** terminal-only data cannot measure backlog; symptoms do not prove root causes; local operation does not provide production access control or an audit trail.

Business expansion, AI integrations, cloud deployment and new direct dependencies require separate discussion and approval. No empty future-component scaffolding is created now.
