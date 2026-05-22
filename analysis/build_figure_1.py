"""
Figure 1 builder - "What is a knowledge graph" (v5)

Teaching schematic for the v5 Results section. Renders a small directional
graph (Patient -> Surgery -> Complication 1 -> Complication 2) with
prose-labeled arrows. Designed to be one-screen readable with no underscores
anywhere.

v5 layout fix vs v4:
  - Widen canvas (15 in) and reposition nodes so arrows have >=1.0 unit of
    clear space between boxes.
  - Shrink arrow mutation_scale and add shrinkA/shrinkB so arrowheads stop
    at the box edge rather than cutting into text.
  - Move arrow labels to y-offset +0.45 (clearly above the arrow line, not
    sitting on box outlines).

Run from project root or any cwd; output path is absolute.
"""

import os
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch

OUT_PATH = Path(__file__).resolve().parent / "figures" / "Figure 1 - What is a knowledge graph.png"

# ---------- figure setup ----------
fig, ax = plt.subplots(figsize=(18.5, 4.5), dpi=300)
ax.set_xlim(0, 18.5)
ax.set_ylim(0, 4.5)
ax.set_axis_off()
fig.patch.set_facecolor("white")

# Color palette
COLOR_ENTITY = "#CFE2F3"   # light blue (Patient + Surgery)
COLOR_ENTITY_EDGE = "#3B6FA8"
COLOR_COMP = "#FBD8C2"     # light coral/peach (Complications)
COLOR_COMP_EDGE = "#C0653A"
COLOR_TEXT = "#1F1F1F"
COLOR_ARROW = "#3A3A3A"

# Node geometry (centers) — v5 spacing: x = 1.6, 5.5, 9.5, 13.0
nodes = [
    {"label": "Patient",                "x": 1.8,  "y": 2.25, "w": 2.2, "h": 1.1, "kind": "entity"},
    {"label": "Lumbar fusion surgery",  "x": 6.5,  "y": 2.25, "w": 3.8, "h": 1.1, "kind": "entity"},
    {"label": "Complication 1",         "x": 11.4, "y": 2.25, "w": 2.8, "h": 1.1, "kind": "complication"},
    {"label": "Complication 2",         "x": 16.6, "y": 2.25, "w": 2.8, "h": 1.1, "kind": "complication"},
]

def draw_node(ax, node):
    if node["kind"] == "entity":
        face, edge = COLOR_ENTITY, COLOR_ENTITY_EDGE
    else:
        face, edge = COLOR_COMP, COLOR_COMP_EDGE
    x, y, w, h = node["x"], node["y"], node["w"], node["h"]
    box = FancyBboxPatch(
        (x - w / 2, y - h / 2), w, h,
        boxstyle="round,pad=0.02,rounding_size=0.25",
        linewidth=1.8, edgecolor=edge, facecolor=face,
    )
    ax.add_patch(box)
    ax.text(
        x, y, node["label"],
        ha="center", va="center",
        fontsize=15, color=COLOR_TEXT,
        fontfamily="DejaVu Sans", fontweight="bold",
    )

for n in nodes:
    draw_node(ax, n)

# ---------- arrows with prose labels ----------
def draw_arrow(ax, src, dst, label):
    # Compute right edge of src and left edge of dst
    x_start = src["x"] + src["w"] / 2 + 0.05
    x_end = dst["x"] - dst["w"] / 2 - 0.05
    y = src["y"]
    arrow = FancyArrowPatch(
        (x_start, y), (x_end, y),
        arrowstyle="-|>", mutation_scale=18,
        linewidth=2.0, color=COLOR_ARROW,
        shrinkA=8, shrinkB=8,
    )
    ax.add_patch(arrow)
    mid_x = (x_start + x_end) / 2
    ax.text(
        mid_x, y + 0.45, label,
        ha="center", va="bottom",
        fontsize=14, fontstyle="italic",
        color=COLOR_TEXT, fontfamily="DejaVu Sans",
    )

draw_arrow(ax, nodes[0], nodes[1], "had")
draw_arrow(ax, nodes[1], nodes[2], "resulted in")
draw_arrow(ax, nodes[2], nodes[3], "preceded")

# ---------- title and caption ----------
ax.text(
    9.25, 4.15, "What is a knowledge graph?",
    ha="center", va="center",
    fontsize=18, fontweight="bold",
    color=COLOR_TEXT, fontfamily="DejaVu Sans",
)

caption = (
    "Nodes represent real-world entities (a patient, a surgery, a clinical complication); "
    "arrows are directional, prose-labeled relationships that describe how one entity preceded another."
)
ax.text(
    9.25, 0.55, caption,
    ha="center", va="center",
    fontsize=11, color=COLOR_TEXT, fontfamily="DejaVu Sans",
    wrap=True,
)

# ---------- legend dots ----------
ax.scatter([1.0], [3.55], s=180, color=COLOR_ENTITY, edgecolor=COLOR_ENTITY_EDGE, linewidth=1.5, zorder=3)
ax.text(1.25, 3.55, "Entity", va="center", ha="left", fontsize=11, color=COLOR_TEXT)
ax.scatter([2.6], [3.55], s=180, color=COLOR_COMP, edgecolor=COLOR_COMP_EDGE, linewidth=1.5, zorder=3)
ax.text(2.85, 3.55, "Complication", va="center", ha="left", fontsize=11, color=COLOR_TEXT)

# ---------- save ----------
os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
# Save without tight bbox so the full 15 in canvas is preserved (>=4500 px at 300 dpi).
plt.savefig(OUT_PATH, dpi=300, facecolor="white")
plt.close(fig)
print(f"Wrote: {OUT_PATH}")
