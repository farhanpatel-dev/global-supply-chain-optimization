"""Plotly figures shared by the Streamlit app and the PNG export script.

Every function takes already-filtered data and returns a plotly Figure, so the
dashboard and scripts/export_dashboard_plots.py draw identical charts.
"""

from __future__ import annotations

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

BLUE, ORANGE, AQUA, AMBER, VIOLET, GRAY = "#257de0", "#f47230", "#00b894", "#f2a600", "#6a4ce2", "#9c9c9c"
TEXT, MUTED = "#191919", "#666666"
MODE_COLORS = {"Ocean": BLUE, "Air": ORANGE, "Road": AQUA, "Rail": VIOLET}
LABEL_POS = {"Rotterdam": "top left", "Frankfurt": "bottom right", "Toronto": "top center",
             "Newark": "bottom right", "Chicago": "top left", "Los Angeles": "bottom left"}
STATUS_COLORS = {"Understocked": ORANGE, "Healthy": AQUA, "Overstocked": BLUE}
OTIF_TARGET = 0.95
# Lines due after the data cutoff only appear if they arrived early, which biases
# those months upward (see docs/METHODOLOGY.md), so monthly charts stop here.
LAST_MONTH = "2025-12"


def _layout(fig: go.Figure, title: str, height: int = 380, subtitle: str | None = None) -> go.Figure:
    text = f"<b>{title}</b>" + (f"<br><span style='font-size:12px;color:{MUTED}'>{subtitle}</span>" if subtitle else "")
    fig.update_layout(
        title=dict(text=text, x=0, xanchor="left", font=dict(size=16, color=TEXT)),
        height=height, template="plotly_white", font=dict(family="Segoe UI, Arial, sans-serif", color=TEXT),
        margin=dict(l=10, r=20, t=80 if subtitle else 60, b=10),
        legend=dict(orientation="h", yanchor="bottom", y=1.0, xanchor="right", x=1, title=None),
    )
    fig.update_xaxes(showgrid=False, linecolor="#cccccc")
    fig.update_yaxes(gridcolor="#eeeeee", zeroline=False)
    return fig


# ------------------------------------------------------------------ helpers

def scorecard(d: pd.DataFrame, by: list[str], min_lines: int = 50) -> pd.DataFrame:
    """OTIF scorecard with each group's share of all OTIF failures."""
    total_fail = (d["is_otif"] == 0).sum()
    g = d.groupby(by)
    out = g.agg(lines=("shipment_id", "size"), otif=("is_otif", "mean"), on_time=("is_on_time", "mean"),
                in_full=("is_in_full", "mean"), avg_lead=("lead_time_days", "mean")).reset_index()
    out["failures"] = g["is_otif"].apply(lambda x: (x == 0).sum()).to_numpy()
    out["share_of_failures"] = out["failures"] / total_fail if total_fail else 0
    return out[out["lines"] >= min_lines].sort_values("otif")


def failure_reasons(d: pd.DataFrame) -> pd.DataFrame:
    reason = pd.Series("OTIF", index=d.index)
    reason[(d["is_on_time"] == 0) & (d["is_in_full"] == 1)] = "Late only"
    reason[(d["is_on_time"] == 1) & (d["is_in_full"] == 0)] = "Short only"
    reason[(d["is_on_time"] == 0) & (d["is_in_full"] == 0)] = "Late and short"
    r = reason[reason != "OTIF"].value_counts().reindex(["Late only", "Short only", "Late and short"]).fillna(0)
    out = r.rename_axis("reason").reset_index(name="lines")
    out["share"] = out["lines"] / out["lines"].sum()
    return out


# ------------------------------------------------------------------ overview

def otif_trend(d: pd.DataFrame, min_lines: int = 50) -> go.Figure:
    m = d.groupby("year_month").agg(otif=("is_otif", "mean"), on_time=("is_on_time", "mean"),
                                    in_full=("is_in_full", "mean"), lines=("shipment_id", "size")).reset_index()
    m = m[(m["lines"] >= min_lines) & (m["year_month"] <= LAST_MONTH)]
    fig = go.Figure()
    fig.add_scatter(x=m["year_month"], y=m["otif"], name="OTIF", mode="lines+markers",
                    line=dict(color=BLUE, width=2.5), marker=dict(size=7))
    fig.add_scatter(x=m["year_month"], y=m["on_time"], name="On time", line=dict(color=ORANGE, width=2))
    fig.add_scatter(x=m["year_month"], y=m["in_full"], name="In full", line=dict(color=AQUA, width=2))
    fig.add_hline(y=OTIF_TARGET, line_dash="dash", line_color=GRAY, annotation_text="95% target",
                  annotation_position="top left", annotation_font_color=MUTED)
    fig.update_yaxes(tickformat=".0%", range=[0.4, 1.0])
    fig.update_layout(hovermode="x unified")
    return _layout(fig, "OTIF, on-time and in-full by promised month",
                   subtitle="Delivered PO lines; the Q3 2024 dip is the Los Angeles port congestion")


def failure_reasons_bar(d: pd.DataFrame) -> go.Figure:
    r = failure_reasons(d)
    fig = go.Figure(go.Bar(x=r["lines"], y=r["reason"], orientation="h", marker_color=[ORANGE, BLUE, VIOLET],
                           text=[f"{n:,.0f} ({s:.0%})" for n, s in zip(r["lines"], r["share"])],
                           textposition="outside", cliponaxis=False))
    fig.update_yaxes(autorange="reversed", showgrid=False)
    fig.update_xaxes(showticklabels=False, range=[0, r["lines"].max() * 1.25])
    return _layout(fig, "Why lines fail OTIF", height=300, subtitle="Lateness drives most failures")


def lead_time_by_mode(d: pd.DataFrame) -> go.Figure:
    normal = d[d["is_lead_time_outlier"] == 0]
    fig = go.Figure()
    for mode in ["Air", "Road", "Rail", "Ocean"]:
        x = normal.loc[normal["transport_mode"] == mode, "lead_time_days"]
        if len(x):
            fig.add_box(x=x, name=mode, marker_color=MODE_COLORS[mode], boxpoints=False, showlegend=False)
    out = d[d["is_lead_time_outlier"] == 1]
    fig.add_scatter(x=out["lead_time_days"], y=out["transport_mode"], mode="markers", name="Flagged outlier",
                    marker=dict(color=ORANGE, size=6, opacity=0.5, line=dict(width=1, color="white")))
    fig.update_xaxes(title="Lead time, order to delivery (days)", showgrid=True, gridcolor="#eeeeee")
    fig.update_yaxes(showgrid=False)
    return _layout(fig, "Lead time by transport mode", height=340,
                   subtitle="Boxes exclude outliers; dots are outliers flagged within their route (IQR + MAD)")


# ------------------------------------------------------------------ bottlenecks

def supplier_bar(d: pd.DataFrame, top: int = 12) -> go.Figure:
    sup = scorecard(d, ["supplier_id", "supplier_name", "country"]).head(top)
    overall = d["is_otif"].mean()
    labels = sup["supplier_id"] + " · " + sup["country"]
    colors = [ORANGE if v < overall - 0.1 else BLUE for v in sup["otif"]]
    fig = go.Figure(go.Bar(x=sup["otif"], y=labels, orientation="h", marker_color=colors,
                           text=[f"{v:.0%}" for v in sup["otif"]], textposition="outside", cliponaxis=False,
                           customdata=sup[["supplier_name", "lines", "share_of_failures"]],
                           hovertemplate="%{customdata[0]}<br>OTIF %{x:.1%}<br>%{customdata[1]:,} lines"
                                         "<br>%{customdata[2]:.1%} of all failures<extra></extra>"))
    fig.add_vline(x=overall, line_dash="dash", line_color=GRAY, annotation_text=f"company {overall:.0%}",
                  annotation_position="top right", annotation_font_color=MUTED)
    fig.update_xaxes(tickformat=".0%", range=[0, 1], showgrid=True, gridcolor="#eeeeee")
    fig.update_yaxes(autorange="reversed", showgrid=False)
    return _layout(fig, f"{top} lowest-OTIF suppliers", height=420,
                   subtitle="Orange = more than 10 points below the company rate")


def carrier_in_full(d: pd.DataFrame) -> go.Figure:
    c = scorecard(d, ["carrier_name"], min_lines=1)
    c = c[c["carrier_name"] != "Unknown"].sort_values("in_full")
    colors = [ORANGE if i == 0 else BLUE for i in range(len(c))]
    fig = go.Figure(go.Bar(x=c["in_full"], y=c["carrier_name"], orientation="h", marker_color=colors,
                           text=[f"{v:.1%}" for v in c["in_full"]], textposition="outside", cliponaxis=False))
    fig.update_xaxes(tickformat=".0%", range=[0.8, 1.0], showgrid=True, gridcolor="#eeeeee")
    fig.update_yaxes(autorange="reversed", showgrid=False)
    return _layout(fig, "In-full rate by carrier", height=360, subtitle="Share of lines delivered complete")


def dc_month_heatmap(d: pd.DataFrame, mode: str | None = "Ocean") -> go.Figure:
    x = d if mode is None else d[d["transport_mode"] == mode]
    x = x[x["year_month"] <= LAST_MONTH]
    p = x.pivot_table(index="city", columns="year_month", values="is_on_time", aggfunc="mean")
    counts = x.pivot_table(index="city", columns="year_month", values="is_on_time", aggfunc="size")
    p = p.where(counts >= 10)
    p = p.loc[p.mean(axis=1).sort_values().index]
    fig = go.Figure(go.Heatmap(z=p.to_numpy(), x=p.columns, y=p.index, zmin=0, zmax=1,
                               colorscale=[[0, ORANGE], [0.5, "#f7f7f7"], [1, BLUE]],
                               colorbar=dict(title="On time", tickformat=".0%", thickness=12),
                               hovertemplate="%{y} · %{x}<br>On time %{z:.1%}<extra></extra>", xgap=2, ygap=2))
    fig.update_xaxes(showgrid=False, tickangle=-45)
    fig.update_yaxes(showgrid=False)
    label = f"{mode} freight" if mode else "All modes"
    return _layout(fig, "On-time rate by distribution centre and month", height=380,
                   subtitle=f"{label}, by promised month; the orange band is the Los Angeles congestion")


# ------------------------------------------------------------------ map

def route_map(d: pd.DataFrame, routes: pd.DataFrame, warehouses: pd.DataFrame, suppliers: pd.DataFrame,
              color_by: str = "On-time rate") -> go.Figure:
    rv = (d.groupby("route_key").agg(lines=("shipment_id", "size"), on_time=("is_on_time", "mean"),
                                     lead=("lead_time_days", "mean")).reset_index().merge(routes, on="route_key"))
    fig = go.Figure()
    max_lines = max(rv["lines"].max(), 1)
    # Draw the busiest routes last so they sit on top.
    for row in rv.sort_values("lines").itertuples():
        if color_by == "On-time rate":
            color = ORANGE if row.on_time < 0.6 else (AMBER if row.on_time < 0.75 else BLUE)
        else:
            color = MODE_COLORS[row.transport_mode]
        fig.add_trace(go.Scattergeo(
            lon=[row.origin_lon, row.dest_lon], lat=[row.origin_lat, row.dest_lat], mode="lines",
            line=dict(width=0.8 + 5 * row.lines / max_lines, color=color), opacity=0.75, showlegend=False,
            hoverinfo="text",
            text=f"{row.route_name}<br>{row.lines:,} lines · on time {row.on_time:.0%} · {row.lead:.0f} days avg"))
    # Legend entries.
    entries = ([("< 60% on time", ORANGE), ("60-75%", AMBER), ("≥ 75%", BLUE)] if color_by == "On-time rate"
               else list(MODE_COLORS.items()))
    for name, color in entries:
        fig.add_trace(go.Scattergeo(lon=[None], lat=[None], mode="lines", line=dict(color=color, width=4), name=name))
    sp = suppliers.drop_duplicates("origin_port")
    fig.add_trace(go.Scattergeo(lon=sp["longitude"], lat=sp["latitude"], text=sp["origin_port"], mode="markers",
                                marker=dict(size=7, color=MUTED, line=dict(width=1, color="white")),
                                name="Origin port", hoverinfo="text"))
    fig.add_trace(go.Scattergeo(lon=warehouses["longitude"], lat=warehouses["latitude"], text=warehouses["city"],
                                mode="markers+text",
                                textposition=[LABEL_POS.get(c, "top center") for c in warehouses["city"]],
                                textfont=dict(size=11, color=TEXT),
                                marker=dict(size=11, color=TEXT, symbol="square", line=dict(width=1, color="white")),
                                name="Distribution centre", hoverinfo="text"))
    fig.update_geos(projection_type="natural earth", showcountries=True, countrycolor="#dddddd",
                    showland=True, landcolor="#f3f3f3", showocean=True, oceancolor="#ffffff",
                    coastlinecolor="#cccccc", lataxis_range=[-45, 85])
    _layout(fig, "Global shipping routes", height=560,
            subtitle=f"Origin port → distribution centre; line width = PO lines, colour = {color_by.lower()}")
    fig.update_layout(margin=dict(l=0, r=0, t=80, b=0))
    return fig


# ------------------------------------------------------------------ inventory

def turnover_by_category(inv: pd.DataFrame) -> go.Figure:
    weeks = inv["snapshot_date_key"].nunique()
    cat = inv.groupby("category").agg(cogs=("cogs_usd", "sum")).reset_index()
    val = inv.groupby(["category", "snapshot_date_key"])["inventory_value_usd"].sum().groupby("category").mean()
    cat["turnover"] = cat["cogs"] * 52 / weeks / cat["category"].map(val)
    cat = cat.sort_values("turnover")
    fig = go.Figure(go.Bar(x=cat["turnover"], y=cat["category"], orientation="h", marker_color=BLUE,
                           text=[f"{v:.1f}x" for v in cat["turnover"]], textposition="outside", cliponaxis=False))
    fig.update_xaxes(showticklabels=False)
    fig.update_yaxes(showgrid=False)
    return _layout(fig, "Inventory turnover by category", height=330,
                   subtitle="Annualised: COGS × 52 / weeks ÷ average weekly inventory value")


def stockout_by_abc(inv: pd.DataFrame) -> go.Figure:
    s = inv.groupby("abc_class")["is_stockout"].mean().reset_index()
    fig = go.Figure(go.Bar(x=s["abc_class"], y=s["is_stockout"], marker_color=[BLUE, BLUE, ORANGE][: len(s)],
                           text=[f"{v:.2%}" for v in s["is_stockout"]], textposition="outside", cliponaxis=False))
    fig.update_yaxes(tickformat=".1%", rangemode="tozero")
    fig.update_xaxes(title="ABC class")
    return _layout(fig, "Stockout rate by ABC class", height=330, subtitle="Share of SKU-DC-weeks with unmet demand")


def stock_status(pol: pd.DataFrame) -> go.Figure:
    status = pol.groupby(["abc_class", "stock_status"]).size().reset_index(name="pairs")
    fig = px.bar(status, x="pairs", y="abc_class", color="stock_status", orientation="h",
                 category_orders={"stock_status": list(STATUS_COLORS), "abc_class": ["A", "B", "C"]},
                 color_discrete_map=STATUS_COLORS)
    fig.update_traces(marker_line_color="white", marker_line_width=2)
    fig.update_yaxes(title="ABC class", showgrid=False)
    fig.update_xaxes(title="SKU × DC pairs", showgrid=True, gridcolor="#eeeeee")
    return _layout(fig, "Stock position vs. safety-stock model", height=330,
                   subtitle="Understocked = below safety stock; overstocked = above 1.5 × target average inventory")


def safety_stock_curve(pol: pd.DataFrame) -> go.Figure:
    """Cost of service: total safety-stock value as the service level rises."""
    from statistics import NormalDist

    import numpy as np

    base = (np.sqrt(pol["lt_avg"] * pol["sigma_d"] ** 2 + pol["d_avg"] ** 2 * pol["lt_std"] ** 2)
            * pol["unit_cost_usd"]).sum()
    levels = np.round(np.arange(0.80, 0.996, 0.005), 3)
    value = [NormalDist().inv_cdf(sl) * base for sl in levels]
    fig = go.Figure(go.Scatter(x=levels, y=value, mode="lines", line=dict(color=BLUE, width=2.5), showlegend=False,
                               hovertemplate="Service level %{x:.1%}<br>Safety stock $%{y:,.0f}<extra></extra>"))
    for sl in (0.90, 0.95, 0.98):
        v = NormalDist().inv_cdf(sl) * base
        fig.add_scatter(x=[sl], y=[v], mode="markers+text", marker=dict(size=9, color=ORANGE),
                        text=[f"{sl:.0%}: ${v / 1e6:.1f}M"], textposition="top left", showlegend=False)
    fig.update_xaxes(tickformat=".0%", title="Service level (all SKU-DC pairs)")
    fig.update_yaxes(tickprefix="$", tickformat=".2s", title=None, rangemode="tozero")
    return _layout(fig, "Cost of service: safety-stock value vs. service level", height=360,
                   subtitle="Each extra point of service costs more than the last")
