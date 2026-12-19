"""End-to-end analytics from independent two-record CSV fixtures."""

import json

import pytest

from merchantops_ai.analytics_cli import main
from merchantops_ai.validation import COLUMNS


@pytest.fixture
def sample_path(csv_bytes, tmp_path):
    path = tmp_path / "sample.csv"
    path.write_bytes(csv_bytes)
    return path


def test_hand_calculated_end_to_end_kpis(sample_path, capsys):
    assert main([str(sample_path)]) == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    report = json.loads(captured.out)
    assert report["kpis"] == {
        "total_requests": 2,
        "successful_requests": 1,
        "failed_requests": 1,
        "success_rate_pct": 50.0,
        "failure_rate_pct": 50.0,
        "average_latency_ms": 13750.0,
        "p95_latency_ms": 14875.0,
        "sla_compliance_rate_pct": 100.0,
    }
    assert "000042" not in captured.out


def test_same_selection_drives_every_summary(sample_path, capsys):
    assert main([str(sample_path), "--country", "CA", "--status", "FAILED", "--summaries"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["kpis"]["total_requests"] == 1
    assert report["kpis"]["failure_rate_pct"] == 100.0
    assert report["kpis"]["sla_compliance_rate_pct"] == 100.0
    summaries = report["summaries"]
    assert sum(row["total_requests"] for row in summaries["daily"]) == 1
    assert sum(row["total_requests"] for row in summaries["weekly"]) == 1
    assert len(summaries["daily"]) == 2  # Source calendar is not shrunk by country.
    assert summaries["daily"][0]["total_requests"] == 0
    assert summaries["daily"][0]["average_latency_ms"] is None
    assert [row["country"] for row in summaries["by_country"]] == ["CA"]
    assert [row["operation_type"] for row in summaries["by_operation"]] == ["MODIFY"]
    assert summaries["errors_by_code"][0]["failed_requests"] == 1


def test_receipt_date_filter_uses_utc_not_original_offset(sample_path, capsys):
    assert main([str(sample_path), "--start-date", "2026-09-01", "--end-date", "2026-09-01"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["kpis"]["total_requests"] == 1
    assert report["kpis"]["success_rate_pct"] == 100.0
    assert report["kpis"]["average_latency_ms"] == 12500.0


def test_no_matches_produces_null_not_invalid_json_nan(sample_path, capsys):
    assert main([str(sample_path), "--start-date", "2027-01-01", "--end-date", "2027-01-02", "--summaries"]) == 0
    output = capsys.readouterr().out
    report = json.loads(output)
    assert report["kpis"]["total_requests"] == 0
    assert report["kpis"]["success_rate_pct"] is None
    assert len(report["summaries"]["daily"]) == 2
    assert "NaN" not in output


@pytest.mark.parametrize("option", ["--start-date", "--end-date"])
def test_one_sided_empty_selection_still_succeeds(sample_path, capsys, option):
    outside = "2027-01-01" if option == "--start-date" else "2025-01-01"
    assert main([str(sample_path), option, outside, "--summaries"]) == 0
    assert json.loads(capsys.readouterr().out)["kpis"]["total_requests"] == 0


def test_invalid_selection_is_not_silently_ignored(sample_path, capsys):
    assert main([str(sample_path), "--country", "UNKNOWN"]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "Analytics failed" in captured.err
    assert "Traceback" not in captured.err


def test_header_only_input_has_empty_report(tmp_path, capsys):
    path = tmp_path / "empty.csv"
    path.write_text(",".join(COLUMNS) + "\n", encoding="utf-8")
    assert main([str(path), "--summaries"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["kpis"]["total_requests"] == 0
    assert report["summaries"]["daily"] == []
    assert report["summaries"]["errors_by_code"] == []


def test_malformed_date_has_argparse_error(sample_path, capsys):
    with pytest.raises(SystemExit) as error:
        main([str(sample_path), "--start-date", "2026-02-30"])
    assert error.value.code == 2
    assert "YYYY-MM-DD" in capsys.readouterr().err
