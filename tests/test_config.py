"""Configuration contract tests; no UI, network or generated dataset required."""

from dataclasses import FrozenInstanceError
from datetime import date
from pathlib import Path

import pytest

from merchantops_ai.config import ConfigurationError, DEFAULT_CONFIG_PATH, load_config


@pytest.fixture
def config_text() -> str:
    return DEFAULT_CONFIG_PATH.read_text(encoding="utf-8")


def write_config(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "business_rules.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_default_configuration_loads_from_another_directory(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    config = load_config()
    assert config.regions == {"NA": ("US", "CA")}
    assert config.countries == ("US", "CA")
    assert config.operations == ("CREATE", "MODIFY")
    assert config.statuses == ("SUCCESS", "FAILED")
    assert config.sla_thresholds_ms["US"] == {"CREATE": 30000, "MODIFY": 15000}
    assert config.sla_thresholds_ms["CA"] == {"CREATE": 30000, "MODIFY": 15000}
    assert config.generator.records == 10000
    assert config.generator.seed == 42
    assert config.generator.start_date == date(2026, 9, 1)
    assert config.generator.end_date == date(2026, 11, 30)
    assert config.uploads.max_bytes == 10 * 1024 * 1024
    assert config.uploads.max_rows == 100000


def test_loaded_configuration_cannot_be_mutated():
    config = load_config()
    with pytest.raises(TypeError):
        config.sla_thresholds_ms["US"]["CREATE"] = 1
    with pytest.raises(TypeError):
        config.regions["NA"] = ("MX",)
    with pytest.raises(FrozenInstanceError):
        config.generator.seed = 1


@pytest.mark.parametrize(("old", "new", "message"), [
    ('operations = ["CREATE", "MODIFY"]', '', "missing: operations"),
    ('channels = ["API", "PORTAL", "BATCH"]', 'channels = []', "channels must be a nonempty list"),
    ('channels = ["API", "PORTAL", "BATCH"]', 'channels = ["API", "API"]', "duplicate values"),
    ('channels = ["API", "PORTAL", "BATCH"]', 'channels = [" API"]', "surrounding whitespace"),
    ('statuses = ["SUCCESS", "FAILED"]', 'statuses = ["SUCCESS", "PENDING"]', "only SUCCESS and FAILED"),
    ('NA = ["US", "CA"]', 'NA = ["US", "CA"]\nOTHER = ["US"]', "more than one configured region"),
    ('NA = ["US", "CA"]', 'NA = ["US", "ca"]', "uppercase two-letter"),
    ('[sla_thresholds_ms.CA]', '[sla_thresholds_ms.MX]', "missing: CA"),
    ('CREATE = 30000', 'TYPO = 30000', "missing: CREATE"),
    ('CREATE = 30000', 'CREATE = 0', "greater than or equal to 1"),
    ('CREATE = 30000', 'CREATE = true', "must be an integer"),
    ('CREATE = 30000', 'CREATE = 30000.5', "must be an integer"),
    ('category = "DEPENDENCY"', 'category = "UNKNOWN"', "not in error_categories"),
    ('stage = "DOWNSTREAM"', 'stage = "UNKNOWN"', "not in failure_stages"),
    ('end_date = 2026-11-30', 'end_date = 2026-08-31', "cannot precede"),
    ('start_date = 2026-09-01', 'start_date = "2026-09-01"', "must be a TOML date"),
    ('records = 10000', 'records = -1', "generator.records must be an integer"),
    ('seed = 42', 'seed = true', "generator.seed must be an integer"),
    ('max_bytes = 10485760', 'max_bytes = 0', "uploads.max_bytes must be an integer"),
    ('max_rows = 100000', 'max_rows = true', "uploads.max_rows must be an integer"),
])
def test_invalid_settings_are_rejected(tmp_path, config_text, old, new, message):
    assert old in config_text
    path = write_config(tmp_path, config_text.replace(old, new, 1))
    with pytest.raises(ConfigurationError, match=message):
        load_config(path)


def test_typo_in_root_setting_is_not_ignored(tmp_path, config_text):
    path = write_config(tmp_path, 'unrecognized_setting = 123\n' + config_text)
    with pytest.raises(ConfigurationError, match="unsupported keys: unrecognized_setting"):
        load_config(path)


def test_sla_for_unconfigured_country_is_rejected(tmp_path, config_text):
    text = config_text + '\n[sla_thresholds_ms.MX]\nCREATE = 30000\nMODIFY = 15000\n'
    with pytest.raises(ConfigurationError, match="unsupported keys: MX"):
        load_config(write_config(tmp_path, text))


def test_valid_explicit_configuration_can_change_threshold(tmp_path, config_text):
    path = write_config(tmp_path, config_text.replace('CREATE = 30000', 'CREATE = 45000', 1))
    config = load_config(path)
    assert config.sla_thresholds_ms["US"]["CREATE"] == 45000
    assert config.sla_thresholds_ms["CA"]["CREATE"] == 30000


def test_zero_seed_and_single_day_range_are_valid(tmp_path, config_text):
    text = config_text.replace('seed = 42', 'seed = 0').replace('end_date = 2026-11-30', 'end_date = 2026-09-01')
    config = load_config(write_config(tmp_path, text))
    assert config.generator.seed == 0
    assert config.generator.start_date == config.generator.end_date


@pytest.mark.parametrize("text", ["", "[broken", 'operations = ["CREATE"]\noperations = ["MODIFY"]', "\ufffd"])
def test_empty_or_malformed_toml_has_clear_error(tmp_path, text):
    with pytest.raises(ConfigurationError):
        load_config(write_config(tmp_path, text))


def test_invalid_encoding_has_clear_error(tmp_path):
    path = tmp_path / "bad.toml"
    path.write_bytes(b"\xff\xfe")
    with pytest.raises(ConfigurationError, match="Cannot load configuration"):
        load_config(path)


def test_missing_file_has_clear_error(tmp_path):
    with pytest.raises(ConfigurationError, match="Cannot load configuration"):
        load_config(tmp_path / "missing.toml")
