"""One explicit shared selection over validated or enriched operation records."""

from dataclasses import dataclass
from datetime import date

import pandas as pd

from merchantops_ai.config import AppConfig, load_config


class FilterError(ValueError):
    """A filter selection or input dataset is invalid."""


@dataclass(frozen=True)
class FilterSpec:
    """Inclusive UTC receipt dates and configured categorical selections.

    None means unrestricted. An empty categorical tuple deliberately matches
    no records, distinguishing a cleared selection from selecting all values.
    """

    start_date: date | None = None
    end_date: date | None = None
    countries: tuple[str, ...] | None = None
    operations: tuple[str, ...] | None = None
    statuses: tuple[str, ...] | None = None

    def __post_init__(self) -> None:
        for name in ("start_date", "end_date"):
            value = getattr(self, name)
            if value is not None and type(value) is not date:
                raise FilterError(f"{name} must be a calendar date, not a timestamp or string.")
        if self.start_date is not None and self.end_date is not None and self.start_date > self.end_date:
            raise FilterError("start_date cannot follow end_date.")
        for name in ("countries", "operations", "statuses"):
            values = getattr(self, name)
            if values is not None and (
                not isinstance(values, tuple)
                or any(not isinstance(value, str) or not value for value in values)
            ):
                raise FilterError(f"{name} must be a tuple of strings or None.")


def apply_filters(
    frame: pd.DataFrame,
    spec: FilterSpec | None = None,
    config: AppConfig | None = None,
) -> pd.DataFrame:
    """Return a copy matching all selections without altering order or columns.

    Date comparisons use receipt dates in UTC, never completion dates. Comparing
    dates directly includes the entire selected final day without adding a day
    to date.max or constructing an out-of-range Pandas midnight timestamp.
    """
    config = load_config() if config is None else config
    spec = FilterSpec() if spec is None else spec
    if not isinstance(spec, FilterSpec):
        raise FilterError("Expected a FilterSpec selection.")
    if not isinstance(frame, pd.DataFrame) or frame.columns.has_duplicates:
        raise FilterError("Expected a DataFrame with unique column names.")
    required = {"received_at", "country", "operation_type", "status"}
    if not required.issubset(frame.columns):
        raise FilterError("Filtering requires receipt time, country, operation and status columns.")
    dtype = frame["received_at"].dtype
    if not isinstance(dtype, pd.DatetimeTZDtype) or str(dtype.tz) != "UTC":
        raise FilterError("received_at must contain normalized UTC-aware timestamps.")
    if frame["received_at"].isna().any():
        raise FilterError("received_at must not contain missing timestamps.")

    mask = pd.Series(True, index=frame.index, dtype="bool")
    for name, column, supported in (
        ("countries", "country", config.countries),
        ("operations", "operation_type", config.operations),
        ("statuses", "status", config.statuses),
    ):
        selected = getattr(spec, name)
        if selected is not None and any(value not in supported for value in selected):
            raise FilterError(f"{name} contains a value not supported by the business configuration.")
        if not frame[column].isin(supported).all():
            raise FilterError(f"{column} contains unvalidated or unsupported values.")
        if selected is not None:
            mask &= frame[column].isin(selected)

    if spec.start_date is not None or spec.end_date is not None:
        receipt_dates = frame["received_at"].dt.date
        if spec.start_date is not None:
            mask &= receipt_dates >= spec.start_date
        if spec.end_date is not None:
            mask &= receipt_dates <= spec.end_date
    return frame.loc[mask].copy(deep=True)
