"""Deterministic summaries of enriched, already-filtered operation records."""

from dataclasses import asdict, dataclass
from datetime import date
import math

import pandas as pd
from pandas.api.types import is_bool_dtype, is_complex_dtype, is_numeric_dtype


class AnalyticsError(ValueError):
    """Input does not meet the analytics boundary contract."""


@dataclass(frozen=True)
class KPIResult:
    total_requests: int
    successful_requests: int
    failed_requests: int
    success_rate_pct: float | None
    failure_rate_pct: float | None
    average_latency_ms: float | None
    p95_latency_ms: float | None
    sla_compliance_rate_pct: float | None


COUNT_COLUMNS = ("total_requests", "successful_requests", "failed_requests")
VALUE_COLUMNS = (
    "success_rate_pct", "failure_rate_pct", "average_latency_ms",
    "p95_latency_ms", "sla_compliance_rate_pct",
)
KPI_COLUMNS = COUNT_COLUMNS + VALUE_COLUMNS


def _check_frame(frame: pd.DataFrame) -> None:
    if not isinstance(frame, pd.DataFrame):
        raise AnalyticsError("Analytics requires an enriched DataFrame.")
    if frame.columns.has_duplicates:
        raise AnalyticsError("Analytics does not accept duplicate columns.")
    required = {"status", "processing_latency_ms", "sla_met"}
    if not required <= set(frame.columns):
        raise AnalyticsError("Analytics requires status, processing_latency_ms and sla_met columns.")
    if not frame["status"].isin(("SUCCESS", "FAILED")).all():
        raise AnalyticsError("Analytics requires terminal SUCCESS or FAILED statuses.")
    latency = frame["processing_latency_ms"]
    if (not is_numeric_dtype(latency.dtype) or is_bool_dtype(latency.dtype)
            or is_complex_dtype(latency.dtype)):
        raise AnalyticsError("Processing latency must be numeric, finite and nonnegative.")
    if latency.isna().any() or any(not math.isfinite(float(value)) or value < 0 for value in latency):
        raise AnalyticsError("Processing latency must be numeric, finite and nonnegative.")
    if not is_bool_dtype(frame["sla_met"].dtype) or frame["sla_met"].isna().any():
        raise AnalyticsError("SLA results must be nonmissing booleans derived by the business rules.")


def _calculate(frame: pd.DataFrame) -> KPIResult:
    """Calculate from rows already checked by the public entry point."""
    total = len(frame)
    if total == 0:
        return KPIResult(0, 0, 0, None, None, None, None, None)
    successful = int(frame["status"].eq("SUCCESS").sum())
    failed = total - successful
    return KPIResult(
        total_requests=total,
        successful_requests=successful,
        failed_requests=failed,
        success_rate_pct=successful / total * 100,
        failure_rate_pct=failed / total * 100,
        average_latency_ms=float(frame["processing_latency_ms"].mean()),
        p95_latency_ms=float(frame["processing_latency_ms"].quantile(0.95, interpolation="linear")),
        sla_compliance_rate_pct=int(frame["sla_met"].sum()) / total * 100,
    )


def calculate_kpis(frame: pd.DataFrame) -> KPIResult:
    """Calculate eight KPIs without changing the shared selection or rounding.

    Every selected terminal request contributes to the mean, percentile and
    denominators, including failures. SLA flags come from the rules layer;
    this function never substitutes a success requirement or recalculates them
    from rounded latency. Empty counts are zero; other empty values are None.
    """
    _check_frame(frame)
    return _calculate(frame)


def _summary_frame(rows: list[dict], leading: dict[str, str]) -> pd.DataFrame:
    types = {**leading, **dict.fromkeys(COUNT_COLUMNS, "int64"), **dict.fromkeys(VALUE_COLUMNS, "float64")}
    result = pd.DataFrame(rows, columns=list(types))
    for column, dtype in types.items():
        result[column] = result[column].astype(dtype)
    return result


def _check_dimension(frame: pd.DataFrame, dimension: str) -> None:
    if dimension not in frame.columns:
        raise AnalyticsError(f"The {dimension} column is required for this summary.")
    if any(not isinstance(value, str) or not value for value in frame[dimension]):
        raise AnalyticsError(f"The {dimension} column must contain nonempty strings.")


def summarize_by(frame: pd.DataFrame, dimension: str) -> pd.DataFrame:
    """Compare countries or operation types using each group's original rows."""
    if dimension not in ("country", "operation_type"):
        raise AnalyticsError("Comparison dimension must be country or operation_type.")
    _check_frame(frame)
    _check_dimension(frame, dimension)
    rows = [
        {dimension: value, **asdict(_calculate(group))}
        for value, group in frame.groupby(dimension, sort=True, observed=True)
    ]
    return _summary_frame(rows, {dimension: "string"})


def error_distribution(frame: pd.DataFrame, dimension: str = "error_code") -> pd.DataFrame:
    """Count failures within the shared selection; percentages use failed rows.

    A success-only or empty selection returns a typed empty table. Successes
    are never brought back into a failure view to alter its denominator.
    """
    if dimension not in ("error_code", "error_category", "failure_stage"):
        raise AnalyticsError("Failure dimension must be error_code, error_category or failure_stage.")
    _check_frame(frame)
    if dimension not in frame.columns:
        raise AnalyticsError(f"The {dimension} column is required for this summary.")
    failed = frame.loc[frame["status"].eq("FAILED")]
    _check_dimension(failed, dimension)
    rows = [
        {dimension: value, "failed_requests": int(count), "share_of_failures_pct": int(count) / len(failed) * 100}
        for value, count in failed.groupby(dimension, sort=True, observed=True).size().items()
    ]
    result = pd.DataFrame(rows, columns=[dimension, "failed_requests", "share_of_failures_pct"])
    result = result.astype({dimension: "string", "failed_requests": "int64", "share_of_failures_pct": "float64"})
    return result.sort_values(["failed_requests", dimension], ascending=[False, True]).reset_index(drop=True)


def _check_bound(value: date | None, name: str) -> None:
    # datetime is a date subclass but is not a whole-day filter boundary.
    if value is not None and type(value) is not date:
        raise AnalyticsError(f"{name} must be a calendar date, not a timestamp or string.")


def time_summary(
    frame: pd.DataFrame,
    frequency: str = "daily",
    start_date: date | None = None,
    end_date: date | None = None,
) -> pd.DataFrame:
    """Summarize receipt-date cohorts with explicitly empty calendar buckets.

    Input must already reflect all shared filters. Bounds define the selected
    calendar interval; rows outside them raise an error rather than being
    silently filtered again. Omitted bounds use the selected receipt min/max.
    An empty input without both bounds has no inferable interval and returns
    an empty table. With both bounds it returns zero-count/undefined-value
    buckets. Weekly labels are Monday through Sunday, with boundary weeks
    marked partial whenever the selected interval does not cover the week.
    """
    if frequency not in ("daily", "weekly"):
        raise AnalyticsError("Frequency must be daily or weekly.")
    _check_bound(start_date, "start_date")
    _check_bound(end_date, "end_date")
    if start_date is not None and end_date is not None and start_date > end_date:
        raise AnalyticsError("start_date cannot be after end_date.")
    _check_frame(frame)
    if "received_at" not in frame.columns:
        raise AnalyticsError("Receipt timestamps are required for time summaries.")
    dtype = frame["received_at"].dtype
    if not isinstance(dtype, pd.DatetimeTZDtype) or str(dtype.tz) != "UTC" or frame["received_at"].isna().any():
        raise AnalyticsError("Receipt timestamps must be nonmissing UTC-aware datetimes.")

    leading = {"period_start": "object", "period_end": "object", "is_partial_period": "bool"}
    receipt_dates = frame["received_at"].dt.date
    if not frame.empty:
        actual_start, actual_end = receipt_dates.min(), receipt_dates.max()
        if (start_date is not None and actual_start < start_date
                or end_date is not None and actual_end > end_date):
            raise AnalyticsError("Time bounds exclude selected records; apply shared filters before summarizing.")
        start_date = actual_start if start_date is None else start_date
        end_date = actual_end if end_date is None else end_date
    elif start_date is None or end_date is None:
        return _summary_frame([], leading)

    assert start_date is not None and end_date is not None
    first = start_date.toordinal()
    last = end_date.toordinal()
    step = 1 if frequency == "daily" else 7
    if frequency == "weekly":
        first -= start_date.weekday()
        bucket_keys = receipt_dates.map(lambda value: date.fromordinal(value.toordinal() - value.weekday()))
    else:
        bucket_keys = receipt_dates
    groups = dict(tuple(frame.groupby(bucket_keys, sort=True, observed=True)))
    empty = frame.iloc[:0]
    rows = []
    for ordinal in range(first, last + 1, step):
        period_start = date.fromordinal(ordinal)
        # Avoid date overflow for the last possible calendar week.
        period_end = date.fromordinal(min(ordinal + step - 1, date.max.toordinal()))
        partial = frequency == "weekly" and (
            period_start < start_date or period_end > end_date or period_end.toordinal() - ordinal < 6
        )
        rows.append({
            "period_start": period_start,
            "period_end": period_end,
            "is_partial_period": partial,
            **asdict(_calculate(groups.get(period_start, empty))),
        })
    return _summary_frame(rows, leading)
