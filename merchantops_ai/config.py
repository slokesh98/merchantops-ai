"""Load the application's business rules without a UI dependency."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from types import MappingProxyType
from typing import Any
import tomllib


DEFAULT_CONFIG_PATH = Path(__file__).resolve().parents[1] / "config" / "business_rules.toml"


class ConfigurationError(ValueError):
    """The configuration cannot be read or does not satisfy its contract."""


@dataclass(frozen=True)
class ErrorDefinition:
    category: str
    stage: str


@dataclass(frozen=True)
class GeneratorConfig:
    records: int
    seed: int
    start_date: date
    end_date: date


@dataclass(frozen=True)
class UploadConfig:
    max_bytes: int
    max_rows: int


@dataclass(frozen=True)
class AppConfig:
    regions: Mapping[str, tuple[str, ...]]
    operations: tuple[str, ...]
    channels: tuple[str, ...]
    statuses: tuple[str, ...]
    error_categories: tuple[str, ...]
    failure_stages: tuple[str, ...]
    sla_thresholds_ms: Mapping[str, Mapping[str, int]]
    errors: Mapping[str, ErrorDefinition]
    generator: GeneratorConfig
    uploads: UploadConfig

    @property
    def countries(self) -> tuple[str, ...]:
        return tuple(country for countries in self.regions.values() for country in countries)


def _table(value: Any, name: str) -> dict[str, Any]:
    if not isinstance(value, dict) or not value:
        raise ConfigurationError(f"{name} must be a nonempty TOML table.")
    if any(not key or key != key.strip() for key in value):
        raise ConfigurationError(f"{name} contains an empty or whitespace-padded key.")
    return value


def _keys(table: Mapping[str, Any], expected: set[str], name: str) -> None:
    missing = expected - table.keys()
    unexpected = table.keys() - expected
    if missing:
        raise ConfigurationError(f"{name} is missing: {', '.join(sorted(missing))}.")
    if unexpected:
        raise ConfigurationError(f"{name} has unsupported keys: {', '.join(sorted(unexpected))}.")


def _strings(value: Any, name: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not value:
        raise ConfigurationError(f"{name} must be a nonempty list of strings.")
    if any(not isinstance(item, str) or not item or item != item.strip() for item in value):
        raise ConfigurationError(f"{name} must contain nonempty strings without surrounding whitespace.")
    if len(set(value)) != len(value):
        raise ConfigurationError(f"{name} must not contain duplicate values.")
    return tuple(value)


def _integer(value: Any, name: str, minimum: int = 1) -> int:
    # bool is a subclass of int, but is not a valid numeric business setting.
    if type(value) is not int or value < minimum:
        raise ConfigurationError(f"{name} must be an integer greater than or equal to {minimum}.")
    return value


def load_config(path: Path | None = None) -> AppConfig:
    """Read and validate a TOML file, returning immutable configuration.

    The default path is relative to this module, independent of the process's
    working directory. Invalid input never falls back to built-in defaults.
    """
    config_path = DEFAULT_CONFIG_PATH if path is None else Path(path)
    try:
        with config_path.open("rb") as source:
            raw = tomllib.load(source)
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise ConfigurationError(f"Cannot load configuration from {config_path}: {exc}") from exc

    _keys(raw, {
        "regions", "operations", "channels", "statuses", "error_categories",
        "failure_stages", "sla_thresholds_ms", "errors", "generator", "uploads",
    }, "configuration")

    operations = _strings(raw["operations"], "operations")
    channels = _strings(raw["channels"], "channels")
    statuses = _strings(raw["statuses"], "statuses")
    if set(statuses) != {"SUCCESS", "FAILED"}:
        raise ConfigurationError("statuses must contain only SUCCESS and FAILED in Phase 1.")
    categories = _strings(raw["error_categories"], "error_categories")
    stages = _strings(raw["failure_stages"], "failure_stages")

    region_table = _table(raw["regions"], "regions")
    regions = {
        region: _strings(countries, f"regions.{region}")
        for region, countries in region_table.items()
    }
    countries = [country for region_countries in regions.values() for country in region_countries]
    if any(len(country) != 2 or not country.isascii() or not country.isalpha()
           or not country.isupper() for country in countries):
        raise ConfigurationError("Country codes must be uppercase two-letter codes, such as US or CA.")
    if len(set(countries)) != len(countries):
        raise ConfigurationError("A country cannot belong to more than one configured region.")

    sla_table = _table(raw["sla_thresholds_ms"], "sla_thresholds_ms")
    _keys(sla_table, set(countries), "sla_thresholds_ms")
    thresholds: dict[str, Mapping[str, int]] = {}
    for country, values in sla_table.items():
        country_rules = _table(values, f"sla_thresholds_ms.{country}")
        _keys(country_rules, set(operations), f"sla_thresholds_ms.{country}")
        thresholds[country] = MappingProxyType({
            operation: _integer(value, f"sla_thresholds_ms.{country}.{operation}")
            for operation, value in country_rules.items()
        })

    errors: dict[str, ErrorDefinition] = {}
    for code, values in _table(raw["errors"], "errors").items():
        error = _table(values, f"errors.{code}")
        _keys(error, {"category", "stage"}, f"errors.{code}")
        if error["category"] not in categories:
            raise ConfigurationError(f"errors.{code}.category is not in error_categories.")
        if error["stage"] not in stages:
            raise ConfigurationError(f"errors.{code}.stage is not in failure_stages.")
        errors[code] = ErrorDefinition(error["category"], error["stage"])

    generation = _table(raw["generator"], "generator")
    _keys(generation, {"records", "seed", "start_date", "end_date"}, "generator")
    for field in ("start_date", "end_date"):
        if type(generation[field]) is not date:
            raise ConfigurationError(f"generator.{field} must be a TOML date: YYYY-MM-DD.")
    if generation["end_date"] < generation["start_date"]:
        raise ConfigurationError("generator.end_date cannot precede generator.start_date.")
    generator = GeneratorConfig(
        records=_integer(generation["records"], "generator.records"),
        seed=_integer(generation["seed"], "generator.seed", minimum=0),
        start_date=generation["start_date"],
        end_date=generation["end_date"],
    )

    upload_table = _table(raw["uploads"], "uploads")
    _keys(upload_table, {"max_bytes", "max_rows"}, "uploads")
    uploads = UploadConfig(
        max_bytes=_integer(upload_table["max_bytes"], "uploads.max_bytes"),
        max_rows=_integer(upload_table["max_rows"], "uploads.max_rows"),
    )

    return AppConfig(
        regions=MappingProxyType(regions),
        operations=operations,
        channels=channels,
        statuses=statuses,
        error_categories=categories,
        failure_stages=stages,
        sla_thresholds_ms=MappingProxyType(thresholds),
        errors=MappingProxyType(errors),
        generator=generator,
        uploads=uploads,
    )
