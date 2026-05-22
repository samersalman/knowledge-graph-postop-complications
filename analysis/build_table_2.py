"""Build Table 2 — Complications by structural role (v5 manuscript).

Reads centrality_table.csv, classifies all 38 complications into Initiator/
Bridge/Endpoint roles by gateway_polarity, and writes a single .docx file
with one large grouped table.

v5 changes vs v4:
  1. Remove the "validated star" treatment on the three highlighted rows
     (anemia, AKI, device-related infection) — v5 validates everything.
  2. Add a new column "Validated cascades (down / up)" displaying
     "{n_bonferroni_sig_downstream} / {n_bonferroni_sig_upstream}" sourced
     from <project>/all_components_summary.json. Initiator rows use an em
     dash for the upstream slot; Endpoint rows use an em dash for the
     downstream slot; Bridges show both.
  3. Formatting recipe matches Table 3: Calibri 10 pt body, bold 10-pt
     headers, top border (sz=8) + bottom border (sz=6) on the header row,
     bottom border (sz=8) on the last row of each panel/section, no
     left/right borders, left-align prose / right-align numerics,
     comma-formatted integers.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

from docx import Document
from docx.enum.table import WD_ALIGN_VERTICAL
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt


# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
HERE = Path(__file__).resolve().parent
AKI_ROOT = HERE.parent  # .../aki_study
CSV_PATH = AKI_ROOT / "centrality_table.csv"
SUMMARY_PATH = AKI_ROOT / "all_components_summary.json"
OUT_DIR = HERE / "tables"
OUT_DIR.mkdir(parents=True, exist_ok=True)
OUT_PATH = OUT_DIR / "Table 2 - Complications by structural role.docx"

EM_DASH = "—"  # —


# ---------------------------------------------------------------------------
# Mapping: subcategory -> (display name, role)
# ---------------------------------------------------------------------------
DISPLAY_NAME = {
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

# Role classification by polarity thresholds — duplicates spec for safety.
INITIATORS = {
    "bleed_acute_blood_loss_anemia",
    "neuro_postop_comp",
    "msk_postop_comp",
    "device_comp",
}
BRIDGES = {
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
}
ENDPOINTS = {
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
}


def role_for(subcat: str) -> str:
    if subcat in INITIATORS:
        return "Initiator"
    if subcat in BRIDGES:
        return "Bridge"
    if subcat in ENDPOINTS:
        return "Endpoint"
    raise KeyError(f"Unclassified subcategory: {subcat}")


# ---------------------------------------------------------------------------
# Load summary + centrality
# ---------------------------------------------------------------------------
def load_summary() -> dict:
    with open(SUMMARY_PATH) as f:
        return json.load(f)


def load_rows():
    summary = load_summary()
    rows = []
    with open(CSV_PATH, newline="") as f:
        for r in csv.DictReader(f):
            sub = r["subcategory"]
            if sub not in DISPLAY_NAME:
                continue  # belt-and-suspenders
            sumrec = summary.get(sub, {})
            rows.append({
                "subcategory": sub,
                "display": DISPLAY_NAME[sub],
                "role": role_for(sub),
                "n": int(r["n_surgeries"]),
                "out_w": int(round(float(r["out_degree_weighted"]))),
                "in_w": int(round(float(r["in_degree_weighted"]))),
                "betw": float(r["betweenness"]),
                "composite": float(r["composite_gateway_score"]),
                "n_sig_down": int(sumrec.get("n_bonferroni_sig_downstream", 0)),
                "n_sig_up": int(sumrec.get("n_bonferroni_sig_upstream", 0)),
            })
    return rows


def validated_str(item: dict) -> str:
    role = item["role"]
    down = item["n_sig_down"]
    up = item["n_sig_up"]
    if role == "Initiator":
        return f"{down} / {EM_DASH}"
    if role == "Endpoint":
        return f"{EM_DASH} / {up}"
    # Bridge — both directions apply
    return f"{down} / {up}"


# ---------------------------------------------------------------------------
# DOCX helpers (Table 3 recipe)
# ---------------------------------------------------------------------------
def _set_cell_border(cell, **kwargs):
    """Set borders on a single cell. Pass top/left/bottom/right=None to clear,
    or a dict like {'sz': 8, 'val': 'single', 'color': '000000'} to set."""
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
                el = OxmlElement(f"w:{edge}")
                el.set(qn("w:val"), "nil")
                tcBorders.append(el)
                continue
            el = OxmlElement(f"w:{edge}")
            el.set(qn("w:val"), spec.get("val", "single"))
            el.set(qn("w:sz"), str(spec.get("sz", 4)))
            el.set(qn("w:color"), spec.get("color", "000000"))
            tcBorders.append(el)


def _set_cell(cell, text, *, bold=False, italic=False, size=10,
              align=WD_ALIGN_PARAGRAPH.LEFT):
    cell.text = ""
    p = cell.paragraphs[0]
    p.alignment = align
    run = p.add_run(text)
    run.bold = bold
    run.italic = italic
    run.font.name = "Calibri"
    run.font.size = Pt(size)
    cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER


# ---------------------------------------------------------------------------
# Build the document
# ---------------------------------------------------------------------------
HEADERS = [
    "Complication",
    "Patients affected (n)",
    "Tendency to start chains",
    "Tendency to bridge other complications",
    "Tendency to end chains",
    "Validated cascades (down / up)",
]
N_COLS = len(HEADERS)
NUMERIC_COLS = (1, 2, 3, 4, 5)


def build():
    rows = load_rows()
    initiators = sorted([r for r in rows if r["role"] == "Initiator"],
                        key=lambda x: -x["composite"])
    bridges    = sorted([r for r in rows if r["role"] == "Bridge"],
                        key=lambda x: -x["composite"])
    endpoints  = sorted([r for r in rows if r["role"] == "Endpoint"],
                        key=lambda x: -x["composite"])

    assert len(initiators) == 4, len(initiators)
    assert len(bridges) == 18, len(bridges)
    assert len(endpoints) == 16, len(endpoints)

    doc = Document()

    # Default Calibri 10
    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(10)

    # Title
    title = doc.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.LEFT
    t_run = title.add_run(
        "Table 2. All 38 complications classified by structural role in the knowledge graph. "
        "The Validated cascades column shows the number of Bonferroni-significant downstream / "
        "upstream pairs for each component."
    )
    t_run.bold = True
    t_run.font.size = Pt(11)

    # Table:
    # 1 header row
    # + 3 section header rows
    # + 38 data rows
    # = 42 rows, N_COLS cols
    n_rows = 1 + 3 + 38
    table = doc.add_table(rows=n_rows, cols=N_COLS)
    table.autofit = True

    # ----- Header row -----
    for j, h in enumerate(HEADERS):
        cell = table.rows[0].cells[j]
        align = WD_ALIGN_PARAGRAPH.LEFT if j == 0 else WD_ALIGN_PARAGRAPH.RIGHT
        _set_cell(cell, h, bold=True, size=10, align=align)
        _set_cell_border(
            cell,
            top={"sz": 8},
            bottom={"sz": 6},
            left=None,
            right=None,
        )

    # Track ranges for each section so we can put a bottom border on the
    # last data row of each section.
    section_blocks = []  # list of (header_row_idx, [data_row_indices])

    def fill_data_row(r_idx, item, *, is_last_in_section: bool):
        # Column 0: complication name (left-aligned)
        _set_cell(table.rows[r_idx].cells[0], item["display"],
                  bold=False, size=10,
                  align=WD_ALIGN_PARAGRAPH.LEFT)
        # Column 1: n
        _set_cell(table.rows[r_idx].cells[1], f"{item['n']:,}",
                  bold=False, size=10,
                  align=WD_ALIGN_PARAGRAPH.RIGHT)
        # Column 2: out_w (start chains)
        _set_cell(table.rows[r_idx].cells[2], f"{item['out_w']:,}",
                  bold=False, size=10,
                  align=WD_ALIGN_PARAGRAPH.RIGHT)
        # Column 3: betweenness (bridge)
        _set_cell(table.rows[r_idx].cells[3], f"{item['betw']:.1f}",
                  bold=False, size=10,
                  align=WD_ALIGN_PARAGRAPH.RIGHT)
        # Column 4: in_w (end chains)
        _set_cell(table.rows[r_idx].cells[4], f"{item['in_w']:,}",
                  bold=False, size=10,
                  align=WD_ALIGN_PARAGRAPH.RIGHT)
        # Column 5: validated cascades
        _set_cell(table.rows[r_idx].cells[5], validated_str(item),
                  bold=False, size=10,
                  align=WD_ALIGN_PARAGRAPH.RIGHT)

        # Borders: no left/right; bottom only on last row of section.
        for ci in range(N_COLS):
            cell = table.rows[r_idx].cells[ci]
            if is_last_in_section:
                _set_cell_border(cell, top=None, bottom={"sz": 8},
                                 left=None, right=None)
            else:
                _set_cell_border(cell, top=None, bottom=None,
                                 left=None, right=None)

    def fill_section_header(r_idx, label):
        # Merge across all columns
        first = table.rows[r_idx].cells[0]
        last = table.rows[r_idx].cells[N_COLS - 1]
        merged = first.merge(last)
        _set_cell(merged, label, bold=True, italic=True, size=10,
                  align=WD_ALIGN_PARAGRAPH.LEFT)
        # Section header gets no extra borders (clean look like Table 3 panels)
        _set_cell_border(merged, top=None, bottom=None, left=None, right=None)

    # Lay out rows
    r = 1
    fill_section_header(r, "Initiators (n = 4)")
    r += 1
    for i, it in enumerate(initiators):
        fill_data_row(r, it, is_last_in_section=(i == len(initiators) - 1))
        r += 1

    fill_section_header(r, "Bridges (n = 18)")
    r += 1
    for i, it in enumerate(bridges):
        fill_data_row(r, it, is_last_in_section=(i == len(bridges) - 1))
        r += 1

    fill_section_header(r, "Endpoints (n = 16)")
    r += 1
    for i, it in enumerate(endpoints):
        fill_data_row(r, it, is_last_in_section=(i == len(endpoints) - 1))
        r += 1

    assert r == n_rows, (r, n_rows)

    # Footnotes
    fn1 = doc.add_paragraph()
    fn1_run = fn1.add_run(
        "Roles assigned by gateway-polarity score, defined as outgoing edge "
        "weight divided by total edge weight. Initiator: polarity > 0.6. "
        "Bridge: polarity 0.4–0.6. Endpoint: polarity < 0.4."
    )
    fn1_run.italic = True
    fn1_run.font.size = Pt(9)

    fn2 = doc.add_paragraph()
    fn2_run = fn2.add_run(
        "Validated cascades are pairs where Fisher's exact p < 5.0×10⁻⁵ "
        "(Bonferroni-corrected for 995 pair tests). 8 of 38 components yielded no "
        "Bonferroni-significant pairs in their applicable direction(s) and are "
        "listed with zero counts."
    )
    fn2_run.italic = True
    fn2_run.font.size = Pt(9)

    fn3 = doc.add_paragraph()
    fn3_run = fn3.add_run(
        "Counts of patients affected reflect surgeries with the complication "
        "recorded as a node in the directed knowledge graph (sourced from the "
        "centrality table). Counts shown in Tables 3–6 may differ slightly "
        "because they use the cohort-level exposure flag derived from V24."
    )
    fn3_run.italic = True
    fn3_run.font.size = Pt(9)

    doc.save(OUT_PATH)
    print(f"Wrote: {OUT_PATH}")
    print(f"  Initiators: {len(initiators)}  Bridges: {len(bridges)}  Endpoints: {len(endpoints)}")

    # Diagnostics for spot-checking
    zero_zero = []
    for it in rows:
        d = it["n_sig_down"]
        u = it["n_sig_up"]
        if d == 0 and u == 0:
            zero_zero.append(it["subcategory"])
    print(f"  Components with 0/0 sig pairs ({len(zero_zero)}): {sorted(zero_zero)}")
    for sub in ("bleed_acute_blood_loss_anemia", "renal_new_AKI", "infect_device_related"):
        match = next((x for x in rows if x["subcategory"] == sub), None)
        if match:
            print(f"  {sub} ({match['role']}): {validated_str(match)}")


if __name__ == "__main__":
    build()
