"""Build kg_comp_presentation.pptx per plan-v7.md (KG-COMP reframe).

9 slides, B&W typewriter style (Courier New, RGB 0,0,0 on white).
Existing v5 color figures inserted unmodified. Idempotent: rerunning overwrites.

Center of gravity: the knowledge graph itself is the discovery instrument.
AKI is a bridge case study, not the subject.
"""

import csv
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.util import Inches, Pt

HERE = Path(__file__).resolve().parent
FIG_DIR = HERE / "figures"
DATA_DIR = HERE.parent / "data"
CENTRALITY_CSV = DATA_DIR / "centrality_table.csv"
OUT_PATH = HERE / "kg_comp_presentation.pptx"

FONT = "Courier New"
BLACK = RGBColor(0x00, 0x00, 0x00)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)

SLIDE_W = Inches(13.333)
SLIDE_H = Inches(7.5)

FOOTER_TEXT = "Knowledge Graphs for Post-Op Complications · TriNetX · v5"
TOTAL_SLIDES = 9


# ------------------------- helpers (verbatim from v5) -------------------------

def set_typewriter(run, size_pt, bold=False):
    run.font.name = FONT
    run.font.size = Pt(size_pt)
    run.font.bold = bold
    run.font.color.rgb = BLACK


def style_paragraph(p, size_pt, bold=False):
    for run in p.runs:
        set_typewriter(run, size_pt, bold)


def set_white_background(slide):
    bg = slide.background
    fill = bg.fill
    fill.solid()
    fill.fore_color.rgb = WHITE


def add_title(slide, text, left=Inches(0.5), top=Inches(0.4),
              width=Inches(12.3), height=Inches(0.9), size=32):
    box = slide.shapes.add_textbox(left, top, width, height)
    tf = box.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = Inches(0)
    tf.margin_top = tf.margin_bottom = Inches(0)
    p = tf.paragraphs[0]
    p.text = text
    style_paragraph(p, size, bold=True)
    return box


def add_body(slide, text, left, top, width, height, size=18, bold=False):
    box = slide.shapes.add_textbox(left, top, width, height)
    tf = box.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = Inches(0.05)
    tf.margin_top = tf.margin_bottom = Inches(0.05)
    lines = text.split("\n") if isinstance(text, str) else list(text)
    for i, line in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.text = line
        style_paragraph(p, size, bold=bold)
    return box


def add_footer(slide, slide_number, total=TOTAL_SLIDES):
    # Footer text bottom-left
    left_box = slide.shapes.add_textbox(
        Inches(0.4), Inches(7.1), Inches(10.5), Inches(0.3)
    )
    tf = left_box.text_frame
    tf.margin_left = tf.margin_right = Inches(0)
    tf.margin_top = tf.margin_bottom = Inches(0)
    p = tf.paragraphs[0]
    p.text = FOOTER_TEXT
    style_paragraph(p, 10)
    # Slide number bottom-right
    right_box = slide.shapes.add_textbox(
        Inches(12.3), Inches(7.1), Inches(0.9), Inches(0.3)
    )
    tf = right_box.text_frame
    tf.margin_left = tf.margin_right = Inches(0)
    tf.margin_top = tf.margin_bottom = Inches(0)
    p = tf.paragraphs[0]
    p.text = f"{slide_number} / {total}"
    p.alignment = 2  # right
    style_paragraph(p, 10)


def add_notes(slide, text):
    notes_tf = slide.notes_slide.notes_text_frame
    notes_tf.text = ""
    paragraphs = text.strip().split("\n")
    for i, line in enumerate(paragraphs):
        p = notes_tf.paragraphs[0] if i == 0 else notes_tf.add_paragraph()
        p.text = line
        for run in p.runs:
            run.font.name = FONT
            run.font.size = Pt(11)
            run.font.color.rgb = BLACK


def style_table(table, header_size=14, body_size=12):
    for row_idx, row in enumerate(table.rows):
        for cell in row.cells:
            cell.fill.solid()
            cell.fill.fore_color.rgb = WHITE
            cell.margin_left = Inches(0.05)
            cell.margin_right = Inches(0.05)
            cell.margin_top = Inches(0.03)
            cell.margin_bottom = Inches(0.03)
            for p in cell.text_frame.paragraphs:
                size = header_size if row_idx == 0 else body_size
                bold = row_idx == 0
                for run in p.runs:
                    set_typewriter(run, size, bold=bold)


def fill_table(table, rows):
    """rows: list-of-lists; first row is header."""
    for r_idx, row_data in enumerate(rows):
        for c_idx, val in enumerate(row_data):
            cell = table.cell(r_idx, c_idx)
            cell.text = str(val)


def add_blank_slide(prs):
    blank_layout = prs.slide_layouts[6]  # 6 = blank
    slide = prs.slides.add_slide(blank_layout)
    set_white_background(slide)
    return slide


# ------------------------- topology data loader -------------------------

def load_topology_buckets(csv_path):
    """Read centrality_table.csv and return three lists of (subcategory, composite_gateway_score)
    for the top 5 by composite_gateway_score within each polarity band:
      - Sources (Gateway): polarity > 0.6
      - Bridges:           0.4 <= polarity <= 0.6
      - Terminals:         polarity < 0.4
    """
    sources = []  # gateway
    bridges = []
    terminals = []

    with open(csv_path, "r", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            try:
                pol = float(row["gateway_polarity"])
                comp = float(row["composite_gateway_score"])
            except (KeyError, ValueError):
                continue
            sub = row.get("subcategory", "")
            entry = (sub, comp)
            if pol > 0.6:
                sources.append(entry)
            elif pol >= 0.4:  # 0.4 <= polarity <= 0.6
                bridges.append(entry)
            else:
                terminals.append(entry)

    sources.sort(key=lambda x: x[1], reverse=True)
    bridges.sort(key=lambda x: x[1], reverse=True)
    terminals.sort(key=lambda x: x[1], reverse=True)

    return sources[:5], bridges[:5], terminals[:5]


# ------------------------- slide builders -------------------------

def build_title(prs):
    slide = add_blank_slide(prs)
    title_box = slide.shapes.add_textbox(
        Inches(0.5), Inches(2.0), Inches(12.3), Inches(2.0)
    )
    tf = title_box.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.text = ("Knowledge Graphs as a Discovery Tool for Post-Operative "
              "Complications after Elective Lumbar Fusion")
    style_paragraph(p, 30, bold=True)

    sub_box = slide.shapes.add_textbox(
        Inches(0.5), Inches(4.1), Inches(12.3), Inches(0.6)
    )
    p = sub_box.text_frame.paragraphs[0]
    p.text = "A network-theoretic framework for surgical outcomes research."
    style_paragraph(p, 18)

    author_box = slide.shapes.add_textbox(
        Inches(0.5), Inches(4.9), Inches(12.3), Inches(0.5)
    )
    p = author_box.text_frame.paragraphs[0]
    p.text = "Samer Salman · 2026-04-27"
    style_paragraph(p, 18)

    coh_box = slide.shapes.add_textbox(
        Inches(0.5), Inches(5.5), Inches(12.3), Inches(0.5)
    )
    p = coh_box.text_frame.paragraphs[0]
    p.text = "TriNetX 100% Cohort · n = 53,357"
    style_paragraph(p, 16)

    add_footer(slide, 1)
    add_notes(slide,
        "This talk reframes a single-disease cascade study as a methodological "
        "contribution: the knowledge graph is itself the discovery instrument "
        "for post-operative outcomes research. Across 53,357 elective lumbar "
        "fusion surgeries, we apply a three-layer KG framework — directed "
        "weighted graph, community detection, centrality with gateway "
        "polarity — to identify sources, bridges, and sinks among 38 "
        "complications. AKI emerges as one bridge-role case study among many. "
        "The deck has nine slides: background, objective, methods, cohort, "
        "network topology, the cascades the KG surfaces, statistical "
        "validation, and conclusion. The headline is that KGs reveal "
        "structural roles invisible to outcome-by-outcome analysis, and "
        "traditional regression confirms the discoveries."
    )
    return slide


def build_background(prs):
    slide = add_blank_slide(prs)
    add_title(slide, "Background")
    bullets = [
        "• Complications are studied in silos.",
        "• Knowledge graphs have yet to be applied to post-operative",
        "  complications/outcomes research in surgery.",
        "• Traditional outcome-by-outcome analyses miss directional,",
        "  network-level relationships.",
    ]
    add_body(slide, "\n".join(bullets), Inches(0.6), Inches(2.0),
             Inches(12.0), Inches(4.5), size=22)
    add_footer(slide, 2)
    add_notes(slide,
        "Outcomes research after surgery has historically treated each "
        "complication — AKI, sepsis, pneumonia, SSI — as an isolated "
        "endpoint, even though clinicians know they cluster.\n"
        "Knowledge graphs are well-established in molecular biology, "
        "drug repurposing, and clinical decision support, but have not "
        "yet been brought to bear on post-operative complications in "
        "surgery.\n"
        "The structural question — which complications drive others, "
        "which absorb cascade signal, which sit in the middle — cannot "
        "be answered by stacking pairwise outcome models. A graph-native "
        "representation lets directionality, centrality, and community "
        "structure all be measured."
    )
    return slide


def build_objective(prs):
    slide = add_blank_slide(prs)
    add_title(slide, "Objective")
    body = (
        "Apply a knowledge graph framework to discover sources, bridges, "
        "and sinks among post-operative complications, validated by "
        "traditional statistics — demonstrating KGs as a discovery "
        "mechanism for outcomes medicine."
    )
    add_body(slide, body, Inches(0.6), Inches(2.0), Inches(12.0),
             Inches(4.0), size=22)
    add_footer(slide, 3)
    add_notes(slide,
        "The objective frames the work as methodological: the deliverable "
        "is the framework, not a single-disease finding.\n"
        "Three deliverables follow: (1) a directed, weighted complication "
        "graph; (2) a centrality-and-polarity classification that assigns "
        "each complication to a Source, Bridge, or Terminal role; and "
        "(3) confirmatory regression that validates the discovered "
        "edges under covariate adjustment.\n"
        "AKI serves as a worked case study illustrating the Bridge role; "
        "Sources and Terminals are illustrated by complementary cases."
    )
    return slide


def build_methods(prs):
    slide = add_blank_slide(prs)
    add_title(slide, "Methods")

    bullets = [
        "• Cohort: 53,357 elective lumbar fusion surgeries",
        "  (TriNetX, 103 health systems)",
        "",
        "• Three-layer KG framework:",
        "  – Layer A: directed weighted graph",
        "    (38 nodes, 1,194 edges, 30-day window)",
        "  – Layer B: Louvain/Leiden communities",
        "    (4 communities, modularity ≈ 0.18)",
        "  – Layer C: PageRank + betweenness +",
        "    gateway polarity → Source / Bridge / Sink",
        "",
        "• Confirmatory statistics:",
        "  – Fisher exact + Bonferroni discovery",
        "  – Covariate-adjusted logistic regression",
    ]
    add_body(slide, "\n".join(bullets), Inches(0.5), Inches(1.5),
             Inches(7.0), Inches(5.5), size=15)

    fig1 = FIG_DIR / "Figure 1 - What is a knowledge graph.png"
    if fig1.exists():
        slide.shapes.add_picture(str(fig1), Inches(7.6), Inches(1.6),
                                 width=Inches(5.4))

    add_footer(slide, 4)
    add_notes(slide,
        "Layer A encodes temporal ordering: each PRECEDES edge means the "
        "source complication occurred before the target within a 30-day "
        "post-operative window, with edge weight equal to co-occurrence "
        "count. This is what makes the graph a causal-discovery scaffold "
        "rather than a co-occurrence matrix.\n"
        "Layer B applies Leiden (gamma sweep) and Louvain community "
        "detection on an undirected projection — 4 communities at "
        "modularity 0.18, stable across resolutions (ARI = 1.0 between "
        "Leiden and Louvain at gamma 1.0).\n"
        "Layer C ranks nodes by composite gateway score (a weighted "
        "blend of PageRank, betweenness, and degree balance) and assigns "
        "structural role using gateway polarity = out-weighted / "
        "(in-weighted + out-weighted): >0.6 = Source/Gateway (mostly "
        "initiates), 0.4–0.6 = Bridge (receives and propagates), <0.4 "
        "= Terminal (cascade endpoint).\n"
        "Confirmatory layer adjusts for 18 covariates including age, "
        "sex, race, BMI, fusion complexity, instrumentation, comorbidities, "
        "and pre-op labs."
    )
    return slide


def build_cohort(prs):
    slide = add_blank_slide(prs)
    add_title(slide, "Cohort")

    left_rows = [
        ["Characteristic", "Value"],
        ["Total surgeries", "53,357"],
        ["Age, median (IQR)", "63 (54–71)"],
        ["Age, mean (SD)", "61.5 (12.5)"],
        ["Male", "22,597 (42.4%)"],
        ["White", "41,135 (77.1%)"],
        ["Black", "4,736 (8.9%)"],
        ["Asian", "970 (1.8%)"],
        ["Other race", "1,449 (2.7%)"],
        ["Unknown race", "5,067 (9.5%)"],
        ["Hispanic ethnicity", "2,573 (4.8%)"],
        ["BMI, median (IQR)", "30.1 (26.3–34.5)"],
        ["Multi-level fusion", "23,294 (43.7%)"],
        ["Instrumentation", "43,507 (81.5%)"],
        ["Combined AP approach", "217 (0.4%)"],
        ["Deformity fusion", "645 (1.2%)"],
    ]
    right_rows = [
        ["Outcome", "n (%)"],
        ["Any 30-day complication", "21,767 (40.8%)"],
        ["Acute blood-loss anemia", "8,072 (15.1%)"],
        ["Post-op musculoskeletal", "4,870 (9.1%)"],
        ["Post-op neurologic", "3,992 (7.5%)"],
        ["Cardiac arrhythmia", "3,559 (6.7%)"],
        ["Motor / sensory deficit", "2,803 (5.3%)"],
        ["AKI", "1,455 (2.7%)"],
    ]

    add_body(slide, "Demographics & surgery", Inches(0.4), Inches(1.5),
             Inches(6.0), Inches(0.4), size=14, bold=True)
    left_table = slide.shapes.add_table(
        len(left_rows), 2, Inches(0.4), Inches(1.9),
        Inches(6.2), Inches(5.0)
    ).table
    left_table.columns[0].width = Inches(3.6)
    left_table.columns[1].width = Inches(2.6)
    fill_table(left_table, left_rows)
    style_table(left_table, header_size=13, body_size=11)

    add_body(slide, "Top 30-day complications", Inches(6.9), Inches(1.5),
             Inches(6.0), Inches(0.4), size=14, bold=True)
    right_table = slide.shapes.add_table(
        len(right_rows), 2, Inches(6.9), Inches(1.9),
        Inches(6.0), Inches(2.9)
    ).table
    right_table.columns[0].width = Inches(3.6)
    right_table.columns[1].width = Inches(2.4)
    fill_table(right_table, right_rows)
    style_table(right_table, header_size=13, body_size=11)

    add_body(slide,
        "Source: TriNetX 100% cohort, 103 health systems · Adult "
        "elective lumbar fusion · Pre-op trauma / malignancy / spine "
        "infection excluded.",
        Inches(0.4), Inches(6.7), Inches(12.5), Inches(0.4), size=10
    )

    add_footer(slide, 5)
    add_notes(slide,
        "53,357 adult elective lumbar fusions across 103 health systems, "
        "after excluding pre-operative trauma, malignancy, and spine "
        "infection. The cohort skews older (median age 63), is majority "
        "female (57.6%), predominantly white (77.1%), and overweight "
        "(median BMI 30).\n"
        "About 44% of surgeries involved multi-level fusion and 82% used "
        "instrumentation — representative of contemporary US practice. "
        "41% of patients experienced at least one complication within 30 "
        "days, most commonly acute blood-loss anemia (15.1%).\n"
        "AKI is shown alongside the other top complications because the "
        "framework treats it as one node in the graph, not a privileged "
        "exposure. Its prevalence (2.7%) makes it a tractable case study "
        "for the bridge role on a later slide.\n"
        "The validation regression on slide 8 adjusts for 18 covariates: "
        "age, sex, race, BMI, fusion complexity, instrumentation, combined "
        "approach, deformity fusion, diabetes with complications, heart "
        "failure, hypertension with complications, obesity, coagulopathy, "
        "anemia deficiency, chronic lung disease, creatinine, albumin, and "
        "hemoglobin."
    )
    return slide


def build_topology(prs):
    slide = add_blank_slide(prs)
    add_title(slide, "Network Topology")

    headline = ("The graph reveals 38 complications with distinct "
                "structural roles.")
    add_body(slide, headline, Inches(0.4), Inches(1.3), Inches(12.5),
             Inches(0.5), size=16, bold=True)

    fig2 = FIG_DIR / "Figure 2 - The complication network.png"
    if fig2.exists():
        slide.shapes.add_picture(str(fig2), Inches(0.3), Inches(1.9),
                                 width=Inches(6.0))

    # Load buckets from CSV
    sources, bridges, terminals = load_topology_buckets(CENTRALITY_CSV)

    # Build a 6-row x 3-col table: header + up to 5 data rows.
    header = ["Sources (Gateway)", "Bridges", "Terminals"]

    def name_at(bucket, i):
        if i < len(bucket):
            return bucket[i][0]
        return ""

    n_rows = 6  # header + up to 5 data rows; load_topology_buckets caps each bucket at 5

    table_left = Inches(6.5)
    table_top = Inches(2.0)
    table_w = Inches(6.6)
    table_h = Inches(4.2)

    table_shape = slide.shapes.add_table(
        n_rows, 3, table_left, table_top, table_w, table_h
    )
    table = table_shape.table
    table.columns[0].width = Inches(2.4)
    table.columns[1].width = Inches(2.3)
    table.columns[2].width = Inches(1.9)

    # Fill header
    for c_idx, val in enumerate(header):
        table.cell(0, c_idx).text = val

    # Fill data rows
    for i in range(n_rows - 1):
        table.cell(i + 1, 0).text = name_at(sources, i)
        table.cell(i + 1, 1).text = name_at(bridges, i)
        table.cell(i + 1, 2).text = name_at(terminals, i)

    style_table(table, header_size=12, body_size=10)

    # Bold the row containing renal_new_AKI in the Bridges column.
    bridges_names = [name for name, _ in bridges]
    if "renal_new_AKI" in bridges_names:
        bridge_idx = bridges_names.index("renal_new_AKI")
        target_row = bridge_idx + 1  # +1 for header
        if target_row < n_rows:
            cell = table.cell(target_row, 1)
            for p in cell.text_frame.paragraphs:
                for run in p.runs:
                    set_typewriter(run, 10, bold=True)

    add_body(slide,
        "Top 5 by composite gateway score within each polarity band "
        "(Gateway >0.6, Bridge 0.4–0.6, Terminal <0.4).",
        Inches(0.4), Inches(6.5), Inches(12.5), Inches(0.4), size=10
    )

    add_footer(slide, 6)
    add_notes(slide,
        "This is the central methodological slide. The network plot on the "
        "left shows the 38 complication nodes laid out by community, with "
        "directed edges weighted by co-occurrence count.\n"
        "The right-hand table reads directly from centrality_table.csv at "
        "build time. Each column shows the top-5 complications by composite "
        "gateway score within one polarity band: Sources (polarity > 0.6) "
        "predominantly initiate cascades; Bridges (0.4–0.6) both receive "
        "and propagate; Terminals (< 0.4) absorb cascade signal as "
        "endpoints.\n"
        "AKI (renal_new_AKI) lands in the Bridges column with polarity "
        "0.59, ranked #9 of 38 by composite gateway score — flagged in "
        "bold because the next two slides develop AKI as the worked "
        "case study for the Bridge role.\n"
        "Note that the framework is descriptive, not yet prescriptive: the "
        "roles tell us which complications to instrument with downstream "
        "monitoring versus which to treat as terminal flags for quality "
        "improvement."
    )
    return slide


def build_kg_results(prs):
    slide = add_blank_slide(prs)
    add_title(slide, "KG Discoveries: Cascades")

    headline = "183 of 995 directed pairs cleared Bonferroni."
    add_body(slide, headline, Inches(0.4), Inches(1.3), Inches(12.5),
             Inches(0.5), size=16, bold=True)

    fig3 = FIG_DIR / "Figure 3 - Three roles, three case studies.png"
    if fig3.exists():
        slide.shapes.add_picture(str(fig3), Inches(0.4), Inches(1.9),
                                 width=Inches(7.6))

    bullets = [
        "Source case study:",
        "  bleed_acute_blood_loss_anemia →",
        "  multiple downstream cascades.",
        "",
        "Bridge case study:",
        "  AKI → sepsis (and 5 other validated",
        "  AKI cascades — see next slide).",
        "",
        "Terminal case study:",
        "  infect_SSI absorbs cascade signal",
        "  as a 30-day endpoint.",
    ]
    add_body(slide, "\n".join(bullets), Inches(8.2), Inches(1.9),
             Inches(4.9), Inches(5.0), size=13)

    add_body(slide,
        "Bonferroni α = 5.0×10⁻⁵ on 995 ordered pairs. AKI illustrates "
        "the bridge role.",
        Inches(0.4), Inches(6.5), Inches(12.5), Inches(0.4), size=10
    )

    add_footer(slide, 7)
    add_notes(slide,
        "Of the 995 directed complication pairs in the 30-day window, 183 "
        "cleared the Bonferroni threshold at α = 5.0×10⁻⁵.\n"
        "Figure 3 splits these into three role-anchored case studies. The "
        "Source panel traces a representative Gateway node's downstream "
        "cascades. The Bridge panel uses AKI: AKI receives signal from "
        "upstream perfusion-related events and propagates it to sepsis, "
        "pneumonia, SSI, wound dehiscence, and device infection.\n"
        "The Terminal panel shows infect_SSI as a sink — it has many "
        "incoming edges and very few outgoing within the 30-day horizon, "
        "consistent with its position as a late post-operative endpoint.\n"
        "Median time gaps for the AKI cascades run from 4 days (Sepsis) to "
        "21 days (Wound dehiscence) — biologically plausible windows for "
        "renal injury to seed downstream complications.\n"
        "These are unadjusted temporal risk ratios derived directly from "
        "the graph; the next slide shows what survives covariate "
        "adjustment."
    )
    return slide


def build_validation(prs):
    slide = add_blank_slide(prs)
    add_title(slide, "Statistical Validation")

    headline = "Traditional statistics validate KG discoveries."
    add_body(slide, headline, Inches(0.4), Inches(1.3), Inches(12.5),
             Inches(0.5), size=16, bold=True)

    rows = [
        ["Outcome", "n", "aOR (95% CI)", "p"],
        ["Sepsis", "459", "13.00 (11.20–15.09)", "<0.001"],
        ["Pneumonia", "462", "6.17 (5.20–7.31)", "<0.001"],
        ["SSI", "995", "4.23 (3.67–4.87)", "<0.001"],
        ["Device infection", "230", "3.78 (2.98–4.80)", "<0.001"],
        ["Wound dehiscence", "750", "3.45 (2.91–4.10)", "<0.001"],
        ["Other complications", "561", "2.97 (2.40–3.67)", "<0.001"],
    ]
    table = slide.shapes.add_table(
        len(rows), 4, Inches(0.4), Inches(2.0),
        Inches(6.2), Inches(3.5)
    ).table
    table.columns[0].width = Inches(2.4)
    table.columns[1].width = Inches(0.8)
    table.columns[2].width = Inches(2.2)
    table.columns[3].width = Inches(0.8)
    fill_table(table, rows)
    style_table(table, header_size=12, body_size=11)

    add_body(slide,
        "Bridge case study: AKI cascades validated. Logistic regression, "
        "18 covariates · C-statistics 0.64–0.78 · all VIF < 2 · "
        "reverse cascades non-significant or protective.",
        Inches(0.4), Inches(5.7), Inches(6.4), Inches(1.0), size=10
    )

    fig4 = FIG_DIR / "Figure 4 - Validated cascades across all components.png"
    if fig4.exists():
        slide.shapes.add_picture(str(fig4), Inches(6.8), Inches(1.9),
                                 width=Inches(6.2))

    add_footer(slide, 8)
    add_notes(slide,
        "This slide reframes the previous version's AKI-centric validation "
        "table as a worked example of one role: the bridge case study, "
        "validating the six AKI cascades the KG flagged.\n"
        "Adjusted ORs are larger than the unadjusted temporal RRs because "
        "the temporal RRs reflect only patients who developed both "
        "complications during the 30-day window — a narrower denominator — "
        "whereas the regression reflects population-level co-occurrence "
        "with confounder adjustment.\n"
        "Model diagnostics: C-statistic range 0.64–0.78, all VIF < 2 "
        "(no problematic collinearity), Hosmer-Lemeshow p > 0.05 for all "
        "models except SSI (p = 0.009 — flagged honestly; discrimination "
        "is acceptable but calibration in the SSI model is imperfect).\n"
        "Directionality finding: every reverse cascade tested was actually "
        "protective — SSI → AKI OR 0.51, Pneumonia → AKI OR 0.25, "
        "Sepsis → AKI OR 0.48 — confirming that AKI sits upstream of the "
        "complications it predicts (true bridge behavior), rather than "
        "being a downstream marker of the same underlying process. "
        "Figure 4 generalizes this confirmation across all components."
    )
    return slide


def build_conclusion(prs):
    slide = add_blank_slide(prs)
    add_title(slide, "Conclusion")

    body = (
        "Knowledge graphs are an effective discovery mechanism for "
        "surgical outcomes research. Sources, bridges, and sinks "
        "identified across 38 complications; validated by traditional "
        "statistics. AKI emerges as a bridge case study. Future work: "
        "extend the framework to other surgical domains and external "
        "cohorts."
    )
    add_body(slide, body, Inches(0.6), Inches(2.0), Inches(12.0),
             Inches(3.5), size=20)

    add_body(slide,
        "Target venues: JAMIA · JBI · NPJ Digital Medicine · "
        "JAMIA Open.",
        Inches(0.6), Inches(5.8), Inches(12.0), Inches(0.6), size=14, bold=True
    )

    add_footer(slide, 9)
    add_notes(slide,
        "Closing argument: the contribution is methodological. The KG is "
        "the discovery instrument, not a single-disease finding.\n"
        "Three concrete deliverables: (1) a directed weighted complication "
        "graph that captures 30-day temporal ordering at cohort scale; "
        "(2) a Source / Bridge / Terminal classification grounded in "
        "PageRank, betweenness, and gateway polarity; (3) a confirmatory "
        "regression layer that converts graph-discovered edges into "
        "covariate-adjusted effect estimates.\n"
        "AKI is the worked bridge case study because it had the "
        "biologically richest set of validated downstream cascades, but "
        "the framework is agnostic to which complication you start from. "
        "Sources and Terminals are illustrated in Figure 3.\n"
        "Future directions: (a) port the framework to cardiac, abdominal, "
        "and orthopedic-trauma cohorts; (b) external validation in "
        "non-TriNetX EHR networks; (c) embed time-varying edge weights "
        "for longer post-operative horizons; (d) couple with mediation "
        "analysis to move from association to mechanism.\n"
        "Target venues span informatics-of-medicine and digital-health "
        "outlets — JAMIA, JBI, NPJ Digital Medicine, JAMIA Open."
    )
    return slide


# ------------------------- main -------------------------

def main():
    prs = Presentation()
    prs.slide_width = SLIDE_W
    prs.slide_height = SLIDE_H

    build_title(prs)
    build_background(prs)
    build_objective(prs)
    build_methods(prs)
    build_cohort(prs)
    build_topology(prs)
    build_kg_results(prs)
    build_validation(prs)
    build_conclusion(prs)

    prs.save(str(OUT_PATH))
    print(f"Wrote {OUT_PATH.name} ({len(prs.slides)} slides)")


if __name__ == "__main__":
    main()
