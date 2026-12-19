# MerchantOps AI

**Merchant Operations Intelligence Platform** — an incremental Gen AI Academy project for analyzing merchant operation requests.

GitHub repository: [slokesh98/merchantops-ai](https://github.com/slokesh98/merchantops-ai) (public).

## Current status

**Milestone 4: interactive dashboard implemented; verification in progress.** Following explicit approval, the browser application now connects shared filters, eight KPI cards, daily/weekly charts, country/operation comparisons, failure investigation, request tables and synthetic CSV uploads to the existing analytics engine. Milestones 1–3 are complete. Milestone 5 (final verification and handoff) still requires explicit approval.

Phase 1 analyzes **Merchant Create and Merchant Modify requests** in the United States and Canada. It is not a transactional application for registering merchants or editing their profiles. A reproducible [10,000-record synthetic CSV](data/synthetic/merchant_operations.csv) is included and loads as the default dashboard dataset.

Latest verified automated baseline (Milestone 3, December 19, 2026): **179 tests passed in 1.08 seconds**. This is not yet a claim that the changed Milestone 4 UI passed its automated checks. The live browser has displayed all eight KPI cards, sidebar filters, four tabs and overview charts; further dashboard verification is in progress. See the [development log](docs/development_log.md) for actual results and prior setup history.

Repository publication is separately authorized and does not complete the pending Milestone 4 verification or approve Milestone 5.

## Technology

| Technology | Purpose |
| --- | --- |
| Python 3.14.11 | Application language; recorded in [.python-version](.python-version) |
| uv 0.14.0 | Python environment, dependency locking and command execution |
| Streamlit 1.68.0 | Local application interface |
| Pandas 3.1.2 | Typed CSV data handling, shared filtering and deterministic analytics |
| Plotly 7.2.0 | Interactive dashboard charts built from analytical summaries |
| Pytest 9.2.0 | Automated checks; development dependency |
| Python standard library + TOML | Configuration, logging, strict CSV parsing and seeded data generation |
| Git | Local version control; remote publishing requires separate approval |

This is a flat Python application package, not a distributable library. It requires no separate build backend, API service or frontend project.

## Setup and run

Run the following commands from this project folder. Setup has been completed on the current Mac; synchronization also prepares a fresh checkout on another machine with uv installed.

### Prerequisites

- Install [uv using its official installation instructions](https://docs.astral.sh/uv/getting-started/installation/) if the `uv` command is unavailable. uv manages the project's Python environment; manual virtual-environment activation is unnecessary.
- A working Git installation is needed for local version control. On macOS, `/usr/bin/git` can be an Apple launcher that requires Command Line Tools. If it reports missing developer tools, that prerequisite must be installed before Git initialization can succeed. uv does not install Git.
- The initial environment synchronization requires access to the approved dependency sources.

On the current Mac, uv was installed in `~/.local/bin` without changing shell startup files. If a new terminal cannot find `uv`, run this once in that terminal:

```bash
export PATH="$HOME/.local/bin:$PATH"
uv --version
```

The selected interpreter is Python **3.14.11**, managed by uv rather than the Apple system Python launcher.

### Synchronize the environment

```bash
uv sync --locked
```

This uses the [dependency declarations](pyproject.toml) and [lockfile](uv.lock), both intended for version control. Do not manually edit the lockfile.

### Launch the application

```bash
uv run --locked streamlit run app.py
```

Open the local URL printed in the terminal, normally <http://localhost:8501>. Keep that terminal running. Press **Control+C** to stop the application.

The dashboard opens with the bundled 10,000-request sample, eight KPI cards, shared sidebar filters and four analysis tabs. Missing or invalid active data produces an explicit error without analytics; a valid header-only CSV produces an intentional empty state. If an older running server still shows the previous data-readiness page, stop that server with **Control+C**, launch the command again from this project folder and refresh the browser.

Alternatively, in VS Code choose **Terminal → Run Task → MerchantOps AI: Run app**. The [task configuration](.vscode/tasks.json) uses the user-local uv installation directly. If uv is installed elsewhere on another computer, update that task command or use the terminal command above. Do not launch a second instance while the task is already running; terminate the existing task before restarting it.

### Run tests

```bash
uv run --locked python -m pytest
```

Read the command's actual output for pass/fail results. The verified Milestone 3 baseline covers configuration, generation, parsing, record validation, the earlier data-readiness UI, exact SLA boundaries, shared filter composition, hand-calculated KPIs, time/group/error summaries and command-line reporting. Verification of the new dashboard and chart behavior is in progress; consult the development log for completed checks.

### Use the dashboard

1. Confirm **Active dataset** shows the expected source name and validated row count.
2. Use **Shared filters** to select the inclusive UTC receipt-date range, countries, operations and request statuses. Both date endpoints are required. Every metric, chart and table uses this selection. Clearing any categorical list intentionally selects no records; **Reset filters** restores the full active dataset.
3. Explore the four tabs:

   | Tab | Contents |
   | --- | --- |
   | Overview | Daily/weekly volume, success/failure counts, mean/P95 latency and SLA trends; expandable trend data |
   | Comparisons | Country and operation charts/tables for request volume, success rate, P95 latency or SLA compliance |
   | Failure investigation | Selected failures by code, category and stage, plus failure records; status filters remain respected |
   | Request records | All selected requests, newest receipt first, with derived latency, error category and SLA fields |

4. To analyze another synthetic file, choose it under **Data source**, then click **Use uploaded CSV**. Choosing a file alone does not activate it. Limits are initially 10 MiB and 100,000 records; the entire candidate must pass validation. A rejected replacement leaves the active dataset unchanged and identifies the retained source explicitly.
5. Click **Use bundled sample** to return to the supplied dataset. Activating a valid upload or restoring the sample resets the shared filters for the new data.

Uploads are held in the current Streamlit session, not saved to disk. Active bytes are revalidated and business fields rederived on each rerun against the current rules. KPI cards and charts display latency in **seconds**; analytical tables, request tables and CLI reports retain **milliseconds**. Empty counts display zero; undefined KPI rates/latencies display **N/A**, and missing time-series values remain gaps rather than fabricated zeros. Weekly hover details identify partial boundary weeks. The sidebar also exposes the configured illustrative processing-time SLA thresholds.

### Review the analytics in Terminal

Run these in a separate terminal while Streamlit is running, or after stopping it. They work in macOS Terminal and VS Code's **Terminal → New Terminal**. Start in the project folder and ensure uv is on your PATH as described above.

```bash
uv run --locked python -m merchantops_ai.analytics_cli
```

The JSON report contains the active selection and all eight KPIs. To select failed Canada Modify requests received in November:

```bash
uv run --locked python -m merchantops_ai.analytics_cli --country CA --operation MODIFY --status FAILED --start-date 2026-11-01 --end-date 2026-11-30
```

Add `--summaries` to either command to include daily and Monday-start weekly results, country/operation comparisons, and failures by code, category and stage. A CSV path is an optional positional argument; `--config PATH` selects another validated business configuration. Repeat `--country`, `--operation` or `--status` to select multiple values; omit a flag to leave that dimension unrestricted.

All outputs use the same filtered selection. Dates are inclusive UTC receipt dates; percentages use a 0–100 scale and latency uses milliseconds. A nonempty failure-only selection has a 100% failure rate. Empty counts are zero; undefined rates and latency are JSON `null` (displayed as `N/A` in dashboard KPI cards). Calculation precedes display rounding; the JSON can show ordinary floating-point decimal tails. Invalid input returns a nonzero exit code with no partial JSON report.

The full bundled dataset reports 10,000 requests, 9,148 successes, 852 failures, 91.48% success, 8.52% failure, 10,954.4284 ms average latency, 30,958.05 ms P95 latency and 93.31% processing-time SLA compliance. These are synthetic teaching results, not measured merchant-system performance.

### Validate the bundled dataset

```bash
uv run --locked python -m merchantops_ai.ingestion
```

The command reports the validated count, schema and UTC receipt range without logging merchant records. A custom path can be supplied as a positional argument. Invalid inputs return a nonzero exit code and bounded diagnostics.

### Reproduce the synthetic dataset

The validated default CSV is already supplied. To intentionally regenerate and replace it:

```bash
uv run --locked python -m merchantops_ai.synthetic --force
```

To create a separate copy, use `--output /tmp/merchantops-copy.csv`. Existing outputs are protected unless `--force` is explicit. Both commands accept `--config PATH` for a different validated business configuration.

See the [data dictionary](docs/data_dictionary.md) for the schema, timestamp rules, generation model, incident windows, reproducibility contract and observed sample counts.

## Project organization

| Location | Responsibility |
| --- | --- |
| [app.py](app.py) | Thin Streamlit entry point |
| [merchantops_ai/](merchantops_ai/) | Application modules; responsibilities remain separate |
| [config/business_rules.toml](config/business_rules.toml) | Executable source of truth for supported values, SLA thresholds and limits |
| [data/synthetic/merchant_operations.csv](data/synthetic/merchant_operations.csv) | Validated, reproducible 10,000-request sample |
| [docs/data_dictionary.md](docs/data_dictionary.md) | CSV contract and generation assumptions |
| [tests/](tests/) | Tests of implemented behavior |
| [docs/](docs/) | Architecture diagrams, real development evidence and later submission guidance |
| [AGENTS.md](AGENTS.md) | Project-specific instructions and milestone approval gates |

Modules and data folders are added when implemented; the project does not create empty future AI or RAG scaffolding.

## Architecture and business rules

Read [ARCHITECTURE.md](ARCHITECTURE.md) for the data contract, processing flow, metric definitions and trade-offs.

- [Architecture diagram (SVG)](docs/diagrams/merchantops-ai-architecture.svg)
- [Editable diagram (Mermaid)](docs/diagrams/merchantops-ai-architecture.mmd)

The agreed SLA is **processing-time compliance**, independent of request success. Initial illustrative thresholds are **30 seconds for Create** and **15 seconds for Modify**. A fast failure may satisfy the time threshold while still counting as a failure. These are teaching parameters, not contractual commitments.

## Incremental delivery

1. **Foundation — complete:** environment, configuration, minimal app and core documentation.
2. **Data — complete:** deterministic generator, 10,000 records, ingestion and validation.
3. **Analytics — implemented and tested:** shared filters, business rules, KPIs and summaries.
4. **Dashboard — implemented, verification in progress:** interactive filters, KPI cards, charts, uploads and investigation views.
5. **Verification and handoff — not yet approved:** final end-to-end verification, final instructions and demonstration guidance.

Each milestone ends with a review and requires explicit approval before the next begins. Nothing is pushed to GitHub or deployed without approval.

## Data and future scope

Only synthetic merchant-operation data is permitted. Uploaded data remains session-local. Do not add real merchant information or credentials to this repository.

Databases, transactional onboarding, live integrations, LLMs, RAG, agents and cloud deployment are outside Phase 1. Later AI capabilities can reuse tested analytics; they will not replace deterministic KPI arithmetic.
