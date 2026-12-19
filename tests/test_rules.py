"""Independent latency and processing-time SLA boundary examples."""

from dataclasses import replace

import pandas as pd
import pytest

from merchantops_ai.config import load_config
from merchantops_ai.rules import RuleError, enrich_records
from merchantops_ai.validation import COLUMNS, validate_records


def normalized_rows(valid_records, completions, operation="CREATE"):
    rows = []
    for index, completion in enumerate(completions):
        rows.append({
            **valid_records[0], "request_id": str(index),
            "operation_type": operation,
            "received_at": "2026-09-01T10:00:00Z", "completed_at": completion,
        })
    return validate_records(pd.DataFrame(rows, columns=COLUMNS))


def test_create_sla_uses_exact_inclusive_nanosecond_boundary(valid_records):
    frame = normalized_rows(valid_records, [
        "2026-09-01T10:00:29.999999999Z",
        "2026-09-01T10:00:30.000000000Z",
        "2026-09-01T10:00:30.000000001Z",
    ])
    result = enrich_records(frame)
    assert result.sla_met.tolist() == [True, True, False]
    assert result.processing_latency_ms.tolist() == pytest.approx(
        [29999.999999, 30000.0, 30000.000001], rel=0, abs=1e-9
    )
    assert result.sla_threshold_ms.tolist() == [30000, 30000, 30000]


def test_modify_has_its_own_sla_and_fast_failed_requests_can_comply(valid_records):
    frame = normalized_rows(valid_records, [
        "2026-09-01T10:00:15Z", "2026-09-01T10:00:15.000000001Z", "2026-09-01T10:00:01Z",
    ], operation="MODIFY")
    frame.loc[2, ["status", "error_code", "failure_stage"]] = ["FAILED", "VALIDATION_ERROR", "VALIDATION"]
    result = enrich_records(frame)
    assert result.sla_met.tolist() == [True, False, True]
    assert result.sla_threshold_ms.tolist() == [15000] * 3
    assert result.error_category.tolist() == ["", "", "VALIDATION"]
    assert result.loc[2, "status"] == "FAILED"


def test_rules_do_not_mutate_input_and_overwrite_untrusted_derived_values(raw_frame):
    frame = validate_records(raw_frame)
    frame.index = [9, 9]
    frame["processing_latency_ms"] = -999
    frame["sla_met"] = False
    frame["error_category"] = "wrong"
    frame["extra"] = ["retain one", "retain two"]
    original = frame.copy(deep=True)
    result = enrich_records(frame)
    pd.testing.assert_frame_equal(frame, original)
    assert result.index.tolist() == [9, 9]
    assert result.processing_latency_ms.tolist() == [12500.0, 15000.0]
    assert result.sla_met.tolist() == [True, True]
    assert result.error_category.tolist() == ["", "DEPENDENCY"]
    assert result.extra.tolist() == ["retain one", "retain two"]
    pd.testing.assert_frame_equal(enrich_records(result), result)


def test_empty_input_retains_typed_derived_columns():
    result = enrich_records(validate_records(pd.DataFrame(columns=COLUMNS)))
    assert result.empty
    assert str(result.processing_latency_ms.dtype) == "float64"
    assert str(result.sla_threshold_ms.dtype) == "int64"
    assert str(result.sla_met.dtype) == "bool"
    assert isinstance(result.error_category.dtype, pd.StringDtype)


def test_configured_country_specific_threshold_is_used(raw_frame):
    config = load_config()
    config = replace(config, sla_thresholds_ms={
        "US": {"CREATE": 10000, "MODIFY": 15000},
        "CA": {"CREATE": 30000, "MODIFY": 20000},
    })
    result = enrich_records(validate_records(raw_frame), config)
    assert result.sla_threshold_ms.tolist() == [10000, 20000]
    assert result.sla_met.tolist() == [False, True]


def test_long_duration_does_not_overflow_int64_timedelta(valid_records):
    row = {**valid_records[0], "received_at": "1700-01-01T00:00:00Z", "completed_at": "2200-01-01T00:00:00Z"}
    result = enrich_records(validate_records(pd.DataFrame([row])))
    # 500 Gregorian years contain 182,621 days, calculated independently.
    assert result.loc[0, "processing_latency_ms"] == 182621 * 86400000
    assert not result.loc[0, "sla_met"]


def test_zero_duration_is_valid(valid_records):
    result = enrich_records(normalized_rows(valid_records, ["2026-09-01T10:00:00Z"]))
    assert result.loc[0, "processing_latency_ms"] == 0
    assert result.loc[0, "sla_met"]


@pytest.mark.parametrize("kind", ["naive", "strings", "missing", "negative", "status", "error_code", "stage"])
def test_unvalidated_calculation_inputs_raise_meaningful_errors(raw_frame, kind):
    frame = validate_records(raw_frame)
    if kind == "naive":
        frame["received_at"] = frame.received_at.dt.tz_localize(None)
    elif kind == "strings":
        frame["received_at"] = frame.received_at.astype(str)
    elif kind == "missing":
        frame.loc[0, "completed_at"] = pd.NaT
    elif kind == "negative":
        frame.loc[0, "completed_at"] = frame.loc[0, "received_at"] - pd.Timedelta(seconds=1)
    elif kind == "status":
        frame.loc[0, "status"] = "PENDING"
    elif kind == "error_code":
        frame.loc[1, "error_code"] = "UNKNOWN"
    elif kind == "stage":
        frame.loc[1, "failure_stage"] = "VALIDATION"
    with pytest.raises(RuleError):
        enrich_records(frame)


def test_missing_sla_never_falls_back(raw_frame):
    config = replace(load_config(), sla_thresholds_ms={"US": {}, "CA": {"MODIFY": 15000}})
    with pytest.raises(RuleError, match="No configured SLA"):
        enrich_records(validate_records(raw_frame), config)


def test_missing_schema_and_bad_threshold_are_rejected(raw_frame):
    frame = validate_records(raw_frame)
    with pytest.raises(RuleError, match="all normalized operation columns"):
        enrich_records(frame.drop(columns="country"))
    config = replace(load_config(), sla_thresholds_ms={"US": {"CREATE": True}, "CA": {"MODIFY": 15000}})
    with pytest.raises(RuleError, match="positive integers"):
        enrich_records(frame, config)
