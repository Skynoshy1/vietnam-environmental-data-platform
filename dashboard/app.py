"""Read-only Streamlit monitoring dashboard (light SaaS analytics UI)."""

from __future__ import annotations

import sys
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from dashboard.data_loader import load_dashboard_data

METRIC_LABELS = {
    "temp_avg_c": "Avg Temperature (°C)",
    "temp_max_c": "Max Temperature (°C)",
    "temp_min_c": "Min Temperature (°C)",
    "humidity_avg_pct": "Avg Relative Humidity (%)",
    "precipitation_sum_mm": "Daily Precipitation Sum (mm)",
    "wind_speed_avg_kmh": "Avg Wind Speed (km/h)",
    "pressure_avg_hpa": "Avg Surface Pressure (hPa)",
    "cloud_cover_avg_pct": "Avg Cloud Cover (%)",
    "shortwave_radiation_avg_wm2": "Avg Shortwave Radiation (W/m²)",
}

METRIC_UNITS = {
    "temp_avg_c": "°C",
    "temp_max_c": "°C",
    "temp_min_c": "°C",
    "humidity_avg_pct": "%",
    "precipitation_sum_mm": "mm",
    "wind_speed_avg_kmh": "km/h",
    "pressure_avg_hpa": "hPa",
    "cloud_cover_avg_pct": "%",
    "shortwave_radiation_avg_wm2": "W/m²",
}

CITY_COLORS = ["#4F46E5", "#0EA5E9", "#10B981"]

CUSTOM_CSS = """
<style>
  .stApp {
    background-color: #F8FAFC;
    color: #0F172A;
  }
  header[data-testid="stHeader"] {
    background: transparent;
  }
  #MainMenu, footer {
    visibility: hidden;
  }
  .block-container {
    padding-top: 1.5rem;
    padding-bottom: 2rem;
    max-width: 1280px;
  }
  .saas-header {
    background: #FFFFFF;
    border: 1px solid #E2E8F0;
    border-radius: 16px;
    padding: 18px 22px;
    box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
    display: flex;
    align-items: center;
    justify-content: space-between;
    margin-bottom: 16px;
  }
  .saas-header-left {
    display: flex;
    align-items: center;
    gap: 14px;
  }
  .saas-brand-badge {
    width: 44px;
    height: 44px;
    border-radius: 12px;
    background: #EEF2FF;
    color: #4F46E5;
    display: flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
  }
  .saas-title {
    font-size: 1.6rem;
    font-weight: 700;
    color: #0F172A;
    margin: 0;
    line-height: 1.2;
  }
  .saas-subtitle {
    font-size: 0.82rem;
    color: #64748B;
    margin-top: 3px;
    display: flex;
    align-items: center;
    gap: 6px;
  }
  .status-dot {
    width: 8px;
    height: 8px;
    border-radius: 50%;
    background: #10B981;
    display: inline-block;
  }
  .kpi-card {
    background: #FFFFFF;
    border: 1px solid #E2E8F0;
    border-radius: 14px;
    padding: 18px 20px;
    box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    min-height: 108px;
  }
  .kpi-label {
    font-size: 0.78rem;
    font-weight: 600;
    color: #64748B;
    margin-bottom: 6px;
  }
  .kpi-value {
    font-size: 1.45rem;
    font-weight: 700;
    color: #0F172A;
    line-height: 1.15;
    white-space: nowrap;
  }
  .kpi-sub {
    font-size: 0.76rem;
    color: #64748B;
    margin-top: 6px;
    line-height: 1.25;
  }
  .kpi-icon {
    width: 44px;
    height: 44px;
    border-radius: 12px;
    display: flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
  }
  .card-title {
    font-size: 1rem;
    font-weight: 700;
    color: #0F172A;
    margin: 0;
  }
  .card-sub {
    font-size: 0.8rem;
    color: #64748B;
    margin-top: 2px;
    margin-bottom: 10px;
  }
  .city-status-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 12px 0;
    border-bottom: 1px solid #F1F5F9;
    gap: 10px;
  }
  .city-status-row:last-child {
    border-bottom: none;
  }
  .pill {
    font-size: 0.72rem;
    font-weight: 700;
    padding: 3px 10px;
    border-radius: 999px;
    white-space: nowrap;
  }
  .pill-pass {
    background: #ECFDF5;
    color: #047857;
    border: 1px solid #A7F3D0;
  }
  .pill-warn {
    background: #FFFBEB;
    color: #B45309;
    border: 1px solid #FDE68A;
  }
  div[data-testid="stVerticalBlockBorderWrapper"] {
    background: #FFFFFF;
    border: 1px solid #E2E8F0;
    border-radius: 14px;
    box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
  }
  div[data-testid="stTabs"] button[role="tab"] {
    font-weight: 600;
    color: #64748B;
    padding: 0.6rem 1rem;
  }
  div[data-testid="stTabs"] button[aria-selected="true"] {
    color: #4F46E5;
  }
</style>
"""


def _kpi_card(
    label: str,
    value: str,
    subtitle: str,
    bg_hex: str,
    fg_hex: str,
    svg_path: str,
) -> str:
    return (
        '<div class="kpi-card">'
        f'<div><div class="kpi-label">{label}</div>'
        f'<div class="kpi-value">{value}</div>'
        f'<div class="kpi-sub">{subtitle}</div></div>'
        f'<div class="kpi-icon" style="background:{bg_hex}; color:{fg_hex};">'
        '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" '
        'stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">'
        f'{svg_path}</svg></div></div>'
    )


def main() -> None:
    st.set_page_config(
        page_title="Vietnam Environmental Data Platform",
        layout="wide",
    )
    st.markdown(CUSTOM_CSS, unsafe_allow_html=True)

    # Top header card (clean, no yellow badges or internal IDs)
    st.markdown(
        '<div class="saas-header">'
        '<div class="saas-header-left">'
        '<div class="saas-brand-badge">'
        '<svg width="24" height="24" viewBox="0 0 24 24" fill="none" '
        'stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M12 2L2 7l10 5 10-5-10-5z"/>'
        '<path d="M2 17l10 5 10-5"/>'
        '<path d="M2 12l10 5 10-5"/>'
        '</svg></div>'
        '<div>'
        '<div class="saas-title">Vietnam Environmental Data Platform</div>'
        '</div></div></div>',
        unsafe_allow_html=True,
    )

    data = load_dashboard_data()
    if not data["ok"]:
        st.error(data["error"])
        st.stop()

    daily_df: pd.DataFrame = data["daily_weather"].copy()
    summary_df: pd.DataFrame = data["city_summary"].copy()
    locations_df: pd.DataFrame = data["locations"].copy()
    daily_df["weather_date"] = pd.to_datetime(daily_df["weather_date"]).dt.date

    # Compact filter strip directly under header
    with st.container(border=True):
        f1, f2, f3 = st.columns([1.4, 1.0, 1.2])
        available_cities = sorted(daily_df["city"].unique().tolist())
        with f1:
            selected_cities = st.multiselect(
                "Cities",
                options=available_cities,
                default=available_cities,
            )
        min_date = daily_df["weather_date"].min()
        max_date = daily_df["weather_date"].max()
        with f2:
            date_range = st.date_input(
                "Date range",
                value=(min_date, max_date),
                min_value=min_date,
                max_value=max_date,
            )
        available_metrics = [c for c in METRIC_LABELS if c in daily_df.columns]
        with f3:
            selected_metric = st.selectbox(
                "Weather metric",
                options=available_metrics,
                format_func=lambda col: METRIC_LABELS.get(col, col),
            )

    if not selected_cities:
        st.warning("Select at least one city in the filter strip above.")
        st.stop()

    if isinstance(date_range, tuple) and len(date_range) == 2:
        start_date, end_date = date_range
    else:
        start_date = end_date = min_date

    filtered_daily = daily_df[
        daily_df["city"].isin(selected_cities)
        & (daily_df["weather_date"] >= start_date)
        & (daily_df["weather_date"] <= end_date)
    ]
    filtered_summary = summary_df[summary_df["city"].isin(selected_cities)]
    filtered_locations = locations_df[locations_df["city"].isin(selected_cities)]

    # 4 custom white KPI cards (human-readable labels, no internal IDs)
    selected_city_names = " · ".join(sorted(selected_cities))
    total_hours = int(filtered_daily["hourly_record_count"].sum())
    total_city_days = int(len(filtered_daily))
    pass_count = int((filtered_locations["dq011_status"] == "PASS").sum())
    warn_count = int((filtered_locations["dq011_status"] == "WARN").sum())

    wm_raw = data["watermark_utc"] or ""
    wm_date = wm_raw[:10] if len(wm_raw) >= 10 else "N/A"
    wm_sub = f"{wm_raw[11:16]} UTC · 48h lookback" if len(wm_raw) >= 16 else "No watermark file"

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        st.markdown(
            _kpi_card(
                "Selected Cities",
                f"{len(selected_cities)}",
                selected_city_names,
                "#EEF2FF",
                "#4F46E5",
                '<path d="M21 10c0 7-9 13-9 13s-9-6-9-13a9 9 0 0 1 18 0z"/><circle cx="12" cy="10" r="3"/>',
            ),
            unsafe_allow_html=True,
        )
    with c2:
        st.markdown(
            _kpi_card(
                "Data Coverage",
                f"{total_city_days} days",
                f"{total_hours:,} hourly records",
                "#E0F2FE",
                "#0284C7",
                '<rect x="3" y="4" width="18" height="18" rx="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/>',
            ),
            unsafe_allow_html=True,
        )
    with c3:
        st.markdown(
            _kpi_card(
                "Coordinate Accuracy",
                f"{pass_count} PASS · {warn_count} WARN",
                "≤10 km / ≤20 km drift threshold",
                "#ECFDF5" if warn_count == 0 else "#FFFBEB",
                "#059669" if warn_count == 0 else "#D97706",
                '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="M9 12l2 2 4-4"/>',
            ),
            unsafe_allow_html=True,
        )
    with c4:
        st.markdown(
            _kpi_card(
                "Latest Data Update",
                wm_date,
                wm_sub,
                "#F1F5F9",
                "#475569",
                '<circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/>',
            ),
            unsafe_allow_html=True,
        )

    # 3 crisp horizontal tabs
    tab_overview, tab_osm, tab_dq = st.tabs(
        ["Overview", "Urban Context (OSM)", "Data Quality & Lineage"]
    )

    with tab_overview:
        metric_label = METRIC_LABELS.get(selected_metric, selected_metric)
        metric_unit = METRIC_UNITS.get(selected_metric, "")
        with st.container(border=True):
            st.markdown(
                f'<div class="card-title">{metric_label}</div>'
                f'<div class="card-sub">Daily comparison across selected Vietnamese cities ({start_date} to {end_date}) — peak value labeled per city</div>',
                unsafe_allow_html=True,
            )
            chart_df = filtered_daily.copy()
            chart_df["weather_date"] = pd.to_datetime(chart_df["weather_date"])

            # Compute peak (maximum) row per city for highlight dot + label
            peak_idx = chart_df.groupby("city")[selected_metric].idxmax()
            peaks_df = chart_df.loc[peak_idx].copy()
            peaks_df["peak_label"] = peaks_df[selected_metric].apply(
                lambda v: f"{v:.1f} {metric_unit}".strip()
            )

            color_scale = alt.Scale(domain=sorted(selected_cities), range=CITY_COLORS)
            base_x = alt.X(
                "weather_date:T",
                title=None,
                axis=alt.Axis(format="%b %d", grid=False, labelColor="#64748B"),
            )
            base_y = alt.Y(
                f"{selected_metric}:Q",
                title=None,
                axis=alt.Axis(gridColor="#E2E8F0", labelColor="#64748B"),
                scale=alt.Scale(padding=14),
            )
            common_tooltip = [
                alt.Tooltip("city:N", title="City"),
                alt.Tooltip("weather_date:T", title="Date", format="%Y-%m-%d"),
                alt.Tooltip(f"{selected_metric}:Q", title=metric_label, format=".2f"),
            ]

            lines = (
                alt.Chart(chart_df)
                .mark_line(strokeWidth=2.5, interpolate="monotone")
                .encode(
                    x=base_x,
                    y=base_y,
                    color=alt.Color(
                        "city:N",
                        scale=color_scale,
                        legend=alt.Legend(orient="top", title=None, labelColor="#334155"),
                    ),
                    tooltip=common_tooltip,
                )
            )
            peak_points = (
                alt.Chart(peaks_df)
                .mark_point(size=90, filled=True, stroke="#FFFFFF", strokeWidth=2)
                .encode(
                    x=base_x,
                    y=base_y,
                    color=alt.Color("city:N", scale=color_scale, legend=None),
                    tooltip=common_tooltip,
                )
            )
            peak_labels = (
                alt.Chart(peaks_df)
                .mark_text(dy=-12, fontWeight="bold", fontSize=11)
                .encode(
                    x=base_x,
                    y=base_y,
                    text="peak_label:N",
                    color=alt.Color("city:N", scale=color_scale, legend=None),
                )
            )

            combined = (
                (lines + peak_points + peak_labels)
                .properties(height=340)
                .configure_view(stroke=None)
                .configure(background="#FFFFFF")
            )
            st.altair_chart(combined, use_container_width=True)

    with tab_osm:
        col_chart, col_status = st.columns([1.45, 1.0])
        with col_chart:
            with st.container(border=True):
                st.markdown(
                    '<div class="card-title">Nearby Tagged OSM Nodes</div>'
                    '<div class="card-sub">amenity, highway, or natural nodes around each Open-Meteo grid point</div>',
                    unsafe_allow_html=True,
                )
                osm_long = filtered_summary.melt(
                    id_vars=["city"],
                    value_vars=["nearby_nodes_5km", "nearby_nodes_10km"],
                    var_name="radius",
                    value_name="node_count",
                )
                osm_long["radius"] = osm_long["radius"].map(
                    {"nearby_nodes_5km": "≤ 5 km", "nearby_nodes_10km": "≤ 10 km"}
                )
                bar_chart = (
                    alt.Chart(osm_long)
                    .mark_bar(cornerRadiusEnd=5, height=18)
                    .encode(
                        y=alt.Y("city:N", title=None, axis=alt.Axis(labelColor="#0F172A", labelFontWeight=600)),
                        x=alt.X("node_count:Q", title="Node count", axis=alt.Axis(gridColor="#E2E8F0", labelColor="#64748B")),
                        color=alt.Color(
                            "radius:N",
                            scale=alt.Scale(domain=["≤ 5 km", "≤ 10 km"], range=["#0EA5E9", "#4F46E5"]),
                            legend=alt.Legend(orient="top", title=None, labelColor="#334155"),
                        ),
                        yOffset="radius:N",
                        tooltip=[
                            alt.Tooltip("city:N", title="City"),
                            alt.Tooltip("radius:N", title="Radius"),
                            alt.Tooltip("node_count:Q", title="Nodes", format=","),
                        ],
                    )
                    .properties(height=250)
                    .configure_view(stroke=None)
                    .configure(background="#FFFFFF")
                )
                st.altair_chart(bar_chart, use_container_width=True)

        with col_status:
            with st.container(border=True):
                st.markdown(
                    '<div class="card-title">Weather Grid Distance Check</div>'
                    '<div class="card-sub">How far the nearest weather data grid point sits from our target city point and the OpenStreetMap city center (PASS &le; 10 km &middot; WARN 10&ndash;20 km).</div>',
                    unsafe_allow_html=True,
                )
                rows_html = []
                for _, row in filtered_summary.sort_values("city").iterrows():
                    status = str(row["dq011_status"])
                    pill_cls = "pill-pass" if status == "PASS" else "pill-warn"
                    rows_html.append(
                        '<div class="city-status-row">'
                        '<div>'
                        f'<div style="font-weight:700; color:#0F172A; font-size:0.9rem;">{row["city"]}</div>'
                        '<div style="font-size:0.78rem; color:#64748B; line-height:1.45;">'
                        f'Target point &rarr; Weather grid: <strong>{row["distance_req_to_open_meteo_km"]:.2f} km</strong><br/>'
                        f'Weather grid &rarr; OSM city center: <strong>{row["distance_open_meteo_to_osm_city_km"]:.2f} km</strong>'
                        '</div></div>'
                        f'<span class="pill {pill_cls}">{status}</span>'
                        '</div>'
                    )
                st.html("".join(rows_html))

    with tab_dq:
        with st.container(border=True):
            st.markdown(
                '<div class="card-title">Coordinate &amp; Model Provenance Table</div>'
                '<div class="card-sub">All 3 coordinate sets preserved distinctly (no snapping). Requested model is shown separately from provider confirmation.</div>',
                unsafe_allow_html=True,
            )
            table_rows = []
            for _, row in filtered_summary.sort_values("city").iterrows():
                req_model = row.get("requested_model") or "—"
                conf_raw = row.get("provider_confirmed_model")
                conf_model = str(conf_raw) if pd.notna(conf_raw) and conf_raw else "unconfirmed"
                table_rows.append(
                    {
                        "City": row["city"],
                        "Target Point (lat, lon)": f"{row['req_lat']:.4f}, {row['req_lon']:.4f}",
                        "Weather Grid (lat, lon)": f"{row['grid_lat']:.2f}, {row['grid_lon']:.2f}",
                        "Map City Center (lat, lon)": f"{row['osm_lat']:.4f}, {row['osm_lon']:.4f}",
                        "Target to Grid (km)": round(float(row["distance_req_to_open_meteo_km"]), 2),
                        "Target to Center (km)": round(float(row["distance_req_to_osm_city_km"]), 2),
                        "Grid to Center (km)": round(float(row["distance_open_meteo_to_osm_city_km"]), 2),
                        "Accuracy Status": row["dq011_status"],
                        "Weather Model (Req / Confirmed)": f"{req_model} / {conf_model}",
                    }
                )
            display_df = pd.DataFrame(table_rows)
            st.dataframe(display_df, use_container_width=True, hide_index=True)


if __name__ == "__main__":
    main()
