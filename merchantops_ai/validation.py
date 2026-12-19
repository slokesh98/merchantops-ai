"""Validate raw operation records before they enter the analytics pipeline."""

from dataclasses import dataclass
import re

import pandas as pd

from merchantops_ai.config import AppConfig, load_config

COLUMNS = (
    "request_id", "merchant_id", "region", "country", "operation_type",
    "channel", "received_at", "completed_at", "status", "error_code", "failure_stage",
)
TIMESTAMP_COLUMNS = ("received_at", "completed_at")
OPTIONAL_COLUMNS = ("error_code", "failure_stage")
MAX_REPORTED_ISSUES = 20
# Deliberately narrower than Pandas' flexible date parser: timezone is mandatory.
_TIMESTAMP_PATTERN = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:\.[0-9]{1,9})?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])\Z"
)


@dataclass(frozen=True)
class ValidationIssue:
    """A safe diagnostic; row is a logical CSV record number (header = 1)."""

    row: int | None
    column: str
    message: str

    def __str__(self) -> str:
        location = "dataset" if self.row is None else f"row {self.row}"
        return f"{location}, {self.column}: {self.message}"


class DatasetValidationError(ValueError):
    """The complete dataset was rejected; no partial result is returned."""

    def __init__(self, issues: list[ValidationIssue] | str, total_count: int | None = None):
        if isinstance(issues, str):
            issues = [ValidationIssue(None, "file", issues)]
        self.total_count = len(issues) if total_count is None else total_count
        self.issues = tuple(issues[:MAX_REPORTED_ISSUES])
        lines = [f"Dataset validation failed ({self.total_count} issue(s))."]
        lines.extend(str(issue) for issue in self.issues)
        omitted = self.total_count - len(self.issues)
        if omitted > 0:
            lines.append(f"{omitted} additional issue(s) omitted.")
        super().__init__("\n".join(lines))


def _timestamp(value: str) -> pd.Timestamp:
    if not _TIMESTAMP_PATTERN.fullmatch(value):
        raise ValueError("Timestamp format does not match the data contract.")
    # as_unit rejects dates outside the supported nanosecond range; no truncation.
    return pd.Timestamp(value).tz_convert("UTC").as_unit("ns")


def validate_records(frame: pd.DataFrame, config: AppConfig | None = None) -> pd.DataFrame:
    """Validate raw strings and return a new canonical, typed dataset.

    All non-timestamp fields must be strings, including empty error fields.
    Timestamps must be ISO 8601 strings with seconds and an explicit timezone.
    Accepted strings use T and Z (or an HH:MM offset), with up to 9 fractional
    digits. Returned timestamps use datetime64[ns, UTC]. No values are trimmed,
    records dropped, or input data mutated. This is an ingestion boundary, not
    an idempotent validator for already-normalized DataFrames.
    """
    config = load_config() if config is None else config
    issues: list[ValidationIssue] = []
    total = 0

    def report(row: int | None, column: str, message: str) -> None:
        nonlocal total
        total += 1
        if len(issues) < MAX_REPORTED_ISSUES:
            issues.append(ValidationIssue(row, column, message))

    if not isinstance(frame, pd.DataFrame):
        raise DatasetValidationError([ValidationIssue(None, "schema", "Expected a DataFrame of raw strings.")])
    columns = list(frame.columns)
    if frame.columns.has_duplicates:
        report(1, "schema", "Duplicate column headers are not permitted.")
    missing = [column for column in COLUMNS if column not in columns]
    if missing:
        report(1, "schema", "Missing required columns: " + ", ".join(missing) + ".")
    if any(column not in COLUMNS for column in columns):
        # Never echo an arbitrary uploaded header in a user-facing diagnostic.
        report(1, "schema", "Unexpected columns are not supported; use exactly the documented schema.")
    if len(frame) > config.uploads.max_rows:
        report(None, "records", f"Maximum of {config.uploads.max_rows:,} records exceeded.")
    if total:
        raise DatasetValidationError(issues, total)

    result = frame.loc[:, list(COLUMNS)].reset_index(drop=True).copy(deep=True)
    parsed = {column: [] for column in TIMESTAMP_COLUMNS}
    seen_request_ids: set[str] = set()
    for number, values in enumerate(result.itertuples(index=False, name=None), start=2):
        row = dict(zip(COLUMNS, values, strict=True))
        good_strings: set[str] = set()
        for column, value in row.items():
            if not isinstance(value, str):
                report(number, column, "Must be a string; missing values are not permitted.")
            elif not value and column not in OPTIONAL_COLUMNS:
                report(number, column, "A value is required.")
            elif value != value.strip():
                report(number, column, "Surrounding whitespace is not permitted.")
            elif any(ord(character) < 32 or ord(character) == 127 for character in value):
                report(number, column, "Control characters are not permitted.")
            else:
                good_strings.add(column)

        if "request_id" in good_strings:
            if row["request_id"] in seen_request_ids:
                report(number, "request_id", "Duplicate request identifier.")
            seen_request_ids.add(row["request_id"])

        allowed = {
            "region": config.regions,
            "country": config.countries,
            "operation_type": config.operations,
            "channel": config.channels,
            "status": config.statuses,
        }
        valid_categories: set[str] = set()
        for column, supported in allowed.items():
            if column in good_strings:
                if row[column] not in supported:
                    report(number, column, "Value is not supported by the business configuration.")
                else:
                    valid_categories.add(column)
        if {"region", "country"} <= valid_categories:
            if row["country"] not in config.regions[row["region"]]:
                report(number, "country", "Country does not belong to the specified region.")
        if {"country", "operation_type"} <= valid_categories:
            if row["operation_type"] not in config.sla_thresholds_ms.get(row["country"], {}):
                report(number, "operation_type", "No configured SLA threshold for this country and operation.")

        current_times: dict[str, pd.Timestamp] = {}
        for column in TIMESTAMP_COLUMNS:
            timestamp = pd.NaT
            if column in good_strings:
                try:
                    timestamp = _timestamp(row[column])
                    current_times[column] = timestamp
                except (ValueError, TypeError, OverflowError):
                    report(number, column, "Must be a valid, supported ISO 8601 timestamp with seconds and timezone.")
            parsed[column].append(timestamp)
        if len(current_times) == 2 and current_times["completed_at"] < current_times["received_at"]:
            report(number, "completed_at", "Completion cannot precede receipt.")

        if "status" in valid_categories:
            if row["status"] == "SUCCESS":
                for column in OPTIONAL_COLUMNS:
                    if column in good_strings and row[column]:
                        report(number, column, "Must be blank for a successful request.")
            elif row["status"] == "FAILED":
                if "error_code" in good_strings:
                    definition = config.errors.get(row["error_code"])
                    if definition is None:
                        report(number, "error_code", "A configured error code is required for a failed request.")
                    elif "failure_stage" in good_strings and row["failure_stage"] != definition.stage:
                        report(number, "failure_stage", "Failure stage must match the configured error code.")
                if "failure_stage" in good_strings and row["failure_stage"] not in config.failure_stages:
                    report(number, "failure_stage", "A configured failure stage is required for a failed request.")

    if total:
        raise DatasetValidationError(issues, total)
    for column in COLUMNS:
        if column in TIMESTAMP_COLUMNS:
            result[column] = pd.array(parsed[column], dtype="datetime64[ns, UTC]")
        else:
            result[column] = result[column].astype("string")
    return result
