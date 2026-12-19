"""Deterministic latency, SLA and error classification for validated records."""

import pandas as pd

from merchantops_ai.config import AppConfig, load_config
from merchantops_ai.validation import COLUMNS

DERIVED_COLUMNS = (
    "processing_latency_ms", "sla_threshold_ms", "sla_met", "error_category",
)


class RuleError(ValueError):
    """Validated records or configuration cannot satisfy the business rules."""


def enrich_records(frame: pd.DataFrame, config: AppConfig | None = None) -> pd.DataFrame:
    """Return a new DataFrame with authoritative derived business fields.

    The input contract is the normalized output of ingestion.load_csv: base
    columns, UTC-aware timestamp columns, and string fields. This boundary
    checks inputs needed by the calculations, not the entire raw CSV contract.
    Existing derived columns are overwritten, never trusted. Extra columns and
    the original index/order are preserved, and the source is not mutated.

    Latency is returned in floating-point milliseconds without display rounding.
    SLA uses exact integer nanoseconds, independent of status, so a request one
    nanosecond over its threshold breaches even if its display rounds down.
    """
    config = load_config() if config is None else config
    if not isinstance(frame, pd.DataFrame) or frame.columns.has_duplicates:
        raise RuleError("Expected a DataFrame with unique column names.")
    if not set(COLUMNS).issubset(frame.columns):
        raise RuleError("Business rules require all normalized operation columns.")
    for column in ("received_at", "completed_at"):
        dtype = frame[column].dtype
        if not isinstance(dtype, pd.DatetimeTZDtype) or str(dtype.tz) != "UTC":
            raise RuleError(f"{column} must contain normalized UTC-aware timestamps.")
        if frame[column].isna().any():
            raise RuleError(f"{column} must not contain missing timestamps.")

    latencies: list[float] = []
    thresholds: list[int] = []
    compliant: list[bool] = []
    categories: list[str] = []
    inputs = frame.loc[:, [
        "received_at", "completed_at", "country", "operation_type",
        "status", "error_code", "failure_stage",
    ]]
    for received, completed, country, operation, status, code, stage in inputs.itertuples(index=False, name=None):
        if not all(isinstance(value, str) for value in (country, operation, status, code, stage)):
            raise RuleError("Country, operation, status and error fields must be normalized strings.")
        if country not in config.countries or operation not in config.operations:
            raise RuleError("Country or operation is not supported by the business configuration.")
        if status not in ("SUCCESS", "FAILED"):
            raise RuleError("Only terminal SUCCESS and FAILED outcomes can be analyzed.")
        try:
            threshold = config.sla_thresholds_ms[country][operation]
        except KeyError as exc:
            raise RuleError("No configured SLA threshold for a country and operation.") from exc
        if type(threshold) is not int or not 0 < threshold <= 2**63 - 1:
            raise RuleError("SLA thresholds must be positive integers representable as int64 milliseconds.")

        try:
            # Python integers avoid overflowing Pandas' int64 Timedelta for
            # individually valid timestamps more than ~292 years apart.
            elapsed_ns = int(completed.value) - int(received.value)
        except (OverflowError, ValueError) as exc:
            raise RuleError("Timestamps must be representable at nanosecond precision.") from exc
        if elapsed_ns < 0:
            raise RuleError("Completion cannot precede receipt.")

        if status == "SUCCESS":
            if code or stage:
                raise RuleError("Successful requests must have blank error fields.")
            category = ""
        else:
            definition = config.errors.get(code)
            if definition is None:
                raise RuleError("A failed request has no configured error mapping.")
            if stage != definition.stage or definition.category not in config.error_categories:
                raise RuleError("A failed request's error mapping is inconsistent with configuration.")
            category = definition.category

        latencies.append(elapsed_ns / 1_000_000)
        thresholds.append(threshold)
        compliant.append(elapsed_ns <= threshold * 1_000_000)
        categories.append(category)

    result = frame.copy(deep=True)
    # Arrays assign positionally, preserving arbitrary and duplicate indexes.
    result["processing_latency_ms"] = pd.array(latencies, dtype="float64")
    result["sla_threshold_ms"] = pd.array(thresholds, dtype="int64")
    result["sla_met"] = pd.array(compliant, dtype="bool")
    result["error_category"] = pd.array(categories, dtype="string")
    return result
