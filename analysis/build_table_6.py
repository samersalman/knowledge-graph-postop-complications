"""Build Table 6 — Endpoints: validated upstream cascades.

Stacked DOCX with one panel per endpoint (16 total). Top 5 upstream
Bonferroni-significant pairs each, mirroring Table 3 Panel C formatting.

Source data: all_components_validation.csv filtered to
  anchor_role == "Endpoint" AND direction == "upstream"

Three endpoints with zero Bonferroni-significant upstream pairs render a
single italic placeholder row. infect_device_related is collapsed to its
top 3 upstream pairs with a redirect to Table 3 Panel C.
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
V5_DIR = HERE
OUT_PATH = HERE / "tables" / "Table 6 - Endpoints validated upstream cascades.docx"

VALIDATION = AKI_DIR / "all_components_validation.csv"
SUMMARY = AKI_DIR / "all_components_summary.json"
CENTRALITY = AKI_DIR / "centrality_table.csv"

DAGGER = "†"   # †
EN_DASH = "–"  # –


# ---------------------------------------------------------------------------
# Subcategory -> prose name map (mirror v4/build_table_3.py)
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
# Endpoint list (16) — sorted alphabetically by prose name when paneled
# ---------------------------------------------------------------------------
ENDPOINTS_16 = [
    "neuro_motor_sensory_deficit",
    "cdvs_vessel_injury",
    "infefct_pneumonia",
    "infect_sepsis",
    "infect_UTI",
    "bleed_seroma",
    "wound_non_infectious_comp",
    "infect_SSI",
    "throm_other",
    "other_complications",
    "wound_dehiscence",
    "pressure_induced_deep_tissue_injury",
    "infect_spine",
    "pressure_ulcer_stage_3",
    "infect_device_related",
    "pressure_ulcer_unstageable",
]

ZERO_PAIR_ENDPOINTS = {
    "pressure_induced_deep_tissue_injury",
    "pressure_ulcer_stage_3",
    "pressure_ulcer_unstageable",
}

DEVICE_RELATED_TOP_N = 3   # collapse infect_device_related panel


# ---------------------------------------------------------------------------
# Formatting helpers
# ---------------------------------------------------------------------------
def fmt_p(p) -> str:
    if pd.isna(p):
        return "n/a"
    if p < 1e-3:
        return "<0.001"
    return f"{p:.3g}"


def fmt_or(or_val, lo=None, hi=None) -> str:
    if pd.isna(or_val):
        return "n/a"
    if lo is None or hi is None or pd.isna(lo) or pd.isna(hi):
        return f"{or_val:.2f}"
    return f"{or_val:.2f} ({lo:.2f}{EN_DASH}{hi:.2f})"


def fmt_n(n) -> str:
    if pd.isna(n):
        return "n/a"
    return f"{int(n):,}"


# ---------------------------------------------------------------------------
# Build per-panel rows
# ---------------------------------------------------------------------------
def build_panel_rows(
    endpoint: str,
    val: pd.DataFrame,
    centrality: dict,
    top_n: int = 5,
) -> list[dict]:
    """Top-N upstream Bonferroni-sig rows for `endpoint`.

    For separation_flag==True rows, use fisher_or with dagger and fisher_p.
    Otherwise use adjusted_or + ci_lower/upper + adjusted_p.
    Sort by adjusted_or descending; separation rows fall to the bottom.
    """
    rows = val[(val["anchor"] == endpoint) & (val["direction"] == "upstream")].copy()
    if rows.empty:
        return []

    out = []
    for _, r in rows.iterrows():
        pred = r["target"]
        sep = bool(r.get("separation_flag", False))
        if sep:
            or_val = r["fisher_or"]
            lo = None
            hi = None
            p_val = r["fisher_p"]
            label = prose(pred) + DAGGER
            or_str = "n/a" if pd.isna(or_val) or or_val == float("inf") else f"{or_val:.2f}"
            sort_key = -1.0  # push to bottom
        else:
            or_val = r["adjusted_or"]
            lo = r["ci_lower"]
            hi = r["ci_upper"]
            p_val = r["adjusted_p"]
            label = prose(pred)
            or_str = fmt_or(or_val, lo, hi)
            sort_key = or_val if not pd.isna(or_val) else 0.0

        out.append({
            "predecessor": pred,
            "label": label,
            "n": centrality.get(pred),
            "or_str": or_str,
            "p_str": fmt_p(p_val),
            "or_sort": sort_key,
            "separation": sep,
        })

    out.sort(key=lambda x: x["or_sort"], reverse=True)
    return out[:top_n]


# ---------------------------------------------------------------------------
# DOCX construction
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
    run = p.add_run("Table 6. Endpoints: validated upstream cascades.")
    run.bold = True
    run.font.size = Pt(11)


def _add_panel_heading(doc: Document, text: str):
    p = doc.add_paragraph()
    run = p.add_run(text)
    run.bold = True
    run.font.size = Pt(10)


def _add_panel_table(doc: Document, headers: list[str], rows: list[list[str]]):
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

    # Right-align numeric columns 1, 2, 3
    for ri in range(len(rows) + 1):
        for ci in (1, 2, 3):
            cell = table.rows[ri].cells[ci]
            for p in cell.paragraphs:
                p.alignment = WD_ALIGN_PARAGRAPH.RIGHT


def _add_placeholder_table(doc: Document, headers: list[str], message: str):
    """Single-row table whose body cell is an italic 9pt placeholder spanning all columns."""
    table = doc.add_table(rows=2, cols=len(headers))
    table.autofit = True

    # Header row (same as a real panel)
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

    # Single placeholder row — message in column 0, blanks elsewhere; bottom border on all
    body = table.rows[1].cells
    for ci in range(len(headers)):
        body[ci].text = ""
        p = body[ci].paragraphs[0]
        if ci == 0:
            run = p.add_run(message)
            run.italic = True
            run.font.size = Pt(9)
        body[ci].vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        _set_cell_border(body[ci], top=None, bottom={"sz": 8}, left=None, right=None)


def _add_footnote(doc: Document, text: str):
    p = doc.add_paragraph()
    run = p.add_run(text)
    run.font.size = Pt(9)
    run.italic = True


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def build_doc():
    val = pd.read_csv(VALIDATION)
    val_ep = val[(val["anchor_role"] == "Endpoint") & (val["direction"] == "upstream")].copy()
    centrality = pd.read_csv(CENTRALITY).set_index("subcategory")["n_surgeries"].to_dict()

    with open(SUMMARY) as f:
        summary = json.load(f)

    # Detect zero-pair endpoints from JSON (per spec; restrict to the 16 endpoints)
    zero_pair_detected = {
        ep for ep in ENDPOINTS_16
        if summary.get(ep, {}).get("n_bonferroni_sig_upstream", 0) == 0
    }
    assert zero_pair_detected == ZERO_PAIR_ENDPOINTS, (
        f"Mismatch in zero-pair endpoints: detected={zero_pair_detected} expected={ZERO_PAIR_ENDPOINTS}"
    )

    # Sort endpoints alphabetically by prose name
    endpoints_sorted = sorted(ENDPOINTS_16, key=lambda k: prose(k).lower())

    # Compute X, Y, Z
    # Y = number of Bonferroni-significant candidate pairs from the Fisher screen
    #     (summary JSON sum across the 16 endpoints).
    Y = sum(summary[ep]["n_bonferroni_sig_upstream"] for ep in ENDPOINTS_16)
    # X = number of those Y pairs that entered covariate-adjusted logistic
    #     regression (top five per endpoint), i.e. the CSV row count.
    X = len(val_ep)
    # Z = of the X LR-fit pairs, count with adjusted_or > 1 (Fisher OR > 1 for
    #     separation rows).
    def _adj_gt1(row):
        if bool(row.get("separation_flag", False)):
            return pd.notna(row["fisher_or"]) and row["fisher_or"] > 1
        return pd.notna(row["adjusted_or"]) and row["adjusted_or"] > 1
    Z = int(val_ep.apply(_adj_gt1, axis=1).sum())

    print(f"X (Bonferroni-sig candidates) = {X}")
    print(f"Y (Bonferroni-sig candidates) = {Y}")
    print(f"Z (survived adjustment, aOR>1, not separated) = {Z}")

    doc = Document()

    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(10)

    _add_title(doc)

    headers = [
        "Upstream complication",
        "Patients affected (n)",
        "Adjusted odds ratio (95% CI)",
        "p-value",
    ]

    panel_letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    rows_per_panel = {}
    panel_count = 0

    for i, ep in enumerate(endpoints_sorted):
        letter = panel_letters[i]
        name = prose(ep)

        if ep in ZERO_PAIR_ENDPOINTS:
            heading = (
                f"Panel 6{letter}. {name}: top upstream cascades."
            )
            _add_panel_heading(doc, heading)
            _add_placeholder_table(
                doc,
                headers,
                "No Bonferroni-significant upstream pairs identified for this endpoint.",
            )
            rows_per_panel[ep] = 0
            panel_count += 1
            doc.add_paragraph()
            continue

        if ep == "infect_device_related":
            top_n = DEVICE_RELATED_TOP_N
            heading = (
                f"Panel 6{letter}. {name}: top {top_n} upstream cascades "
                f"(see Table 3 Panel C for the full panel of 22 upstream complications)."
            )
        else:
            top_n = 5
            heading = f"Panel 6{letter}. {name}: top upstream cascades."

        panel_rows = build_panel_rows(ep, val_ep, centrality, top_n=top_n)
        rows_per_panel[ep] = len(panel_rows)
        panel_count += 1

        _add_panel_heading(doc, heading)
        if not panel_rows:
            # Defensive — should not occur given the JSON check above
            _add_placeholder_table(
                doc,
                headers,
                "No Bonferroni-significant upstream pairs identified for this endpoint.",
            )
        else:
            table_rows = [
                [r["label"], fmt_n(r["n"]), r["or_str"], r["p_str"]]
                for r in panel_rows
            ]
            _add_panel_table(doc, headers, table_rows)
        doc.add_paragraph()

    # Footnotes
    _add_footnote(
        doc,
        f"Across all 16 endpoints, Y={Y:,} candidate cascade pairs reached "
        f"Bonferroni significance; X={X:,} entered covariate-adjusted logistic "
        f"regression (top five per endpoint); Z={Z:,} retained adjusted odds "
        f"ratio > 1.",
    )
    _add_footnote(
        doc,
        "Three endpoints (pressure-induced deep tissue injury, pressure ulcer stage "
        "3, pressure ulcer unstageable) yielded no Bonferroni-significant upstream "
        "pairs and are listed with a placeholder row.",
    )
    _add_footnote(
        doc,
        "Adjusted odds ratios from logistic regression controlling for age, sex, "
        "race, BMI, multi-level fusion, instrumentation, and pre-operative "
        "comorbidities and laboratory values.",
    )
    _add_footnote(
        doc,
        f"{DAGGER} Unadjusted odds ratio from Fisher's exact test "
        "(covariate-adjusted model not estimable due to complete or quasi-complete "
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
    print(f"Panel count: {panel_count}")
    print("Rows per panel (sorted by prose name):")
    for ep in endpoints_sorted:
        marker = " [zero-pair placeholder]" if ep in ZERO_PAIR_ENDPOINTS else ""
        print(f"  {prose(ep)}: {rows_per_panel[ep]} row(s){marker}")


if __name__ == "__main__":
    build_doc()
