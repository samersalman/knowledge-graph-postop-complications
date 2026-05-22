"""
Figure 4 — Validated cascades across all components (breadth visualization).

Three-panel vertical forest plot summarizing the strongest Bonferroni-significant
adjusted odds ratio for each anchor in each applicable direction:

  Panel A — Initiators (4): top downstream cascade per initiator
  Panel B — Bridges (13 with sig pairs): top downstream + top upstream cascade
            per bridge (where available)
  Panel C — Endpoints (13 with sig pairs): top upstream cascade per endpoint

Source: all_components_validation.csv (150 Bonferroni-sig rows).
Color scheme matches Figure 2 (initiator orange / bridge green / endpoint blue).
Log-scale x-axis. Diamond markers, error bars for 95% CIs.

Run from any cwd; output path is absolute.
"""

from __future__ import annotations

import os
import math
from pathlib import Path

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D


# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
HERE = Path(__file__).resolve().parent
BASE = HERE.parent / "data"
SRC_CSV = BASE / "all_components_validation.csv"
OUT_PATH = HERE / "figures" / "Figure 4 - Validated cascades across all components.png"


# ---------------------------------------------------------------------------
# Color scheme — matches v4/build_figure_2.py
# ---------------------------------------------------------------------------
COLOR_INITIATOR = "#E07A5F"   # warm orange-red
COLOR_BRIDGE = "#81B29A"      # green
COLOR_ENDPOINT = "#3D5A80"    # cool blue
COLOR_TEXT = "#1F1F1F"
COLOR_GRID = "#CFCFCF"
COLOR_BAND = "#F4F2EE"        # light gray alt-row background

ROLE_COLOR = {
    "Initiator": COLOR_INITIATOR,
    "Bridge": COLOR_BRIDGE,
    "Endpoint": COLOR_ENDPOINT,
}


# ---------------------------------------------------------------------------
# Subcategory -> prose name mapping (from v4/build_table_3.py NAME_MAP)
# ---------------------------------------------------------------------------
NAME_MAP = {
    "bleed_acute_blood_loss_anemia": "Acute blood-loss anemia",
    "neuro_postop_comp": "Post-operative neurologic complications",
    "msk_postop_comp": "Post-operative musculoskeletal complications",
    "device_comp": "Device complications",
    "cdvs_cardiac_arrhythmia": "Cardiac arrhythmia",
    "renal_new_AKI": "Acute kidney injury",
    "resp_general_comp": "Respiratory complications",
    "bleed_hemorrhage": "Hemorrhage",
    "resp_failure_postop": "Post-operative respiratory failure",
    "renal_new_dialysis_dependence": "New dialysis dependence",
    "cdvs_heart_failure": "Heart failure",
    "gi_postop_ileus": "Post-operative ileus",
    "cdvs_cardiac_arrest": "Cardiac arrest",
    "pressure_ulcer_stage_4": "Pressure ulcer, stage 4",
    "throm_PE": "Pulmonary embolism",
    "neuro_nerve_comp": "Nerve complications",
    "neuro_stroke": "Stroke",
    "cdvs_acute_myocardial_infarction": "Acute myocardial infarction",
    "bleed_hematoma": "Hematoma",
    "throm_DVT": "Deep-vein thrombosis",
    "infect_septic_shock": "Septic shock",
    "resp_ARDS": "Acute respiratory distress syndrome",
    "neuro_motor_sensory_deficit": "Motor or sensory deficit",
    "cdvs_vessel_injury": "Vessel injury",
    "infefct_pneumonia": "Pneumonia",  # data-typo intentional
    "infect_sepsis": "Sepsis",
    "infect_UTI": "Urinary tract infection",
    "bleed_seroma": "Seroma",
    "wound_non_infectious_comp": "Non-infectious wound complications",
    "infect_SSI": "Surgical site infection",
    "throm_other": "Other thromboembolic complications",
    "other_complications": "Other complications",
    "wound_dehiscence": "Wound dehiscence",
    "pressure_induced_deep_tissue_injury": "Pressure-induced deep tissue injury",
    "infect_spine": "Spine infection",
    "pressure_ulcer_stage_3": "Pressure ulcer, stage 3",
    "infect_device_related": "Device-related infection",
    "pressure_ulcer_unstageable": "Pressure ulcer, unstageable",
}


def prose(key: str) -> str:
    return NAME_MAP.get(key, key)


# ---------------------------------------------------------------------------
# Plot bounds (log scale)
# ---------------------------------------------------------------------------
X_MIN = 0.5
X_MAX = 100.0
X_TICKS = [0.5, 1, 2, 5, 10, 20, 50, 100]
X_P_TEXT = 130.0  # x-coord for the p-value text annotation (just past axis)


# ---------------------------------------------------------------------------
# Row construction
# ---------------------------------------------------------------------------
def _row_or_ci_p(r: pd.Series) -> tuple[float, float | None, float | None, float, bool]:
    """Return (point_estimate, ci_lower, ci_upper, p_value, is_separation).

    For separation rows, fall back to fisher_or (which can be inf).
    Cap inf at X_MAX for plotting.
    """
    sep = bool(r["separation_flag"])
    if sep or pd.isna(r["adjusted_or"]):
        # use fisher_or; may be inf
        or_val = float(r["fisher_or"])
        p_val = float(r["fisher_p"])
        lo = None
        hi = None
        if not math.isfinite(or_val):
            or_val = X_MAX  # cap at right edge
        return or_val, lo, hi, p_val, True
    return (
        float(r["adjusted_or"]),
        float(r["ci_lower"]),
        float(r["ci_upper"]),
        float(r["adjusted_p"]),
        False,
    )


def _format_p(p: float) -> str:
    if pd.isna(p):
        return "n/a"
    if p < 1e-3:
        return f"p<0.001"
    if p < 0.01:
        return f"p={p:.3f}"
    return f"p={p:.3g}"


def _format_or_label(or_val: float, lo: float | None, hi: float | None,
                     is_sep: bool) -> str:
    """Inline OR (CI) string for the row."""
    if is_sep:
        # complete separation — show OR=inf†
        return "OR=∞ (sep)"
    if lo is None or hi is None:
        if or_val < 10:
            return f"{or_val:.2f}"
        return f"{or_val:.1f}"
    if or_val < 10:
        return f"{or_val:.2f} ({lo:.2f}-{hi:.2f})"
    return f"{or_val:.1f} ({lo:.1f}-{hi:.1f})"


def _row_dict(r: pd.Series, label: str, role: str) -> dict:
    or_val, lo, hi, p, is_sep = _row_or_ci_p(r)
    return {
        "label": label + (" †" if is_sep else ""),
        "or": or_val,
        "lo": lo,
        "hi": hi,
        "p": p,
        "is_sep": is_sep,
        "role": role,
    }


def _pick_top(df: pd.DataFrame) -> pd.Series | None:
    """Pick the row with the highest adjusted_or (fall back to fisher_or for sep rows)."""
    if df.empty:
        return None
    df = df.copy()
    # ranking: adjusted_or, with separation rows getting a very large number
    def rank_val(r):
        if bool(r["separation_flag"]) or pd.isna(r["adjusted_or"]):
            fo = float(r["fisher_or"])
            return fo if math.isfinite(fo) else 1e9  # rank inf as "huge"
        return float(r["adjusted_or"])
    df = df.assign(_rank=df.apply(rank_val, axis=1))
    df = df.sort_values("_rank", ascending=False)
    return df.iloc[0]


def build_panel_a(data: pd.DataFrame) -> list[dict]:
    """Top downstream cascade per initiator (4 rows)."""
    rows = []
    init = data[data["anchor_role"] == "Initiator"]
    for anchor in sorted(init["anchor"].unique()):
        sub = init[init["anchor"] == anchor]
        top = _pick_top(sub)
        if top is None:
            continue
        label = f"{prose(anchor)} → {prose(top['target'])}"
        rows.append(_row_dict(top, label, "Initiator"))
    # Sort by OR descending so the strongest sits at the top of the panel
    rows.sort(key=lambda d: d["or"], reverse=True)
    return rows


def build_panel_b(data: pd.DataFrame) -> list[dict]:
    """For each bridge: top downstream then top upstream where available.

    Order: alphabetical by anchor name; within an anchor, downstream row first, then upstream.
    """
    rows = []
    bridge = data[data["anchor_role"] == "Bridge"]
    anchors = sorted(bridge["anchor"].unique())
    for anchor in anchors:
        sub = bridge[bridge["anchor"] == anchor]
        # downstream first
        ds = sub[sub["direction"] == "downstream"]
        top_ds = _pick_top(ds)
        if top_ds is not None:
            # bridge -> target
            label = f"{prose(anchor)} → {prose(top_ds['target'])}"
            rows.append(_row_dict(top_ds, label, "Bridge"))
        # then upstream
        us = sub[sub["direction"] == "upstream"]
        top_us = _pick_top(us)
        if top_us is not None:
            # In an "upstream" row from the bridge's perspective, the anchor is
            # the SINK and the `target` column holds the predecessor.
            # So the cascade reads: predecessor -> bridge.
            label = f"{prose(top_us['target'])} → {prose(anchor)}"
            rows.append(_row_dict(top_us, label, "Bridge"))
    return rows


def build_panel_c(data: pd.DataFrame) -> list[dict]:
    """Top upstream cascade per endpoint (one row per endpoint with sig pairs)."""
    rows = []
    ep = data[data["anchor_role"] == "Endpoint"]
    for anchor in sorted(ep["anchor"].unique()):
        sub = ep[ep["anchor"] == anchor]
        top = _pick_top(sub)
        if top is None:
            continue
        # upstream: predecessor -> endpoint
        label = f"{prose(top['target'])} → {prose(anchor)}"
        rows.append(_row_dict(top, label, "Endpoint"))
    rows.sort(key=lambda d: d["or"], reverse=True)
    return rows


# ---------------------------------------------------------------------------
# Drawing
# ---------------------------------------------------------------------------
def _clip_x(v: float) -> float:
    return min(max(v, X_MIN), X_MAX)


def draw_panel(ax, rows: list[dict], title: str):
    """Draw a forest panel from a list of row dicts.

    Rows display top-to-bottom in the order given (we'll reverse internally so
    the first item in `rows` ends up on the top of the panel).
    """
    n = len(rows)
    # Reverse so index 0 plots at the TOP
    rows_plot = list(reversed(rows))
    ys = np.arange(n)

    # Alternate row backgrounds — banding by y position
    for i, y in enumerate(ys):
        if i % 2 == 0:
            ax.axhspan(y - 0.5, y + 0.5, facecolor=COLOR_BAND,
                       edgecolor="none", zorder=0)

    # Vertical reference at OR=1
    ax.axvline(1.0, color="#888888", lw=1.0, ls="--", zorder=1)

    labels = []
    for y, r in zip(ys, rows_plot):
        color = ROLE_COLOR[r["role"]]
        or_val = _clip_x(r["or"])

        # CI bar
        if r["lo"] is not None and r["hi"] is not None:
            lo = _clip_x(r["lo"])
            hi = _clip_x(r["hi"])
            ax.plot([lo, hi], [y, y],
                    color=color, lw=2.0, solid_capstyle="round", zorder=2)

        # Diamond marker at point estimate
        ax.scatter([or_val], [y], marker="D", s=70,
                   facecolor=color, edgecolor="white", linewidth=1.0,
                   zorder=3)

        # Inline OR/CI text + p-value, placed in the right margin (data coords)
        or_str = _format_or_label(r["or"], r["lo"], r["hi"], r["is_sep"])
        p_str = _format_p(r["p"])
        ax.text(X_P_TEXT, y, f"{or_str}   {p_str}",
                ha="left", va="center", fontsize=8.4, color=COLOR_TEXT,
                fontfamily="DejaVu Sans", clip_on=False, zorder=4)

        labels.append(r["label"])

    # Axes
    ax.set_xscale("log")
    ax.set_xlim(X_MIN, X_MAX)
    ax.set_xticks(X_TICKS)
    ax.set_xticklabels([str(t) for t in X_TICKS], fontsize=8.5)
    ax.set_yticks(ys)
    ax.set_yticklabels(labels, fontsize=8.5, color=COLOR_TEXT)
    ax.set_ylim(-0.5, n - 0.5)
    ax.tick_params(axis="x", colors="#444444")
    ax.tick_params(axis="y", colors="#222222")
    ax.set_xlabel("Adjusted odds ratio (log scale)", fontsize=9.5,
                  color=COLOR_TEXT)

    # Spines
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color("#999999")
    ax.spines["bottom"].set_color("#999999")
    ax.grid(axis="x", color=COLOR_GRID, lw=0.5, ls=":", zorder=0)
    ax.set_axisbelow(True)

    # Panel title above the axes
    ax.set_title(title, fontsize=12, fontweight="bold",
                 color=COLOR_TEXT, loc="left", pad=8)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main():
    data = pd.read_csv(SRC_CSV)
    # safety: keep only Bonferroni-sig (file has 150 already-sig rows)
    data = data[data["bonferroni_sig"] == True].copy()

    panel_a = build_panel_a(data)
    panel_b = build_panel_b(data)
    panel_c = build_panel_c(data)

    print(f"Panel A rows (initiators):  {len(panel_a)}")
    print(f"Panel B rows (bridges):     {len(panel_b)}")
    print(f"Panel C rows (endpoints):   {len(panel_c)}")
    print(f"Total rows:                 {len(panel_a) + len(panel_b) + len(panel_c)}")

    # Figure layout — vertical stack with row-count proportional heights
    n_a, n_b, n_c = len(panel_a), len(panel_b), len(panel_c)
    # Per-row vertical inches (rough), plus per-panel padding
    row_h = 0.28
    pad_h = 1.10  # title + axis labels per panel
    fig_h = n_a * row_h + n_b * row_h + n_c * row_h + 3 * pad_h + 0.6
    fig_h = max(13.0, min(fig_h, 16.0))
    fig_w = 8.0

    fig = plt.figure(figsize=(fig_w, fig_h), dpi=200)
    fig.patch.set_facecolor("white")

    # GridSpec with heights proportional to row counts
    height_ratios = [n_a, n_b, n_c]
    gs = fig.add_gridspec(
        nrows=3, ncols=1,
        height_ratios=height_ratios,
        hspace=0.55,
        left=0.40, right=0.78, top=0.96, bottom=0.05,
    )

    ax_a = fig.add_subplot(gs[0, 0])
    ax_b = fig.add_subplot(gs[1, 0])
    ax_c = fig.add_subplot(gs[2, 0])

    # Count unique bridges represented in panel_b (source CSV has 13)
    n_bridges = data[data["anchor_role"] == "Bridge"]["anchor"].nunique()

    draw_panel(ax_a, panel_a, f"A. Initiators (n={n_a})")
    draw_panel(ax_b, panel_b,
               f"B. Bridges (n={n_bridges} bridges, {n_b} cascade rows)")
    draw_panel(ax_c, panel_c, f"C. Endpoints (n={n_c})")

    # Footer / legend with role colors
    legend_handles = [
        Line2D([0], [0], marker="D", color="w",
               markerfacecolor=COLOR_INITIATOR, markeredgecolor="white",
               markersize=9, label="Initiator"),
        Line2D([0], [0], marker="D", color="w",
               markerfacecolor=COLOR_BRIDGE, markeredgecolor="white",
               markersize=9, label="Bridge"),
        Line2D([0], [0], marker="D", color="w",
               markerfacecolor=COLOR_ENDPOINT, markeredgecolor="white",
               markersize=9, label="Endpoint"),
    ]
    fig.legend(handles=legend_handles, loc="upper right",
               bbox_to_anchor=(0.985, 0.995), ncol=3, frameon=False,
               fontsize=9)

    # Save
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    plt.savefig(OUT_PATH, dpi=200, bbox_inches="tight", facecolor="white")
    plt.close(fig)

    # File metadata for verification
    size_kb = os.path.getsize(OUT_PATH) / 1024.0
    print(f"\nWrote: {OUT_PATH}")
    print(f"File size: {size_kb:.1f} KB")

    try:
        from PIL import Image
        with Image.open(OUT_PATH) as im:
            print(f"Dimensions: {im.size[0]} x {im.size[1]} px")
    except Exception:
        pass

    # Draft caption to stdout
    n_endpoints_panel_c = n_c  # endpoints displayed
    caption = (
        f"Figure 4. Validated cascades across all 38 components. Each row shows "
        f"the strongest Bonferroni-significant adjusted odds ratio (with 95% "
        f"confidence interval) for one anchor in one direction. "
        f"Panel A: {n_a} initiators (top downstream cascade). "
        f"Panel B: bridges (top downstream and top upstream cascade where "
        f"available; {n_b} cascade rows). "
        f"Panel C: {n_endpoints_panel_c} endpoints with at least one "
        f"Bonferroni-significant upstream cascade (3 rare endpoints "
        f"[pressure-induced deep tissue injury, pressure ulcer stage 3, "
        f"pressure ulcer unstageable] omitted). "
        f"Color encodes role (orange = initiator, green = bridge, blue = "
        f"endpoint). Log-scale x-axis. "
        f"† indicates a complete-separation row where the adjusted model "
        f"failed to converge; the unadjusted Fisher's exact OR is shown."
    )
    print("\n=== Draft caption ===")
    print(caption)

    print("\n=== Role colors (RGB hex) ===")
    print(f"Initiator: {COLOR_INITIATOR}")
    print(f"Bridge:    {COLOR_BRIDGE}")
    print(f"Endpoint:  {COLOR_ENDPOINT}")


if __name__ == "__main__":
    main()
