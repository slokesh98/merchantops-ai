# Development log

This document records actual work and verification. Planned capabilities are not completed work.

## Milestone 1 — foundation complete (2026-12-19)

### Authorization and scope

The user approved beginning implementation after reviewing the architecture, stack, data sample, deliverables and folder layout. The previously agreed milestone gate remains in force: complete foundation, report results, and wait for approval before generating data or implementing ingestion.

### Implemented

- Initialized a uv project with a flat application package and no build-backend dependency.
- Installed uv 0.14.0 in the user's local bin directory without modifying shell startup files.
- Installed and pinned uv-managed Python 3.14.11; resolved Streamlit 1.68.0, Pandas 3.1.2, Plotly 7.2.0 and development dependency Pytest 9.2.0. Generated the dependency lockfile and project virtual environment.
- Initialized local Git on branch `main`; no remote, commit or push was created.
- Added a minimal Streamlit foundation screen. It shows configured scope and illustrative SLA thresholds, explicitly identifying data generation and analytics as future work.
- Added standard-library TOML configuration loading with immutable typed settings and explicit errors for invalid or missing configuration.
- Added configuration boundary tests and foundation UI/error-path tests.
- Added project instructions, README, architecture documentation and local Streamlit settings. Preserved the existing SVG and Mermaid diagram downloads.
- Added a VS Code background task named `MerchantOps AI: Run app` and launched the local foundation application.

### Decisions and trade-offs

- Keep deterministic configuration handling independent of Streamlit; UI depends on application logic, never the reverse.
- Resolve the default configuration path relative to its module so launching from another working directory does not change which rules load.
- Reject invalid configuration rather than silently substituting thresholds. Reject booleans as numeric settings even though Python treats `bool` as an `int` subclass.
- Keep settings immutable to avoid accidentally changing rules during a Streamlit rerun.
- Do not create empty data, agent or RAG modules. Add them only in the approved milestone where they become useful.
- The foundation screen contains no invented request counts or charts.

### Challenges and resolutions

- Initial restricted checks reported that Apple's Python/Git launchers could not locate developer tools. An approved check outside the sandbox confirmed Git 2.50.1 was already available; no Git installation was needed.
- The first uv installer download failed with an HTTP/2 framing error. Retrying the official installer over HTTP/1.1 succeeded.
- A read-only review identified a duplicate upload-size setting in the Streamlit server configuration. Removed it; upload behavior will be implemented against the business rules in its own milestone.
- First-time dependency downloads were unusually slow: uv reported 19m 13s preparing the runtime packages. Transfers completed without changing package sources or adding unapproved direct dependencies.
- The first test run had 33 passes and one UI startup timeout at 20 seconds. A diagnostic rerun passed both UI tests in 0.49 seconds without an application-code fix; the exact cause of the initial delay was not proven. Increased the smoke-test completion budget to 60 seconds to allow slow initial imports. This is not an application performance target.
- VS Code exposed no registered test controller, so tests were executed through the project's uv/Pytest command instead. The VS Code task-output lookup was unavailable, but browser inspection independently confirmed that the launched app was working.

### Verification

| Check | Actual result |
| --- | --- |
| `uv sync --locked` | Exit 0; resolved 41 packages in 3 ms and checked 38 installed packages in 1 ms |
| Initial `uv run --locked python -m pytest` | 33 passed, 1 failed: 20-second UI startup timeout |
| Focused diagnostic UI rerun | 2 passed in 0.49 seconds |
| Final `uv run --locked python -m pytest` | **34 passed in 0.54 seconds**, exit 0 |
| Editor diagnostics | No errors found |
| Local browser at `http://localhost:8501` | Rendered title, scope, planned dataset settings, four country/operation SLA rows, explicit not-yet-implemented notice and next milestone |
| Git ignore rules | Verified `.venv`, `.env` and `.pytest_cache` are ignored |

The suite comprises 32 configuration cases and 2 foundation UI checks. No analytics, CSV validation or synthetic-generation tests are claimed because those features are not implemented yet. No blocking Milestone 1 application issues remain; review/approval is required before Milestone 2.

### Learning and evidence suggestions

- Capture the architecture approval and the milestone boundary.
- Capture the foundation screen, including its explicit not-yet-implemented status.
- Capture the final **34 passed** test output and locked environment synchronization.
- Discuss configuration versus application code, typed immutable data structures, fail-fast validation and the separation between business logic and presentation.
- Add personal learning observations to the existing Google Doc; these are prompts for reflection, not fabricated learner statements.

### Suggested commit

`chore: initialize MerchantOps AI foundation`

### Next gate

Milestone 2 needs explicit approval: generate exactly 10,000 synthetic records and implement/document CSV ingestion and validation. No Milestone 2 functionality is included here.

## Milestone 2 — data foundation complete (2026-12-19)

### Authorization and scope

The user explicitly approved Milestone 2 after the foundation report. This milestone implements generation, ingestion and validation, not shared filters, KPIs, interactive uploads or charts. Milestone 3 remains gated on approval.

### Implemented

- [Synthetic generator](../merchantops_ai/synthetic.py), with a local seeded random instance, fixed receipt window, deterministic identifiers and serialization, weekday/hourly variations, long-tail latency, conditional failures and two documented incident windows.
- [Bundled CSV](../data/synthetic/merchant_operations.csv): exactly 10,000 records, 10,000 distinct request IDs, 1,095,834 bytes.
- [CSV ingestion](../merchantops_ai/ingestion.py), accepting paths, bytes and binary streams with bounded reads and a metadata-only validation CLI.
- [Record validation](../merchantops_ai/validation.py), enforcing the eleven-column contract, enums, country/region consistency, timestamp format/order, error relationships, unique requests and available SLA coverage. No derived metric columns are added.
- Atomic output publication after the generator validates its own serialized CSV through the common ingestion path. Existing files require explicit `--force` for replacement.
- A data-ready status in the existing [UI](../merchantops_ai/ui.py), based on actually loading the bundled file. Invalid or empty files get explicit states; no dashboard analytics are fabricated.
- [Data dictionary](data_dictionary.md), including exact timestamp rules, synthetic assumptions, incident windows and reproduction instructions. Updated README, architecture and project status instructions.
- Three new test modules for generation, ingestion and validation, shared hand-authored fixtures, and two additional UI-state tests. No new dependencies were installed; Python/dependency pins are unchanged.

### Decisions and learning opportunities

- Separate byte decoding/CSV structure from business validation. Pandas receives validated columns rather than silently renaming duplicate headers or converting `NA` to a missing value.
- Preserve zero-prefixed identifiers, normalize timezone-aware timestamps to UTC, and reject naive timestamps instead of guessing their meaning.
- Use independent tiny fixtures for validation tests, not records generated by the same code being tested.
- Keep the generator and ingestion on the same contract: output is accepted only after the consumer validates it.
- Newly created merchants become eligible for subsequent Modify requests only after successful creation completion. Existing merchant pools allow realistic modifications without requiring a Create inside the sample window.
- Preserve existing CSVs on failed generation/validation/publication and require an explicit overwrite choice. Same-directory publication is atomic and no-clobber by default.
- Bound error output to 20 safe row/column diagnostics plus an accurate issue count. This is a structural validator, not a detector of whether external content is genuinely synthetic.

### Challenge and resolution

Review identified that binary streams can return fewer bytes than requested before reaching EOF. A one-read implementation could accept only a valid prefix and miss a later invalid record or oversized remainder. Ingestion now reads repeatedly until EOF or the aggregate byte limit plus one. A chunked-stream regression test verifies this behavior; read-only follow-up review confirmed the correction.

### Actual verification

| Check | Result |
| --- | --- |
| Baseline foundation suite | 34 passed in 0.54 seconds |
| `uv run --locked python -m merchantops_ai.synthetic` | Exit 0; generated and validated 10,000 records |
| `uv run --locked python -m merchantops_ai.ingestion` | Exit 0; validated all 10,000 records and printed the canonical schema and UTC receipt range |
| `uv run --locked python -m pytest` | **103 passed in 0.73 seconds**, exit 0 |
| Separate default generation into a temporary directory | Byte-for-byte identical to the bundled file; temporary directory cleaned up |
| Dataset coverage | US 7,051; CA 2,949; Create 5,938; Modify 4,062; Success 9,148; Failed 852; all five error codes present |
| Record count | 10,001 physical CSV lines: one header and 10,000 generated records |
| Editor diagnostics | No errors found |
| Live browser reload | Displayed “Bundled CSV validated: 10,000 records.” and actual receipt dates September 1–November 30, 2026 |

The full suite includes 4 UI tests, 32 configuration cases, 12 generation checks, 18 ingestion checks and 37 validation cases. Tests cover byte/row limits, duplicate headers, malformed CSV, encoding, nanosecond precision, naive/invalid timestamps, empty input, schema-only input, whole-dataset rejection, bounded diagnostics, deterministic output, merchant chronology and failed output writes.

The validated receipt timestamp range is `2026-09-01T00:16:25.142000+00:00` through `2026-11-30T23:00:17.934000+00:00`. Reported counts describe the synthetic output, not real-world operational performance. No blocking Milestone 2 issue remains.

### Evidence for the existing Google Doc

- Capture the actual dataset-ready message in the browser.
- Capture the generator and validator command output.
- Capture the CSV header and a few synthetic records with the [data dictionary](data_dictionary.md).
- Capture **103 passed** from the test run.
- Explain the short-read correction, reusable data contract and byte-for-byte repeatability as concrete engineering iterations. Add personal reflections separately.

### Suggested commit and next gate

Suggested message: `feat: add reproducible merchant dataset and CSV validation`

No remote repository was configured and nothing was pushed. Request approval before Milestone 3: shared filtering, derived latency/SLA rules, eight KPIs and grouped analytical summaries.

## Milestone 3 — analytics complete (2026-12-19)

### Scope and delivered files

The user approved analytics. Implemented [rules](../merchantops_ai/rules.py), [shared filters](../merchantops_ai/filters.py), [analytics](../merchantops_ai/analytics.py) and an [analytics CLI](../merchantops_ai/analytics_cli.py), with four corresponding test modules. Updated the readiness message, README, architecture and data dictionary. No dependencies or original diagram files changed.

### Decisions and learning opportunities

- Derive latency and SLA from validated timestamps and configuration. Compare integer nanoseconds against the threshold before rounding; fast failures can comply with the processing-time SLA.
- Apply shared filters once. All metrics and summaries use that selection; error distributions use only its failures.
- Use inclusive UTC receipt dates, Monday-start weeks with partial-week flags, linear P95 and row-level aggregate calculations.
- Empty counts are zero; undefined values are Python `None`, summary-table missing values and JSON `null`, for later display as N/A.
- Keep deterministic calculations independent of Streamlit; the browser remains a readiness screen until Milestone 4.

### Actual verification

| Check | Result |
| --- | --- |
| `uv run --locked python -m pytest` | **179 passed in 1.08 seconds**, exit 0 |
| `uv run --locked python -m merchantops_ai.analytics_cli` | Exit 0; 10,000 total, 9,148 successful, 852 failed; success 91.48%, failure 8.52%, average 10,954.4284 ms, P95 30,958.05 ms, SLA 93.31% |
| Independent standard-library reference over the CSV | All eight KPIs matched, using CSV/datetime, `math.fsum` and inclusive `statistics.quantiles` |
| CLI with CA, MODIFY, FAILED and November 1–30, 2026, plus `--summaries` | 16 records, 30 daily buckets, 6 weekly buckets; every comparison, trend and failure summary reconciled to the same selection |
| Independent read-only code review | No blocking findings |
| Browser inspection | The running browser still showed the earlier readiness screen; no operational dashboard is claimed for this milestone |

Earlier interrupted tool calls did not establish verification results. Checks were resumed; a uv cache-lock permission error required execution outside the filesystem sandbox. No application correctness fix was needed for the successful checks above.

### Run instructions and evidence

Run `uv run --locked python -m merchantops_ai.analytics_cli --summaries` to inspect calculated results, and `uv run --locked python -m pytest` for tests. Suggested screenshots: the eight CLI KPIs, the filtered report and the 179-passing-test output. Discuss why percentages and percentiles must be calculated from original records, and why successful outcomes and time-SLA compliance are distinct.

Suggested commit: `feat: add shared filters and deterministic merchant analytics`.

No commit was made because Git author details are not configured; no remote publishing occurred. Milestone 4 remained gated until the user requested the finished browser experience and replied “Okay please” to the dashboard approval discussion. That approval covers the interactive dashboard, not Milestone 5 verification/handoff.

## Milestone 4 — dashboard implemented; verification pending (2026-12-19)

### Authorization and delivered functionality

The user approved connecting the analytics to the browser after observing that the previous readiness screen was not a finished application. Replaced [ui.py](../merchantops_ai/ui.py) with the dashboard and added [charts.py](../merchantops_ai/charts.py). The thin entry point, configuration, dataset and locked dependencies are unchanged. Updated [UI tests](../tests/test_app.py), added [chart tests](../tests/test_charts.py), and updated README, architecture and data dictionary.

- Eight calculated KPI cards; shared inclusive UTC receipt-date, country, operation and status filters; reset action and explicit active selection.
- Overview with daily/weekly volume, success/failure, mean/P95 latency and time-SLA trends. Monday weeks identify partial periods in hover details.
- Country and operation comparisons, selectable comparison metric, and underlying summary tables.
- Failure investigation by error code, category and stage, with the selected failed records; complete selected request table with sortable columns.
- Explicit CSV activation after whole-file validation and rule derivation. Invalid replacement leaves the previous active dataset and filters intact and displays a persistent rejection notice naming the retained source.
- Header-only data and no-match selections show zero counts and undefined metrics as N/A. Source changes reset filters to prevent stale date/category selections.

### Design and learning

UI orchestration applies shared filters once, then delegates calculations and figures to independent modules. Plotly only formats prepared summary values; it does not filter records or recalculate business metrics. KPI cards/charts display latency in seconds; record and summary tables label milliseconds. Missing-value trends stay gaps. Uploaded bytes remain in session state, not in files or global caches, and are revalidated on each rerun against current rules. This prioritizes transparent, correct behavior over premature caching for the initial 10,000-row sample.

### Actual checks and remaining work

- Live browser reload rendered the new sidebar, upload controls, four tabs, all eight expected bundled-data KPIs and the four Overview plots, with no visible exception.
- Root editor diagnostics: no errors found.
- Read-only review identified a possible frontend/backend reset mismatch when deleting widget keys. Reset now explicitly assigns source-specific defaults before widget construction, so Streamlit sends changed values to browser controls. The reset test also checks the frontend-update signal and a subsequent Weekly interaction. This correction awaits test execution.
- Added 27 chart cases and replaced the four readiness tests with 16 dashboard interaction cases. **These new tests have not run yet.** AppTest upload cases substitute the uploader return value but exercise actual activation, validation and session-state code; they do not claim coverage of the browser file chooser.
- A focused chart test command could not acquire uv's cache lock inside the sandbox. The escalation request was rejected by the user; it was not retried. Permission to run the full suite was subsequently requested in chat and remains pending.
- Latest completed full suite remains the Milestone 3 result: 179 passed. Do not interpret that as verification of the new dashboard changes.

Run the application with `uv run --locked streamlit run app.py` and tests with `uv run --locked python -m pytest`. The existing server has picked up the dashboard; no second instance is needed. Suggested evidence: the populated Overview, the same filters applied to comparisons and failures, an invalid upload retaining its prior source, and the actual test result when execution is permitted.

Suggested commit: `feat: add interactive merchant operations dashboard`.

Milestone 4 is not yet reported as verified. Milestone 5 final verification/handoff is not approved. No new dependency, remote repository, push, deployment or Git commit was introduced.

## GitHub publication — user-authorized public repository (2026-12-19)

The user explicitly requested GitHub publication under `slokesh98`, initially selected private visibility, then requested public visibility and created [slokesh98/merchantops-ai](https://github.com/slokesh98/merchantops-ai). Public visibility was confirmed in GitHub before publication.

Published the initial 38-file project snapshot on `main` through the user's authenticated GitHub browser session, with commit message `feat: publish MerchantOps AI analytics dashboard`. It includes source code, configuration, the 10,000-record synthetic CSV, tests, documentation and original diagrams, `.python-version`, `pyproject.toml` and `uv.lock`. Folder paths and dotfiles were preserved. Virtual environments, caches, credentials, runtime uploads and logs were excluded.

Before committing, the upload manifest matched all 38 intended relative paths. After GitHub processed the commit, its public recursive-tree API listed all 38 files without truncation; every path and byte count matched the local snapshot. The repository page rendered the README and showed Public visibility, the `main` branch and `slokesh98` as the commit author. This publication note is a follow-up documentation update.

GitHub's authenticated web interface supplied the commit identity; no local author identity was invented. GitHub CLI and local Git author settings were not configured. The local folder has not been connected to this remote history; future terminal pushes require normal Git setup and authentication. No application deployment was performed.

Publication does **not** complete Milestone 4 verification or approve Milestone 5. The latest executed automated suite remains the Milestone 3 baseline (179 passed); the changed dashboard's tests are still pending permission to run. The README retains this distinction. No new test-pass claim is made by publishing the repository.
