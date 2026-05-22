"""
Figure 2 - The complication network (v5).

v5 fixes vs v4:
1. 14"x11" canvas at 200 dpi (was 300) -> smaller PNG, same on-page size at 6.5".
2. spring_layout iterations=500, k=2.2/sqrt(n) -> nodes spread more aggressively.
3. Non-highlighted nodes labeled with 3-letter codes (deterministic, unique,
   uppercase) instead of numbers. Highlights keep full prose names.
4. Light-gray (RGBA 0.95,0.95,0.95,0.85) bbox behind every label for contrast.
5. Programmatic acceptance test: assert no two label bboxes overlap by more
   than 5 px; jitter and re-render up to 5 times if necessary. PASS/FAIL printed.
"""

from __future__ import annotations

import re
from pathlib import Path

import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
import networkx as nx
import numpy as np
import pandas as pd

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
HERE = Path(__file__).resolve().parent
BASE = HERE.parent / "data"
EDGES_CSV = BASE / "layer_a_edges.csv"
NODES_CSV = BASE / "layer_a_nodes.csv"
CENTRALITY_CSV = BASE / "centrality_table.csv"
OUT_DIR = HERE / "figures"
OUT_PATH = OUT_DIR / "Figure 2 - The complication network.png"

OUT_DIR.mkdir(parents=True, exist_ok=True)

# ---------------------------------------------------------------------------
# Display-name mapping (subcategory -> prose label)
# ---------------------------------------------------------------------------
DISPLAY = {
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
    "infefct_pneumonia": "Pneumonia",  # data typo intentional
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

HIGHLIGHTS = {
    "bleed_acute_blood_loss_anemia",
    "renal_new_AKI",
    "infect_device_related",
}

# Role colors
COLOR_INITIATOR = "#E07A5F"
COLOR_BRIDGE = "#81B29A"
COLOR_ENDPOINT = "#3D5A80"


def role_for(polarity: float) -> str:
    if polarity > 0.6:
        return "Initiator"
    if polarity < 0.4:
        return "Endpoint"
    return "Bridge"


ROLE_COLOR = {
    "Initiator": COLOR_INITIATOR,
    "Bridge": COLOR_BRIDGE,
    "Endpoint": COLOR_ENDPOINT,
}


# ---------------------------------------------------------------------------
# 3-letter abbreviation algorithm
# ---------------------------------------------------------------------------
# Strategy: deterministic, mnemonic, unique 3-letter uppercase codes.
#   1. A small clinical-abbreviation dictionary supplies well-known codes
#      first (e.g. AMI, DVT, PE, ARDS->ARD, UTI, SSI, AKI). These are the
#      standard medical abbreviations a reader will recognize at a glance.
#   2. For everything else, derive from the prose display-name:
#      a. Tokenize, drop stopwords (filler/scaffold words).
#      b. If >=3 content tokens: first letter of each (initialism).
#      c. If 2 tokens: first letter of token-1 + first 2 letters of token-2.
#      d. If 1 token: first 3 letters.
#   3. On collision, replace the last char with the next unused letter from
#      the pool of all letters across the remaining tokens (in order); fall
#      back to digits as a last resort.
# Result: deterministic, unique 3-letter codes that are pronounceable
# mnemonics rather than dense duplicate-letter strings.
# ---------------------------------------------------------------------------

# Hand-picked clinical abbreviations (first preference)
PREFERRED_CODES = {
    "cdvs_acute_myocardial_infarction": "AMI",
    "resp_ARDS": "ARD",
    "throm_DVT": "DVT",
    "throm_PE": "PUE",  # PE is too short; pulm embolism
    "infect_UTI": "UTI",
    "infect_SSI": "SSI",
    "cdvs_cardiac_arrhythmia": "CAR",
    "cdvs_cardiac_arrest": "CAA",
    "cdvs_heart_failure": "CHF",
    "infect_sepsis": "SEP",
    "infect_septic_shock": "SHK",
    "infefct_pneumonia": "PNA",
    "neuro_stroke": "CVA",
    "bleed_hemorrhage": "HEM",
    "bleed_hematoma": "HMT",
    "bleed_seroma": "SER",
    "wound_dehiscence": "DEH",
    "renal_new_dialysis_dependence": "DIA",
    "gi_postop_ileus": "ILS",
    "neuro_postop_comp": "NEU",
    "neuro_nerve_comp": "NRV",
    "neuro_motor_sensory_deficit": "MSD",
    "msk_postop_comp": "MSK",
    "resp_failure_postop": "RFL",
    "resp_general_comp": "RES",
    "device_comp": "DEV",
    "cdvs_vessel_injury": "VES",
    "infect_spine": "SPI",
    "wound_non_infectious_comp": "WND",
    "throm_other": "THR",
    "other_complications": "OTH",
    "pressure_ulcer_stage_3": "PU3",
    "pressure_ulcer_stage_4": "PU4",
    "pressure_ulcer_unstageable": "PUU",
    "pressure_induced_deep_tissue_injury": "PDT",
}


STOPWORDS = {
    "of", "or", "the", "a", "an", "and", "in", "to", "with", "new",
    "post", "operative", "postoperative", "other", "complications",
    "complication", "related", "induced", "stage", "unstageable",
    "non", "deep",
}


def tokens_for(display: str) -> list[str]:
    """Lowercase content tokens with stopwords removed."""
    raw = re.split(r"[^A-Za-z0-9]+", display.lower())
    return [t for t in raw if t and t not in STOPWORDS]


def candidate_code(toks: list[str]) -> str:
    """Build a 3-letter code from content tokens."""
    if not toks:
        return "XXX"
    if len(toks) >= 3:
        return "".join(t[0] for t in toks[:3]).upper()
    if len(toks) == 2:
        return (toks[0][0] + toks[1][:2]).upper()
    # single token
    return (toks[0] + "XX")[:3].upper()


def assign_codes(subs_in_order: list[str]) -> dict[str, str]:
    """Deterministic unique 3-letter codes for non-highlighted subcategories."""
    used: set[str] = set()
    out: dict[str, str] = {}
    # Pass 1: preferred codes
    for sub in subs_in_order:
        if sub in PREFERRED_CODES:
            code = PREFERRED_CODES[sub]
            assert code not in used, f"Preferred-code collision: {code}"
            used.add(code)
            out[sub] = code
    # Pass 2: derive for the rest
    for sub in subs_in_order:
        if sub in out:
            continue
        toks = tokens_for(DISPLAY[sub])
        code = candidate_code(toks)
        if code in used:
            pool = "".join(toks).upper()
            seen_perturb = set()
            for ch in pool:
                if ch in seen_perturb:
                    continue
                seen_perturb.add(ch)
                trial = code[:2] + ch
                if trial not in used:
                    code = trial
                    break
            if code in used:
                for d in "123456789":
                    trial = code[:2] + d
                    if trial not in used:
                        code = trial
                        break
        used.add(code)
        out[sub] = code
    return out


# ---------------------------------------------------------------------------
# Load data
# ---------------------------------------------------------------------------
edges_df = pd.read_csv(EDGES_CSV)
nodes_df = pd.read_csv(NODES_CSV)
cent_df = pd.read_csv(CENTRALITY_CSV)

assert len(cent_df) == 38, f"Expected 38 nodes, got {len(cent_df)}"

cent_df["role"] = cent_df["gateway_polarity"].apply(role_for)
cent_df["display"] = cent_df["subcategory"].map(DISPLAY)
missing_display = cent_df[cent_df["display"].isna()]
assert missing_display.empty, f"Missing display: {missing_display['subcategory'].tolist()}"

# Build directed graph
G = nx.DiGraph()
for _, row in cent_df.iterrows():
    G.add_node(
        row["subcategory"],
        role=row["role"],
        n_surgeries=int(row["n_surgeries"]),
        display=row["display"],
        polarity=float(row["gateway_polarity"]),
    )

node_set = set(G.nodes)
for _, row in edges_df.iterrows():
    src = row["gateway"]
    dst = row["secondary"]
    if src not in node_set or dst not in node_set:
        continue
    G.add_edge(src, dst, weight=float(row["n_cascades"]))

print(f"Graph: {G.number_of_nodes()} nodes, {G.number_of_edges()} directed edges")

# Order non-highlighted nodes by descending n_surgeries for code assignment
non_highlight_sorted = (
    cent_df[~cent_df["subcategory"].isin(HIGHLIGHTS)]
    .sort_values("n_surgeries", ascending=False)
    .reset_index(drop=True)
)
abbrev_codes = assign_codes(non_highlight_sorted["subcategory"].tolist())

# Sanity check: 35 codes, all unique, all 3 letters/digits
assert len(abbrev_codes) == 35, f"Expected 35 codes, got {len(abbrev_codes)}"
assert len(set(abbrev_codes.values())) == 35, "Duplicate codes!"
assert all(len(c) == 3 for c in abbrev_codes.values()), "Non-3-char code!"

display_by_sub = dict(zip(cent_df["subcategory"], cent_df["display"]))


# ---------------------------------------------------------------------------
# Plot helper -- supports re-rendering with jitter for the overlap test
# ---------------------------------------------------------------------------
def relax_positions(pos: dict, min_dist: float, iters: int = 200) -> dict:
    """Iteratively push nodes apart so no two are closer than min_dist (in
    layout coordinates). Pure repulsion, no attractive force, so it preserves
    the spring-layout topology while opening up clusters."""
    nodes = list(pos.keys())
    p = np.array([pos[n] for n in nodes], dtype=float)
    for _ in range(iters):
        moved = False
        n = len(p)
        for i in range(n):
            for j in range(i + 1, n):
                d = p[i] - p[j]
                dist = np.linalg.norm(d)
                if dist < min_dist:
                    if dist < 1e-9:
                        d = np.random.default_rng(i * 31 + j).uniform(-1, 1, size=2)
                        dist = np.linalg.norm(d)
                    push = (min_dist - dist) / 2.0
                    unit = d / dist
                    p[i] += unit * push
                    p[j] -= unit * push
                    moved = True
        if not moved:
            break
    return {n: p[i] for i, n in enumerate(nodes)}


def render(seed: int, k_factor: float, jitter: float = 0.0,
           min_dist: float = 0.0):
    """Render the figure once. Returns (fig, ax, pos, label_artists)."""
    n_nodes = G.number_of_nodes()
    pos = nx.spring_layout(
        G, seed=seed, k=k_factor / np.sqrt(n_nodes), iterations=500
    )
    if jitter > 0:
        rng = np.random.default_rng(seed)
        for n in pos:
            pos[n] = pos[n] + rng.uniform(-jitter, jitter, size=2)
    if min_dist > 0:
        pos = relax_positions(pos, min_dist=min_dist)

    n_surg = np.array([G.nodes[n]["n_surgeries"] for n in G.nodes])
    sizes = 120 + np.sqrt(n_surg) * 18
    sizes = np.clip(sizes, 120, 2200)

    node_colors = [ROLE_COLOR[G.nodes[n]["role"]] for n in G.nodes]
    edgecolors = ["black" if n in HIGHLIGHTS else "#444444" for n in G.nodes]
    linewidths = [2.4 if n in HIGHLIGHTS else 0.6 for n in G.nodes]

    weights = np.array([G[u][v]["weight"] for u, v in G.edges])
    if len(weights) > 0:
        log_w = np.log1p(weights)
        log_w_norm = (log_w - log_w.min()) / max(log_w.max() - log_w.min(), 1e-9)
        edge_widths = 0.25 + log_w_norm * 2.75
        edge_alphas = 0.12 + log_w_norm * 0.55
    else:
        edge_widths = []
        edge_alphas = []

    fig, ax = plt.subplots(figsize=(14, 11), dpi=200)
    ax.set_axis_off()
    ax.set_facecolor("white")
    fig.patch.set_facecolor("white")

    edge_rgba = [(0.25, 0.25, 0.25, float(a)) for a in edge_alphas]
    nx.draw_networkx_edges(
        G, pos, ax=ax,
        arrows=True, arrowstyle="-|>", arrowsize=8,
        width=list(edge_widths),
        edge_color=edge_rgba,
        connectionstyle="arc3,rad=0.07",
        min_source_margin=8, min_target_margin=10,
    )
    nx.draw_networkx_nodes(
        G, pos, ax=ax,
        node_color=node_colors,
        node_size=list(sizes),
        edgecolors=edgecolors,
        linewidths=linewidths,
    )

    label_bbox = dict(
        boxstyle="round,pad=0.18",
        facecolor=(0.95, 0.95, 0.95, 0.85),
        edgecolor="none",
    )
    highlight_bbox = dict(
        boxstyle="round,pad=0.25",
        facecolor=(0.95, 0.95, 0.95, 0.92),
        edgecolor="black",
        linewidth=0.8,
    )

    label_artists: list = []
    # Highlighted -- full prose, slight offset, bold + outlined bbox
    for n in HIGHLIGHTS:
        if n not in G.nodes:
            continue
        x, y = pos[n]
        t = ax.annotate(
            G.nodes[n]["display"],
            xy=(x, y),
            xytext=(10, 10),
            textcoords="offset points",
            fontsize=10,
            fontweight="bold",
            color="black",
            ha="left",
            va="bottom",
            bbox=highlight_bbox,
            zorder=5,
        )
        label_artists.append(t)

    # Non-highlighted -- 3-letter codes, centered on node
    for n in G.nodes:
        if n in HIGHLIGHTS:
            continue
        x, y = pos[n]
        t = ax.text(
            x, y,
            abbrev_codes[n],
            fontsize=7,
            fontweight="bold",
            color="black",
            ha="center",
            va="center",
            bbox=label_bbox,
            zorder=4,
        )
        label_artists.append(t)

    # Legends
    legend_handles = [
        mpatches.Patch(facecolor=COLOR_INITIATOR, edgecolor="black", label="Initiator (polarity > 0.6)"),
        mpatches.Patch(facecolor=COLOR_BRIDGE, edgecolor="black", label="Bridge (polarity 0.4-0.6)"),
        mpatches.Patch(facecolor=COLOR_ENDPOINT, edgecolor="black", label="Endpoint (polarity < 0.4)"),
    ]
    role_legend = ax.legend(
        handles=legend_handles,
        loc="upper left",
        title="Role (gateway polarity)",
        frameon=True, framealpha=0.95,
        fontsize=10, title_fontsize=11,
    )
    ax.add_artist(role_legend)

    size_handles = [
        plt.scatter([], [], s=120, c="lightgray", edgecolors="black", label="few patients"),
        plt.scatter([], [], s=600, c="lightgray", edgecolors="black", label="many patients"),
        plt.scatter([], [], s=1800, c="lightgray", edgecolors="black", label="most patients"),
    ]
    size_legend = ax.legend(
        handles=size_handles,
        loc="lower left",
        title="Node size = patients affected",
        frameon=True, framealpha=0.95,
        fontsize=9, title_fontsize=10,
        labelspacing=1.4, borderpad=1.0,
    )
    ax.add_artist(size_legend)

    ax.set_title(
        "Figure 2. The complication network in lumbar spinal fusion",
        fontsize=14, fontweight="bold", pad=12,
    )

    fig.tight_layout()
    return fig, ax, pos, label_artists


# ---------------------------------------------------------------------------
# Overlap acceptance test
# ---------------------------------------------------------------------------
OVERLAP_THRESHOLD_PX = 5.0


def overlap_count(fig, label_artists) -> int:
    """Number of label-pair overlaps where overlap area exceeds 5x5 px (in display pixels)."""
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    bboxes = [a.get_window_extent(renderer=renderer) for a in label_artists]
    n = len(bboxes)
    overlaps = 0
    for i in range(n):
        for j in range(i + 1, n):
            b1, b2 = bboxes[i], bboxes[j]
            dx = min(b1.x1, b2.x1) - max(b1.x0, b2.x0)
            dy = min(b1.y1, b2.y1) - max(b1.y0, b2.y0)
            if dx > OVERLAP_THRESHOLD_PX and dy > OVERLAP_THRESHOLD_PX:
                overlaps += 1
    return overlaps


# Try increasing k + min_dist relaxation until no overlaps (or budget exhausted).
# (seed, k_factor, jitter, min_dist) -- min_dist is in spring-layout coords
# (typically [-1, 1] range, so 0.18 ~ 9% of canvas width).
ATTEMPTS = [
    (42, 2.2, 0.0, 0.0),
    (42, 3.0, 0.0, 0.18),
    (42, 3.5, 0.0, 0.22),
    (7,  3.5, 0.01, 0.24),
    (13, 4.0, 0.02, 0.26),
    (29, 4.5, 0.02, 0.28),
    (3,  5.0, 0.02, 0.30),
    (11, 5.5, 0.02, 0.32),
]

best_fig = None
best_overlaps = None
best_label_artists = None

for seed, k_factor, jit, mind in ATTEMPTS:
    fig, ax, pos, label_artists = render(
        seed=seed, k_factor=k_factor, jitter=jit, min_dist=mind
    )
    n_over = overlap_count(fig, label_artists)
    print(f"  attempt seed={seed} k={k_factor} jitter={jit} min_dist={mind}: "
          f"{n_over} overlapping label pairs")
    if best_overlaps is None or n_over < best_overlaps:
        if best_fig is not None:
            plt.close(best_fig)
        best_fig = fig
        best_overlaps = n_over
        best_label_artists = label_artists
    else:
        plt.close(fig)
    if n_over == 0:
        break

assert best_fig is not None
fig = best_fig

# Save final at the full 14"x11" canvas (no tight crop) so on-page rendering
# at 6.5" inherits a known 2800x2200 px target.
fig.savefig(OUT_PATH, dpi=200, facecolor="white")
plt.close(fig)

print(f"\nWrote: {OUT_PATH}")
print(f"Overlap acceptance test: {'PASS' if best_overlaps == 0 else f'FAIL ({best_overlaps} pairs > 5px overlap)'}")

# ---------------------------------------------------------------------------
# Print 3-letter code key (for caption)
# ---------------------------------------------------------------------------
print("\n3-letter abbreviation key (for figure caption):")
# Print sorted alphabetically by code for easy reading in caption
for sub, code in sorted(abbrev_codes.items(), key=lambda kv: kv[1]):
    print(f"  {code} = {display_by_sub[sub]}")
