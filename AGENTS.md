# MerchantOps AI — project instructions

## Scope and approval
- Build a local, modular Python analytics application for synthetic Merchant Create and Merchant Modify request records in the US and Canada.
- Milestones 1–3 (foundation, synthetic dataset and ingestion/validation, analytics) are complete. The user approved Milestone 4 (interactive dashboard). Complete and report one milestone at a time; wait for explicit approval before the next milestone.
- Milestones: 1 foundation; 2 synthetic dataset and ingestion/validation; 3 analytics; 4 interactive dashboard; 5 verification and handoff.
- Do not introduce extra features, direct dependencies, frameworks or significant architectural changes without approval.
- Do not push, publish, deploy or create remote repositories without explicit approval. Recommend milestone commit messages; do not invent author identity.

## Approved technology
- Python 3.14, uv, Streamlit, Pandas, Plotly and Pytest. Pin the actual Python patch version and commit uv.lock.
- Use the standard library for TOML, logging, date handling, CLI arguments and seeded random generation.
- Keep a flat merchantops_ai package; avoid a build backend unless packaging becomes necessary and is approved.
- No database, backend API, transactional onboarding, live integrations, LLMs, RAG, agents or cloud infrastructure in Phase 1.

## Design
- Keep app.py thin and UI concerns in merchantops_ai/ui.py.
- Keep ingestion, validation, business rules, filters, analytics and chart construction separate. Add modules when the relevant milestone is implemented, not as empty placeholders.
- Configuration in config/business_rules.toml is the executable source of truth for geography, supported operations, SLA thresholds, error catalog and upload limits.
- Business logic must be deterministic and testable without Streamlit. Use explicit inputs and meaningful validation errors; do not silently fall back after invalid configuration.
- Never log raw uploaded records, credentials or other sensitive information.

## Approved baseline data and metric semantics
- Synthetic data only. One row is one unique terminal request; SUCCESS and FAILED are the only statuses. Merchant IDs may repeat.
- Region NA maps to US and CA. Preserve literal NA and identifier strings during CSV loading.
- Initial operations CREATE and MODIFY; channels API, PORTAL and BATCH.
- Receipt and completion timestamps are timezone-aware, normalized to UTC; completion cannot precede receipt.
- Derive latency, error category, SLA threshold and compliance rather than accepting contradictory CSV fields.
- Processing-time SLA is status-independent: latency <= configured threshold. A fast failure may comply with the time SLA and still count as failed.
- Initial thresholds: CREATE 30,000 ms, MODIFY 15,000 ms for US and CA. These are illustrative, not contractual.
- Apply shared filters once. Every metric, chart and table uses that selection; failure views use its failed subset.
- Use receipt-time cohorts, inclusive UTC calendar dates, Monday-start weeks and linear-interpolation P95.
- Include both successes and failures in latency statistics. Compute aggregate rates and percentiles from underlying records, not daily averages.
- Empty selection: zero counts, undefined rates/latency displayed as N/A.
- Default generated sample: exactly 10,000 records, seed 42, fixed receipt-date interval 2026-09-01 through 2026-11-30.
- Reject invalid uploads atomically. Make any retained active dataset explicit. Uploads stay in the session; initial limits are 10 MiB and 100,000 rows.

## Verification and milestone reporting
- Use uv for environment management, application execution and Pytest execution.
- Test meaningful behavior and boundary conditions; do not invent successful checks or write assertions that merely mirror implementation.
- Report actual commands, results, blockers and remaining work. Keep README.md, ARCHITECTURE.md and docs/development_log.md accurate.
- Each milestone report includes files changed, decisions/trade-offs, run/test instructions, actual results, learning opportunities, suggested screenshots and a suggested Git commit message.
- Stop after each milestone and request approval for the next.

## Documentation
- README.md: setup, operation and status. ARCHITECTURE.md: design, diagrams and metric definitions.
- Preserve the existing diagram files. Keep the original attached master prompt untouched.
- Custom reusable skills are optional future work, not part of Milestone 1.
