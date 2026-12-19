"""Plotly presentation of already-filtered analytics summaries.

Builders never filter records or calculate business KPIs. Latency conversion
from milliseconds to seconds is presentation-only; missing values stay gaps.
"""

import pandas as pd
import plotly.graph_objects as go


TEAL = "#087F8C"
NAVY = "#18314B"
CORAL = "#C9544D"
PURPLE = "#7856A6"
PALE_TEAL = "#7DB9C0"

_DIMENSIONS = {"country": "Country", "operation_type": "Operation"}
_FAILURE_DIMENSIONS = {
    "error_code": "Error code",
    "error_category": "Error category",
    "failure_stage": "Failure stage",
}
_METRICS = {
    "total_requests": ("Total requests", "Requests", 1, ",.0f"),
    "success_rate_pct": ("Success rate", "Success rate (%)", 1, ".2f"),
    "p95_latency_ms": ("P95 processing latency", "Latency (seconds)", 1000, ".3f"),
    "sla_compliance_rate_pct": ("Processing-time SLA compliance", "Compliance (%)", 1, ".2f"),
}
_TIME_COLUMNS = ("period_start", "period_end", "is_partial_period")
_PERIOD_HOVER = (
    "Receipt period (UTC): %{x|%Y-%m-%d} to %{customdata[0]}"
    "<br>%{customdata[1]}"
)


def _base(title: str, y_title: str = "", *, empty: str | None = None) -> go.Figure:
    figure = go.Figure()
    figure.update_layout(
        template="plotly_white", title={"text": title, "x": 0, "font": {"size": 18}},
        font={"family": "sans-serif", "color": NAVY, "size": 12},
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        height=350, margin={"l": 12, "r": 20, "t": 75, "b": 48},
        legend={"orientation": "h", "y": 1.15, "x": 0},
        hovermode="x unified", yaxis_title=y_title,
    )
    figure.update_xaxes(showgrid=False, zeroline=False)
    figure.update_yaxes(gridcolor="#E5ECF2", zeroline=False, rangemode="tozero")
    if empty:
        figure.add_annotation(
            text=empty, x=0.5, y=0.5, xref="paper", yref="paper",
            showarrow=False, font={"size": 14, "color": NAVY},
        )
        figure.update_xaxes(visible=False)
        figure.update_yaxes(visible=False)
    return figure


def _check(summary: pd.DataFrame, columns: tuple[str, ...]) -> bool:
    if not isinstance(summary, pd.DataFrame):
        raise ValueError("Charts require an analytics summary DataFrame.")
    if summary.empty:
        return False
    missing = [name for name in columns if name not in summary.columns]
    if missing:
        raise ValueError("Chart summary is missing columns: " + ", ".join(missing))
    return True


def _values(series: pd.Series, divisor: int = 1) -> list[float | None]:
    return [None if pd.isna(value) else float(value) / divisor for value in series]


def _periods(summary: pd.DataFrame) -> tuple[list[str], list[list[str]]]:
    starts = [value.isoformat() for value in summary["period_start"]]
    details = [
        [end.isoformat(), "Partial reporting week" if partial else "Complete reporting period"]
        for end, partial in zip(summary["period_end"], summary["is_partial_period"])
    ]
    return starts, details


def volume_chart(summary: pd.DataFrame, frequency: str = "daily") -> go.Figure:
    """Plot counts, including genuine zero-volume periods and partial weeks."""
    if frequency not in ("daily", "weekly"):
        raise ValueError("Volume frequency must be daily or weekly.")
    title = f"{frequency.title()} request volume"
    if not _check(summary, (*_TIME_COLUMNS, "total_requests")):
        return _base(title, "Requests", empty="No requests in this selection.")
    figure = _base(title, "Requests")
    starts, details = _periods(summary)
    figure.add_trace(go.Bar(
        x=starts, y=summary["total_requests"].tolist(), name="Requests", customdata=details,
        marker_color=[PALE_TEAL if partial else TEAL for partial in summary["is_partial_period"]],
        hovertemplate=_PERIOD_HOVER + "<br>Requests: %{y:,.0f}<extra></extra>",
    ))
    figure.update_xaxes(type="date", title="Receipt date (UTC)" if frequency == "daily" else "Week beginning Monday (UTC)")
    figure.update_yaxes(tickformat=",d")
    return figure


def outcome_chart(summary: pd.DataFrame) -> go.Figure:
    """Plot selected successes and failures without changing their denominator."""
    title = "Success and failure trends"
    if not _check(summary, (*_TIME_COLUMNS, "successful_requests", "failed_requests")):
        return _base(title, "Requests", empty="No requests in this selection.")
    figure = _base(title, "Requests")
    starts, details = _periods(summary)
    for column, name, color in (
        ("successful_requests", "Successful", TEAL), ("failed_requests", "Failed", CORAL),
    ):
        figure.add_trace(go.Scatter(
            x=starts, y=_values(summary[column]), name=name, mode="lines+markers",
            line={"color": color, "width": 2}, marker={"size": 4}, connectgaps=False,
            customdata=details,
            hovertemplate=_PERIOD_HOVER + f"<br>{name}: %{{y:,.0f}}<extra></extra>",
        ))
    figure.update_xaxes(type="date", title="Receipt period start (UTC)")
    figure.update_yaxes(tickformat=",d")
    return figure


def comparison_chart(
    summary: pd.DataFrame, dimension: str, metric: str = "success_rate_pct",
) -> go.Figure:
    """Compare precomputed country/operation metrics; latency is shown in seconds."""
    if dimension not in _DIMENSIONS:
        raise ValueError("Comparison dimension must be country or operation_type.")
    if metric not in _METRICS:
        raise ValueError("Unsupported comparison metric.")
    metric_title, axis_title, divisor, number_format = _METRICS[metric]
    dimension_title = _DIMENSIONS[dimension]
    title = f"{metric_title} by {dimension_title.lower()}"
    if not _check(summary, (dimension, metric)):
        return _base(title, axis_title, empty="No requests in this selection.")
    figure = _base(title, axis_title)
    labels = summary[dimension].tolist()
    colors = {"US": TEAL, "CA": PURPLE, "CREATE": TEAL, "MODIFY": PURPLE}
    suffix = "%" if metric.endswith("_pct") else " s" if divisor == 1000 else ""
    figure.add_trace(go.Bar(
        x=labels, y=_values(summary[metric], divisor), name=metric_title,
        marker_color=[colors.get(label, NAVY) for label in labels],
        hovertemplate=f"{dimension_title}: %{{x}}<br>{metric_title}: %{{y:{number_format}}}{suffix}<extra></extra>",
    ))
    figure.update_xaxes(type="category", title=dimension_title)
    if metric.endswith("_pct"):
        figure.update_yaxes(range=[0, 100], ticksuffix="%")
    return figure


def latency_chart(summary: pd.DataFrame) -> go.Figure:
    """Plot mean and linear P95, retaining undefined no-volume periods as gaps."""
    title = "Processing latency trends"
    if not _check(summary, (*_TIME_COLUMNS, "average_latency_ms", "p95_latency_ms")):
        return _base(title, "Latency (seconds)", empty="No latency observations in this selection.")
    figure = _base(title, "Latency (seconds)")
    starts, details = _periods(summary)
    for column, name, color in (
        ("average_latency_ms", "Average", TEAL), ("p95_latency_ms", "P95", PURPLE),
    ):
        figure.add_trace(go.Scatter(
            x=starts, y=_values(summary[column], 1000), name=name, mode="lines+markers",
            line={"color": color, "width": 2}, marker={"size": 4}, connectgaps=False,
            customdata=details,
            hovertemplate=_PERIOD_HOVER + f"<br>{name}: %{{y:.3f}} s<extra></extra>",
        ))
    figure.update_xaxes(type="date", title="Receipt period start (UTC)")
    return figure


def sla_chart(summary: pd.DataFrame) -> go.Figure:
    """Plot status-independent time compliance as already calculated by analytics."""
    title = "Processing-time SLA compliance"
    if not _check(summary, (*_TIME_COLUMNS, "sla_compliance_rate_pct")):
        return _base(title, "Compliance (%)", empty="No SLA observations in this selection.")
    figure = _base(title, "Compliance (%)")
    starts, details = _periods(summary)
    figure.add_trace(go.Scatter(
        x=starts, y=_values(summary["sla_compliance_rate_pct"]), name="SLA compliance",
        mode="lines+markers", line={"color": TEAL, "width": 2}, marker={"size": 4},
        connectgaps=False, customdata=details,
        hovertemplate=_PERIOD_HOVER + "<br>Time-SLA compliance: %{y:.2f}%<extra></extra>",
    ))
    figure.update_xaxes(type="date", title="Receipt period start (UTC)")
    figure.update_yaxes(range=[0, 100], ticksuffix="%")
    return figure


def failure_chart(summary: pd.DataFrame, dimension: str) -> go.Figure:
    """Plot failure counts and their share of the selected failed requests."""
    if dimension not in _FAILURE_DIMENSIONS:
        raise ValueError("Failure dimension must be error_code, error_category or failure_stage.")
    dimension_title = _FAILURE_DIMENSIONS[dimension]
    title = f"Failures by {dimension_title.lower()}"
    if not _check(summary, (dimension, "failed_requests", "share_of_failures_pct")):
        return _base(title, empty="No failed requests in this selection.")
    figure = _base(title, dimension_title)
    figure.add_trace(go.Bar(
        x=summary["failed_requests"].tolist(), y=summary[dimension].tolist(),
        orientation="h", name="Failed requests", marker_color=CORAL,
        customdata=[[value] for value in _values(summary["share_of_failures_pct"])],
        hovertemplate=f"{dimension_title}: %{{y}}<br>Failed requests: %{{x:,.0f}}"
        "<br>Share of selected failures: %{customdata[0]:.2f}%<extra></extra>",
    ))
    figure.update_layout(hovermode="closest")
    figure.update_xaxes(title="Failed requests", tickformat=",d")
    figure.update_yaxes(type="category", autorange="reversed")
    return figure
