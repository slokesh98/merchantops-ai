"""Chart contracts: semantic values, presentation units and missing-data gaps."""

from datetime import date
import json

import pandas as pd
import pytest

from merchantops_ai.charts import (
    comparison_chart, failure_chart, latency_chart, outcome_chart, sla_chart, volume_chart,
)


@pytest.fixture
def periods():
    return pd.DataFrame({
        "period_start": [date(2026, 9, 7), date(2026, 9, 14), date(2026, 9, 21)],
        "period_end": [date(2026, 9, 13), date(2026, 9, 20), date(2026, 9, 27)],
        "is_partial_period": [True, False, False],
        "total_requests": [4, 0, 1],
        "successful_requests": [3, 0, 0],
        "failed_requests": [1, 0, 1],
        "average_latency_ms": [1250.5, float("nan"), 500],
        "p95_latency_ms": [2000.125, float("nan"), 500],
        "sla_compliance_rate_pct": [75.0, float("nan"), 100.0],
    })


def test_weekly_volume_keeps_zero_counts_and_identifies_partial_week(periods):
    figure = volume_chart(periods, "weekly")
    assert list(figure.data[0].y) == [4, 0, 1]
    assert list(figure.data[0].x) == ["2026-09-07", "2026-09-14", "2026-09-21"]
    assert list(figure.data[0].customdata[0]) == ["2026-09-13", "Partial reporting week"]
    assert "Monday" in figure.layout.xaxis.title.text
    assert "%{customdata[1]}" in figure.data[0].hovertemplate


def test_outcomes_preserve_selected_success_and_failure_counts(periods):
    figure = outcome_chart(periods)
    assert [trace.name for trace in figure.data] == ["Successful", "Failed"]
    assert list(figure.data[0].y) == [3, 0, 0]
    assert list(figure.data[1].y) == [1, 0, 1]
    assert sum(figure.data[0].y) + sum(figure.data[1].y) == 5


def test_latency_display_converts_ms_to_seconds_without_rounding_or_filling_gaps(periods):
    original = periods.copy(deep=True)
    figure = latency_chart(periods)
    assert list(figure.data[0].y) == [1.2505, None, 0.5]
    assert list(figure.data[1].y) == [2.000125, None, 0.5]
    assert all(trace.connectgaps is False for trace in figure.data)
    assert figure.layout.yaxis.title.text == "Latency (seconds)"
    pd.testing.assert_frame_equal(periods, original)


def test_sla_neither_converts_to_success_rate_nor_replaces_missing_values(periods):
    figure = sla_chart(periods)
    assert list(figure.data[0].y) == [75, None, 100]
    assert figure.data[0].connectgaps is False
    assert tuple(figure.layout.yaxis.range) == (0, 100)
    # The final period contains only a fast failed request, yet complies.
    assert periods.iloc[-1].successful_requests == 0
    assert figure.data[0].y[-1] == 100


@pytest.mark.parametrize("builder", [volume_chart, outcome_chart, latency_chart, sla_chart])
def test_time_charts_expose_period_end_and_partial_flag_and_serialize(builder, periods):
    figure = builder(periods)
    for trace in figure.data:
        assert trace.customdata[0][0] == "2026-09-13"
        assert trace.customdata[0][1] == "Partial reporting week"
        assert "%{customdata[0]}" in trace.hovertemplate
        assert "%{customdata[1]}" in trace.hovertemplate
    encoded = json.loads(figure.to_json())
    assert encoded["data"]
    if builder in (latency_chart, sla_chart):
        assert encoded["data"][0]["y"][1] is None


@pytest.mark.parametrize(("metric", "expected", "axis"), [
    ("total_requests", [12, 4], "Requests"),
    ("success_rate_pct", [75, 100], "Success rate (%)"),
    ("p95_latency_ms", [3.25, 14.1234], "Latency (seconds)"),
    ("sla_compliance_rate_pct", [50, 75], "Compliance (%)"),
])
def test_comparisons_use_given_group_metrics_not_recomputed_averages(metric, expected, axis):
    summary = pd.DataFrame({
        "country": ["CA", "US"], "total_requests": [12, 4],
        "success_rate_pct": [75, 100], "p95_latency_ms": [3250, 14123.4],
        "sla_compliance_rate_pct": [50, 75],
    })
    original = summary.copy(deep=True)
    figure = comparison_chart(summary, "country", metric)
    assert list(figure.data[0].x) == ["CA", "US"]
    assert list(figure.data[0].y) == expected
    assert figure.layout.yaxis.title.text == axis
    pd.testing.assert_frame_equal(summary, original)


def test_operation_comparison_uses_same_metric_contract():
    figure = comparison_chart(pd.DataFrame({
        "operation_type": ["CREATE", "MODIFY"], "success_rate_pct": [80, 90],
    }), "operation_type")
    assert list(figure.data[0].x) == ["CREATE", "MODIFY"]
    assert list(figure.data[0].y) == [80, 90]
    assert figure.layout.xaxis.title.text == "Operation"


@pytest.mark.parametrize("dimension", ["error_code", "error_category", "failure_stage"])
def test_failure_counts_and_shares_are_from_selected_failures(dimension):
    summary = pd.DataFrame({
        dimension: ["TIMEOUT", "VALIDATION"], "failed_requests": [3, 1],
        "share_of_failures_pct": [75.0, 25.0],
    })
    original = summary.copy(deep=True)
    figure = failure_chart(summary, dimension)
    assert list(figure.data[0].x) == [3, 1]
    assert list(figure.data[0].y) == ["TIMEOUT", "VALIDATION"]
    assert [row[0] for row in figure.data[0].customdata] == [75, 25]
    assert "selected failures" in figure.data[0].hovertemplate
    assert figure.layout.yaxis.autorange == "reversed"
    assert json.loads(figure.to_json())["data"][0]["orientation"] == "h"
    pd.testing.assert_frame_equal(summary, original)


@pytest.mark.parametrize(("builder", "args"), [
    (volume_chart, ()), (outcome_chart, ()), (latency_chart, ()), (sla_chart, ()),
    (comparison_chart, ("country",)), (failure_chart, ("error_code",)),
])
def test_empty_selection_has_no_fabricated_trace(builder, args):
    figure = builder(pd.DataFrame(), *args)
    assert not figure.data
    assert "No " in figure.layout.annotations[0].text


@pytest.mark.parametrize(("builder", "args"), [
    (volume_chart, ("monthly",)),
    (comparison_chart, ("merchant_id",)),
    (comparison_chart, ("country", "failure_rate_pct")),
    (failure_chart, ("status",)),
])
def test_unsupported_chart_request_is_explicit(builder, args):
    with pytest.raises(ValueError):
        builder(pd.DataFrame(), *args)


def test_nonempty_summary_missing_required_metric_is_actionable(periods):
    with pytest.raises(ValueError, match="p95_latency_ms"):
        latency_chart(periods.drop(columns="p95_latency_ms"))
