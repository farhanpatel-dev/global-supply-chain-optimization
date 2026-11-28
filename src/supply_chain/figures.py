"""Static figures for the docs (docs/figures/*.png)."""

from __future__ import annotations

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

from . import config, kpis  # noqa: E402

BLUE, ORANGE, AQUA, GRAY = "#257de0", "#f47230", "#00b894", "#9c9c9c"
TEXT, MUTED = "#191919", "#666666"


def _style(ax, title, subtitle=None):
    ax.set_title(title, loc="left", fontsize=12, color=TEXT, pad=18 if subtitle else 8, weight="bold")
    if subtitle:
        ax.text(0, 1.02, subtitle, transform=ax.transAxes, fontsize=9, color=MUTED)
    for s in ["top", "right"]:
        ax.spines[s].set_visible(False)
    for s in ["left", "bottom"]:
        ax.spines[s].set_color("#cccccc")
    ax.tick_params(colors=MUTED, labelsize=8)
    ax.grid(axis="y", color="#eeeeee", linewidth=0.8)
    ax.set_axisbelow(True)


def _save(fig, name):
    config.FIGURES_DIR.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(config.FIGURES_DIR / name, dpi=150)
    plt.close(fig)


def otif_trend(star):
    t = kpis.monthly_trend(star)
    t = t[t["lines"] >= 300]          # drop thin edge months
    fig, ax = plt.subplots(figsize=(9, 3.6))
    x = pd.to_datetime(t["year_month"])
    ax.plot(x, t["otif_rate"] * 100, color=BLUE, lw=2, marker="o", ms=4, label="OTIF")
    ax.plot(x, t["on_time_rate"] * 100, color=ORANGE, lw=2, label="On time")
    ax.axhline(config.OTIF_TARGET * 100, color=GRAY, ls="--", lw=1)
    ax.text(x.iloc[0], config.OTIF_TARGET * 100 + 1, "95% target", fontsize=8, color=MUTED)
    ax.set_ylabel("% of delivered lines", color=MUTED, fontsize=9)
    ax.set_ylim(30, 100)
    ax.legend(frameon=False, fontsize=8, loc="lower right")
    _style(ax, "OTIF by promised month", "Q3 2024 dip = port congestion at Los Angeles")
    _save(fig, "otif_trend.png")


def supplier_bottlenecks(star):
    s = kpis.otif_by(star, ["supplier_id", "country"]).sort_values("otif_rate").head(10)
    fig, ax = plt.subplots(figsize=(9, 4))
    labels = s["supplier_id"] + " (" + s["country"] + ")"
    ax.barh(labels[::-1], s["otif_rate"][::-1] * 100, color=BLUE, height=0.6)
    overall = kpis.headline(star)["otif_rate"] * 100
    ax.axvline(overall, color=GRAY, ls="--", lw=1)
    ax.text(overall + 0.5, -0.6, f"company {overall:.0f}%", fontsize=8, color=MUTED)
    for i, v in enumerate(s["otif_rate"][::-1] * 100):
        ax.text(v + 0.5, i, f"{v:.0f}%", va="center", fontsize=8, color=TEXT)
    ax.set_xlim(0, 100)
    ax.grid(False)
    _style(ax, "Ten weakest suppliers by OTIF", "Delivered PO lines, Jan 2024 - Dec 2025")
    ax.grid(axis="x", color="#eeeeee")
    _save(fig, "supplier_bottlenecks.png")


def congestion(star):
    c = kpis.congestion_check(star)
    x = pd.to_datetime(c["year_month"])
    others = c.drop(columns=["year_month", "DC-LAX"]).mean(axis=1)
    fig, ax = plt.subplots(figsize=(9, 3.4))
    ax.plot(x, c["DC-LAX"] * 100, color=ORANGE, lw=2, label="Ocean into Los Angeles")
    ax.plot(x, others * 100, color=BLUE, lw=2, label="Ocean into other DCs (avg)")
    ax.set_ylabel("% on time", color=MUTED, fontsize=9)
    ax.set_ylim(0, 100)
    ax.legend(frameon=False, fontsize=8, loc="lower right")
    _style(ax, "Ocean on-time rate: Los Angeles vs other DCs", "By promised month")
    _save(fig, "lax_congestion.png")


def lead_time_by_mode(star):
    s = star["fact_shipments"]
    d = s[s["status"] == "DELIVERED"]
    modes = ["Air", "Road", "Rail", "Ocean"]
    fig, ax = plt.subplots(figsize=(9, 3.6))
    data = [d.loc[(d["transport_mode"] == m) & (d["is_lead_time_outlier"] == 0), "lead_time_days"] for m in modes]
    out = [d.loc[(d["transport_mode"] == m) & (d["is_lead_time_outlier"] == 1), "lead_time_days"] for m in modes]
    ax.boxplot(data, vert=False, tick_labels=modes, showfliers=False, widths=0.5,
               medianprops=dict(color=BLUE, lw=2), boxprops=dict(color=MUTED),
               whiskerprops=dict(color=MUTED), capprops=dict(color=MUTED))
    for i, o in enumerate(out, start=1):
        ax.scatter(o, [i] * len(o), s=10, color=ORANGE, alpha=0.5, zorder=3,
                   label="flagged outlier" if i == 1 else None)
    ax.set_xlabel("Lead time, order to delivery (days)", color=MUTED, fontsize=9)
    ax.legend(frameon=False, fontsize=8, loc="lower right")
    _style(ax, "Lead time by transport mode",
           "Dots = outliers flagged within their own route (IQR + MAD), so some sit inside the mode-wide box")
    ax.grid(axis="x", color="#eeeeee")
    _save(fig, "lead_time_by_mode.png")


def stock_status(star):
    p = star["fact_inventory_policy"]
    t = p.pivot_table(index="abc_class", columns="stock_status", values="product_key",
                      aggfunc="count").fillna(0)
    t = t.reindex(columns=["Understocked", "Healthy", "Overstocked"], fill_value=0)
    fig, ax = plt.subplots(figsize=(9, 3.4))
    left = pd.Series(0.0, index=t.index)
    for col, color in zip(t.columns, [ORANGE, AQUA, BLUE]):
        ax.barh(t.index, t[col], left=left, color=color, height=0.55, label=col,
                edgecolor="white", linewidth=2)
        left += t[col]
    ax.invert_yaxis()
    ax.set_xlabel("SKU x DC pairs", color=MUTED, fontsize=9)
    ax.legend(frameon=False, fontsize=8, ncol=3, loc="upper center", bbox_to_anchor=(0.5, -0.25))
    _style(ax, "Inventory position vs. safety-stock model, by ABC class")
    ax.grid(axis="x", color="#eeeeee")
    _save(fig, "stock_status.png")


def build_all(star):
    otif_trend(star)
    supplier_bottlenecks(star)
    congestion(star)
    lead_time_by_mode(star)
    stock_status(star)
