"""Deterministic, fictional request generation; never an operational benchmark."""

import argparse
import csv
from datetime import UTC, date, datetime, time, timedelta
import heapq
import io
import math
import os
from pathlib import Path
import random
import sys
import tempfile

import pandas as pd

from merchantops_ai.config import AppConfig, ConfigurationError, load_config
from merchantops_ai.ingestion import DEFAULT_DATA_PATH, load_csv
from merchantops_ai.validation import COLUMNS, DatasetValidationError

GENERATOR_VERSION = "1.0"

# Model parameters describe teaching scenarios, not business requirements.
# Intervals are UTC, inclusive at the start and exclusive at the end.
INCIDENT_WINDOWS = (
    (datetime(2026, 10, 13, 14, tzinfo=UTC), datetime(2026, 10, 15, 22, tzinfo=UTC), "API"),
    (datetime(2026, 11, 9, tzinfo=UTC), datetime(2026, 11, 11, tzinfo=UTC), "CA"),
)


def _iso(timestamp: datetime) -> str:
    return timestamp.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _incident(timestamp: datetime, country: str, channel: str) -> bool:
    api_start, api_end, _ = INCIDENT_WINDOWS[0]
    ca_start, ca_end, _ = INCIDENT_WINDOWS[1]
    return (
        channel == "API" and api_start <= timestamp < api_end
        or country == "CA" and ca_start <= timestamp < ca_end
    )


def _receipt_times(rng: random.Random, start: date, end: date, count: int) -> list[datetime]:
    dates = [start + timedelta(days=offset) for offset in range((end - start).days + 1)]
    weights = [
        (1.0 if day.weekday() < 5 else 0.45)
        * (1 + 0.20 * index / max(len(dates) - 1, 1))
        * (1.8 if date(2026, 10, 13) <= day <= date(2026, 10, 15) else 1.0)
        for index, day in enumerate(dates)
    ]
    received = []
    for day in rng.choices(dates, weights=weights, k=count):
        # 70% of requests arrive 14:00–21:59 UTC; the rest span the full day.
        hour = rng.randrange(14, 22) if rng.random() < 0.70 else rng.randrange(24)
        timestamp = datetime.combine(day, time(hour), tzinfo=UTC)
        received.append(timestamp + timedelta(milliseconds=rng.randrange(3_600_000)))
    return sorted(received)


def generate_records(config: AppConfig | None = None) -> pd.DataFrame:
    """Generate receipt-ordered raw string records without changing random globals.

    Merchant pools are country-specific. A newly created merchant becomes
    eligible for Modify only after its successful Create request has completed.
    """
    config = config if config is not None else load_config()
    if not set(config.operations) <= {"CREATE", "MODIFY"}:
        raise ValueError("The Phase 1 generator supports CREATE and MODIFY operations only.")
    if config.generator.records > config.uploads.max_rows:
        raise ValueError("generator.records exceeds the configured CSV row limit.")
    rng = random.Random(config.generator.seed)
    country_regions = {
        country: region for region, countries in config.regions.items() for country in countries
    }
    countries = tuple(country_regions)
    country_weights = [{"US": 0.70, "CA": 0.30}.get(country, 1.0) for country in countries]
    operation_weights = [{"CREATE": 0.60, "MODIFY": 0.40}[op] for op in config.operations]
    channel_weights = [{"API": 0.60, "PORTAL": 0.25, "BATCH": 0.15}.get(ch, 1.0) for ch in config.channels]
    codes = tuple(config.errors)
    default_error_weights = {
        "VALIDATION_ERROR": 0.35, "DUPLICATE_MERCHANT": 0.15,
        "DOWNSTREAM_TIMEOUT": 0.25, "SERVICE_UNAVAILABLE": 0.15, "INTERNAL_ERROR": 0.10,
    }
    pools = {
        country: [f"MER-{country}-EXISTING-{number:04d}" for number in range(1, 251)]
        for country in countries
    }
    pending: list[tuple[datetime, str, str]] = []
    rows: list[dict[str, str]] = []

    for index, received in enumerate(_receipt_times(
        rng, config.generator.start_date, config.generator.end_date, config.generator.records
    ), start=1):
        while pending and pending[0][0] <= received:
            _, country_ready, merchant_ready = heapq.heappop(pending)
            pools[country_ready].append(merchant_ready)

        country = rng.choices(countries, weights=country_weights, k=1)[0]
        operation = rng.choices(config.operations, weights=operation_weights, k=1)[0]
        channel = rng.choices(config.channels, weights=channel_weights, k=1)[0]
        incident = _incident(received, country, channel)
        failure_probability = (0.08 if operation == "CREATE" else 0.04)
        failure_probability += 0.01 if country == "CA" else 0.0
        failure_probability += 0.015 if channel == "BATCH" else 0.0
        if incident:
            failure_probability = 0.35
        failed = rng.random() < failure_probability
        code = ""
        stage = ""
        if failed:
            weights = [
                default_error_weights.get(error_code, 1.0)
                * (4 if incident and config.errors[error_code].category == "DEPENDENCY" else 1)
                for error_code in codes
            ]
            code = rng.choices(codes, weights=weights, k=1)[0]
            stage = config.errors[code].stage

        # Success and general processing failures have a right-skewed latency.
        median_ms = 9000 if operation == "CREATE" else 4000
        duration_ms = rng.lognormvariate(math.log(median_ms), 0.65)
        duration_ms *= {"API": 1.0, "PORTAL": 1.10, "BATCH": 1.35}.get(channel, 1.0)
        duration_ms *= 1.10 if country == "CA" else 1.0
        duration_ms *= 1.8 if incident else 1.0
        if failed and stage == "VALIDATION":
            duration_ms = rng.uniform(150, 2500)
        elif code == "DOWNSTREAM_TIMEOUT":
            duration_ms = rng.uniform(35_000, 75_000) * (1.8 if incident else 1.0)
        elif code == "SERVICE_UNAVAILABLE":
            duration_ms = rng.uniform(500, 20_000)
        duration_ms = min(180_000, max(100, round(duration_ms)))
        completed = received + timedelta(milliseconds=duration_ms)

        if operation == "CREATE":
            # For a duplicate rejection the submitted identifier is already known.
            merchant = (
                rng.choice(pools[country]) if code == "DUPLICATE_MERCHANT"
                else f"MER-{country}-NEW-{index:06d}"
            )
            if not failed:
                heapq.heappush(pending, (completed, country, merchant))
        else:
            merchant = rng.choice(pools[country])

        rows.append({
            "request_id": f"REQ-{index:06d}",
            "merchant_id": merchant,
            "region": country_regions[country],
            "country": country,
            "operation_type": operation,
            "channel": channel,
            "received_at": _iso(received),
            "completed_at": _iso(completed),
            "status": "FAILED" if failed else "SUCCESS",
            "error_code": code,
            "failure_stage": stage,
        })
    return pd.DataFrame(rows, columns=COLUMNS, dtype="str")


def generate_csv(
    output: Path | None = None,
    config: AppConfig | None = None,
    *,
    force: bool = False,
) -> Path:
    """Validate the complete serialized dataset before publishing it atomically.

    Existing files are preserved unless force=True. Failed generation,
    validation or publication leaves the existing target unchanged.
    """
    config = config if config is not None else load_config()
    target = Path(output) if output is not None else DEFAULT_DATA_PATH
    if target.exists() and not force:
        raise FileExistsError("Output already exists; use --force to replace it explicitly.")

    records = generate_records(config)
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(COLUMNS)
    writer.writerows(records.itertuples(index=False, name=None))
    payload = buffer.getvalue().encode("utf-8")
    load_csv(payload, config=config)

    target.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".merchantops-", suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        if force:
            os.replace(temporary, target)
        else:
            # Same-directory hard link is an atomic no-clobber publication, even
            # if another writer creates the destination after the earlier check.
            os.link(temporary, target)
        return target
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate validated synthetic merchant-operation CSV data.")
    parser.add_argument("--output", type=Path, default=DEFAULT_DATA_PATH)
    parser.add_argument("--config", type=Path, default=None)
    parser.add_argument("--force", action="store_true", help="Explicitly replace an existing output file.")
    args = parser.parse_args(argv)
    try:
        config = load_config(args.config)
        output = generate_csv(args.output, config, force=args.force)
    except (ConfigurationError, DatasetValidationError, ValueError, OSError) as exc:
        print(f"Generation failed: {exc}", file=sys.stderr)
        return 1
    print(f"Generated and validated {config.generator.records:,} synthetic records: {output}")
    print(f"Generator {GENERATOR_VERSION}; seed {config.generator.seed}; UTC receipt dates "
          f"{config.generator.start_date} through {config.generator.end_date}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
