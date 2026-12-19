"""Dashboard interactions over independently known CSV records.

AppTest cannot operate the browser's file chooser. Upload tests substitute only
that widget's return value, then exercise the real activation button, validation,
session state and rendered dashboard. Browser upload checks remain separate.
"""

from dataclasses import dataclass
from datetime import date
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from merchantops_ai.config import ConfigurationError
from merchantops_ai.ingestion import load_csv as read_csv
from merchantops_ai.validation import COLUMNS, DatasetValidationError

APP_PATH = Path(__file__).resolve().parents[1] / "app.py"
# Allow first imports of native dependencies on slower local machines.
APP_TIMEOUT_SECONDS = 60


def _run() -> AppTest:
    return AppTest.from_file(str(APP_PATH), default_timeout=APP_TIMEOUT_SECONDS).run()


def _metrics(app: AppTest) -> dict[str, str]:
    return {metric.label: metric.value for metric in app.metric}


def _record_tables(app: AppTest):
    return [table.value for table in app.dataframe if "request_id" in table.value.columns]


def _messages(app: AppTest) -> str:
    return "\n".join(
        node.value for group in (app.info, app.warning, app.success, app.error, app.caption, app.markdown)
        for node in group
    )


@pytest.fixture
def small_dataset(monkeypatch, csv_bytes):
    def load_test_csv(source=None, config=None):
        if source is None or isinstance(source, (str, Path)):
            return read_csv(csv_bytes, config)
        return read_csv(source, config)

    monkeypatch.setattr("merchantops_ai.ui.load_csv", load_test_csv)


@dataclass
class UploadedCSV:
    name: str
    content: bytes

    @property
    def size(self) -> int:
        return len(self.content)

    def getvalue(self) -> bytes:
        return self.content


def test_bundled_dashboard_displays_calculated_results() -> None:
    app = _run()

    assert not app.exception
    assert not app.error
    assert app.title[0].value == "MerchantOps AI"
    assert _metrics(app) == {
        "Total requests": "10,000",
        "Successful requests": "9,148",
        "Failed requests": "852",
        "Success rate": "91.48%",
        "Failure rate": "8.52%",
        "Average latency": "10.95 s",
        "P95 latency": "30.96 s",
        "SLA compliance": "93.31%",
    }
    assert [tab.label for tab in app.tabs] == [
        "Overview", "Comparisons", "Failure investigation", "Request records",
    ]
    assert app.get("plotly_chart")
    assert "not implemented yet" not in _messages(app)


def test_hand_calculated_two_record_metrics(small_dataset) -> None:
    app = _run()

    assert not app.exception
    assert _metrics(app) == {
        "Total requests": "2",
        "Successful requests": "1",
        "Failed requests": "1",
        "Success rate": "50.00%",
        "Failure rate": "50.00%",
        "Average latency": "13.75 s",
        "P95 latency": "14.88 s",
        "SLA compliance": "100.00%",
    }


def test_country_operation_status_selection_reaches_all_record_views(small_dataset) -> None:
    app = _run()
    app.multiselect(key="filter_countries").set_value(["CA"])
    app.multiselect(key="filter_operations").set_value(["MODIFY"])
    app.multiselect(key="filter_statuses").set_value(["FAILED"]).run()

    assert not app.exception
    values = _metrics(app)
    assert values["Total requests"] == "1"
    assert values["Failure rate"] == "100.00%"
    # This failed request completed exactly on its processing-time threshold.
    assert values["SLA compliance"] == "100.00%"
    tables = _record_tables(app)
    assert tables
    for table in tables:
        assert table["request_id"].tolist() == ["000002"]
        assert table["country"].tolist() == ["CA"]
        assert table["status"].tolist() == ["FAILED"]


def test_success_filter_does_not_reintroduce_failures(small_dataset) -> None:
    app = _run()
    app.multiselect(key="filter_statuses").set_value(["SUCCESS"]).run()

    assert not app.exception
    assert _metrics(app)["Failed requests"] == "0"
    assert _metrics(app)["Success rate"] == "100.00%"
    assert "no failed" in _messages(app).lower()
    for table in _record_tables(app):
        assert set(table["status"]) <= {"SUCCESS"}


def test_empty_country_selection_is_none_not_all(small_dataset) -> None:
    app = _run()
    app.multiselect(key="filter_countries").set_value([]).run()

    assert not app.exception
    assert not app.error
    values = _metrics(app)
    assert values["Total requests"] == "0"
    assert values["Successful requests"] == "0"
    assert values["Failed requests"] == "0"
    assert all(values[name] == "N/A" for name in (
        "Success rate", "Failure rate", "Average latency", "P95 latency", "SLA compliance",
    ))
    message = _messages(app).lower()
    assert "no records match" in message
    assert all(table.empty for table in _record_tables(app))


def test_date_selection_uses_inclusive_utc_receipt_days(small_dataset) -> None:
    app = _run()
    app.date_input(key="filter_dates").set_value((date(2026, 9, 1), date(2026, 9, 1))).run()

    assert not app.exception
    assert _metrics(app)["Total requests"] == "1"
    assert _metrics(app)["Success rate"] == "100.00%"
    assert _metrics(app)["Average latency"] == "12.50 s"
    for table in _record_tables(app):
        assert set(table["request_id"]) <= {"000001"}


def test_incomplete_date_range_does_not_calculate_stale_metrics(small_dataset) -> None:
    app = _run()
    app.date_input(key="filter_dates").set_value((date(2026, 9, 1),)).run()

    assert not app.exception
    assert not app.metric
    assert "choose both" in _messages(app).lower()


def test_reset_restores_source_calendar_and_all_categories(small_dataset) -> None:
    app = _run()
    app.multiselect(key="filter_countries").set_value(["CA"])
    app.multiselect(key="filter_statuses").set_value(["FAILED"])
    app.date_input(key="filter_dates").set_value((date(2026, 9, 2), date(2026, 9, 2))).run()
    assert _metrics(app)["Total requests"] == "1"

    app.button(key="reset_filters").click().run()

    assert not app.exception
    assert _metrics(app)["Total requests"] == "2"
    assert set(app.multiselect(key="filter_countries").value) == {"US", "CA"}
    assert set(app.multiselect(key="filter_statuses").value) == {"SUCCESS", "FAILED"}
    assert app.date_input(key="filter_dates").value == (date(2026, 9, 1), date(2026, 9, 2))

    # Reset values must reach the browser, not just AppTest's Python state.
    assert app.multiselect(key="filter_countries").proto.set_value
    assert app.multiselect(key="filter_statuses").proto.set_value
    assert app.date_input(key="filter_dates").proto.set_value
    app.radio(key="trend_interval").set_value("Weekly").run()
    assert not app.exception
    assert _metrics(app)["Total requests"] == "2"
    assert set(app.multiselect(key="filter_countries").value) == {"US", "CA"}


def test_bad_configuration_stops_before_business_values(monkeypatch) -> None:
    def reject_configuration():
        raise ConfigurationError("Invalid SLA configuration")

    monkeypatch.setattr("merchantops_ai.ui.load_config", reject_configuration)
    app = _run()

    assert not app.exception
    assert "configuration could not be loaded" in _messages(app).lower()
    assert not app.metric
    assert not app.get("plotly_chart")


def test_invalid_bundled_data_does_not_render_analytics(monkeypatch) -> None:
    def reject_dataset(*args, **kwargs):
        raise DatasetValidationError("CSV cannot be read.")

    monkeypatch.setattr("merchantops_ai.ui.load_csv", reject_dataset)
    app = _run()

    assert not app.exception
    assert app.error
    assert not app.metric
    assert not app.get("plotly_chart")


def test_header_only_source_has_explicit_empty_state(monkeypatch) -> None:
    def load_empty_dataset(*args, config=None, **kwargs):
        return read_csv((",".join(COLUMNS) + "\n").encode(), config)

    monkeypatch.setattr("merchantops_ai.ui.load_csv", load_empty_dataset)
    app = _run()

    assert not app.exception
    assert not app.error
    assert _metrics(app)["Total requests"] == "0"
    assert _metrics(app)["P95 latency"] == "N/A"
    assert "no operation records" in _messages(app).lower()


def test_upload_requires_activation_and_can_return_to_bundled(monkeypatch, csv_bytes) -> None:
    upload = UploadedCSV("two-requests.csv", csv_bytes)
    monkeypatch.setattr("streamlit.file_uploader", lambda *args, **kwargs: upload)
    app = _run()
    assert _metrics(app)["Total requests"] == "10,000"

    app.button(key="activate_upload").click().run()
    assert not app.exception
    assert not app.error
    assert _metrics(app)["Total requests"] == "2"
    assert app.session_state["active_upload"]["content"] == csv_bytes
    assert "two-requests.csv" in _messages(app)
    assert app.date_input(key="filter_dates").value == (date(2026, 9, 1), date(2026, 9, 2))

    app.multiselect(key="filter_countries").set_value(["CA"]).run()
    app.button(key="use_bundled").click().run()
    assert not app.exception
    assert _metrics(app)["Total requests"] == "10,000"
    assert "active_upload" not in app.session_state or app.session_state["active_upload"] is None


def test_invalid_replacement_keeps_previous_dataset_and_filter(monkeypatch, csv_bytes) -> None:
    current = [UploadedCSV("accepted.csv", csv_bytes)]
    monkeypatch.setattr("streamlit.file_uploader", lambda *args, **kwargs: current[0])
    app = _run()
    app.button(key="activate_upload").click().run()
    app.multiselect(key="filter_countries").set_value(["CA"]).run()
    assert _metrics(app)["Total requests"] == "1"

    # A valid prefix followed by a malformed record must not partially replace it.
    current[0] = UploadedCSV("rejected.csv", csv_bytes + b"bad,row\n")
    app.button(key="activate_upload").click().run()

    assert not app.exception
    assert app.error
    assert app.session_state["active_upload"]["name"] == "accepted.csv"
    assert app.session_state["active_upload"]["content"] == csv_bytes
    assert _metrics(app)["Total requests"] == "1"
    assert app.multiselect(key="filter_countries").value == ["CA"]
    message = _messages(app).lower()
    assert "rejected" in message
    assert "accepted.csv" in message
    assert "active" in message
    # Rejection must remain explicit on later interactions, not just the click.
    app.run()
    assert app.error
    assert "accepted.csv" in _messages(app)


@pytest.mark.parametrize("content", [b"", b"request_id,unknown_column\n1,2\n"])
def test_invalid_first_upload_retains_bundled_source(monkeypatch, content) -> None:
    upload = UploadedCSV("invalid.csv", content)
    monkeypatch.setattr("streamlit.file_uploader", lambda *args, **kwargs: upload)
    app = _run()
    app.button(key="activate_upload").click().run()

    assert not app.exception
    assert app.error
    assert _metrics(app)["Total requests"] == "10,000"
    assert "bundled" in _messages(app).lower()
    assert "active" in _messages(app).lower()


def test_header_only_upload_is_valid_and_does_not_retain_old_metrics(monkeypatch) -> None:
    upload = UploadedCSV("empty.csv", (",".join(COLUMNS) + "\n").encode())
    monkeypatch.setattr("streamlit.file_uploader", lambda *args, **kwargs: upload)
    app = _run()
    app.button(key="activate_upload").click().run()

    assert not app.exception
    assert not app.error
    assert _metrics(app)["Total requests"] == "0"
    assert _metrics(app)["SLA compliance"] == "N/A"
    assert "empty.csv" in _messages(app)
    assert "no operation records" in _messages(app).lower()
