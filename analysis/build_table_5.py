"""Build Table 5 — Bridges: bidirectional cascades.

Two sub-tables in one DOCX:
  Table 5A: Bridges as downstream sources (top-3 Bonferroni-sig downstream
            partners per bridge).
  Table 5B: Bridges as upstream sinks    (top-3 Bonferroni-sig upstream
            partners per bridge).

Source: all_components_validation.csv (filtered by anchor_role == 'Bridge').
Top 3 per (anchor, direction) by adjusted_or descending.

5 of the 18 bridges have zero Bonferroni-sig pairs in any direction
(bleed_hemorrhage, cdvs_cardiac_arrest, pressure_ulcer_stage_4,
renal_new_dialysis_dependence, resp_ARDS) — rendered as a single italic
placeholder row in both 5A and 5B.

AKI (renal_new_AKI) appears as one redirect row in both panels pointing the
reader to Table 3 Panel B for full detail.

Formatting recipe mirrors v4/build_table_3.py.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
from docx import Document
from docx.enum.table import WD_ALIGN_VERTICAL
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.oxml import OxmlElement
from docx.shared import Pt


# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
HERE = Path(__file__).resolve().parent
AKI_DIR = HERE.parent / "data"
SRC_VALIDATION = AKI_DIR / "all_components_validation.csv"
SRC_SUMMARY = AKI_DIR / "all_components_summary.json"
CENTRALITY = AKI_DIR / "centrality_table.csv"
OUT_PATH = HERE / "tables" / "Table 5 - Bridges bidirectional cascades.docx"

DAGGER = "†"   # †
EN_DASH = "–"  # –


# ---------------------------------------------------------------------------
# Subcategory -> prose name map (copied from v4/build_table_3.py)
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
    "infefct_pneumonia": "Pneumonia",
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
    if key in NAME_MAP:
        return NAME_MAP[key]
    raise KeyError(f"No prose mapping for {key!r}")


# 18 bridges per v5 plan
BRIDGES = [
    "cdvs_cardiac_arrhythmia",
    "renal_new_AKI",
    "resp_general_comp",
    "bleed_hemorrhage",
    "resp_failure_postop",
    "renal_new_dialysis_dependence",
    "cdvs_heart_failure",
    "gi_postop_ileus",
    "cdvs_cardiac_arrest",
    "pressure_ulcer_stage_4",
    "throm_PE",
    "neuro_nerve_comp",
    "neuro_stroke",
    "cdvs_acute_myocardial_infarction",
    "bleed_hematoma",
    "throm_DVT",
    "infect_septic_shock",
    "resp_ARDS",
]


# ---------------------------------------------------------------------------
# Formatting helpers (copied from v4/build_table_3.py)
# ---------------------------------------------------------------------------
def fmt_p(p: float) -> str:
    if pd.isna(p):
        return "n/a"
    if p < 1e-3:
        return "<0.001"
    return f"{p:.3g}"


def fmt_or(or_val: float, lo: float | None = None, hi: float | None = None) -> str:
    if pd.isna(or_val):
        return "n/a"
    if lo is None or hi is None or pd.isna(lo) or pd.isna(hi):
        return f"{or_val:.2f}"
    return f"{or_val:.2f} ({lo:.2f}{EN_DASH}{hi:.2f})"


def fmt_n(n: int | float) -> str:
    if pd.isna(n):
        return "n/a"
    return f"{int(n):,}"


# ---------------------------------------------------------------------------
# Row builders
# ---------------------------------------------------------------------------
def _build_row_from_validation(r: pd.Series) -> dict:
    """Construct a dict with formatted columns for one validation row.

    Honors separation_flag: if True, render Fisher OR / fisher_p with a
    dagger so the row is flagged as unadjusted (complete separation).
    """
    sep = bool(r["separation_flag"])
    if sep:
        or_val = r["fisher_or"]
        p_val = r["fisher_p"]
        # No CI for Fisher
        or_str = f"{or_val:.2f}" if pd.notna(or_val) and or_val != float("inf") else "n/a"
        if or_val == float("inf"):
            or_str = "∞"  # ∞
        partner_label = prose(r["target"]) + DAGGER
        or_sort = or_val if pd.notna(or_val) and or_val != float("inf") else 1e9
    else:
        or_val = r["adjusted_or"]
        or_str = fmt_or(or_val, r.get("ci_lower"), r.get("ci_upper"))
        p_val = r["adjusted_p"]
        partner_label = prose(r["target"])
        or_sort = or_val if pd.notna(or_val) else -1.0

    return {
        "anchor": r["anchor"],
        "target": r["target"],
        "partner_label": partner_label,
        "n_str": fmt_n(r["n_exposed"]),
        "or_str": or_str,
        "p_str": fmt_p(p_val),
        "or_sort": or_sort,
    }


def build_section_rows(direction: str) -> list[dict]:
    """Produce ordered rows for either 'downstream' (5A) or 'upstream' (5B).

    For each of the 18 bridges (sorted alphabetically by prose name):
      * If bridge == renal_new_AKI: insert a single redirect row.
      * If bridge has zero Bonferroni-sig pairs in this direction: one
        italic placeholder row.
      * Else: top-3 Bonferroni-sig partners by adjusted_or descending.
    """
    df = pd.read_csv(SRC_VALIDATION)
    df = df[(df["anchor_role"] == "Bridge") & (df["direction"] == direction)].copy()

    with open(SRC_SUMMARY) as f:
        summary = json.load(f)

    bridges_sorted = sorted(BRIDGES, key=lambda b: prose(b).lower())
    rows: list[dict] = []

    for b in bridges_sorted:
        bridge_label = prose(b)

        # AKI special handling:
        #  - 5A (downstream): redirect to Table 3 Panel B (covers AKI downstream).
        #  - 5B (upstream): render the actual top-3 upstream pairs from the CSV;
        #    Panel B does NOT cover AKI upstream, so the redirect here would point
        #    the reader at the wrong data.
        if b == "renal_new_AKI":
            if direction == "downstream":
                rows.append({
                    "is_first_in_group": True,
                    "is_redirect": True,
                    "is_placeholder": False,
                    "bridge_label": bridge_label,
                    "partner_label": (
                        f"{bridge_label} — see Table 3 Panel B for full top-3"
                    ),
                    "n_str": "",
                    "or_str": "",
                    "p_str": "",
                })
                continue
            # direction == "upstream": fall through to the standard top-3 path
            # (no redirect — actual AKI upstream pairs render below).

        # Zero Bonferroni-sig pairs in this direction => placeholder
        sig_key = f"n_bonferroni_sig_{direction}"
        sig_count = summary.get(b, {}).get(sig_key, 0)
        sub = df[df["anchor"] == b]
        # Only Bonferroni-sig pairs are eligible
        sub = sub[sub["bonferroni_sig"] == True]  # noqa: E712

        if sig_count == 0 or sub.empty:
            rows.append({
                "is_first_in_group": True,
                "is_redirect": False,
                "is_placeholder": True,
                "bridge_label": bridge_label,
                "partner_label": (
                    f"No Bonferroni-significant {direction} pairs"
                ),
                "n_str": "",
                "or_str": "",
                "p_str": "",
            })
            continue

        # Build all candidate rows then pick top-3 by or_sort desc
        cand = [_build_row_from_validation(r) for _, r in sub.iterrows()]
        cand.sort(key=lambda x: x["or_sort"], reverse=True)
        top = cand[:3]
        for i, c in enumerate(top):
            rows.append({
                "is_first_in_group": (i == 0),
                "is_redirect": False,
                "is_placeholder": False,
                "bridge_label": bridge_label if i == 0 else "",
                "partner_label": c["partner_label"],
                "n_str": c["n_str"],
                "or_str": c["or_str"],
                "p_str": c["p_str"],
            })

    return rows


# ---------------------------------------------------------------------------
# DOCX construction (mirrors v4/build_table_3.py)
# ---------------------------------------------------------------------------
def _set_cell_border(cell, **kwargs):
    tc = cell._tc
    tcPr = tc.get_or_add_tcPr()
    tcBorders = tcPr.find(qn("w:tcBorders"))
    if tcBorders is None:
        tcBorders = OxmlElement("w:tcBorders")
        tcPr.append(tcBorders)
    for edge in ("top", "left", "bottom", "right"):
        if edge in kwargs:
            spec = kwargs[edge]
            tag = qn(f"w:{edge}")
            existing = tcBorders.find(tag)
            if existing is not None:
                tcBorders.remove(existing)
            if spec is None:
                continue
            el = OxmlElement(f"w:{edge}")
            el.set(qn("w:val"), spec.get("val", "single"))
            el.set(qn("w:sz"), str(spec.get("sz", 4)))
            el.set(qn("w:color"), spec.get("color", "000000"))
            tcBorders.append(el)


def _add_title(doc: Document):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.LEFT
    run = p.add_run("Table 5. Bridges: bidirectional cascades.")
    run.bold = True
    run.font.size = Pt(11)


def _add_panel_heading(doc: Document, text: str):
    p = doc.add_paragraph()
    run = p.add_run(text)
    run.bold = True
    run.font.size = Pt(10)


def _add_section_table(doc: Document, headers: list[str], rows: list[dict]):
    """Render one of the two sub-tables.

    rows is a list of dicts with keys: bridge_label, partner_label, n_str,
    or_str, p_str, is_first_in_group, is_redirect, is_placeholder.
    """
    table = doc.add_table(rows=1 + len(rows), cols=len(headers))
    table.autofit = True

    # Header row
    hdr = table.rows[0].cells
    for i, h in enumerate(headers):
        hdr[i].text = ""
        p = hdr[i].paragraphs[0]
        run = p.add_run(h)
        run.bold = True
        run.font.size = Pt(10)
        hdr[i].vertical_alignment = WD_ALIGN_VERTICAL.BOTTOM
        _set_cell_border(
            hdr[i],
            top={"sz": 8},
            bottom={"sz": 6},
            left=None,
            right=None,
        )

    # Body rows
    for ri, row in enumerate(rows):
        tr = table.rows[ri + 1].cells
        cells_text = [
            row["bridge_label"],
            row["partner_label"],
            row["n_str"],
            row["or_str"],
            row["p_str"],
        ]
        for ci, val in enumerate(cells_text):
            tr[ci].text = ""
            p = tr[ci].paragraphs[0]
            run = p.add_run(val)
            run.font.size = Pt(10)
            # Placeholder rows: italic 9pt for the partner column message
            if row.get("is_placeholder") and ci == 1:
                run.font.size = Pt(9)
                run.italic = True
            # Redirect rows: italic for the partner column
            if row.get("is_redirect") and ci == 1:
                run.italic = True
            tr[ci].vertical_alignment = WD_ALIGN_VERTICAL.CENTER

            if ri == len(rows) - 1:
                _set_cell_border(
                    tr[ci], top=None, bottom={"sz": 8}, left=None, right=None
                )
            else:
                _set_cell_border(
                    tr[ci], top=None, bottom=None, left=None, right=None
                )

    # Right-align numeric columns (2, 3, 4 = n, OR, p)
    for ri in range(len(rows) + 1):
        for ci in (2, 3, 4):
            cell = table.rows[ri].cells[ci]
            for p in cell.paragraphs:
                p.alignment = WD_ALIGN_PARAGRAPH.RIGHT


def _add_footnote(doc: Document, text: str):
    p = doc.add_paragraph()
    run = p.add_run(text)
    run.font.size = Pt(9)
    run.italic = True


# ---------------------------------------------------------------------------
# Summary statistics for footnote
# ---------------------------------------------------------------------------
def _compute_summary_stats() -> tuple[int, int, int, list[str]]:
    """Return (X_lr_fit, Y_bonferroni_sig, Z_adj_or_gt1, zero_pair_bridges).

    Y = number of Bonferroni-significant candidate pairs from the Fisher
        screen, summed from summary JSON across both directions for all 18
        bridges.
    X = number of those Y pairs that entered covariate-adjusted logistic
        regression (top three per direction per bridge), i.e. the CSV row
        count for anchor_role == 'Bridge'.
    Z = of the X LR-fit pairs, count with adjusted_or > 1 (Fisher OR > 1 for
        separation rows).
    """
    with open(SRC_SUMMARY) as f:
        summary = json.load(f)

    Y = sum(
        summary[br]["n_bonferroni_sig_downstream"]
        + summary[br]["n_bonferroni_sig_upstream"]
        for br in BRIDGES
    )

    df = pd.read_csv(SRC_VALIDATION)
    b = df[df["anchor_role"] == "Bridge"].copy()
    X = len(b)

    def adj_gt1(row):
        if bool(row["separation_flag"]):
            return pd.notna(row["fisher_or"]) and row["fisher_or"] > 1
        return pd.notna(row["adjusted_or"]) and row["adjusted_or"] > 1

    Z = int(b.apply(adj_gt1, axis=1).sum())

    zero_pair = []
    for br in BRIDGES:
        s = summary.get(br, {})
        if s.get("n_bonferroni_sig_downstream", 0) == 0 and \
                s.get("n_bonferroni_sig_upstream", 0) == 0:
            zero_pair.append(br)
    return X, Y, Z, zero_pair


# ---------------------------------------------------------------------------
# Main builder
# ---------------------------------------------------------------------------
def build_doc():
    rows_a = build_section_rows("downstream")
    rows_b = build_section_rows("upstream")

    # Per-bridge row distribution diagnostic
    def _distribution(rows: list[dict]) -> dict:
        dist: dict[str, int] = {}
        last_bridge = None
        for r in rows:
            if r["is_first_in_group"]:
                last_bridge = r["bridge_label"]
                dist[last_bridge] = dist.get(last_bridge, 0) + 1
            else:
                dist[last_bridge] = dist.get(last_bridge, 0) + 1
        return dist

    dist_a = _distribution(rows_a)
    dist_b = _distribution(rows_b)
    print(f"Table 5A rows: {len(rows_a)}")
    print(f"Table 5B rows: {len(rows_b)}")
    print("5A bridge distribution:")
    for k, v in dist_a.items():
        print(f"  {k}: {v}")
    print("5B bridge distribution:")
    for k, v in dist_b.items():
        print(f"  {k}: {v}")

    X, Y, Z, zero_pair = _compute_summary_stats()
    zero_pair_labels = [prose(b) for b in zero_pair]
    print(f"\nX (Bonferroni-sig): {X}; Y (candidate pairs validated): {Y}; "
          f"Z (adjusted OR > 1): {Z}")
    print(f"Zero-pair bridges ({len(zero_pair)}): {zero_pair_labels}")

    doc = Document()

    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(10)

    _add_title(doc)

    # ----- Table 5A -----
    _add_panel_heading(
        doc,
        "Table 5A. Bridges as downstream sources "
        "(top three Bonferroni-significant downstream partners per bridge).",
    )
    headers_a = [
        "Bridge",
        "Downstream complication",
        "Patients (n)",
        "Adjusted odds ratio (95% CI)",
        "p-value",
    ]
    _add_section_table(doc, headers_a, rows_a)
    doc.add_paragraph()

    # ----- Table 5B -----
    _add_panel_heading(
        doc,
        "Table 5B. Bridges as upstream sinks "
        "(top three Bonferroni-significant upstream partners per bridge).",
    )
    headers_b = [
        "Bridge",
        "Upstream complication",
        "Patients (n)",
        "Adjusted odds ratio (95% CI)",
        "p-value",
    ]
    _add_section_table(doc, headers_b, rows_b)
    doc.add_paragraph()

    # ----- Footnotes -----
    _add_footnote(
        doc,
        f"Across all 18 bridges, Y={Y} candidate cascade pairs reached "
        f"Bonferroni significance; X={X} entered covariate-adjusted logistic "
        f"regression (top three per direction per bridge); Z={Z} retained "
        f"adjusted odds ratio > 1.",
    )
    _add_footnote(
        doc,
        "Five bridges (hemorrhage, cardiac arrest, pressure ulcer stage 4, "
        "new dialysis dependence, acute respiratory distress syndrome) "
        "yielded no Bonferroni-significant pairs in either direction and are "
        "listed with a placeholder row.",
    )
    _add_footnote(
        doc,
        "In Table 5A, acute kidney injury is shown as a single redirect row; "
        "its full top-three downstream partners are reported in Table 3 Panel "
        "B. In Table 5B, acute kidney injury's three top upstream partners "
        "are listed in full.",
    )
    _add_footnote(
        doc,
        "Adjusted odds ratios from logistic regression controlling for age, "
        "sex, race, BMI, multi-level fusion, instrumentation, and "
        "pre-operative comorbidities and laboratory values.",
    )
    _add_footnote(
        doc,
        f"{DAGGER} Unadjusted odds ratio from Fisher's exact test "
        "(covariate-adjusted model failed to converge owing to complete "
        "separation).",
    )
    _add_footnote(
        doc,
        "Bonferroni significance threshold: α = 5.0×10⁻⁵ "
        "(Bonferroni correction for 995 directed pair tests in the elective "
        "lumbar fusion cohort).",
    )

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    doc.save(OUT_PATH)
    print(f"\nSaved to: {OUT_PATH}")


if __name__ == "__main__":
    build_doc()
