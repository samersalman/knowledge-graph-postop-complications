"""
Build Table 1 - Cohort characteristics.docx for v5 results.

Reads:
  cascade_output/aki_study/table1_demographics.csv  (long form: variable, category, statistic, value)

Writes:
  cascade_output/aki_study/v5/tables/Table 1 - Cohort characteristics.docx

Style rules (CRITICAL):
  - No underscores anywhere in user-visible cell text or headers.
  - Section header rows (Demographics, Surgical characteristics, Outcomes) are bold.
  - Title above the table: "Table 1. Cohort characteristics ..."
"""
from __future__ import annotations

import csv
from pathlib import Path

from docx import Document
from docx.shared import Pt, Inches, RGBColor
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.oxml.ns import qn
from docx.oxml import OxmlElement


HERE = Path(__file__).resolve().parent
SRC_CSV = HERE.parent / "table1_demographics.csv"
OUT_DOCX = HERE / "tables" / "Table 1 - Cohort characteristics.docx"


# ---------------------------------------------------------------------------
# Plain-prose label maps
# ---------------------------------------------------------------------------

COMPLICATION_LABELS = {
    "bleed_acute_blood_loss_anemia": "Acute blood-loss anemia",
    "msk_postop_comp": "Post-operative musculoskeletal complications",
    "neuro_postop_comp": "Post-operative neurologic complications",
    "cdvs_cardiac_arrhythmia": "Cardiac arrhythmia",
    "neuro_motor_sensory_deficit": "Motor or sensory deficit",
}


# ---------------------------------------------------------------------------
# CSV parsing
# ---------------------------------------------------------------------------


def load_demographics(csv_path: Path) -> dict[tuple[str, str, str], str]:
    """Return {(variable, category, statistic): value} from the long-form CSV."""
    out: dict[tuple[str, str, str], str] = {}
    with csv_path.open("r", newline="") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            key = (row["variable"], row["category"], row["statistic"])
            out[key] = row["value"]
    return out


def get(d: dict, variable: str, category: str = "", statistic: str = "") -> str:
    return d.get((variable, category, statistic), "")


# ---------------------------------------------------------------------------
# DOCX helpers
# ---------------------------------------------------------------------------


def shade_cell(cell, hex_color: str) -> None:
    """Set cell background shading to hex_color (e.g. 'D9E2F3')."""
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_color)
    tc_pr.append(shd)


def set_cell_text(cell, text: str, bold: bool = False, size: int = 10) -> None:
    cell.text = ""
    p = cell.paragraphs[0]
    run = p.add_run(text)
    run.font.size = Pt(size)
    run.font.name = "Calibri"
    if bold:
        run.bold = True
    cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER


def add_data_row(table, label: str, value: str, indent: bool = False) -> None:
    row = table.add_row()
    set_cell_text(row.cells[0], ("    " + label) if indent else label)
    set_cell_text(row.cells[1], value)


def add_section_header(table, title: str) -> None:
    row = table.add_row()
    cells = row.cells
    # merge the two cells across the row
    merged = cells[0].merge(cells[1])
    set_cell_text(merged, title, bold=True)
    shade_cell(merged, "D9E2F3")  # light blue


# ---------------------------------------------------------------------------
# Build
# ---------------------------------------------------------------------------


def build_doc(data: dict) -> Document:
    doc = Document()

    # Page margins
    for section in doc.sections:
        section.left_margin = Inches(1.0)
        section.right_margin = Inches(1.0)
        section.top_margin = Inches(1.0)
        section.bottom_margin = Inches(1.0)

    # Title
    title = doc.add_paragraph()
    title_run = title.add_run(
        "Table 1. Cohort characteristics — adult elective lumbar fusion surgeries (N = 53,357)."
    )
    title_run.bold = True
    title_run.font.size = Pt(11)
    title_run.font.name = "Calibri"

    # Table
    table = doc.add_table(rows=1, cols=2)
    table.alignment = WD_TABLE_ALIGNMENT.LEFT
    table.style = "Light Grid Accent 1"
    table.autofit = False

    # Column widths
    col_widths = (Inches(3.6), Inches(2.4))
    for col, width in zip(table.columns, col_widths):
        col.width = width
        for cell in col.cells:
            cell.width = width

    # Header row
    hdr = table.rows[0].cells
    set_cell_text(hdr[0], "Characteristic", bold=True)
    set_cell_text(hdr[1], "Value", bold=True)
    for c in hdr:
        shade_cell(c, "BFBFBF")  # light grey

    # ---------- Cohort ----------
    add_section_header(table, "Cohort")
    add_data_row(table, "Total surgeries, n", get(data, "N (elective cohort)", "", "n"))

    # ---------- Demographics ----------
    add_section_header(table, "Demographics")
    add_data_row(
        table,
        "Age (years), median (IQR)",
        get(data, "age_at_surgery", "", "median (IQR)"),
    )
    add_data_row(
        table,
        "Age (years), mean (SD)",
        get(data, "age_at_surgery", "", "mean (SD)"),
    )
    add_data_row(
        table,
        "Age, n available",
        get(data, "age_at_surgery", "", "n available"),
    )
    add_data_row(
        table,
        "Male, n (%)",
        get(data, "sex_male", "", "n (%)"),
    )

    # Race sub-rows
    add_data_row(table, "Race, n (%)", "")
    for cat in ("White", "Black", "Asian", "Other", "Unknown"):
        add_data_row(
            table,
            cat,
            get(data, "race", cat, "n (%)"),
            indent=True,
        )

    add_data_row(
        table,
        "Hispanic ethnicity, n (%)",
        get(data, "ethnicity_hispanic", "", "n (%)"),
    )
    add_data_row(
        table,
        "BMI (kg/m²), median (IQR)",
        get(data, "bmi", "", "median (IQR)"),
    )
    add_data_row(
        table,
        "BMI, n available",
        get(data, "bmi", "", "n available"),
    )

    # ---------- Surgical characteristics ----------
    add_section_header(table, "Surgical characteristics")
    add_data_row(
        table,
        "Multi-level fusion, n (%)",
        get(data, "fusion_multi_level", "", "n (%)"),
    )
    add_data_row(
        table,
        "Instrumentation, n (%)",
        get(data, "has_instrumentation", "", "n (%)"),
    )
    add_data_row(
        table,
        "Combined anterior/posterior approach, n (%)",
        get(data, "combined_ap", "", "n (%)"),
    )
    add_data_row(
        table,
        "Deformity fusion, n (%)",
        get(data, "deformity_fusion", "", "n (%)"),
    )

    # ---------- Outcomes ----------
    add_section_header(table, "Outcomes")
    add_data_row(
        table,
        "Any complication within 30 days, n (%)",
        get(data, "any_complication_within_30d", "", "n (%)"),
    )
    add_data_row(
        table,
        "Time to first complication (days), median (IQR)",
        get(data, "time_to_first_complication_days", "", "median (IQR)"),
    )

    # Top complications
    add_data_row(table, "Top 5 complications, n (%)", "")
    for category, value in (
        (k, v)
        for (var, k, stat), v in data.items()
        if var == "top_complication" and stat == "n (%)"
    ):
        # category looks like "1. bleed_acute_blood_loss_anemia"
        # split rank prefix
        if ". " in category:
            _, raw_name = category.split(". ", 1)
        else:
            raw_name = category
        prose = COMPLICATION_LABELS.get(raw_name, raw_name.replace("_", " "))
        add_data_row(table, prose, value, indent=True)

    # Footer note
    note = doc.add_paragraph()
    note_run = note.add_run(
        "Values are n (%) unless otherwise noted. IQR = interquartile range; "
        "SD = standard deviation; BMI = body mass index. "
        "Denominators reflect available data; missingness is reported as “n available” for "
        "continuous measures."
    )
    note_run.italic = True
    note_run.font.size = Pt(9)
    note_run.font.name = "Calibri"

    return doc


def audit_underscores(doc: Document) -> list[str]:
    """Return any cell strings that contain an underscore."""
    bad: list[str] = []
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                txt = cell.text
                if "_" in txt:
                    bad.append(txt)
    return bad


def main() -> None:
    data = load_demographics(SRC_CSV)
    doc = build_doc(data)

    OUT_DOCX.parent.mkdir(parents=True, exist_ok=True)
    doc.save(OUT_DOCX)

    # Verify
    bad = audit_underscores(Document(OUT_DOCX))
    if bad:
        raise SystemExit(f"Underscore audit failed in {len(bad)} cells: {bad[:5]}")

    n_rows = sum(len(t.rows) for t in Document(OUT_DOCX).tables)
    print(f"Wrote: {OUT_DOCX}")
    print(f"Total table rows: {n_rows}")
    print("Underscore audit: clean")


if __name__ == "__main__":
    main()
