"""Hand-calculated analytics examples, independent of the synthetic generator."""

from dataclasses import asdict, FrozenInstanceError
from datetime import date, datetime

import pandas as pd
import pytest

from merchantops_ai.analytics import (
    AnalyticsError, KPI_COLUMNS, calculate_kpis, error_distribution, summarize_by, time_summary,
)


@pytest.fixture
def enriched():
    return pd.DataFrame({
        "request_id": ["a", "b", "c", "d"],
        "received_at": pd.to_datetime([
            "2026-09-06T23:59:59Z", "2026-09-07T00:00:00Z",
            "2026-09-07T10:00:00Z", "2026-09-09T11:00:00Z",
        ], utc=True),
        "completed_at": pd.to_datetime([
            "2026-09-07T00:00:00Z", "2026-09-07T00:00:02Z",
            "2026-09-07T10:00:03Z", "2026-09-09T11:00:06Z",
        ], utc=True),
        "country": ["US", "CA", "CA", "CA"],
        "operation_type": ["CREATE", "MODIFY", "MODIFY", "CREATE"],
        "status": ["SUCCESS", "SUCCESS", "FAILED", "SUCCESS"],
        "processing_latency_ms": [1000.0, 2000.0, 3000.0, 6000.0],
        "sla_met": [True, True, True, False],
        "error_code": ["", "", "VALIDATION_ERROR", ""],
        "error_category": ["", "", "VALIDATION", ""],
        "failure_stage": ["", "", "VALIDATION", ""],
    })


def test_four_rows_match_hand_calculated_kpis_and_do_not_mutate(enriched):
    original = enriched.copy(deep=True)
    result = calculate_kpis(enriched)
    assert asdict(result) == {
        "total_requests": 4, "successful_requests": 3, "failed_requests": 1,
        "success_rate_pct": 75.0, "failure_rate_pct": 25.0,
        "average_latency_ms": 3000.0, "p95_latency_ms": pytest.approx(5550.0),
        "sla_compliance_rate_pct": 75.0,
    }
    pd.testing.assert_frame_equal(enriched, original)
    with pytest.raises(FrozenInstanceError):
        result.total_requests = 5


def test_failed_only_selection_keeps_its_own_denominator_and_fast_sla(enriched):
    result = calculate_kpis(enriched.loc[enriched.status.eq("FAILED")])
    assert result.total_requests == result.failed_requests == 1
    assert result.failure_rate_pct == 100
    assert result.success_rate_pct == 0
    assert result.average_latency_ms == result.p95_latency_ms == 3000
    assert result.sla_compliance_rate_pct == 100


def test_success_only_selection_is_one_hundred_percent_success(enriched):
    result = calculate_kpis(enriched.loc[enriched.status.eq("SUCCESS")])
    assert result.total_requests == 3
    assert result.success_rate_pct == 100
    assert result.failure_rate_pct == 0
    assert result.sla_compliance_rate_pct == pytest.approx(200 / 3)


def test_empty_kpis_distinguish_counts_from_undefined_values(enriched):
    result = calculate_kpis(enriched.iloc[:0])
    assert result.total_requests == result.successful_requests == result.failed_requests == 0
    assert all(value is None for name, value in asdict(result).items() if not name.endswith("requests"))


def test_country_groups_recompute_rates_and_percentiles_from_rows(enriched):
    summary = summarize_by(enriched, "country").set_index("country")
    assert summary.loc["US", "total_requests"] == 1
    assert summary.loc["CA", "total_requests"] == 3
    assert summary.loc["CA", "success_rate_pct"] == pytest.approx(200 / 3)
    assert summary.loc["CA", "average_latency_ms"] == pytest.approx(11000 / 3)
    assert summary.loc["CA", "p95_latency_ms"] == pytest.approx(5700)
    # Overall success rate is 75%, not the mean of 100% and 66.67%.
    assert calculate_kpis(enriched).success_rate_pct != pytest.approx(summary.success_rate_pct.mean())


def test_operation_comparison_and_typed_empty(enriched):
    summary = summarize_by(enriched, "operation_type").set_index("operation_type")
    assert summary.loc["CREATE", "average_latency_ms"] == 3500
    assert summary.loc["MODIFY", "failure_rate_pct"] == 50
    empty = summarize_by(enriched.iloc[:0], "country")
    assert tuple(empty.columns) == ("country", *KPI_COLUMNS)
    assert empty.empty
    assert str(empty.total_requests.dtype) == "int64"
    assert str(empty.p95_latency_ms.dtype) == "float64"


@pytest.mark.parametrize("dimension", ["error_code", "error_category", "failure_stage"])
def test_error_denominator_is_selected_failures_not_total_requests(enriched, dimension):
    summary = error_distribution(enriched, dimension)
    assert len(summary) == 1
    assert summary.loc[0, "failed_requests"] == 1
    assert summary.loc[0, "share_of_failures_pct"] == 100
    assert error_distribution(enriched.loc[enriched.status.eq("SUCCESS")], dimension).empty


def test_failure_sort_is_deterministic_for_count_ties(enriched):
    rows = pd.concat([enriched.iloc[[2]]] * 4, ignore_index=True)
    rows["error_code"] = ["B", "A", "C", "C"]
    summary = error_distribution(rows)
    assert summary.error_code.tolist() == ["C", "A", "B"]
    assert summary.failed_requests.tolist() == [2, 1, 1]
    assert summary.share_of_failures_pct.tolist() == [50, 25, 25]


def test_daily_summary_uses_receipt_cohort_and_zero_fills_gap(enriched):
    summary = time_summary(enriched).set_index("period_start")
    # First request completes Monday but belongs to Sunday's receipt cohort.
    assert summary.loc[date(2026, 9, 6), "total_requests"] == 1
    assert summary.loc[date(2026, 9, 7), "total_requests"] == 2
    gap = summary.loc[date(2026, 9, 8)]
    assert gap.total_requests == gap.successful_requests == gap.failed_requests == 0
    assert pd.isna(gap.average_latency_ms)
    assert pd.isna(gap.sla_compliance_rate_pct)
    assert not summary.is_partial_period.any()


def test_week_starts_monday_and_partial_edges_are_labeled(enriched):
    weekly = time_summary(enriched, "weekly")
    assert weekly.period_start.tolist() == [date(2026, 8, 31), date(2026, 9, 7)]
    assert weekly.period_end.tolist() == [date(2026, 9, 6), date(2026, 9, 13)]
    assert weekly.is_partial_period.tolist() == [True, True]
    assert weekly.total_requests.tolist() == [1, 3]
    assert weekly.loc[1, "p95_latency_ms"] == pytest.approx(5700)
    complete = time_summary(enriched, "weekly", date(2026, 8, 31), date(2026, 9, 13))
    assert not complete.is_partial_period.any()


def test_explicit_empty_interval_has_zero_counts_and_undefined_values(enriched):
    summary = time_summary(enriched.iloc[:0], start_date=date(2026, 9, 1), end_date=date(2026, 9, 3))
    assert len(summary) == 3
    assert summary.total_requests.eq(0).all()
    assert summary.success_rate_pct.isna().all()
    assert summary.p95_latency_ms.isna().all()
    assert time_summary(enriched.iloc[:0]).empty
    assert time_summary(enriched.iloc[:0], start_date=date(2026, 9, 1)).empty


def test_time_bounds_never_silently_refilter_existing_selection(enriched):
    with pytest.raises(AnalyticsError, match="exclude selected records"):
        time_summary(enriched, start_date=date(2026, 9, 7))
    with pytest.raises(AnalyticsError, match="exclude selected records"):
        time_summary(enriched, end_date=date(2026, 9, 8))


@pytest.mark.parametrize("kwargs", [
    {"frequency": "monthly"},
    {"start_date": "2026-09-01"},
    {"end_date": datetime(2026, 9, 30)},
    {"start_date": date(2026, 9, 30), "end_date": date(2026, 9, 1)},
])
def test_invalid_time_summary_arguments_are_clear_errors(enriched, kwargs):
    with pytest.raises(AnalyticsError):
        time_summary(enriched, **kwargs)


def test_calendar_extreme_does_not_overflow_on_final_day(enriched):
    result = time_summary(enriched.iloc[:0], "daily", date.max, date.max)
    assert result.period_start.tolist() == [date.max]
    weekly = time_summary(enriched.iloc[:0], "weekly", date.max, date.max)
    assert weekly.period_end.tolist() == [date.max]
    assert weekly.is_partial_period.tolist() == [True]


@pytest.mark.parametrize(("column", "values"), [
    ("status", ["SUCCESS", "PENDING", "FAILED", "SUCCESS"]),
    ("processing_latency_ms", [1.0, float("nan"), 3.0, 6.0]),
    ("processing_latency_ms", [1.0, float("inf"), 3.0, 6.0]),
    ("processing_latency_ms", [1.0, -2.0, 3.0, 6.0]),
    ("processing_latency_ms", ["1", "2", "3", "6"]),
    ("sla_met", [1, 1, 1, 0]),
    ("sla_met", [True, True, None, False]),
])
def test_invalid_enriched_values_do_not_get_silently_skipped(enriched, column, values):
    enriched[column] = values
    with pytest.raises(AnalyticsError):
        calculate_kpis(enriched)


def test_required_derived_fields_and_duplicate_columns_are_rejected(enriched):
    with pytest.raises(AnalyticsError, match="requires status"):
        calculate_kpis(enriched.drop(columns="sla_met"))
    duplicate = pd.concat([enriched, enriched[["status"]]], axis=1)
    with pytest.raises(AnalyticsError, match="duplicate columns"):
        calculate_kpis(duplicate)


def test_group_dimensions_cannot_silently_drop_rows(enriched):
    enriched.loc[0, "country"] = None
    with pytest.raises(AnalyticsError, match="nonempty strings"):
        summarize_by(enriched, "country")
    with pytest.raises(AnalyticsError, match="Comparison dimension"):
        summarize_by(enriched, "channel")
    with pytest.raises(AnalyticsError, match="Failure dimension"):
        error_distribution(enriched, "country")


def test_time_summary_requires_utc_receipt_timestamps(enriched):
    enriched["received_at"] = enriched["received_at"].dt.tz_localize(None)
    with pytest.raises(AnalyticsError, match="UTC-aware"):
        time_summary(enriched)


def test_summary_functions_leave_input_unchanged(enriched):
    original = enriched.copy(deep=True)
    summarize_by(enriched, "country")
    error_distribution(enriched)
    time_summary(enriched)
    pd.testing.assert_frame_equal(enriched, original)
