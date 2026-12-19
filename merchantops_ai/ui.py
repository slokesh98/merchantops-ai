"""Session-local dashboard; calculations live in independent modules."""

import logging
import math
from pathlib import Path

import pandas as pd
import streamlit as st

from merchantops_ai.analytics import calculate_kpis, error_distribution, summarize_by, time_summary
from merchantops_ai.charts import (
    comparison_chart, failure_chart, latency_chart, outcome_chart, sla_chart, volume_chart,
)
from merchantops_ai.config import AppConfig, ConfigurationError, load_config
from merchantops_ai.filters import FilterError, FilterSpec, apply_filters
from merchantops_ai.ingestion import DEFAULT_DATA_PATH, load_csv
from merchantops_ai.rules import RuleError, enrich_records
from merchantops_ai.validation import DatasetValidationError

logger = logging.getLogger(__name__)
def _filter_defaults(records: pd.DataFrame, config: AppConfig) -> dict:
    start = config.generator.start_date if records.empty else records["received_at"].min().date()
    end = config.generator.end_date if records.empty else records["received_at"].max().date()
    return {
        "filter_dates": (start, end), "filter_countries": list(config.countries),
        "filter_operations": list(config.operations), "filter_statuses": list(config.statuses),
    }


def _reset_filters(records: pd.DataFrame, config: AppConfig) -> None:
    # Explicit assignment sends updated values to existing browser widgets.
    # Deleting keys alone can reset Python state without updating their chips.
    for key, value in _filter_defaults(records, config).items():
        st.session_state[key] = value


def _activate_upload(upload, config: AppConfig) -> bool:
    """Publish session state only after the entire candidate passes validation."""
    if upload is None:
        st.session_state["upload_error"] = "Choose a synthetic CSV before activating it."
        return False
    content = upload.getvalue()
    try:
        candidate = load_csv(content, config)
        enrich_records(candidate, config)
    except (DatasetValidationError, RuleError) as exc:
        st.session_state["upload_error"] = f"Upload rejected. {exc}"
        logger.warning("Uploaded dataset rejected by validation.")
        return False
    st.session_state["active_upload"] = {"name": Path(upload.name).name, "content": content}
    st.session_state.pop("upload_error", None)
    _reset_filters(candidate, config)
    return True


def _dataset_controls(config: AppConfig) -> None:
    st.header("Data source")
    st.caption("Synthetic data only. Uploads stay in this browser session and are not saved to disk.")
    upload = st.file_uploader(
        "Choose a synthetic CSV", type=["csv"], key="uploaded_csv",
        max_upload_size=max(1, math.ceil(config.uploads.max_bytes / (1024 * 1024))),
        help="Select a file, then activate it. All records must pass the schema and business-rule checks.",
    )
    st.caption(
        f"Limit: {config.uploads.max_bytes / (1024 * 1024):g} MiB · "
        f"{config.uploads.max_rows:,} records."
    )
    if st.button("Use uploaded CSV", key="activate_upload", width="stretch"):
        _activate_upload(upload, config)
    if st.button("Use bundled sample", key="use_bundled", width="stretch"):
        st.session_state.pop("active_upload", None)
        st.session_state.pop("upload_error", None)
        st.session_state["reset_filters_pending"] = True


def _filters(records: pd.DataFrame, config: AppConfig) -> FilterSpec:
    st.header("Shared filters")
    st.caption("Applies to every metric, chart and table. Dates use receipt time in UTC.")
    if st.button("Reset filters", key="reset_filters", width="stretch"):
        _reset_filters(records, config)
    for key, value in _filter_defaults(records, config).items():
        if key not in st.session_state:
            st.session_state[key] = value
    start = config.generator.start_date if records.empty else records["received_at"].min().date()
    end = config.generator.end_date if records.empty else records["received_at"].max().date()
    dates = st.date_input(
        "Receipt date range (UTC)", min_value=start, max_value=end,
        key="filter_dates", format="YYYY-MM-DD",
    )
    countries = st.multiselect("Country", config.countries, key="filter_countries")
    operations = st.multiselect("Operation", config.operations, key="filter_operations")
    statuses = st.multiselect("Request status", config.statuses, key="filter_statuses")
    st.caption("Clearing a list selects no records. Reset filters restores the full dataset.")
    if len(dates) != 2:
        st.info("Choose both a start and an end date to display the dashboard.")
        st.stop()
    return FilterSpec(dates[0], dates[1], tuple(countries), tuple(operations), tuple(statuses))


def _metrics(selected: pd.DataFrame) -> None:
    kpis = calculate_kpis(selected)

    def percent(value):
        return "N/A" if value is None else f"{value:.2f}%"

    def seconds(value):
        return "N/A" if value is None else f"{value / 1000:.2f} s"

    values = [
        ("Total requests", f"{kpis.total_requests:,}", "Unique terminal requests in the shared selection."),
        ("Successful requests", f"{kpis.successful_requests:,}", "Selected requests with a SUCCESS outcome."),
        ("Failed requests", f"{kpis.failed_requests:,}", "Selected requests with a FAILED outcome."),
        ("Success rate", percent(kpis.success_rate_pct), "Successful / all selected requests."),
        ("Failure rate", percent(kpis.failure_rate_pct), "Failed / all selected requests."),
        ("Average latency", seconds(kpis.average_latency_ms), "Mean completion minus receipt time, including failures."),
        ("P95 latency", seconds(kpis.p95_latency_ms), "Linear-interpolation 95th percentile, including failures."),
        ("SLA compliance", percent(kpis.sla_compliance_rate_pct), "Latency at or below the configured threshold, regardless of outcome."),
    ]
    for offset in (0, 4):
        for column, (label, value, help_text) in zip(st.columns(4), values[offset:offset + 4]):
            column.metric(label, value, help=help_text, border=True)


def _records_table(frame: pd.DataFrame, key: str) -> None:
    st.dataframe(
        frame.sort_values("received_at", ascending=False), key=key, hide_index=True,
        width="stretch", height=420,
        column_config={
            "request_id": "Request ID", "merchant_id": "Merchant ID", "region": "Region",
            "country": "Country", "operation_type": "Operation", "channel": "Channel",
            "received_at": st.column_config.DatetimeColumn("Received (UTC)", timezone="UTC"),
            "completed_at": st.column_config.DatetimeColumn("Completed (UTC)", timezone="UTC"),
            "status": "Status", "error_code": "Error code", "failure_stage": "Failure stage",
            "error_category": "Error category",
            "processing_latency_ms": st.column_config.NumberColumn("Latency (ms)", format="%.3f"),
            "sla_threshold_ms": st.column_config.NumberColumn("SLA threshold (ms)"),
            "sla_met": st.column_config.CheckboxColumn("Time SLA met"),
        },
    )


def _dashboard(selected: pd.DataFrame, spec: FilterSpec) -> None:
    _metrics(selected)
    st.caption("Latency includes successful and failed requests. Time-SLA compliance does not imply success.")
    if selected.empty:
        st.info("No records match the shared filters. Adjust the selection or reset filters; undefined metrics are N/A.")
    overview, comparisons, failures, records = st.tabs([
        "Overview", "Comparisons", "Failure investigation", "Request records",
    ])
    with overview:
        frequency = st.radio("Trend interval", ["Daily", "Weekly"], horizontal=True, key="trend_interval")
        trend = time_summary(selected, frequency.lower(), spec.start_date, spec.end_date)
        st.caption("Receipt-time cohorts · Weeks start Monday. Partial boundary weeks are identified in chart hover details.")
        left, right = st.columns(2)
        with left:
            st.plotly_chart(volume_chart(trend, frequency.lower()), width="stretch", key="volume")
            st.plotly_chart(latency_chart(trend), width="stretch", key="latency")
        with right:
            st.plotly_chart(outcome_chart(trend), width="stretch", key="outcomes")
            st.plotly_chart(sla_chart(trend), width="stretch", key="sla")
        with st.expander("View trend data"):
            st.dataframe(trend, hide_index=True, width="stretch")
            st.caption("Latency columns in this table are milliseconds; charts show seconds. Missing rates and latencies mean N/A.")
    with comparisons:
        metrics = {
            "Request volume": "total_requests", "Success rate": "success_rate_pct",
            "P95 latency": "p95_latency_ms", "SLA compliance": "sla_compliance_rate_pct",
        }
        choice = st.selectbox("Comparison metric", list(metrics), key="comparison_metric")
        for column, dimension in zip(st.columns(2), ("country", "operation_type")):
            summary = summarize_by(selected, dimension)
            with column:
                st.plotly_chart(comparison_chart(summary, dimension, metrics[choice]), width="stretch", key=f"compare_{dimension}")
                st.dataframe(summary, hide_index=True, width="stretch")
        st.caption("Comparisons use each group's underlying selected requests—not averages of daily rates. Table latency is in milliseconds.")
    with failures:
        failed = selected.loc[selected["status"].eq("FAILED")]
        st.subheader(f"{len(failed):,} failed requests in this selection")
        st.caption("Error shares use selected failures as the denominator. The request-status filter is never overridden.")
        if failed.empty:
            st.info("No failed requests in the current selection.")
        else:
            for column, dimension in zip(st.columns(3), ("error_code", "error_category", "failure_stage")):
                with column:
                    st.plotly_chart(failure_chart(error_distribution(selected, dimension), dimension), width="stretch", key=f"failure_{dimension}")
        _records_table(failed, "failed_records")
    with records:
        st.subheader(f"{len(selected):,} selected requests")
        st.caption("All selected records, most recent receipt first. Sort columns or use the table's search control to investigate a request.")
        _records_table(selected, "request_records")


def render_app() -> None:
    st.set_page_config(page_title="MerchantOps AI", page_icon="📊", layout="wide")
    st.title("MerchantOps AI")
    st.caption("MERCHANT OPERATIONS INTELLIGENCE · NORTH AMERICA · SYNTHETIC DATA")
    try:
        config = load_config()
    except ConfigurationError as exc:
        logger.error("Business configuration could not be loaded: %s", exc)
        st.error("Application configuration could not be loaded. Check the local configuration and server logs.")
        st.stop()
    with st.sidebar:
        _dataset_controls(config)
    upload = st.session_state.get("active_upload")
    source_name = upload["name"] if upload else DEFAULT_DATA_PATH.name
    source_kind = "Uploaded CSV" if upload else "Bundled sample"
    try:
        raw = load_csv(upload["content"], config) if upload else load_csv(config=config)
        enriched = enrich_records(raw, config)
    except (DatasetValidationError, RuleError) as exc:
        logger.warning("Active dataset validation failed.")
        st.error(f"{source_kind} is unavailable or invalid. {exc}")
        st.caption("No analytics are shown. Choose a valid synthetic CSV or restore the bundled sample.")
        st.stop()
    st.caption(f"Active dataset: {source_kind} · {source_name} · {len(raw):,} validated records")
    if "upload_error" in st.session_state:
        st.error(st.session_state["upload_error"])
        st.warning(f"Active dataset unchanged: {source_kind} · {source_name} · {len(raw):,} records.")
    if raw.empty:
        st.warning("The CSV has a valid header but contains no operation records.")
    if st.session_state.pop("reset_filters_pending", False):
        _reset_filters(enriched, config)
    with st.sidebar:
        st.success(f"Active: {source_kind} · {len(raw):,} records")
        spec = _filters(enriched, config)
        with st.expander("Processing-time SLA rules"):
            st.table([
                {"Country": country, "Operation": operation, "Threshold (s)": threshold / 1000}
                for country, operations in config.sla_thresholds_ms.items()
                for operation, threshold in operations.items()
            ])
            st.caption("Illustrative, not contractual. A fast failed request can meet the time SLA.")
    try:
        selected = apply_filters(enriched, spec, config)
    except FilterError as exc:
        st.error(f"Invalid filter selection. {exc} Reset filters to continue.")
        st.stop()
    st.write(
        f"**{spec.start_date.isoformat()} → {spec.end_date.isoformat()} UTC** · "
        f"{', '.join(spec.countries) or 'No countries'} · "
        f"{', '.join(spec.operations) or 'No operations'} · "
        f"{', '.join(spec.statuses) or 'No statuses'}"
    )
    _dashboard(selected, spec)
