"""
Figure 3 builder (v5) - "Three roles, three case studies"

V5 fixes (vs v4):
1. Increased per-panel canvas height (figure height 10.5 -> 13.0 in,
   ~3066 px -> ~3800 px at dpi=300) to give vertical breathing room for
   radial labels.
2. Larger radial layout: surrounding-node labels sit on a circle of 1.6x
   the v4 radius (rx,ry: 1.20,0.95 -> 1.92,1.52), pushing labels away
   from the focal node and aOR badges.
3. Padded label bbox: each satellite label is wrapped in an 8-pt-padded
   white bbox so labels never sit transparently on edges or other text.
4. Radial-label collision avoidance: uses adjustText if available; else
   falls back to a manual angular-perturbation routine that rotates each
   label around its arc until pairwise bbox distance > a threshold.
5. Forest-plot half is unchanged.

Run from any cwd; output path is absolute.
"""

import os
import math
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch
from matplotlib.transforms import Bbox

# Optional: adjustText for label de-collision
try:
    from adjustText import adjust_text
    HAS_ADJUST_TEXT = True
except ImportError:
    HAS_ADJUST_TEXT = False

# ---------- paths ----------
from pathlib import Path as _Path
HERE = _Path(__file__).resolve().parent
BASE = str(HERE.parent / "data")
OUT_PATH = os.path.join(
    str(HERE), "figures", "Figure 3 - Three roles, three case studies.png"
)

SOURCE_CSV = os.path.join(BASE, "source_anchor_adjusted_lr.csv")
TABLE3_CSV = os.path.join(BASE, "table3.csv")
SINK_CSV = os.path.join(BASE, "sink_anchor_adjusted_lr.csv")

# ---------- prose label mapping ----------
PROSE = {
    "bleed_acute_blood_loss_anemia": "Acute blood-loss anemia",
    "renal_new_AKI": "Acute kidney injury",
    "infect_device_related": "Device-related infection",
    "cdvs_cardiac_arrhythmia": "Cardiac arrhythmia",
    "infect_SSI": "Surgical site infection",
    "wound_dehiscence": "Wound dehiscence",
    "msk_postop_comp": "Post-operative\nmusculoskeletal complications",
    "neuro_postop_comp": "Post-operative\nneurologic complications",
    "neuro_motor_sensory_deficit": "Motor or sensory deficit",
    "infect_spine": "Spine infection",
    "infect_sepsis": "Sepsis",
    "other_complications": "Other complications",
    "infefct_pneumonia": "Pneumonia",
    # table3 lowercase forms
    "AKI": "Acute kidney injury",
    "SSI": "Surgical site infection",
    "Wound Dehiscence": "Wound dehiscence",
    "Sepsis": "Sepsis",
    "Pneumonia": "Pneumonia",
    "Other Complications": "Other complications",
    "Device-Related Infection": "Device-related infection",
}


def short(label):
    """Single-line label (replace newline with space) for forest-plot ticks."""
    return label.replace("\n", " ")


# ---------- load and prepare panel data ----------
def load_panel_a():
    df = pd.read_csv(SOURCE_CSV)
    rows = []
    for _, r in df.iterrows():
        sec = r["secondary"]
        rows.append({
            "label": PROSE[sec],
            "or": float(r["adjusted_or"]),
            "lo": float(r["ci_lower"]),
            "hi": float(r["ci_upper"]),
        })
    rows.sort(key=lambda d: d["or"], reverse=True)
    return rows


def load_panel_b():
    df = pd.read_csv(TABLE3_CSV)
    rows = []
    for _, r in df.iterrows():
        pair = r["cascade_pair"]
        secondary = pair.split("->")[1].strip()
        ci_str = str(r["adjusted_ci"]).strip()
        lo, hi = ci_str.split("-")
        rows.append({
            "label": PROSE[secondary],
            "or": float(r["adjusted_or"]),
            "lo": float(lo),
            "hi": float(hi),
        })
    rows.sort(key=lambda d: d["or"], reverse=True)
    return rows


def load_panel_c():
    df = pd.read_csv(SINK_CSV)
    rows = []
    for _, r in df.iterrows():
        aor = float(r["adjusted_or"])
        if aor > 1e6:
            continue
        rows.append({
            "label": PROSE[r["predecessor"]],
            "or": aor,
            "lo": float(r["ci_lower"]),
            "hi": float(r["ci_upper"]),
        })
    rows.sort(key=lambda d: d["or"], reverse=True)
    return rows


panel_a = load_panel_a()
panel_b = load_panel_b()
panel_c = load_panel_c()

# ---------- color palette ----------
COLOR_INITIATOR = "#E07A5F"
COLOR_BRIDGE = "#81B29A"
COLOR_ENDPOINT = "#3D5A80"
COLOR_SATELLITE = "#D8D4CF"
COLOR_SATELLITE_EDGE = "#7A736B"
COLOR_TEXT = "#1F1F1F"
COLOR_ARROW = "#4A4A4A"
COLOR_GRID = "#CFCFCF"

PANELS = [
    {
        "letter": "A",
        "role": "Initiator",
        "center_label": "Acute blood-loss anemia",
        "center_key": "bleed_acute_blood_loss_anemia",
        "color": COLOR_INITIATOR,
        "rows": panel_a,
        "arrow_outward": True,
        "subtitle": "anemia precedes 6 downstream complications",
    },
    {
        "letter": "B",
        "role": "Bridge",
        "center_label": "Acute kidney injury",
        "center_key": "renal_new_AKI",
        "color": COLOR_BRIDGE,
        "rows": panel_b,
        "arrow_outward": True,
        "subtitle": "AKI propagates risk to 6 downstream complications",
    },
    {
        "letter": "C",
        "role": "Endpoint",
        "center_label": "Device-related infection",
        "center_key": "infect_device_related",
        "color": COLOR_ENDPOINT,
        "rows": panel_c,
        "arrow_outward": False,
        "subtitle": "5 upstream complications converge on device-related infection",
    },
]

# ---------- figure layout ----------
# v5: Increased canvas from 18 x 10.5 in to 18 x 13.0 in (~3900 px tall at
# dpi=300) so the larger radial halo plus padded labels have room.
FIG_WIDTH_IN = 18.0
FIG_HEIGHT_IN = 13.0
fig = plt.figure(figsize=(FIG_WIDTH_IN, FIG_HEIGHT_IN), dpi=300)
fig.patch.set_facecolor("white")

gs = fig.add_gridspec(
    nrows=2, ncols=3,
    height_ratios=[1.6, 1.0],
    hspace=0.05, wspace=0.55,
    left=0.12, right=0.94, top=0.90, bottom=0.06,
)

# ---------- helpers ----------
def draw_node(ax, x, y, w, h, label, face, edge, fontsize=11, fontweight="bold",
              text_color=COLOR_TEXT, zorder=3):
    box = FancyBboxPatch(
        (x - w / 2, y - h / 2), w, h,
        boxstyle="round,pad=0.02,rounding_size=0.10",
        linewidth=1.6, edgecolor=edge, facecolor=face, zorder=zorder,
    )
    ax.add_patch(box)
    ax.text(
        x, y, label, ha="center", va="center",
        fontsize=fontsize, fontweight=fontweight, color=text_color,
        fontfamily="DejaVu Sans", zorder=zorder + 1,
    )


def edge_offset(cx, cy, tx, ty, half_w, half_h):
    dx = tx - cx
    dy = ty - cy
    if dx == 0 and dy == 0:
        return cx, cy
    scale_x = half_w / abs(dx) if dx != 0 else float("inf")
    scale_y = half_h / abs(dy) if dy != 0 else float("inf")
    s = min(scale_x, scale_y)
    return cx + dx * s, cy + dy * s


def manual_decollide_angles(angles, min_sep_rad=None):
    """Manual fallback collision avoidance: ensure adjacent angles are
    separated by at least min_sep_rad. Iteratively spreads any colliding
    pairs apart while keeping the relative ordering and the average angle.

    angles: iterable of radians (any order). Returns same length list,
    in original order, with adjusted radian values.
    """
    n = len(angles)
    if n <= 1:
        return list(angles)
    if min_sep_rad is None:
        # default: a quarter of the average spacing
        min_sep_rad = (2 * math.pi / n) * 0.25

    # Sort with original indices
    indexed = sorted(enumerate(angles), key=lambda p: p[1])
    order = [i for i, _ in indexed]
    sorted_a = [a for _, a in indexed]

    # Iteratively widen pairs that are too close
    for _ in range(50):
        changed = False
        for i in range(n):
            j = (i + 1) % n
            a_i = sorted_a[i]
            a_j = sorted_a[j]
            diff = (a_j - a_i) % (2 * math.pi)
            if diff < min_sep_rad:
                push = (min_sep_rad - diff) / 2.0
                sorted_a[i] = a_i - push
                sorted_a[j] = a_j + push
                changed = True
        if not changed:
            break

    out = [0.0] * n
    for slot, orig_idx in enumerate(order):
        out[orig_idx] = sorted_a[slot]
    return out


def draw_halo(ax, panel):
    """Render the focal-node halo subgraph for a single panel."""
    # v5 (rev): wider/taller axes limits to match the larger radius and
    # measure-then-fit pills.
    ax.set_xlim(-2.85, 2.85)
    ax.set_ylim(-2.05, 2.05)
    ax.set_aspect("equal")
    ax.set_axis_off()

    cx, cy = 0.0, 0.0

    # ---- Center pill: measure-then-fit ----
    # Render the text first (no background) so we can measure its actual
    # rendered glyph extent in data coords, then size the colored pill to
    # fit it.
    center_text = ax.text(
        cx, cy, panel["center_label"],
        ha="center", va="center",
        fontsize=12, fontweight="bold", color="white",
        fontfamily="DejaVu Sans", zorder=4,
    )
    ax.figure.canvas.draw()
    renderer = ax.figure.canvas.get_renderer()
    c_bbox_disp = center_text.get_window_extent(renderer=renderer)
    c_bbox_data = c_bbox_disp.transformed(ax.transData.inverted())
    c_pad_x, c_pad_y = 0.22, 0.12
    cw = c_bbox_data.width + 2 * c_pad_x
    ch = c_bbox_data.height + 2 * c_pad_y
    cw_half, ch_half = cw / 2.0, ch / 2.0
    center_box = FancyBboxPatch(
        (cx - cw_half, cy - ch_half), cw, ch,
        boxstyle="round,pad=0.02,rounding_size=0.10",
        linewidth=1.6, edgecolor=panel["color"], facecolor=panel["color"],
        zorder=3,
    )
    ax.add_patch(center_box)

    n = len(panel["rows"])
    # v5: 1.6x v4 radii, bumped further for measure-then-fit pills.
    rx, ry = 2.15, 1.65
    angles = [math.pi / 2 - 2 * math.pi * i / n for i in range(n)]

    # Manual de-collision step on the angular positions, primarily to
    # break ties when n is small (no-op when default uniform spacing
    # already exceeds threshold).
    if not HAS_ADJUST_TEXT:
        angles = manual_decollide_angles(angles, min_sep_rad=2 * math.pi / n * 0.85)

    # Per-satellite padding for measure-then-fit pills.
    s_pad_x, s_pad_y = 0.18, 0.10

    # Collect text artists for adjustText
    label_texts = []
    label_anchor_xy = []

    for ang, row in zip(angles, panel["rows"]):
        sx = rx * math.cos(ang)
        sy = ry * math.sin(ang)

        # ---- Satellite text first (no bbox), then measure ----
        t = ax.text(
            sx, sy, row["label"], ha="center", va="center",
            fontsize=8.5, fontweight="normal", color=COLOR_TEXT,
            fontfamily="DejaVu Sans", zorder=5,
        )
        ax.figure.canvas.draw()
        renderer = ax.figure.canvas.get_renderer()
        s_bbox_disp = t.get_window_extent(renderer=renderer)
        s_bbox_data = s_bbox_disp.transformed(ax.transData.inverted())
        sw = s_bbox_data.width + 2 * s_pad_x
        sh = s_bbox_data.height + 2 * s_pad_y
        sw_half, sh_half = sw / 2.0, sh / 2.0

        # ---- Arrow endpoints using measured half-extents ----
        c_edge = edge_offset(cx, cy, sx, sy, cw_half, ch_half)
        s_edge = edge_offset(sx, sy, cx, cy, sw_half, sh_half)

        if panel["arrow_outward"]:
            arr_start, arr_end = c_edge, s_edge
        else:
            arr_start, arr_end = s_edge, c_edge

        arrow = FancyArrowPatch(
            arr_start, arr_end,
            arrowstyle="-|>", mutation_scale=14,
            linewidth=1.5, color=COLOR_ARROW, zorder=2,
        )
        ax.add_patch(arrow)

        # aOR badge: pulled closer to the center node so it doesn't
        # overlap with the satellite label, which is now further out.
        # v4 used 0.62 / 0.38 (close to satellite); v5 uses 0.50 / 0.50
        # (midpoint) so the badge stays clear of the larger center pill.
        badge_frac = 0.50
        bx = arr_start[0] + (arr_end[0] - arr_start[0]) * badge_frac
        by = arr_start[1] + (arr_end[1] - arr_start[1]) * badge_frac
        ax.text(
            bx, by, f"aOR {row['or']:.2f}" if row['or'] < 10 else f"aOR {row['or']:.1f}",
            ha="center", va="center", fontsize=8.5, fontweight="bold",
            color=COLOR_TEXT,
            bbox=dict(boxstyle="round,pad=0.18", fc="white",
                      ec=COLOR_SATELLITE_EDGE, lw=0.8, alpha=0.95),
            zorder=4,
        )

        # ---- Single gray satellite pill, sized to fit the measured text ----
        box = FancyBboxPatch(
            (sx - sw_half, sy - sh_half), sw, sh,
            boxstyle="round,pad=0.02,rounding_size=0.10",
            linewidth=1.6, edgecolor=COLOR_SATELLITE_EDGE,
            facecolor=COLOR_SATELLITE, zorder=3,
        )
        ax.add_patch(box)
        label_texts.append(t)
        label_anchor_xy.append((sx, sy))

    # adjustText pass: gently nudge labels apart while keeping them
    # near their satellite anchor positions. The anchor x/y coords act
    # as both attractors and 'avoid' points for other labels.
    if HAS_ADJUST_TEXT and label_texts:
        anchor_x = [p[0] for p in label_anchor_xy]
        anchor_y = [p[1] for p in label_anchor_xy]
        try:
            adjust_text(
                label_texts,
                x=anchor_x, y=anchor_y,
                ax=ax,
                expand=(1.15, 1.25),
                arrowprops=None,
                only_move={"text": "xy"},
                force_text=(0.5, 0.7),
                force_static=(0.2, 0.2),
                max_move=12,
            )
        except Exception:
            # Any adjustText hiccup is non-fatal; v4-style layout remains.
            pass


def draw_forest(ax, panel):
    """Render the small forest plot (unchanged from v4)."""
    rows = panel["rows"]
    rows_sorted = sorted(rows, key=lambda d: d["or"])
    n = len(rows_sorted)
    ys = np.arange(n)

    ors = np.array([r["or"] for r in rows_sorted])
    los = np.array([r["lo"] for r in rows_sorted])
    his = np.array([r["hi"] for r in rows_sorted])
    labels = [short(r["label"]) for r in rows_sorted]

    for y, lo, hi in zip(ys, los, his):
        ax.plot([lo, hi], [y, y], color=panel["color"], lw=2.2,
                solid_capstyle="round", zorder=2)
    ax.scatter(ors, ys, s=70, color=panel["color"],
               edgecolor="white", linewidth=1.2, zorder=3)
    ax.axvline(1.0, color="#888888", lw=1.0, ls="--", zorder=1)

    ax.set_xscale("log")
    ax.set_yticks(ys)
    ax.set_yticklabels(labels, fontsize=9, color=COLOR_TEXT)
    ax.set_ylim(-0.6, n - 0.4)
    ax.set_xlim(0.8, 1500)
    xticks = [1, 2, 5, 10, 25, 100]
    ax.set_xticks(xticks)
    ax.set_xticklabels([str(t) for t in xticks], fontsize=9)
    ax.set_xlabel("Adjusted odds ratio (log scale)", fontsize=10, color=COLOR_TEXT)

    for y, r in zip(ys, rows_sorted):
        if r["or"] < 10:
            txt = f"{r['or']:.2f} ({r['lo']:.2f}-{r['hi']:.2f})"
        else:
            txt = f"{r['or']:.1f} ({r['lo']:.1f}-{r['hi']:.1f})"
        ax.text(
            220, y, txt,
            ha="left", va="center", fontsize=8.5, color=COLOR_TEXT,
            fontfamily="DejaVu Sans", clip_on=False,
        )

    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color("#999999")
    ax.spines["bottom"].set_color("#999999")
    ax.tick_params(axis="x", colors="#444444")
    ax.tick_params(axis="y", colors="#222222")
    ax.grid(axis="x", color=COLOR_GRID, lw=0.6, ls=":", zorder=0)
    ax.set_axisbelow(True)


# ---------- render panels ----------
for col, panel in enumerate(PANELS):
    ax_top = fig.add_subplot(gs[0, col])
    ax_bot = fig.add_subplot(gs[1, col])

    draw_halo(ax_top, panel)
    draw_forest(ax_bot, panel)

    title = f"{panel['letter']}.  {panel['role']}: {panel['center_label']}"
    ax_top.text(
        0.0, 1.10, title,
        transform=ax_top.transAxes,
        ha="left", va="bottom",
        fontsize=14, fontweight="bold", color=COLOR_TEXT,
    )
    ax_top.text(
        0.0, 1.04, panel["subtitle"],
        transform=ax_top.transAxes,
        ha="left", va="bottom", fontsize=10.5,
        fontstyle="italic", color="#444444",
    )

# ---------- super-title ----------
fig.suptitle(
    "Three roles in the post-operative complication cascade",
    fontsize=18, fontweight="bold", color=COLOR_TEXT, y=0.985,
)

# ---------- save ----------
os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
plt.savefig(OUT_PATH, dpi=300, bbox_inches="tight", pad_inches=0.25, facecolor="white")
plt.close(fig)
print(f"Wrote: {OUT_PATH}")
print(f"adjustText available: {HAS_ADJUST_TEXT}")

# ---------- echo plotted values ----------
def echo(panel):
    print(f"\n=== Panel {panel['letter']}: {panel['role']} ({panel['center_label']}) ===")
    print(f"  arrow direction: {'outward (center -> satellites)' if panel['arrow_outward'] else 'inward (satellites -> center)'}")
    for r in sorted(panel["rows"], key=lambda d: d["or"], reverse=True):
        print(f"  {short(r['label'])}: aOR={r['or']:.3f} ({r['lo']:.3f}-{r['hi']:.3f})")

for p in PANELS:
    echo(p)
