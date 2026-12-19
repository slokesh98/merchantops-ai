"""UTC receipt-date and composed categorical selection behavior."""

from dataclasses import FrozenInstanceError
from datetime import date, datetime

import pandas as pd
import pytest

from merchantops_ai.filters import FilterError, FilterSpec, apply_filters
from merchantops_ai.rules import enrich_records
from merchantops_ai.validation import COLUMNS, validate_records


def test_no_filters_returns_independent_copy_with_all_derived_columns(raw_frame):
    frame = enrich_records(validate_records(raw_frame))
    original = frame.copy(deep=True)
    result = apply_filters(frame)
    pd.testing.assert_frame_equal(result, frame)
    result.loc[0, "country"] = "CA"
    pd.testing.assert_frame_equal(frame, original)


def test_shared_filters_compose_and_preserve_order_index_and_extra_columns(raw_frame):
    frame = enrich_records(validate_records(raw_frame))
    frame.index = [8, 3]
    original = frame.copy(deep=True)
    result = apply_filters(frame, FilterSpec(
        start_date=date(2026, 9, 2), end_date=date(2026, 9, 2),
        countries=("CA",), operations=("MODIFY",), statuses=("FAILED",),
    ))
    assert result.request_id.tolist() == ["000002"]
    assert result.index.tolist() == [3]
    assert "sla_met" in result.columns
    pd.testing.assert_frame_equal(frame, original)


@pytest.mark.parametrize("name", ["countries", "operations", "statuses"])
def test_empty_tuple_matches_no_records_not_all_records(raw_frame, name):
    frame = enrich_records(validate_records(raw_frame))
    result = apply_filters(frame, FilterSpec(**{name: ()}))
    assert result.empty
    assert list(result.columns) == list(frame.columns)
    assert result.dtypes.equals(frame.dtypes)


def test_filter_uses_normalized_utc_receipt_not_original_offset_or_completion(raw_frame):
    # Second receipt is 23:59:55 -04:00 on Sep 1, i.e. Sep 2 in UTC.
    frame = validate_records(raw_frame)
    frame.loc[0, "completed_at"] = pd.Timestamp("2026-09-02T02:00:00Z")
    result = apply_filters(frame, FilterSpec(end_date=date(2026, 9, 1)))
    assert result.request_id.tolist() == ["000001"]


def test_inclusive_date_boundaries_keep_last_nanosecond_and_exclude_next_day(valid_records):
    times = [
        "2026-09-06T23:59:59.999999999Z",  # Sunday
        "2026-09-07T00:00:00Z",  # Monday
        "2026-09-07T23:59:59.999999999Z",
        "2026-09-08T00:00:00Z",
    ]
    rows = [{**valid_records[0], "request_id": str(index), "received_at": value, "completed_at": value}
            for index, value in enumerate(times)]
    frame = validate_records(pd.DataFrame(rows))
    result = apply_filters(frame, FilterSpec(start_date=date(2026, 9, 7), end_date=date(2026, 9, 7)))
    assert result.request_id.tolist() == ["1", "2"]


def test_full_calendar_date_range_does_not_overflow_pandas(raw_frame):
    frame = validate_records(raw_frame)
    pd.testing.assert_frame_equal(apply_filters(frame, FilterSpec(start_date=date.min, end_date=date.max)), frame)


def test_filter_empty_input_and_no_match_are_typed_empty(raw_frame):
    empty = validate_records(pd.DataFrame(columns=COLUMNS))
    pd.testing.assert_frame_equal(apply_filters(empty, FilterSpec(countries=("US",))), empty)
    frame = validate_records(raw_frame)
    assert apply_filters(frame, FilterSpec(start_date=date(2027, 1, 1))).empty


@pytest.mark.parametrize("kwargs", [
    {"start_date": "2026-09-01"}, {"end_date": datetime(2026, 9, 1)},
    {"start_date": date(2026, 9, 2), "end_date": date(2026, 9, 1)},
    {"countries": "US"}, {"countries": ["US"]}, {"operations": (1,)},
])
def test_invalid_filter_spec_shapes_fail(kwargs):
    with pytest.raises(FilterError):
        FilterSpec(**kwargs)


@pytest.mark.parametrize("kwargs", [
    {"countries": ("MX",)}, {"operations": ("ACTIVATE",)}, {"statuses": ("PENDING",)},
])
def test_unknown_selections_are_rejected_even_for_empty_data(kwargs):
    empty = validate_records(pd.DataFrame(columns=COLUMNS))
    with pytest.raises(FilterError, match="not supported"):
        apply_filters(empty, FilterSpec(**kwargs))


def test_spec_is_immutable():
    spec = FilterSpec(countries=("US",))
    with pytest.raises(FrozenInstanceError):
        spec.countries = ("CA",)


def test_missing_and_untyped_receipt_columns_are_rejected(raw_frame):
    with pytest.raises(FilterError, match="UTC-aware"):
        apply_filters(raw_frame)
    frame = validate_records(raw_frame)
    with pytest.raises(FilterError, match="requires receipt time"):
        apply_filters(frame.drop(columns="received_at"))


def test_duplicate_index_does_not_duplicate_or_drop_rows(raw_frame):
    frame = validate_records(raw_frame)
    frame.index = [4, 4]
    result = apply_filters(frame, FilterSpec(countries=("US",)))
    assert result.request_id.tolist() == ["000001"]
    assert result.index.tolist() == [4]
