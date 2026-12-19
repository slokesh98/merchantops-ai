"""Generator acceptance checks: repeatability, record consistency and safe output."""

from dataclasses import replace
from datetime import datetime
import random

import pandas as pd
import pytest

from merchantops_ai.config import load_config
from merchantops_ai.ingestion import load_csv
from merchantops_ai.synthetic import generate_csv, generate_records, main
from merchantops_ai.validation import COLUMNS


@pytest.fixture
def small_config():
    config = load_config()
    return replace(config, generator=replace(config.generator, records=100))


def test_same_inputs_reproduce_identical_csv_bytes(tmp_path, small_config):
    first = generate_csv(tmp_path / "first.csv", small_config)
    second = generate_csv(tmp_path / "second.csv", small_config)
    assert first.read_bytes() == second.read_bytes()
    assert b"\r\n" not in first.read_bytes()
    assert len(load_csv(first, small_config)) == 100


def test_seed_changes_output_without_modifying_global_random(small_config):
    before = random.getstate()
    first = generate_records(small_config)
    changed = replace(small_config, generator=replace(small_config.generator, seed=7))
    second = generate_records(changed)
    assert not first.equals(second)
    assert random.getstate() == before


@pytest.fixture(scope="module")
def default_records():
    return generate_records()


def test_default_dataset_has_count_unique_ids_and_full_category_coverage(default_records):
    config = load_config()
    assert len(default_records) == 10000
    assert tuple(default_records.columns) == COLUMNS
    assert default_records["request_id"].is_unique
    assert set(default_records["country"]) == {"US", "CA"}
    assert set(default_records["region"]) == {"NA"}
    assert set(default_records["operation_type"]) == {"CREATE", "MODIFY"}
    assert set(default_records["status"]) == {"SUCCESS", "FAILED"}
    assert set(default_records["channel"]) == set(config.channels)
    assert set(default_records.loc[default_records.status == "FAILED", "error_code"]) == set(config.errors)


def test_default_dataset_obeys_chronology_and_error_relationships(default_records):
    config = load_config()
    received = pd.to_datetime(default_records["received_at"], utc=True)
    completed = pd.to_datetime(default_records["completed_at"], utc=True)
    assert received.is_monotonic_increasing
    assert (completed >= received).all()
    assert received.min().date() >= config.generator.start_date
    assert received.max().date() <= config.generator.end_date
    success = default_records[default_records.status == "SUCCESS"]
    assert success["error_code"].eq("").all()
    assert success["failure_stage"].eq("").all()
    for row in default_records[default_records.status == "FAILED"].itertuples():
        assert config.errors[row.error_code].stage == row.failure_stage


def test_merchant_country_and_creation_history_are_consistent(default_records):
    assert default_records.groupby("merchant_id")["country"].nunique().max() == 1
    creations = {
        row.merchant_id: datetime.fromisoformat(row.completed_at)
        for row in default_records.itertuples()
        if row.operation_type == "CREATE" and row.status == "SUCCESS"
    }
    successful_creates = default_records[
        (default_records.operation_type == "CREATE") & (default_records.status == "SUCCESS")
    ]
    assert successful_creates["merchant_id"].is_unique
    new_modifications = default_records[
        (default_records.operation_type == "MODIFY") & default_records.merchant_id.str.contains("-NEW-")
    ]
    assert not new_modifications.empty
    for row in new_modifications.itertuples():
        assert row.merchant_id in creations
        assert creations[row.merchant_id] <= datetime.fromisoformat(row.received_at)


def test_existing_output_requires_explicit_force(tmp_path, small_config):
    target = tmp_path / "data.csv"
    target.write_bytes(b"keep existing file")
    with pytest.raises(FileExistsError, match="--force"):
        generate_csv(target, small_config)
    assert target.read_bytes() == b"keep existing file"
    generate_csv(target, small_config, force=True)
    assert len(load_csv(target, small_config)) == 100
    assert not list(tmp_path.glob(".merchantops-*.tmp"))


def test_invalid_generated_payload_does_not_touch_target(tmp_path, small_config, monkeypatch):
    target = tmp_path / "data.csv"
    target.write_bytes(b"previous valid dataset")

    def reject(*args, **kwargs):
        raise ValueError("test validation rejection")

    monkeypatch.setattr("merchantops_ai.synthetic.load_csv", reject)
    with pytest.raises(ValueError, match="validation rejection"):
        generate_csv(target, small_config, force=True)
    assert target.read_bytes() == b"previous valid dataset"
    assert not list(tmp_path.glob(".merchantops-*.tmp"))


def test_failed_publication_preserves_existing_file_and_cleans_temp(tmp_path, small_config, monkeypatch):
    target = tmp_path / "data.csv"
    target.write_bytes(b"previous valid dataset")

    def refuse_replace(*args):
        raise OSError("simulated filesystem error")

    monkeypatch.setattr("merchantops_ai.synthetic.os.replace", refuse_replace)
    with pytest.raises(OSError, match="simulated filesystem error"):
        generate_csv(target, small_config, force=True)
    assert target.read_bytes() == b"previous valid dataset"
    assert not list(tmp_path.glob(".merchantops-*.tmp"))


def test_single_record_and_single_day_configuration(small_config):
    config = replace(small_config, generator=replace(
        small_config.generator, records=1, end_date=small_config.generator.start_date
    ))
    records = generate_records(config)
    assert len(records) == 1
    assert datetime.fromisoformat(records.iloc[0]["received_at"]).date() == config.generator.start_date


def test_generation_rejects_counts_above_csv_limit_before_allocating(small_config):
    config = replace(small_config, generator=replace(
        small_config.generator, records=small_config.uploads.max_rows + 1
    ))
    with pytest.raises(ValueError, match="CSV row limit"):
        generate_records(config)


def test_latency_patterns_include_fast_validation_and_slow_timeouts(default_records):
    durations = (
        pd.to_datetime(default_records.completed_at, utc=True)
        - pd.to_datetime(default_records.received_at, utc=True)
    ).dt.total_seconds()
    validation_failures = durations[default_records.failure_stage == "VALIDATION"]
    timeout_failures = durations[default_records.error_code == "DOWNSTREAM_TIMEOUT"]
    assert not validation_failures.empty
    assert not timeout_failures.empty
    assert validation_failures.between(0.15, 2.5).all()
    assert timeout_failures.ge(35).all()


def test_cli_existing_output_reports_error_without_traceback(tmp_path, capsys):
    target = tmp_path / "existing.csv"
    target.write_text("unchanged", encoding="utf-8")
    assert main(["--output", str(target)]) == 1
    captured = capsys.readouterr()
    assert "--force" in captured.err
    assert "Traceback" not in captured.err
    assert target.read_text(encoding="utf-8") == "unchanged"
