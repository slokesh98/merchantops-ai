"""Review deterministic analytics before building the interactive dashboard."""

import argparse
from dataclasses import asdict
from datetime import date
import json
from pathlib import Path
from typing import Sequence
import sys

import pandas as pd

from merchantops_ai.analytics import (
    AnalyticsError,
    calculate_kpis,
    error_distribution,
    summarize_by,
    time_summary,
)
from merchantops_ai.config import ConfigurationError, load_config
from merchantops_ai.filters import FilterError, FilterSpec, apply_filters
from merchantops_ai.ingestion import DEFAULT_DATA_PATH, load_csv
from merchantops_ai.rules import RuleError, enrich_records
from merchantops_ai.validation import DatasetValidationError


def _date(value: str) -> date:
    try:
        parsed = date.fromisoformat(value)
        if parsed.isoformat() != value:
            raise ValueError
        return parsed
    except ValueError as exc:
        raise argparse.ArgumentTypeError("Use a valid calendar date in YYYY-MM-DD format.") from exc


def _records(table: pd.DataFrame) -> list[dict]:
    # Pandas serializes undefined numeric cells as JSON null, never NaN.
    return json.loads(table.to_json(orient="records", date_format="iso", double_precision=15))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Calculate merchant-operation KPIs from a validated CSV.")
    parser.add_argument("path", nargs="?", type=Path, default=DEFAULT_DATA_PATH)
    parser.add_argument("--config", type=Path, help="Optional business-rules TOML path")
    parser.add_argument("--start-date", type=_date, help="First included UTC receipt date")
    parser.add_argument("--end-date", type=_date, help="Last included UTC receipt date")
    parser.add_argument("--country", action="append", help="Country code; repeat to select several")
    parser.add_argument("--operation", action="append", help="Operation; repeat to select several")
    parser.add_argument("--status", action="append", help="Request status; repeat to select several")
    parser.add_argument("--summaries", action="store_true", help="Include daily/weekly, comparison and error summaries")
    args = parser.parse_args(argv)

    try:
        config = load_config(args.config)
        spec = FilterSpec(
            start_date=args.start_date,
            end_date=args.end_date,
            countries=None if args.country is None else tuple(args.country),
            operations=None if args.operation is None else tuple(args.operation),
            statuses=None if args.status is None else tuple(args.status),
        )
        validated = load_csv(args.path, config)
        enriched = enrich_records(validated, config)
        selected = apply_filters(enriched, spec, config)
        report = {
            "reporting_timezone": "UTC",
            "latency_unit": "milliseconds",
            "sla_definition": "processing time at or below threshold, independent of status",
            "selection": {
                **asdict(spec),
                "start_date": spec.start_date.isoformat() if spec.start_date else None,
                "end_date": spec.end_date.isoformat() if spec.end_date else None,
            },
            "kpis": asdict(calculate_kpis(selected)),
        }
        if args.summaries:
            # Category selections must not silently shorten the reporting calendar.
            start = spec.start_date
            end = spec.end_date
            if not validated.empty:
                start = start or validated["received_at"].min().date()
                end = end or validated["received_at"].max().date()
            if start is not None and end is not None and start > end:
                # An open-ended selection wholly outside the source has no
                # inferable opposite bound, rather than an invalid requested range.
                start, end = spec.start_date, spec.end_date
            report["summaries"] = {
                "daily": _records(time_summary(selected, "daily", start, end)),
                "weekly": _records(time_summary(selected, "weekly", start, end)),
                "by_country": _records(summarize_by(selected, "country")),
                "by_operation": _records(summarize_by(selected, "operation_type")),
                "errors_by_code": _records(error_distribution(selected, "error_code")),
                "errors_by_category": _records(error_distribution(selected, "error_category")),
                "errors_by_stage": _records(error_distribution(selected, "failure_stage")),
            }
        serialized = json.dumps(report, indent=2, allow_nan=False)
    except (ConfigurationError, DatasetValidationError, RuleError, FilterError, AnalyticsError) as exc:
        print(f"Analytics failed: {exc}", file=sys.stderr)
        return 1

    # Print only a completed report: no partial results after a summary error.
    print(serialized)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
