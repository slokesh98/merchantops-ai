"""Bounded CSV ingestion and a validation-only command-line entry point."""

import argparse
from collections.abc import Sequence
import csv
import io
from pathlib import Path
import sys
from typing import BinaryIO

import pandas as pd

from merchantops_ai.config import AppConfig, ConfigurationError, load_config
from merchantops_ai.validation import COLUMNS, DatasetValidationError, ValidationIssue, validate_records

DEFAULT_DATA_PATH = Path(__file__).resolve().parents[1] / "data" / "synthetic" / "merchant_operations.csv"


def _reject(column: str, message: str, row: int | None = None) -> DatasetValidationError:
    return DatasetValidationError([ValidationIssue(row, column, message)])


def _read_bytes(source: Path | bytes | BinaryIO, max_bytes: int) -> bytes:
    def read_bounded(stream: BinaryIO) -> bytes:
        chunks: list[bytes] = []
        size = 0
        while size <= max_bytes:
            chunk = stream.read(max_bytes + 1 - size)
            if not isinstance(chunk, bytes):
                raise _reject("file", "CSV input must be bytes; text streams are not supported.")
            if not chunk:
                break
            chunks.append(chunk)
            size += len(chunk)
        return b"".join(chunks)

    try:
        if isinstance(source, Path):
            with source.open("rb") as handle:
                payload = read_bounded(handle)
        elif isinstance(source, bytes):
            payload = source
        else:
            payload = read_bounded(source)
    except DatasetValidationError:
        raise
    except (OSError, ValueError, AttributeError, TypeError) as exc:
        raise _reject("file", "Cannot read CSV source; provide an accessible file or binary stream.") from exc
    if not isinstance(payload, bytes):
        raise _reject("file", "CSV input must be bytes; text streams are not supported.")
    if len(payload) > max_bytes:
        raise _reject("file", f"File exceeds the {max_bytes:,}-byte size limit.")
    if not payload:
        raise _reject("file", "The file is empty. Provide a CSV with the documented header.")
    return payload


def load_csv(source: Path | bytes | BinaryIO = DEFAULT_DATA_PATH, config: AppConfig | None = None) -> pd.DataFrame:
    """Read, strictly parse and atomically validate a synthetic operations CSV.

    Only UTF-8 (with optional BOM) and comma-separated CSV are supported. Reads
    from streams begin at their current cursor position. Blank physical records
    are not silently discarded. A header-only file is a valid empty dataset.
    No uploaded content or raw cell values are logged or included in errors.
    """
    config = load_config() if config is None else config
    payload = _read_bytes(source, config.uploads.max_bytes)
    try:
        text = payload.decode("utf-8-sig", errors="strict")
    except UnicodeDecodeError as exc:
        raise _reject("file", "CSV must use UTF-8 encoding, optionally with a UTF-8 BOM.") from exc

    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    try:
        headers = next(reader, None)
        if headers is None:
            raise _reject("schema", "A CSV header is required.", row=1)
        # Check the header before reading records; Pandas must not rename duplicates.
        validate_records(pd.DataFrame(columns=headers), config)
        rows: list[list[str]] = []
        for number, row in enumerate(reader, start=2):
            if len(rows) >= config.uploads.max_rows:
                raise _reject("records", f"Maximum of {config.uploads.max_rows:,} records exceeded.", number)
            if len(row) != len(headers):
                raise _reject("schema", "Record field count does not match the CSV header.", number)
            rows.append(row)
    except csv.Error as exc:
        raise _reject("file", "CSV could not be parsed. Check quoting, delimiters and field lengths.") from exc

    return validate_records(pd.DataFrame(rows, columns=headers, dtype="string"), config)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate a synthetic merchant operations CSV without calculating KPIs.")
    parser.add_argument("path", type=Path, nargs="?", default=DEFAULT_DATA_PATH, help="CSV path (defaults to the bundled sample)")
    parser.add_argument("--config", type=Path, help="Optional business-rules TOML path")
    args = parser.parse_args(argv)
    try:
        frame = load_csv(args.path, load_config(args.config))
    except (ConfigurationError, DatasetValidationError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(f"Validated {len(frame):,} records.")
    print("Columns: " + ", ".join(COLUMNS))
    if frame.empty:
        print("Receipt range (UTC): none; valid header-only dataset.")
    else:
        print(f"Receipt range (UTC): {frame['received_at'].min().isoformat()} through {frame['received_at'].max().isoformat()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
