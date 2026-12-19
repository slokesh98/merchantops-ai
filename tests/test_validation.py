"""Data contract behavior with tiny independent, hand-authored examples."""

from dataclasses import replace

import pandas as pd
import pytest

from merchantops_ai.config import load_config
from merchantops_ai.validation import COLUMNS, DatasetValidationError, validate_records


def test_valid_data_normalizes_utc_without_mutating_input(raw_frame):
    original = raw_frame.copy(deep=True)
    result = validate_records(raw_frame)
    pd.testing.assert_frame_equal(raw_frame, original)
    assert tuple(result.columns) == COLUMNS
    assert result.loc[0, "request_id"] == "000001"
    assert result.loc[0, "merchant_id"] == "000042"
    assert result.loc[0, "region"] == "NA"
    assert result.loc[0, "error_code"] == ""
    assert result.loc[1, "received_at"] == pd.Timestamp("2026-09-02T03:59:55Z")
    assert result.loc[1, "completed_at"] == pd.Timestamp("2026-09-02T04:00:10Z")
    assert str(result["received_at"].dtype) == "datetime64[ns, UTC]"
    assert not result.isna().any().any()


def test_empty_schema_valid_dataset_retains_types():
    result = validate_records(pd.DataFrame(columns=COLUMNS))
    assert result.empty
    assert tuple(result.columns) == COLUMNS
    assert str(result["completed_at"].dtype) == "datetime64[ns, UTC]"
    assert isinstance(result["request_id"].dtype, pd.StringDtype)


def test_reordered_headers_are_canonicalized(raw_frame):
    result = validate_records(raw_frame.loc[:, list(reversed(COLUMNS))])
    assert tuple(result.columns) == COLUMNS
    assert result.loc[0, "country"] == "US"


@pytest.mark.parametrize(("column", "value", "message"), [
    ("request_id", "", "A value is required"),
    ("merchant_id", None, "Must be a string"),
    ("country", 1, "Must be a string"),
    ("request_id", " 000001", "Surrounding whitespace"),
    ("merchant_id", "hidden\ntext", "Control characters"),
    ("country", "MX", "not supported"),
    ("region", "EMEA", "not supported"),
    ("operation_type", "ACTIVATE", "not supported"),
    ("channel", "OTHER", "not supported"),
    ("status", "PENDING", "not supported"),
    ("error_code", "INTERNAL_ERROR", "blank for a successful"),
    ("failure_stage", "PROCESSING", "blank for a successful"),
    ("completed_at", "2026-09-01T09:59:59Z", "cannot precede"),
    ("received_at", "2026-09-01T10:00:00", "ISO 8601"),
    ("received_at", "09/01/2026 10:00:00Z", "ISO 8601"),
    ("received_at", "2026-02-30T10:00:00Z", "ISO 8601"),
    ("received_at", "9999-01-01T10:00:00Z", "ISO 8601"),
    ("received_at", "2026-09-01T10:00:00+01:60", "ISO 8601"),
    ("received_at", "2026-09-01T10:00:00.1234567890Z", "ISO 8601"),
])
def test_invalid_cells_are_rejected(raw_frame, column, value, message):
    raw_frame[column] = raw_frame[column].astype(object)
    raw_frame.loc[0, column] = value
    with pytest.raises(DatasetValidationError, match=message) as error:
        validate_records(raw_frame)
    assert any(issue.row == 2 and issue.column == column for issue in error.value.issues)


@pytest.mark.parametrize(("column", "value", "message"), [
    ("error_code", "", "configured error code is required"),
    ("error_code", "UNKNOWN", "configured error code is required"),
    ("failure_stage", "", "Failure stage must match"),
    ("failure_stage", "PROCESSING", "Failure stage must match"),
    ("failure_stage", "UNKNOWN", "configured failure stage is required"),
])
def test_failed_request_requires_matching_error_and_stage(raw_frame, column, value, message):
    raw_frame.loc[1, column] = value
    with pytest.raises(DatasetValidationError, match=message):
        validate_records(raw_frame)


def test_duplicate_request_ids_rejected_but_repeated_merchants_allowed(raw_frame):
    raw_frame.loc[1, "merchant_id"] = raw_frame.loc[0, "merchant_id"]
    assert len(validate_records(raw_frame)) == 2
    raw_frame.loc[1, "request_id"] = raw_frame.loc[0, "request_id"]
    with pytest.raises(DatasetValidationError, match="Duplicate request identifier") as error:
        validate_records(raw_frame)
    assert error.value.issues[0].row == 3


def test_zero_duration_and_dates_outside_generated_window_are_valid(raw_frame):
    raw_frame.loc[0, "received_at"] = "2025-01-01T00:00:00Z"
    raw_frame.loc[0, "completed_at"] = "2025-01-01T00:00:00Z"
    result = validate_records(raw_frame)
    assert result.loc[0, "received_at"] == result.loc[0, "completed_at"]


def test_numerical_timestamp_precision_is_not_silently_lost(raw_frame):
    raw_frame.loc[0, "received_at"] = "2026-09-01T10:00:00.123456789Z"
    result = validate_records(raw_frame)
    assert result.loc[0, "received_at"].nanosecond == 789


def test_country_region_consistency_uses_configuration(raw_frame):
    config = replace(load_config(), regions={"NA": ("US",), "OTHER": ("CA",)})
    with pytest.raises(DatasetValidationError, match="does not belong"):
        validate_records(raw_frame, config)


def test_missing_sla_coverage_never_silently_falls_back(raw_frame):
    config = replace(load_config(), sla_thresholds_ms={"US": {"CREATE": 30000}, "CA": {}})
    with pytest.raises(DatasetValidationError, match="No configured SLA"):
        validate_records(raw_frame, config)


def test_schema_requires_exact_columns(raw_frame):
    with pytest.raises(DatasetValidationError, match="Missing required columns: channel"):
        validate_records(raw_frame.drop(columns="channel"))
    raw_frame["arbitrary-untrusted-header"] = "not logged"
    with pytest.raises(DatasetValidationError, match="Unexpected columns") as error:
        validate_records(raw_frame)
    assert "arbitrary-untrusted-header" not in str(error.value)


def test_duplicate_dataframe_headers_are_rejected(raw_frame):
    raw_frame.columns = list(COLUMNS[:-1]) + ["error_code"]
    with pytest.raises(DatasetValidationError, match="Duplicate column headers"):
        validate_records(raw_frame)


def test_issue_details_are_bounded_and_never_echo_cell_values(raw_frame):
    many = pd.concat([raw_frame.iloc[[0]]] * 25, ignore_index=True)
    many["request_id"] = [str(index) for index in range(25)]
    many["country"] = "private-untrusted-content"
    with pytest.raises(DatasetValidationError) as error:
        validate_records(many)
    assert error.value.total_count == 25
    assert len(error.value.issues) == 20
    assert "5 additional issue(s) omitted" in str(error.value)
    assert "private-untrusted-content" not in str(error.value)


def test_logical_record_numbers_ignore_dataframe_index(raw_frame):
    raw_frame.index = [400, 999]
    raw_frame.loc[999, "country"] = "XX"
    with pytest.raises(DatasetValidationError) as error:
        validate_records(raw_frame)
    assert error.value.issues[0].row == 3


def test_direct_dataframe_row_limit_is_enforced(raw_frame):
    config = load_config()
    config = replace(config, uploads=replace(config.uploads, max_rows=1))
    with pytest.raises(DatasetValidationError, match="Maximum of 1 records"):
        validate_records(raw_frame, config)
