"""Build Table 3 — Validated cascade findings across the three structural roles.

Three-panel DOCX:
  Panel A: Initiator (anemia) -> 15 downstream complications
  Panel B: Bridge (AKI) -> 6 downstream complications
  Panel C: Endpoint (device-related infection) <- 22 upstream complications

Adjusted ORs from logistic regression where available, otherwise unadjusted
Fisher's exact OR with a "dagger" footnote indicator.
"""

from __future__ import annotations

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
OUT_PATH = HERE / "tables" / "Table 3 - Validated cascade findings across roles.docx"

SRC_LR = AKI_DIR / "source_anchor_adjusted_lr.csv"
SRC_FISHER = AKI_DIR / "source_anchor_fisher.csv"
B_LR = AKI_DIR / "table3.csv"
SINK_LR = AKI_DIR / "sink_anchor_adjusted_lr.csv"
SINK_FISHER = AKI_DIR / "sink_anchor_fisher.csv"
CENTRALITY = AKI_DIR / "centrality_table.csv"

DAGGER = "†"  # †
EN_DASH = "–"  # –


# ---------------------------------------------------------------------------
# Subcategory -> prose name map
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
# Formatting helpers
# ---------------------------------------------------------------------------
def fmt_p(p: float) -> str:
    if pd.isna(p):
        return "n/a"
    if p < 1e-3:
        return "<0.001"
    # 3 sig figs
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
# Build row data
# ---------------------------------------------------------------------------
def build_panel_a() -> list[dict]:
    """15 anemia -> downstream rows. 6 adjusted, 9 Fisher-only."""
    lr = pd.read_csv(SRC_LR)
    fisher = pd.read_csv(SRC_FISHER)
    centrality = pd.read_csv(CENTRALITY).set_index("subcategory")["n_surgeries"].to_dict()

    # 6 adjusted rows
    adjusted_rows = []
    for _, r in lr.iterrows():
        sec = r["secondary"]
        adjusted_rows.append({
            "secondary": sec,
            "label": prose(sec),
            "n": centrality.get(sec, r.get("n_events")),
            "or_str": fmt_or(r["adjusted_or"], r["ci_lower"], r["ci_upper"]),
            "p_str": fmt_p(r["p_value"]),
            "or_sort": r["adjusted_or"],
            "adjusted": True,
        })

    # 9 Fisher-only rows: bonferroni sig AND not in adjusted
    sig = fisher[fisher["p_bonferroni_sig"] == True].copy()
    adj_secs = set(lr["secondary"].tolist())
    fisher_only = sig[~sig["subcategory_sec"].isin(adj_secs)].copy()

    fisher_rows = []
    for _, r in fisher_only.iterrows():
        sec = r["subcategory_sec"]
        fisher_rows.append({
            "secondary": sec,
            "label": prose(sec) + DAGGER,
            "n": centrality.get(sec, r.get("n_sec")),
            "or_str": f"{r['odds_ratio']:.2f}",
            "p_str": fmt_p(r["p_value"]),
            "or_sort": r["odds_ratio"],
            "adjusted": False,
        })

    # Sort each group by OR descending
    adjusted_rows.sort(key=lambda x: x["or_sort"], reverse=True)
    fisher_rows.sort(key=lambda x: x["or_sort"], reverse=True)

    return adjusted_rows + fisher_rows


def build_panel_b() -> list[dict]:
    """6 AKI -> downstream rows from table3.csv."""
    df = pd.read_csv(B_LR)
    centrality = pd.read_csv(CENTRALITY).set_index("subcategory")["n_surgeries"].to_dict()

    pair_to_subcat = {
        "AKI -> SSI": "infect_SSI",
        "AKI -> Wound Dehiscence": "wound_dehiscence",
        "AKI -> Sepsis": "infect_sepsis",
        "AKI -> Pneumonia": "infefct_pneumonia",
        "AKI -> Other Complications": "other_complications",
        "AKI -> Device-Related Infection": "infect_device_related",
    }

    rows = []
    for _, r in df.iterrows():
        sec_subcat = pair_to_subcat[r["cascade_pair"]]
        # parse adjusted_ci like "3.674-4.871"
        ci = r["adjusted_ci"].split("-")
        lo = float(ci[0])
        hi = float(ci[1])
        # adjusted_p like "2.11e-89"
        p_val = float(r["adjusted_p"])
        rows.append({
            "secondary": sec_subcat,
            "label": prose(sec_subcat),
            "n": centrality.get(sec_subcat),
            "or_str": fmt_or(r["adjusted_or"], lo, hi),
            "p_str": fmt_p(p_val),
            "or_sort": r["adjusted_or"],
        })

    rows.sort(key=lambda x: x["or_sort"], reverse=True)
    return rows


def build_panel_c() -> list[dict]:
    """22 upstream -> device-related infection rows. 5 adjusted (drop SSI), 17 Fisher-only."""
    lr = pd.read_csv(SINK_LR)
    fisher = pd.read_csv(SINK_FISHER)
    centrality = pd.read_csv(CENTRALITY).set_index("subcategory")["n_surgeries"].to_dict()

    # Drop SSI singularity row from adjusted
    lr = lr[lr["predecessor"] != "infect_SSI"].copy()

    adjusted_rows = []
    for _, r in lr.iterrows():
        pred = r["predecessor"]
        adjusted_rows.append({
            "predecessor": pred,
            "label": prose(pred),
            "n": centrality.get(pred),
            "or_str": fmt_or(r["adjusted_or"], r["ci_lower"], r["ci_upper"]),
            "p_str": fmt_p(r["p_value"]),
            "or_sort": r["adjusted_or"],
            "adjusted": True,
        })

    # Fisher-only: bonferroni-sig AND not in adjusted AND not infect_SSI
    sig = fisher[fisher["p_bonferroni_sig"] == True].copy()
    adj_preds = set(lr["predecessor"].tolist())
    fisher_only = sig[
        (~sig["predecessor"].isin(adj_preds)) & (sig["predecessor"] != "infect_SSI")
    ].copy()

    fisher_rows = []
    for _, r in fisher_only.iterrows():
        pred = r["predecessor"]
        fisher_rows.append({
            "predecessor": pred,
            "label": prose(pred) + DAGGER,
            "n": centrality.get(pred),
            "or_str": f"{r['odds_ratio']:.2f}",
            "p_str": fmt_p(r["p_value"]),
            "or_sort": r["odds_ratio"],
            "adjusted": False,
        })

    adjusted_rows.sort(key=lambda x: x["or_sort"], reverse=True)
    fisher_rows.sort(key=lambda x: x["or_sort"], reverse=True)
    return adjusted_rows + fisher_rows


# ---------------------------------------------------------------------------
# DOCX construction
# ---------------------------------------------------------------------------
def _set_cell_border(cell, **kwargs):
    """Set borders on a single cell."""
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
    run = p.add_run("Table 3. Validated cascade findings across the three structural roles.")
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
        # top + bottom borders on header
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
            # plain rows: no borders inside, only bottom on last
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


def build_doc():
    panel_a_rows = build_panel_a()
    panel_b_rows = build_panel_b()
    panel_c_rows = build_panel_c()

    print(f"Panel A rows: {len(panel_a_rows)} (expected 15)")
    print(f"Panel B rows: {len(panel_b_rows)} (expected 6)")
    print(f"Panel C rows: {len(panel_c_rows)} (expected 22)")

    assert len(panel_a_rows) == 15, f"Panel A has {len(panel_a_rows)} rows"
    assert len(panel_b_rows) == 6, f"Panel B has {len(panel_b_rows)} rows"
    assert len(panel_c_rows) == 22, f"Panel C has {len(panel_c_rows)} rows"

    doc = Document()

    # Tighten default style
    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(10)

    _add_title(doc)

    # ----- Panel A -----
    _add_panel_heading(
        doc,
        "Panel A. Initiator role: acute blood-loss anemia "
        "→ downstream complications (15 Bonferroni-significant pairs).",
    )
    headers = [
        "Downstream complication",
        "Patients affected (n)",
        "Odds ratio (95% CI)",
        "p-value",
    ]
    rows = []
    for r in panel_a_rows:
        rows.append([r["label"], fmt_n(r["n"]), r["or_str"], r["p_str"]])
    _add_panel_table(doc, headers, rows)

    doc.add_paragraph()

    # ----- Panel B -----
    _add_panel_heading(
        doc,
        "Panel B. Bridge role: acute kidney injury "
        "→ downstream complications (6 covariate-adjusted models).",
    )
    headers_b = [
        "Downstream complication",
        "Patients affected (n)",
        "Adjusted odds ratio (95% CI)",
        "p-value",
    ]
    rows_b = [[r["label"], fmt_n(r["n"]), r["or_str"], r["p_str"]] for r in panel_b_rows]
    _add_panel_table(doc, headers_b, rows_b)

    doc.add_paragraph()

    # ----- Panel C -----
    _add_panel_heading(
        doc,
        "Panel C. Endpoint role: upstream complications "
        "→ device-related infection (22 Bonferroni-significant pairs).",
    )
    headers_c = [
        "Upstream complication",
        "Patients affected (n)",
        "Odds ratio (95% CI)",
        "p-value",
    ]
    rows_c = [[r["label"], fmt_n(r["n"]), r["or_str"], r["p_str"]] for r in panel_c_rows]
    _add_panel_table(doc, headers_c, rows_c)

    doc.add_paragraph()

    # ----- Footnotes -----
    _add_footnote(
        doc,
        "Adjusted odds ratios from logistic regression controlling for age, sex, race, "
        "BMI, multi-level fusion, instrumentation, and pre-operative comorbidities and "
        "laboratory values.",
    )
    _add_footnote(
        doc,
        f"{DAGGER} Unadjusted odds ratio from Fisher's exact test "
        "(covariate-adjusted model not run for this pair).",
    )
    _add_footnote(
        doc,
        "Bonferroni significance threshold: α = 5.0×10⁻⁵ "
        "(Bonferroni correction for 995 directed pair tests in the elective "
        "lumbar fusion cohort).",
    )
    _add_footnote(
        doc,
        "Panel C excludes the surgical site infection → device-related infection pair "
        "because the adjusted logistic regression failed to converge "
        "(complete separation; aOR not estimable).",
    )

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    doc.save(OUT_PATH)
    print(f"Saved to: {OUT_PATH}")


if __name__ == "__main__":
    build_doc()
