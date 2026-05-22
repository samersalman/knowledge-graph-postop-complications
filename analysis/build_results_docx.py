"""Build results.docx for v5 of the cascade discovery study (final manuscript).

Assembles 7 prose paragraphs (~2,200-2,500 words), 4 figures with captions,
6 tables (copied via copy_body), and a footnotes section. Performs a pre-flight
underscore audit on prose and captions, and a post-save structural audit.
"""
from copy import deepcopy
from pathlib import Path

from docx import Document
from docx.shared import Inches, Pt
from docx.enum.text import WD_BREAK


BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "figures"
TBL_DIR = BASE / "tables"
OUT = BASE / "results.docx"

FIG1 = FIG_DIR / "Figure 1 - What is a knowledge graph.png"
FIG2 = FIG_DIR / "Figure 2 - The complication network.png"
FIG3 = FIG_DIR / "Figure 3 - Three roles, three case studies.png"
FIG4 = FIG_DIR / "Figure 4 - Validated cascades across all components.png"

TBL1 = TBL_DIR / "Table 1 - Cohort characteristics.docx"
TBL2 = TBL_DIR / "Table 2 - Complications by structural role.docx"
TBL3 = TBL_DIR / "Table 3 - Validated cascade findings across roles.docx"
TBL4 = TBL_DIR / "Table 4 - Initiators validated downstream cascades.docx"
TBL5 = TBL_DIR / "Table 5 - Bridges bidirectional cascades.docx"
TBL6 = TBL_DIR / "Table 6 - Endpoints validated upstream cascades.docx"


# -----------------------------------------------------------------------------
# Methods prose (target 600-800 words across 4-5 paragraphs, no underscores,
# no subheadings — continuous prose to match the Results style).
# -----------------------------------------------------------------------------

METHODS_PARAGRAPHS = [
    # ----- Methods 1 — cohort and data source (~120 words) -----
    "We assembled 53,357 elective lumbar fusion surgeries from the 100% "
    "TriNetX cohort, restricted to the V2 elective extraction that excludes "
    "emergency and trauma admissions per the V2 cohort definition. Surgery "
    "records originate from the merged cohort dataset (merged dataset CSV) "
    "augmented with V3 and V4 supplemental variables, and all analyses were "
    "executed against the 100% TriNetX knowledge graph hosted on the desktop "
    "100pct Neo4j instance at bolt localhost 7688. Each surgery is annotated "
    "with up to 38 post-operative complication categories, each carrying a "
    "first-postop-day timestamp that supports strict temporal ordering of "
    "within-patient complication pairs. Cohort characteristics, including "
    "demographic distributions, operative complexity flags, Elixhauser "
    "comorbidities, and pre-operative laboratory values, are detailed in "
    "Table 1.",

    # ----- Methods 2 — KG construction & PRECEDES edges (~120 words) -----
    "Within the knowledge graph, every surgery carries directed RESULTED IN "
    "edges to its complication nodes. We paired these complications into "
    "directional PRECEDES edges using the first-postop-day property: "
    "complication A precedes complication B in the same patient if and only "
    "if A's first-postop-day is strictly earlier than B's. Pairs sharing a "
    "day were excluded from the directional aggregation because the "
    "underlying records do not support a defensible ordering. Aggregating "
    "the resulting within-patient pairs across the entire cohort yields the "
    "directed complication network shown in Figure 2: 38 complication "
    "nodes joined by 995 distinct directional links, where each link "
    "represents the existence of at least one ordered occurrence of that "
    "complication pair somewhere in the cohort.",

    # ----- Methods 3 — structural role classification (~120 words) -----
    "Each of the 38 complication nodes was assigned to one of three "
    "structural roles using graph topology alone, drawing on two "
    "node-level statistics from the centrality table: a gateway-polarity "
    "score, defined as the signed difference between out-degree and "
    "in-degree normalized by their sum, and betweenness centrality. Nodes "
    "with net outward polarity and low betweenness were classified as "
    "initiators, nodes with net inward polarity and low betweenness as "
    "endpoints, and nodes with high betweenness as bridges regardless of "
    "polarity. The thresholds and the resulting partition into 4 "
    "initiators, 18 bridges, and 16 endpoints (Table 2) were computed "
    "deterministically by the centrality script. Importantly, role "
    "assignment used no clinical priors of any kind: organ system, "
    "severity, and specialty assignment did not enter the classification.",

    # ----- Methods 4 — cascade validation pipeline (~250 words) -----
    "Validated cascades were identified by a two-stage pipeline. In stage "
    "one, every one of the 995 directional pairs was tested with Fisher's "
    "exact test against the V2 elective cohort, and family-wise error was "
    "controlled by Bonferroni correction at alpha = 0.05 / 995 = 5.0 x "
    "10^-5. In stage two, every pair surviving stage one entered "
    "covariate-adjusted logistic regression using the same fixed adjustment "
    "set throughout: age, sex, race (with White as the reference category), "
    "body mass index, multi-level fusion, instrumentation, combined "
    "approach, deformity fusion, the comorbidities diabetes with "
    "complications, heart failure, hypertension with complications, "
    "obesity, coagulopathy, anemia deficiency, and chronic lung disease, "
    "and the pre-operative laboratory values creatinine, albumin, and "
    "hemoglobin. Each fitted model reported area under the receiver "
    "operating characteristic curve, the Hosmer-Lemeshow goodness-of-fit "
    "statistic, and the maximum variance inflation factor across "
    "covariates. Bridges, by definition, propagate in both directions, so "
    "every bridge component was tested in both downstream and upstream "
    "directions independently. When a candidate pair contained no zero "
    "cell, the logistic regression failed to converge owing to complete "
    "separation; in that case the unadjusted Fisher's exact odds ratio "
    "was reported in place of the adjusted odds ratio and the row was "
    "flagged with a dagger. In the v5 results this fallback was required "
    "for exactly two pairs: surgical site infection to device-related "
    "infection, and sepsis to septic shock. The full pipeline is "
    "implemented in the all-components validation script (script 24).",

    # ----- Methods 5 — software, reproducibility, verification (~80 words) -----
    "All analyses were performed in Python 3.11 using statsmodels for "
    "logistic regression, NetworkX for graph metrics, and the Neo4j 5.x "
    "Python bolt driver for graph queries. Reproducibility was enforced "
    "by an independent verification script (verify v5) that re-derives "
    "every numeric value reported in the Results from the underlying "
    "source CSVs and emits a verification report; the v5 results "
    "presented here matched on 327 of 327 cells after acceptable "
    "rounding tolerance.",
]


# -----------------------------------------------------------------------------
# Seven prose paragraphs (target 2,200-2,500 words, no underscores)
# -----------------------------------------------------------------------------

PARAGRAPHS = [
    # ----- Paragraph 1 — what a knowledge graph is (~100 words) -----
    "A knowledge graph stores patients, surgeries, and what happened next "
    "as a network of nodes connected by labeled arrows. Unlike a "
    "spreadsheet, where each row is one patient and outcomes sit in "
    "disconnected columns, the graph keeps the connections between events, "
    "including the order in which they occurred. That lets us trace how "
    "one complication leads to another rather than count each in "
    "isolation. Figure 1 illustrates the pattern: a lumbar fusion surgery "
    "resulted in acute kidney injury, which led to sepsis. By making both "
    "the directional path and the aggregated complication network "
    "first-class objects, the representation lets us describe how "
    "complications relate to one another rather than only to surgery "
    "itself.",

    # ----- Paragraph 2 — cohort and complication network (~120 words) -----
    "We assembled 53,357 elective lumbar fusion surgeries across 103 health "
    "systems (Table 1). Thirty-eight types of post-operative complications "
    "were linked to each surgery, along with the day each complication "
    "first appeared in the record. From these timestamps the graph derives "
    "directional links: when complication A appears strictly before "
    "complication B in the same patient, an arrow runs from A to B. "
    "Aggregating across all surgeries gives the network shown in Figure 2: "
    "38 complication nodes connected by 995 directional links. Each "
    "directional link is a candidate cascade pair, a hypothesis that "
    "experiencing complication A raises the probability of subsequently "
    "experiencing complication B, and because every pair is testable, every "
    "pair was tested. The validated cascades that survive the testing "
    "pipeline are reported in Tables 3 through 6 and in Figures 3 and 4.",

    # ----- Paragraph 3 — three structural roles (~150 words) -----
    "The graph's own structure, without any clinical hypothesis built in, "
    "sorted the 38 complications into three roles. Initiators frequently "
    "start chains, sending more arrows outward than they receive. Bridges "
    "sit in the middle, both receiving inflow and propagating it onward. "
    "Endpoints absorb arrows but rarely send any further. The graph "
    "identified 4 initiators, 18 bridges, and 16 endpoints (Table 2). "
    "Role assignment used each node's degree balance and betweenness "
    "centrality alone, not organ system, severity, or specialty. Table 2 "
    "lists every component, its role, supporting patient count, and the "
    "count of Bonferroni-significant covariate-adjusted cascades retained "
    "per direction. We validated every component rather than only "
    "top-ranked candidates so that the cascade structure of the entire "
    "network, including rare components, can be reported without "
    "selection on the outcome. Bridges, by definition, are tested in "
    "both downstream and upstream directions. For each role we present a "
    "worked case study (acute blood-loss anemia as initiator, acute "
    "kidney injury as bridge, device-related infection as endpoint) in "
    "Tables 3 and Figure 3.",

    # ----- Paragraph 4 — initiators (~330 words) -----
    "Acute blood-loss anemia was the most active initiator. Out of 8,072 "
    "patients who experienced it, the graph showed it preceded multiple "
    "downstream complications at rates exceeding chance after Bonferroni "
    "correction. After adjusting for age, sex, body mass index, race, "
    "operative complexity (multi-level fusion, instrumentation, combined "
    "approach, deformity fusion), comorbidities (diabetes with "
    "complications, heart failure, hypertension with complications, "
    "obesity, coagulopathy, anemia deficiency, chronic lung disease), and "
    "pre-operative laboratory values (creatinine, albumin, hemoglobin), "
    "the strongest downstream links from anemia were surgical site "
    "infection (adjusted odds ratio 2.27), wound dehiscence (2.24), "
    "cardiac arrhythmia (2.05), post-operative neurologic complications "
    "(2.02), and post-operative musculoskeletal complications (1.38) "
    "(Table 3, Panel A; Figure 3, Panel A). The remaining three initiators "
    "each contributed cascades of their own. Device complications (1,690 "
    "patients) propagated most strikingly to post-operative musculoskeletal "
    "complications, with an adjusted odds ratio of 11.47 — by far the "
    "largest effect size among initiator downstream links — and also to "
    "acute blood-loss anemia (adjusted odds ratio 2.03), motor or sensory "
    "deficit (1.41), and post-operative neurologic complications (1.39), "
    "consistent with both a mechanical hardware-related signature and a "
    "broader systemic downstream pattern (Table 4, Panel D; Figure 4, "
    "Panel A). Post-operative neurologic "
    "complications (3,992 patients) preceded surgical site infection "
    "(adjusted odds ratio 3.55), other complications (3.27), wound "
    "dehiscence (2.96), and acute blood-loss anemia (2.02). Post-operative "
    "musculoskeletal complications (4,870 patients) led to surgical site "
    "infection (adjusted odds ratio 2.76), motor or sensory deficit "
    "(1.34), urinary tract infection (1.35), and additional infectious "
    "and neurologic downstream events. Across all four initiators "
    "combined, 46 candidate pairs cleared the Bonferroni threshold, 20 "
    "produced convergent covariate-adjusted models, and all 20 retained "
    "an adjusted odds ratio above 1 (Table 4; Figure 4, Panel A).",

    # ----- Paragraph 5 — bridges (~470 words) -----
    "The graph identified 18 bridge complications. Acute kidney injury "
    "(1,455 patients, 2.7%) sat firmly in this band. In the downstream "
    "direction, after covariate adjustment, acute kidney injury preceded "
    "sepsis (adjusted odds ratio 13.0), surgical site infection (4.23), "
    "acute blood-loss anemia (4.06), post-operative neurologic "
    "complications (1.91), and post-operative musculoskeletal "
    "complications (1.36) (Table 3, Panel B; Table 5A; Figure 3, Panel B). "
    "The new and methodologically central finding in this version is that "
    "the same component is not only an emitter but also a receiver. "
    "Upstream of acute kidney injury, after the same covariate "
    "adjustment, post-operative neurologic complications (adjusted odds "
    "ratio 1.86), motor or sensory deficit (1.83), and post-operative "
    "musculoskeletal complications (1.38) all independently raised the "
    "subsequent risk of acute kidney injury (Table 5B). Bridge components "
    "are therefore not bystanders that happen to sit between an exposure "
    "and an outcome; they are propagation hubs whose risk surfaces "
    "operate in both directions, and a covariate-adjusted analysis of one "
    "direction without the other underspecifies the cascade. Two further "
    "bridges illustrate how broadly bidirectional propagation runs. "
    "Post-operative respiratory failure (998 patients) — the bridge with "
    "the highest betweenness centrality in the network — emitted strong "
    "downstream signals to pneumonia (adjusted odds ratio 15.75), "
    "respiratory complications (15.71), sepsis (11.01), and acute "
    "blood-loss anemia (5.86) (Table 5A; Figure 4, Panel B), while in "
    "the opposite direction it was itself a downstream consequence of "
    "prior respiratory complications (adjusted odds ratio 15.79), "
    "urinary tract infection (3.13), post-operative neurologic "
    "complications (2.32), motor or sensory deficit (2.27), and "
    "post-operative musculoskeletal complications (1.37) (Table 5B). "
    "Heart failure (1,406 patients) (Table 5A; Table 5B; Figure 4, "
    "Panel B) preceded acute myocardial infarction (adjusted odds ratio "
    "13.66), acute blood-loss anemia (2.42), post-operative neurologic "
    "complications (1.73), motor or sensory deficit (1.70), and "
    "post-operative musculoskeletal complications (1.35); upstream, "
    "acute blood-loss anemia (adjusted odds ratio 2.48), post-operative "
    "neurologic complications (1.80), motor or sensory deficit (1.74), "
    "device complications (1.66), and post-operative musculoskeletal "
    "complications (1.36) all elevated its risk, again with the same "
    "covariate set holding the comparison between exposure and "
    "non-exposure constant on age, sex, body mass index, comorbidities, "
    "operative complexity, and pre-operative labs. "
    "Across the 18 bridges combined, 100 candidate pairs cleared the "
    "Bonferroni threshold, 82 entered covariate-adjusted models — the "
    "remaining 18 either failed to converge or had insufficient unique "
    "covariate combinations — and 80 of those 82 retained an adjusted "
    "odds ratio above 1 (Table 5; Figure 4, Panel B). Read together, "
    "Tables 5A and 5B make explicit a structure that is implicit in any "
    "graph-theoretic notion of a bridge: most bridges have a stronger "
    "direction (the downstream effect for acute kidney injury, "
    "respiratory failure, and heart failure is on average larger than "
    "the upstream effect), but neither direction is null. A "
    "single-direction analysis would therefore systematically "
    "underestimate the role each of these complications plays in the "
    "cascade structure of the cohort.",

    # ----- Paragraph 6 — endpoints (~360 words) -----
    "Device-related infection (230 patients) was the dominant endpoint. "
    "Although adjusted modeling failed for the surgical site infection to "
    "device-related infection pair owing to complete separation — every "
    "case of device-related infection in the cohort was preceded by a "
    "surgical site infection in our extraction window, leaving the "
    "logistic regression with no zero cell to estimate against (the "
    "unadjusted Fisher's exact odds ratio is reported in its place and "
    "marked with a dagger) — the remaining upstream links surviving "
    "covariate adjustment were spine infection (adjusted odds ratio "
    "91.1), wound dehiscence (39.41), sepsis (31.51), other complications "
    "(15.72), and acute blood-loss anemia (3.11) (Table 3, Panel C; Table "
    "6; Figure 3, Panel C). The breadth of upstream sources is itself the "
    "finding: device-related infection is a convergence point for diverse "
    "pathways, including infectious, wound-related, and systemic, rather "
    "than an isolated wound-site event. Other clinically headline "
    "endpoints showed similarly broad convergence. Sepsis (459 patients) "
    "had five upstream sources surviving covariate adjustment: surgical "
    "site infection (adjusted odds ratio 37.90), acute kidney injury "
    "(12.22), post-operative respiratory failure (11.01), respiratory "
    "complications (7.03), and acute blood-loss anemia (3.07). The "
    "co-presence of an infectious upstream source (surgical site "
    "infection) and several organ-dysfunction upstream sources (acute "
    "kidney injury, respiratory failure, anemia) is consistent with "
    "sepsis being reached by both source-control failures and "
    "physiologic-decompensation pathways, and the covariate-adjusted "
    "estimates show those pathways remain large after age, comorbidities, "
    "and operative complexity are held constant. Spine infection (430 "
    "patients) was concentrated upstream of device-related infection in "
    "the broader network: spine infection itself was preceded by surgical "
    "site infection (adjusted odds ratio 62.84), sepsis (28.18), and "
    "wound dehiscence (17.08), each of which has its own broader "
    "upstream signature in Table 6. Across the 16 endpoints combined, 56 "
    "candidate pairs cleared the Bonferroni threshold, 48 entered "
    "covariate-adjusted models, and all 48 retained an adjusted odds "
    "ratio above 1 (Table 6; Figure 4, Panel C). No endpoint other than "
    "device-related infection required a complete-separation fallback in "
    "Tables 3 and 6.",

    # ----- Paragraph 7 — discovery instrument (~440 words) -----
    "Three patterns deserve emphasis when reading the omnibus result in "
    "Figure 4. First, the breadth of validated cascades is real but not "
    "universal. Of the 38 complications studied, 30 yielded at least one "
    "Bonferroni-significant covariate-adjusted cascade in at least one "
    "direction; the eight that did not are rare events (median n = 16, "
    "range 4 to 104), and the absence of significant pairs reflects "
    "insufficient cell counts in the elective lumbar fusion cohort rather "
    "than absence of association. The eight non-yielding components were "
    "hemorrhage, cardiac arrest, acute respiratory distress syndrome, new "
    "dialysis dependence, and four pressure-injury subtypes (pressure "
    "ulcer stages 3 and 4, unstageable pressure ulcer, and "
    "pressure-induced deep tissue injury). Second, the validation funnel "
    "from candidate to retained finding is reasonably tight. Combined "
    "across roles, 202 candidate pairs cleared the family-wise "
    "Bonferroni threshold (alpha = 5.0 x 10^-5), 150 of those entered "
    "covariate-adjusted logistic regression, and 148 retained an adjusted "
    "odds ratio above 1, with two complete-separation exclusions — for "
    "example, surgical site infection to device-related infection "
    "(Table 3, Panel C and Table 6), reported using the unadjusted "
    "Fisher's exact odds ratio in place of the adjusted odds ratio. "
    "Figure 4 displays the strongest validated cascade per "
    "component per direction across all three roles; rare components "
    "that contributed no Bonferroni-significant pair are omitted from "
    "the panels (Panel B omits 5 such bridges; Panel C omits 3 such "
    "endpoints), and the caption documents the omission so the reader "
    "can reconstruct the full denominator from Table 2. Third, the "
    "structural roles assigned by the graph track propagation behavior, "
    "not organ system. Anemia, neurologic, and musculoskeletal events "
    "cluster together as initiators because they trigger forward chains; "
    "acute kidney injury, respiratory failure, heart failure, "
    "thromboembolic events, and several infectious bridges cluster as "
    "bridges because they both receive and transmit; and device-related "
    "infection, sepsis, spine infection, and several wound and "
    "infectious endpoints cluster as endpoints because diverse pathways "
    "converge on them. Table 2 summarizes this clustering, which would "
    "be invisible to a traditional outcome table organized by organ "
    "system. The methodologic claim is therefore narrow but defensible: "
    "combining graph topology with standard epidemiologic adjustment is "
    "a scalable hypothesis-generating instrument for routinely captured "
    "EHR data. In one pass it surfaces directional, covariate-adjusted "
    "cascade structure across an entire complication network, with "
    "explicit accounting for which components yielded validated "
    "cascades, which did not, and why. The cascades it surfaces are not "
    "themselves causal claims; they are pre-screened, multiplicity-"
    "controlled, covariate-adjusted hypotheses, ready to be tested "
    "against external cohorts, mechanistic priors, or quasi-experimental "
    "designs in subsequent work.",
]


# -----------------------------------------------------------------------------
# Captions
# -----------------------------------------------------------------------------

FIG1_CAPTION = (
    "What a knowledge graph is. Each circle (node) represents an entity — "
    "a patient, a surgery, or a complication — and each arrow (relationship) "
    "records that one led to the next."
)

FIG2_CAPTION = (
    "The complication network for elective lumbar fusion (53,357 surgeries; "
    "38 complication nodes; 995 directional links). Node color indicates "
    "structural role (orange = initiator, green = bridge, blue = endpoint). "
    "Node size is proportional to the number of patients affected; arrow "
    "thickness is proportional to the strength of the link. The three "
    "highlighted candidates selected for detailed validation are labeled by "
    "name; the remaining 35 nodes are labeled with three-letter codes. "
    "Abbreviation key: "
    "AMI = Acute myocardial infarction; "
    "ARD = Acute respiratory distress syndrome; "
    "CAA = Cardiac arrest; "
    "CAR = Cardiac arrhythmia; "
    "CHF = Heart failure; "
    "CVA = Stroke; "
    "DEH = Wound dehiscence; "
    "DEV = Device complications; "
    "DIA = New dialysis dependence; "
    "DVT = Deep-vein thrombosis; "
    "HEM = Hemorrhage; "
    "HMT = Hematoma; "
    "ILS = Post-operative ileus; "
    "MSD = Motor or sensory deficit; "
    "MSK = Post-operative musculoskeletal complications; "
    "NEU = Post-operative neurologic complications; "
    "NRV = Nerve complications; "
    "OTH = Other complications; "
    "PDT = Pressure-induced deep tissue injury; "
    "PNA = Pneumonia; "
    "PU3 = Pressure ulcer, stage 3; "
    "PU4 = Pressure ulcer, stage 4; "
    "PUE = Pulmonary embolism; "
    "PUU = Pressure ulcer, unstageable; "
    "RES = Respiratory complications; "
    "RFL = Post-operative respiratory failure; "
    "SEP = Sepsis; "
    "SER = Seroma; "
    "SHK = Septic shock; "
    "SPI = Spine infection; "
    "SSI = Surgical site infection; "
    "THR = Other thromboembolic complications; "
    "UTI = Urinary tract infection; "
    "VES = Vessel injury; "
    "WND = Non-infectious wound complications."
)

FIG3_CAPTION = (
    "The three structural roles, each illustrated with a focal complication. "
    "Panel A (initiator): acute blood-loss anemia, with arrows pointing "
    "outward to its downstream cascades. Panel B (bridge): acute kidney "
    "injury, with arrows pointing outward to its six downstream cascades. "
    "Panel C (endpoint): device-related infection, with arrows pointing "
    "inward from its strongest upstream predecessors. The forest plot "
    "beneath each panel shows the covariate-adjusted odds ratio with 95% "
    "confidence interval for each link (log scale)."
)

FIG4_CAPTION = (
    "Validated cascades across the complication network. Each row shows the "
    "strongest Bonferroni-significant covariate-adjusted odds ratio (with "
    "95% confidence interval) for one anchor complication in one direction. "
    "Panel A: top downstream cascade for each of the 4 initiators. Panel B: "
    "top downstream and top upstream cascade per bridge for the 13 bridges "
    "with at least one Bonferroni-significant pair (5 rare bridges with no "
    "significant pairs are not shown). Panel C: top upstream cascade for "
    "each of the 13 endpoints with at least one Bonferroni-significant pair "
    "(3 rare endpoints with no significant pairs are not shown). Color "
    "encodes structural role (orange = initiator, green = bridge, blue = "
    "endpoint). Log-scale x-axis. † = complete-separation row where the "
    "covariate-adjusted model failed to converge; the unadjusted Fisher's "
    "exact odds ratio is shown."
)


# -----------------------------------------------------------------------------
# Footnotes (Phase 5)
# -----------------------------------------------------------------------------

FOOTNOTE_COVARIATES = (
    "Covariates. All covariate-adjusted logistic regression models in Tables "
    "3 through 6 and in Figures 3 and 4 adjusted for: age, sex, race (White "
    "as reference), body mass index, multi-level fusion, instrumentation, "
    "combined approach, deformity fusion, comorbidities (diabetes with "
    "complications, heart failure, hypertension with complications, obesity, "
    "coagulopathy, anemia deficiency, chronic lung disease), and "
    "pre-operative laboratory values (creatinine, albumin, hemoglobin)."
)

FOOTNOTE_BONFERRONI = (
    "Multiplicity. Significance threshold for cascade discovery: "
    "alpha = 5.0 x 10^-5 (Bonferroni correction for 995 directed pair tests "
    "in the elective lumbar fusion cohort)."
)

FOOTNOTE_DAGGER = (
    "† Indicates a row where covariate-adjusted logistic regression failed "
    "to converge owing to complete separation; the unadjusted Fisher's "
    "exact odds ratio is shown in place of the adjusted odds ratio."
)

FOOTNOTE_SEPARATION = (
    "Complete-separation exclusions. Two pairs were excluded from "
    "covariate-adjusted modeling for complete separation: surgical site "
    "infection to device-related infection (Table 3, Panel C, Table 6) and "
    "sepsis to septic shock (Table 5B). Both are reported with the "
    "unadjusted Fisher's exact odds ratio."
)


# -----------------------------------------------------------------------------
# Helpers (mirroring v4 pattern)
# -----------------------------------------------------------------------------

def add_caption(doc, label, text):
    """Add a paragraph with a bolded 'Figure N.' prefix followed by caption text."""
    p = doc.add_paragraph()
    run = p.add_run(label + " ")
    run.bold = True
    p.add_run(text)
    return p


def copy_body(src_doc, dst_doc):
    """Copy all body elements (paragraphs and tables) from src to dst, skipping sectPr.

    Inserts before the destination's <w:sectPr> (the trailing element of
    python-docx's default body) so the new content stays inside the same
    section as the rest of the document. Using body.append() instead would
    put the content AFTER sectPr, putting tables in a new section while
    inter-table page breaks pile up at the end of the prior section as blank
    pages.

    After insertion, walks back from the last newly inserted element and
    strips trailing empty <w:p> elements that carry neither text, drawing,
    nor break — sub-table .docx files always emit one of these before their
    own sectPr, and stacked across six sub-tables they would otherwise
    accumulate inside the destination section.
    """
    from docx.oxml.ns import qn

    p_tag = qn("w:p")
    tbl_tag = qn("w:tbl")
    t_tag = qn("w:t")
    drawing_tag = qn("w:drawing")
    br_tag = qn("w:br")

    body = dst_doc.element.body
    sectPr = None
    for child in body:
        if child.tag.endswith("}sectPr"):
            sectPr = child
            break

    appended = []
    for el in src_doc.element.body:
        if el.tag.endswith("}sectPr"):
            continue
        new_el = deepcopy(el)
        if sectPr is not None:
            sectPr.addprevious(new_el)
        else:
            body.append(new_el)
        appended.append(new_el)

    # Strip trailing empty paragraphs from the freshly inserted block.
    while appended:
        last = appended[-1]
        if last.tag == tbl_tag:
            break
        if last.tag != p_tag:
            break
        has_text = any((t.text or "").strip() for t in last.iter(t_tag))
        has_drawing = last.find(".//" + drawing_tag) is not None
        has_break = last.find(".//" + br_tag) is not None
        if has_text or has_drawing or has_break:
            break
        body.remove(last)
        appended.pop()


# -----------------------------------------------------------------------------
# Main
# -----------------------------------------------------------------------------

def main():
    # Pre-flight: verify no underscores leak into prose or captions.
    for i, para in enumerate(PARAGRAPHS, 1):
        if "_" in para:
            raise ValueError(f"Underscore detected in paragraph {i}: {para[:120]}")
    for i, para in enumerate(METHODS_PARAGRAPHS, 1):
        if "_" in para:
            raise ValueError(
                f"Underscore detected in METHODS paragraph {i}: {para[:120]}"
            )
    for name, cap in [
        ("Fig1", FIG1_CAPTION),
        ("Fig2", FIG2_CAPTION),
        ("Fig3", FIG3_CAPTION),
        ("Fig4", FIG4_CAPTION),
    ]:
        if "_" in cap:
            raise ValueError(f"Underscore detected in {name} caption")
    for name, fn in [
        ("covariates", FOOTNOTE_COVARIATES),
        ("bonferroni", FOOTNOTE_BONFERRONI),
        ("dagger", FOOTNOTE_DAGGER),
        ("separation", FOOTNOTE_SEPARATION),
    ]:
        if "_" in fn:
            raise ValueError(f"Underscore detected in footnote '{name}'")

    # Pre-flight: verify all input files exist.
    for path in [FIG1, FIG2, FIG3, FIG4, TBL1, TBL2, TBL3, TBL4, TBL5, TBL6]:
        if not path.exists():
            raise FileNotFoundError(f"Required input missing: {path}")

    doc = Document()

    # Methods section (precedes Results, continuous prose, no subheadings)
    doc.add_heading("Methods", level=1)
    for para_text in METHODS_PARAGRAPHS:
        doc.add_paragraph(para_text)
    doc.add_page_break()

    # Title
    doc.add_heading("Results", level=1)

    # Seven prose paragraphs
    for para_text in PARAGRAPHS:
        doc.add_paragraph(para_text)

    # Page break before figures
    doc.add_page_break()

    # Figures 1-4 with captions
    for label, caption, path in [
        ("Figure 1.", FIG1_CAPTION, FIG1),
        ("Figure 2.", FIG2_CAPTION, FIG2),
        ("Figure 3.", FIG3_CAPTION, FIG3),
        ("Figure 4.", FIG4_CAPTION, FIG4),
    ]:
        add_caption(doc, label, caption)
        doc.add_picture(str(path), width=Inches(6.5))
        doc.add_paragraph()

    # Page break before tables
    doc.add_page_break()

    # Tables 1-6, page break between
    table_paths = [TBL1, TBL2, TBL3, TBL4, TBL5, TBL6]
    for i, tbl_path in enumerate(table_paths):
        src = Document(str(tbl_path))
        copy_body(src, doc)
        if i < len(table_paths) - 1:
            doc.add_page_break()

    # Footnotes section
    doc.add_page_break()
    doc.add_heading("Footnotes", level=2)
    for fn_text in [
        FOOTNOTE_COVARIATES,
        FOOTNOTE_BONFERRONI,
        FOOTNOTE_DAGGER,
        FOOTNOTE_SEPARATION,
    ]:
        doc.add_paragraph(fn_text)

    doc.save(str(OUT))
    print(f"Wrote {OUT}")

    # ----- Post-save audit -----
    print("\n=== POST-SAVE AUDIT ===")
    written = Document(str(OUT))

    # Heading count
    heading_count = sum(
        1 for p in written.paragraphs
        if p.style is not None and (p.style.name or "").startswith("Heading")
    )
    print(f"Headings: {heading_count}")

    # Paragraph count (all)
    print(f"Paragraphs (all): {len(written.paragraphs)}")

    # Word count of the seven prose sections
    word_count = sum(len(p.split()) for p in PARAGRAPHS)
    print(f"Prose word count (sections 1-7): {word_count}")
    if not (2200 <= word_count <= 2500):
        print(f"  WARNING: word count outside target band 2200-2500")

    # Word count of the Methods section
    methods_word_count = sum(len(p.split()) for p in METHODS_PARAGRAPHS)
    print(f"Methods word count: {methods_word_count}")
    if not (600 <= methods_word_count <= 800):
        print(f"  WARNING: Methods word count outside target band 600-800")

    # Embedded images
    from docx.oxml.ns import qn
    blip_count = len(written.element.findall(".//" + qn("a:blip")))
    print(f"Embedded images (a:blip): {blip_count} (expected 4)")

    # Tables
    print(f"Tables: {len(written.tables)} (expected 6)")
    for i, t in enumerate(written.tables, 1):
        print(f"  Table {i}: rows={len(t.rows)} cols={len(t.columns)}")

    # Underscore audit on prose paragraphs only (skip table cell text).
    # We collect XML element <-> paragraph mapping by walking the body and
    # only counting paragraphs that are NOT descendants of a table.
    body = written.element.body
    table_tag = qn("w:tbl")
    p_tag = qn("w:p")

    def is_descendant_of_table(el):
        cur = el.getparent()
        while cur is not None:
            if cur.tag == table_tag:
                return True
            cur = cur.getparent()
        return False

    bad_prose = []
    for p_el in body.iter(p_tag):
        if is_descendant_of_table(p_el):
            continue
        # gather text from all w:t descendants
        text = "".join(t.text or "" for t in p_el.iter(qn("w:t")))
        if "_" in text:
            bad_prose.append(text[:160])
    print(f"Prose paragraphs with underscores: {len(bad_prose)} (must be 0)")
    for s in bad_prose:
        print("  PROSE:", s)

    # Consecutive page-break audit: walk the body's TOP-LEVEL children in
    # document order (so a <w:tbl> sitting between two paragraphs separates
    # them — using body.iter(p_tag) here would falsely report consecutive
    # because it skips over tables). Fail if two adjacent body children are
    # both empty page-break-only paragraphs, since that renders as a blank
    # page in Word.
    br_tag = qn("w:br")
    br_type_attr = qn("w:type")
    drawing_tag = qn("w:drawing")

    def paragraph_is_only_pagebreak(p_el):
        """True if paragraph contains a page break and otherwise no text/drawing."""
        has_pagebreak = any(
            br.get(br_type_attr) == "page" for br in p_el.iter(br_tag)
        )
        if not has_pagebreak:
            return False
        text = "".join(t.text or "" for t in p_el.iter(qn("w:t")))
        if text.strip():
            return False
        if p_el.find(".//" + drawing_tag) is not None:
            return False
        return True

    children = [
        c for c in body.iterchildren()
        if not c.tag.endswith("}sectPr")
    ]
    pagebreak_count = 0
    consecutive_run = False
    prev_was_pb = False
    for i, c in enumerate(children):
        is_pb = c.tag == p_tag and paragraph_is_only_pagebreak(c)
        if is_pb:
            pagebreak_count += 1
            if prev_was_pb:
                consecutive_run = True
                print(
                    f"  FAIL: consecutive empty page-break paragraphs at "
                    f"body-child indices {i - 1} and {i}"
                )
        prev_was_pb = is_pb
    if consecutive_run:
        print("Consecutive page-break audit: FAIL")
    else:
        print(
            f"Consecutive page-break audit: PASS "
            f"({pagebreak_count} page-break paragraphs, no consecutive run)"
        )
    assert not consecutive_run, (
        "Consecutive empty page-break paragraphs detected; would render as blank pages"
    )

    # File size
    size = OUT.stat().st_size
    print(f"File size: {size} bytes ({size / 1024 / 1024:.2f} MB)")


if __name__ == "__main__":
    main()
