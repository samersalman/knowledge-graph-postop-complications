"""Build Table 4 — Initiators: validated downstream cascades (all 4 initiators).

Stacked four-panel DOCX (one panel per Initiator anchor):
  Panel 4A: bleed_acute_blood_loss_anemia (top 3 — see Table 3 Panel A for full)
  Panel 4B: neuro_postop_comp
  Panel 4C: msk_postop_comp
  Panel 4D: device_comp

Source data: all_components_validation.csv filtered to anchor_role == "Initiator"
and direction == "downstream", top 5 per anchor by adjusted_or descending.

Formatting mirrors v4/build_table_3.py Panel A exactly (Calibri 10 pt body, bold
10-pt headers; top sz=8 + bottom sz=6 borders on header; bottom sz=8 on last row;
no L/R borders; right-align numeric columns).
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
OUT_PATH = HERE / "tables" / "Table 4 - Initiators validated downstream cascades.docx"

VALIDATION_CSV = AKI_DIR / "all_components_validation.csv"
SUMMARY_JSON = AKI_DIR / "all_components_summary.json"
CENTRALITY = AKI_DIR / "centrality_table.csv"

DAGGER = "†"
EN_DASH = "–"

# Initiator panel definitions (key, panel letter, prose label)
INITIATORS = [
    ("bleed_acute_blood_loss_anemia", "A", "acute blood-loss anemia"),
    ("neuro_postop_comp", "B", "post-operative neurologic complications"),
    ("msk_postop_comp", "C", "post-operative musculoskeletal complications"),
    ("device_comp", "D", "device complications"),
]

# Panel 4A is the abbreviated reference panel (top 3); rest are top 5.
PANEL_A_ROW_LIMIT = 3
DEFAULT_ROW_LIMIT = 5


# ---------------------------------------------------------------------------
# Subcategory -> prose name map (mirrors build_table_3.py NAME_MAP)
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
# Build row data per initiator
# ---------------------------------------------------------------------------
def load_initiator_rows() -> dict[str, pd.DataFrame]:
    """Return dict of anchor -> top-K rows DataFrame, sorted by adjusted_or desc."""
    df = pd.read_csv(VALIDATION_CSV)
    df = df[(df["anchor_role"] == "Initiator") & (df["direction"] == "downstream")].copy()

    out = {}
    for anchor, _letter, _label in INITIATORS:
        sub = df[df["anchor"] == anchor].copy()

        # Sort: separation rows fall back to fisher_or; non-separation use adjusted_or.
        # CSV currently has no separation rows for initiators, but handle generally.
        def or_for_sort(row):
            if row.get("separation_flag", False):
                return row["fisher_or"]
            v = row["adjusted_or"]
            return v if pd.notna(v) else row["fisher_or"]

        sub["_or_sort"] = sub.apply(or_for_sort, axis=1)
        sub = sub.sort_values("_or_sort", ascending=False)
        out[anchor] = sub
    return out


def build_panel_rows(sub: pd.DataFrame, row_limit: int) -> list[dict]:
    """Build row dicts for one initiator panel."""
    rows: list[dict] = []
    for _, r in sub.head(row_limit).iterrows():
        target = r["target"]
        label = prose(target)
        sep = bool(r.get("separation_flag", False))
        if sep:
            label = label + DAGGER
            or_val = r["fisher_or"]
            p_val = r["fisher_p"]
            or_str = fmt_or(or_val)  # no CI for separation rows
        else:
            or_val = r["adjusted_or"]
            p_val = r["adjusted_p"]
            or_str = fmt_or(or_val, r["ci_lower"], r["ci_upper"])

        rows.append({
            "label": label,
            "n": r["n_events"],
            "or_str": or_str,
            "p_str": fmt_p(p_val),
        })
    return rows


# ---------------------------------------------------------------------------
# Footer X / Y / Z computation
# ---------------------------------------------------------------------------
def compute_xyz() -> tuple[int, int, int]:
    """Compute footer summary numbers.

    Y = sum of n_bonferroni_sig_downstream from the Fisher screen (summary JSON)
        for the 4 initiators — number of Bonferroni-significant candidate pairs.
    X = number of those Bonferroni-sig pairs carried into covariate-adjusted
        logistic regression (capped at top 5 per anchor-direction) = CSV row count.
    Z = of the X LR-fit pairs, count with adjusted_or > 1 (Fisher OR > 1 for
        separation rows).
    """
    with open(SUMMARY_JSON) as f:
        summary = json.load(f)

    y = sum(summary[k]["n_bonferroni_sig_downstream"] for k, _, _ in INITIATORS)

    df = pd.read_csv(VALIDATION_CSV)
    ini = df[(df["anchor_role"] == "Initiator") & (df["direction"] == "downstream")].copy()
    x = len(ini)

    def adj_gt1(row):
        if bool(row.get("separation_flag", False)):
            return pd.notna(row["fisher_or"]) and row["fisher_or"] > 1
        return pd.notna(row["adjusted_or"]) and row["adjusted_or"] > 1

    z = int(ini.apply(adj_gt1, axis=1).sum())

    return x, y, z


# ---------------------------------------------------------------------------
# DOCX construction (mirrors build_table_3.py)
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
    run = p.add_run(
        "Table 4. Initiators: validated downstream cascades."
    )
    run.bold = True
    run.font.size = Pt(11)


def _add_panel_heading(doc: Document, text: str):
    p = doc.add_paragraph()
    run = p.add_run(text)
    run.bold = True
    run.font.size = Pt(10)


def _add_panel_caption(doc: Document, text: str):
    p = doc.add_paragraph()
    run = p.add_run(text)
    run.italic = True
    run.font.size = Pt(9)


def _add_panel_table(doc: Document, headers: list[str], rows: list[list[str]]):
    table = doc.add_table(rows=1 + len(rows), cols=len(headers))
    table.autofit = True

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

    for ri, row in enumerate(rows):
        tr = table.rows[ri + 1].cells
        for ci, val in enumerate(row):
            tr[ci].text = ""
            p = tr[ci].paragraphs[0]
            run = p.add_run(val)
            run.font.size = Pt(10)
            tr[ci].vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            if ri == len(rows) - 1:
                _set_cell_border(tr[ci], top=None, bottom={"sz": 8}, left=None, right=None)
            else:
                _set_cell_border(tr[ci], top=None, bottom=None, left=None, right=None)

    # Right-align numeric columns 1, 2, 3 (n, OR, p)
    for ri in range(len(rows) + 1):
        for ci in (1, 2, 3):
            cell = table.rows[ri].cells[ci]
            for p in cell.paragraphs:
                p.alignment = WD_ALIGN_PARAGRAPH.RIGHT


def _add_footnote(doc: Document, text: str):
    p = doc.add_paragraph()
    run = p.add_run(text)
    run.font.size = Pt(9)
    run.italic = True


# ---------------------------------------------------------------------------
# Build
# ---------------------------------------------------------------------------
def build_doc():
    init_data = load_initiator_rows()

    panel_row_specs: list[tuple[str, str, str, list[dict], str | None]] = []
    # (anchor_key, panel_letter, anchor_label, rows, optional caption)
    for anchor, letter, label in INITIATORS:
        sub = init_data[anchor]
        if anchor == "bleed_acute_blood_loss_anemia":
            limit = PANEL_A_ROW_LIMIT
            caption = "See Table 3 Panel A for the full anemia → downstream panel."
        else:
            limit = DEFAULT_ROW_LIMIT
            caption = None
        rows = build_panel_rows(sub, limit)
        panel_row_specs.append((anchor, letter, label, rows, caption))

    # Sanity print
    for anchor, letter, _label, rows, _cap in panel_row_specs:
        print(f"Panel 4{letter} ({anchor}): {len(rows)} rows")

    counts = [len(r) for _, _, _, r, _ in panel_row_specs]
    expected = [PANEL_A_ROW_LIMIT, DEFAULT_ROW_LIMIT, DEFAULT_ROW_LIMIT, DEFAULT_ROW_LIMIT]
    assert counts == expected, f"Row counts {counts} != {expected}"

    x, y, z = compute_xyz()
    print(f"Footer counts: X={x}, Y={y}, Z={z}")

    doc = Document()
    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(10)

    _add_title(doc)

    headers = [
        "Downstream complication",
        "Patients affected (n)",
        "Adjusted odds ratio (95% CI)",
        "p-value",
    ]

    for anchor, letter, label, rows, caption in panel_row_specs:
        heading = (
            f"Panel 4{letter}. Initiator: {label} → top downstream cascades."
        )
        _add_panel_heading(doc, heading)
        if caption:
            _add_panel_caption(doc, caption)
        body_rows = [[r["label"], fmt_n(r["n"]), r["or_str"], r["p_str"]] for r in rows]
        _add_panel_table(doc, headers, body_rows)
        doc.add_paragraph()

    # Footnotes
    _add_footnote(
        doc,
        "Adjusted odds ratios from logistic regression controlling for age, sex, race, "
        "BMI, multi-level fusion, instrumentation, and pre-operative comorbidities and "
        "laboratory values. Top five Bonferroni-significant downstream pairs per "
        "initiator, ranked by adjusted odds ratio.",
    )
    _add_footnote(
        doc,
        f"{DAGGER} Unadjusted odds ratio from Fisher's exact test "
        "(complete or quasi-complete separation; covariate-adjusted CI not estimable).",
    )
    # Build the X/Y/Z line with proper unicode
    summary_line = (
        f"Across all 4 initiators, Y={y} candidate cascade pairs reached "
        f"Bonferroni significance (α = 5.0×10⁻⁵); "
        f"X={x} entered covariate-adjusted logistic regression "
        f"(top five per initiator); "
        f"Z={z} retained adjusted odds ratio > 1."
    )
    _add_footnote(doc, summary_line)

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    doc.save(OUT_PATH)
    size = OUT_PATH.stat().st_size
    print(f"Saved to: {OUT_PATH}")
    print(f"File size: {size:,} bytes")


if __name__ == "__main__":
    build_doc()
