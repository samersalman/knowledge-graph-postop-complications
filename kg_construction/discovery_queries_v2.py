"""
discovery_queries_v2.py -- 5%-graph discovery query library (Q1-Q13b) + DOCX summary.

Reusable library of 13 graph-traversal queries (plus Q13b) authored against the
5%-sample lumbar fusion Neo4j knowledge graph. Each query is exposed as a
standalone ``q<N>_<name>(driver, ...)`` function so the 100% suite
(``discovery_queries_100pct_v2.py``) can re-import them verbatim and run them
head-to-head against the full-cohort DBMS. When invoked as a script it executes
all queries against the configured target and emits a formatted ``.docx`` report.

Before running, copy ``config.example.py`` to ``config.py`` and fill in
credentials (or set the matching environment variables).

Usage:
    python discovery_queries_v2.py --target desktop           # run all, write .docx
    python discovery_queries_v2.py --target desktop --query 3  # run one query only
    python discovery_queries_v2.py --target desktop --query 11 # gateway complications
    python discovery_queries_v2.py --target desktop --no-docx  # print only, skip .docx
"""

import argparse
from datetime import date, datetime
from pathlib import Path

import pandas as pd
from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt, RGBColor
from neo4j import GraphDatabase

from config import add_target_arg, get_neo4j_config

# ── Output directory ────────────────────────────────────────────────────────

OUTPUT_DIR = Path(__file__).parent / "output"


# ── Query functions ─────────────────────────────────────────────────────────


def q1_los_drivers(driver):
    """Comorbidity pairs that predict prolonged length of stay (>5 days)."""
    query = """
    MATCH (s:Surgery)-[:HAS_COMORBIDITY]->(c1:Comorbidity),
          (s)-[:HAS_COMORBIDITY]->(c2:Comorbidity)
    WHERE elementId(c1) < elementId(c2)
      AND s.los_days IS NOT NULL
    WITH c1.name AS cmr1, c2.name AS cmr2,
         count(s) AS total_surgeries,
         sum(CASE WHEN s.los_days > 5 THEN 1 ELSE 0 END) AS prolonged,
         avg(s.los_days) AS avg_los
    WHERE total_surgeries >= 10
    RETURN cmr1, cmr2, total_surgeries, prolonged,
           round(prolonged * 100.0 / total_surgeries, 1) AS prolonged_pct,
           round(avg_los, 1) AS avg_los_days
    ORDER BY prolonged_pct DESC LIMIT 25
    """
    with driver.session() as session:
        return [dict(r) for r in session.run(query)]


def q2_multilevel_vs_single(driver):
    """Complication rates for multi-level vs single-level fusions by approach."""
    query = """
    MATCH (s:Surgery)-[:VIA_APPROACH]->(a:SurgicalApproach)
    OPTIONAL MATCH (s)-[:RESULTED_IN]->(c:Complication)
    WITH a.name AS approach,
         CASE WHEN s.multi_level THEN 'Multi-level' ELSE 'Single-level' END AS level_type,
         count(DISTINCT s) AS total,
         count(DISTINCT CASE WHEN c IS NOT NULL THEN s END) AS complicated,
         avg(s.los_days) AS avg_los
    WHERE total >= 10
    RETURN approach, level_type, total, complicated,
           round(complicated * 100.0 / total, 1) AS complication_pct,
           round(avg_los, 1) AS avg_los_days
    ORDER BY approach, level_type
    """
    with driver.session() as session:
        return [dict(r) for r in session.run(query)]


def q3_opioid_comorbidity_interaction(driver):
    """Complication rates for preop opioid users stratified by comorbidity."""
    query = """
    MATCH (s:Surgery)-[:HAD_PREOP_MED]->(m:MedicationClass {name: 'Opioids'}),
          (s)-[:HAS_COMORBIDITY]->(cmr:Comorbidity)
    OPTIONAL MATCH (s)-[:RESULTED_IN]->(c:Complication)
    WITH cmr.name AS comorbidity,
         count(DISTINCT s) AS opioid_with_cmr,
         count(DISTINCT CASE WHEN c IS NOT NULL THEN s END) AS complicated
    WHERE opioid_with_cmr >= 10
    WITH comorbidity, opioid_with_cmr, complicated,
         round(complicated * 100.0 / opioid_with_cmr, 1) AS complication_pct
    // Get baseline opioid complication rate for comparison
    RETURN comorbidity, opioid_with_cmr, complicated, complication_pct
    ORDER BY complication_pct DESC LIMIT 25
    """
    with driver.session() as session:
        rows = [dict(r) for r in session.run(query)]

    # Get baseline opioid rate (no comorbidity filter)
    baseline_q = """
    MATCH (s:Surgery)-[:HAD_PREOP_MED]->(m:MedicationClass {name: 'Opioids'})
    OPTIONAL MATCH (s)-[:RESULTED_IN]->(c:Complication)
    RETURN count(DISTINCT s) AS total,
           count(DISTINCT CASE WHEN c IS NOT NULL THEN s END) AS complicated
    """
    with driver.session() as session:
        b = session.run(baseline_q).single()
        baseline_pct = round(b["complicated"] * 100.0 / b["total"], 1) if b["total"] > 0 else 0

    for r in rows:
        r["baseline_opioid_pct"] = baseline_pct
        r["excess_risk"] = round(r["complication_pct"] - baseline_pct, 1)

    return rows


def q4_revision_timing(driver):
    """Early vs late revision patterns by approach and comorbidity burden."""
    query = """
    MATCH (s:Surgery)-[rev:FOLLOWED_BY_REVISION]->(s2:Surgery),
          (s)-[:VIA_APPROACH]->(a:SurgicalApproach)
    OPTIONAL MATCH (s)-[:HAS_COMORBIDITY]->(cmr:Comorbidity)
    WITH s, a.name AS approach, rev.days_after AS days_to_revision,
         CASE
             WHEN rev.days_after <= 90 THEN 'Early (<=90d)'
             WHEN rev.days_after <= 365 THEN 'Medium (91-365d)'
             ELSE 'Late (>1yr)'
         END AS timing_group,
         count(DISTINCT cmr) AS comorbidity_count
    WITH timing_group, approach,
         count(s) AS revisions,
         round(avg(days_to_revision), 0) AS avg_days,
         round(avg(comorbidity_count), 1) AS avg_comorbidities
    WHERE revisions >= 3
    RETURN timing_group, approach, revisions, avg_days, avg_comorbidities
    ORDER BY timing_group, revisions DESC
    """
    with driver.session() as session:
        return [dict(r) for r in session.run(query)]


def q5_lab_complication_pathways(driver):
    """Abnormal preop lab values and their associated complications."""
    query = """
    MATCH (s:Surgery)-[lab:HAD_PREOP_LAB]->(lt:LabTest),
          (s)-[:RESULTED_IN]->(c:Complication)
    WHERE lab.value IS NOT NULL
      AND NOT (lt.name = 'Potassium' AND lab.value > 9999)
    WITH lt.name AS lab_name,
         CASE
             WHEN lt.name = 'Albumin' AND lab.value < 3.5 THEN 'Low'
             WHEN lt.name = 'Albumin' AND lab.value >= 3.5 THEN 'Normal'
             WHEN lt.name = 'Creatinine' AND lab.value > 1.2 THEN 'High'
             WHEN lt.name = 'Creatinine' AND lab.value <= 1.2 THEN 'Normal'
             WHEN lt.name = 'Hemoglobin' AND lab.value < 12 THEN 'Low'
             WHEN lt.name = 'Hemoglobin' AND lab.value >= 12 THEN 'Normal'
             WHEN lt.name = 'Platelet' AND lab.value < 150 THEN 'Low'
             WHEN lt.name = 'Platelet' AND lab.value >= 150 THEN 'Normal'
             WHEN lt.name = 'WBC' AND lab.value > 11 THEN 'High'
             WHEN lt.name = 'WBC' AND lab.value <= 11 THEN 'Normal'
             WHEN lt.name = 'Sodium' AND lab.value < 135 THEN 'Low'
             WHEN lt.name = 'Sodium' AND lab.value >= 135 THEN 'Normal'
             WHEN lt.name = 'Potassium' AND lab.value > 5.0 THEN 'High'
             WHEN lt.name = 'Potassium' AND lab.value <= 5.0 THEN 'Normal'
             WHEN lt.name = 'INR' AND lab.value > 1.1 THEN 'High'
             WHEN lt.name = 'INR' AND lab.value <= 1.1 THEN 'Normal'
             WHEN lt.name = 'Glucose' AND lab.value > 126 THEN 'High'
             WHEN lt.name = 'Glucose' AND lab.value <= 126 THEN 'Normal'
             ELSE NULL
         END AS lab_status,
         c.subcategory AS complication,
         count(DISTINCT s) AS surgeries
    WHERE lab_status IS NOT NULL
    WITH lab_name, lab_status, complication, surgeries
    ORDER BY lab_name, lab_status, surgeries DESC
    WITH lab_name, lab_status,
         collect(complication)[0..3] AS top_complications,
         sum(surgeries) AS total_complicated
    RETURN lab_name, lab_status, total_complicated,
           top_complications
    ORDER BY lab_name, lab_status DESC
    """
    with driver.session() as session:
        rows = [dict(r) for r in session.run(query)]
    for r in rows:
        r["top_complications"] = ", ".join(r["top_complications"])
    return rows


def q6_surgical_complexity(driver):
    """Surgical complexity (CPT count, osteotomy) vs outcomes."""
    query = """
    MATCH (s:Surgery)
    OPTIONAL MATCH (s)-[:RESULTED_IN]->(c:Complication)
    OPTIONAL MATCH (s)-[:FOLLOWED_BY_REVISION]->(rev)
    WITH CASE
             WHEN s.n_cpt_codes <= 2 THEN '1-2 CPTs'
             WHEN s.n_cpt_codes <= 4 THEN '3-4 CPTs'
             WHEN s.n_cpt_codes <= 6 THEN '5-6 CPTs'
             ELSE '7+ CPTs'
         END AS complexity,
         s.has_osteotomy AS has_osteotomy,
         count(DISTINCT s) AS total,
         count(DISTINCT CASE WHEN c IS NOT NULL THEN s END) AS complicated,
         count(DISTINCT CASE WHEN rev IS NOT NULL THEN s END) AS revised,
         avg(s.los_days) AS avg_los
    RETURN complexity, has_osteotomy, total, complicated,
           round(complicated * 100.0 / total, 1) AS complication_pct,
           revised,
           round(revised * 100.0 / total, 1) AS revision_pct,
           round(avg_los, 1) AS avg_los_days
    ORDER BY complexity, has_osteotomy
    """
    with driver.session() as session:
        return [dict(r) for r in session.run(query)]


def q7_repeat_surgery_outcomes(driver):
    """Outcomes for 1st vs 2nd vs 3rd+ lumbar fusion surgeries."""
    query = """
    MATCH (p:Patient)-[:HAD_SURGERY]->(s:Surgery)
    OPTIONAL MATCH (s)-[:RESULTED_IN]->(c:Complication)
    OPTIONAL MATCH (s)-[:FOLLOWED_BY_REVISION]->(rev)
    WITH CASE
             WHEN s.fusion_surgery_number = 1 THEN '1st fusion'
             WHEN s.fusion_surgery_number = 2 THEN '2nd fusion'
             ELSE '3rd+ fusion'
         END AS surgery_order,
         count(DISTINCT s) AS total,
         count(DISTINCT CASE WHEN c IS NOT NULL THEN s END) AS complicated,
         count(DISTINCT CASE WHEN rev IS NOT NULL THEN s END) AS revised,
         avg(s.los_days) AS avg_los,
         collect(DISTINCT c.subcategory) AS complication_types
    RETURN surgery_order, total, complicated,
           round(complicated * 100.0 / total, 1) AS complication_pct,
           revised,
           round(revised * 100.0 / total, 1) AS revision_pct,
           round(avg_los, 1) AS avg_los_days,
           complication_types[0..5] AS top_complications
    ORDER BY surgery_order
    """
    with driver.session() as session:
        rows = [dict(r) for r in session.run(query)]
    for r in rows:
        r["top_complications"] = ", ".join(r.get("top_complications") or [])
    return rows


def q8_approach_complication_signatures(driver):
    """Each surgical approach's unique complication profile (normalized rates)."""
    query = """
    MATCH (s:Surgery)-[:VIA_APPROACH]->(a:SurgicalApproach)
    WITH a.name AS approach, count(DISTINCT s) AS total_for_approach
    WHERE total_for_approach >= 10
    WITH approach, total_for_approach
    MATCH (s2:Surgery)-[:VIA_APPROACH]->(a2:SurgicalApproach {name: approach}),
          (s2)-[:RESULTED_IN]->(c:Complication)
    WITH approach, total_for_approach,
         c.subcategory AS complication,
         count(DISTINCT s2) AS n_with_comp
    WHERE n_with_comp >= 3
    RETURN approach, total_for_approach, complication, n_with_comp,
           round(n_with_comp * 100.0 / total_for_approach, 1) AS rate_pct
    ORDER BY approach, rate_pct DESC
    """
    with driver.session() as session:
        return [dict(r) for r in session.run(query)]


def q9_medication_protection(driver):
    """Complication rates by preop medication class vs no-medication baseline."""
    # Per-medication-class rates (readmission = IMP or EMER encounters only)
    med_query = """
    MATCH (s:Surgery)-[:HAD_PREOP_MED]->(m:MedicationClass)
    OPTIONAL MATCH (s)-[:RESULTED_IN]->(c:Complication)
    OPTIONAL MATCH (s)-[readm:READMITTED_VIA]->(e:Encounter)
        WHERE readm.days_after <= 90 AND e.type IN ['IMP', 'EMER']
    WITH m.name AS medication,
         count(DISTINCT s) AS total,
         count(DISTINCT CASE WHEN c IS NOT NULL THEN s END) AS complicated,
         count(DISTINCT CASE WHEN e IS NOT NULL THEN s END) AS readmitted_90d,
         avg(s.los_days) AS avg_los
    RETURN medication, total, complicated,
           round(complicated * 100.0 / total, 1) AS complication_pct,
           readmitted_90d,
           round(readmitted_90d * 100.0 / total, 1) AS readmission_90d_pct,
           round(avg_los, 1) AS avg_los_days
    ORDER BY complication_pct DESC
    """
    # No-medication baseline
    baseline_query = """
    MATCH (s:Surgery)
    WHERE NOT EXISTS { (s)-[:HAD_PREOP_MED]->() }
    OPTIONAL MATCH (s)-[:RESULTED_IN]->(c:Complication)
    OPTIONAL MATCH (s)-[readm:READMITTED_VIA]->(e:Encounter)
        WHERE readm.days_after <= 90 AND e.type IN ['IMP', 'EMER']
    WITH count(DISTINCT s) AS total,
         count(DISTINCT CASE WHEN c IS NOT NULL THEN s END) AS complicated,
         count(DISTINCT CASE WHEN e IS NOT NULL THEN s END) AS readmitted_90d,
         avg(s.los_days) AS avg_los
    RETURN 'No medications' AS medication, total, complicated,
           round(complicated * 100.0 / total, 1) AS complication_pct,
           readmitted_90d,
           round(readmitted_90d * 100.0 / total, 1) AS readmission_90d_pct,
           round(avg_los, 1) AS avg_los_days
    """
    with driver.session() as session:
        rows = [dict(r) for r in session.run(med_query)]
        baseline = [dict(r) for r in session.run(baseline_query)]
    return baseline + rows


def q10_demographic_disparity(driver):
    """Complication and revision rates by sex and race, controlling for comorbidity burden."""
    query = """
    MATCH (p:Patient)-[:HAD_SURGERY]->(s:Surgery)
    OPTIONAL MATCH (s)-[:HAS_COMORBIDITY]->(cmr:Comorbidity)
    OPTIONAL MATCH (s)-[:RESULTED_IN]->(c:Complication)
    OPTIONAL MATCH (s)-[:FOLLOWED_BY_REVISION]->(rev)
    WITH p.sex AS sex, p.race AS race, s,
         count(DISTINCT cmr) AS n_comorbidities,
         count(DISTINCT c) > 0 AS had_complication,
         count(DISTINCT rev) > 0 AS had_revision
    WITH sex, race,
         CASE
             WHEN n_comorbidities = 0 THEN '0'
             WHEN n_comorbidities <= 2 THEN '1-2'
             WHEN n_comorbidities <= 4 THEN '3-4'
             ELSE '5+'
         END AS cmr_burden,
         count(*) AS total,
         sum(CASE WHEN had_complication THEN 1 ELSE 0 END) AS complicated,
         sum(CASE WHEN had_revision THEN 1 ELSE 0 END) AS revised,
         avg(s.los_days) AS avg_los
    WHERE total >= 10
    RETURN sex, race, cmr_burden, total, complicated,
           round(complicated * 100.0 / total, 1) AS complication_pct,
           revised,
           round(revised * 100.0 / total, 1) AS revision_pct,
           round(avg_los, 1) AS avg_los_days
    ORDER BY sex, race, cmr_burden
    """
    with driver.session() as session:
        return [dict(r) for r in session.run(query)]


def q11_complication_cascades(driver):
    """Complication temporal cascades — 'gateway' complications."""
    cascade_query = """
    MATCH (s:Surgery)-[r1:RESULTED_IN]->(c1:Complication),
          (s)-[r2:RESULTED_IN]->(c2:Complication)
    WHERE c1.subcategory <> c2.subcategory
    WITH s, c1.subcategory AS gateway, c2.subcategory AS secondary,
         min(r1.days_after) AS gateway_day, min(r2.days_after) AS secondary_day
    WHERE gateway_day < secondary_day
    WITH gateway, secondary,
         count(DISTINCT s) AS cascade_count,
         round(avg(secondary_day - gateway_day), 1) AS avg_gap_days,
         round(avg(gateway_day), 1) AS avg_gateway_day,
         round(avg(secondary_day), 1) AS avg_secondary_day
    WHERE cascade_count >= 5
    RETURN gateway, secondary, cascade_count, avg_gap_days,
           avg_gateway_day, avg_secondary_day
    ORDER BY cascade_count DESC
    LIMIT 30
    """
    with driver.session() as session:
        cascades = [dict(r) for r in session.run(cascade_query)]

    # Baseline complication rates + gateway surgery counts for risk ratios
    baseline_query = """
    MATCH (s:Surgery)
    WITH count(s) AS total
    MATCH (s2:Surgery)-[:RESULTED_IN]->(c:Complication)
    WITH total, c.subcategory AS complication,
         count(DISTINCT s2) AS n_with_comp
    RETURN total, complication,
           round(n_with_comp * 100.0 / total, 1) AS baseline_pct,
           n_with_comp
    """
    gateway_count_query = """
    MATCH (s:Surgery)-[:RESULTED_IN]->(c:Complication)
    RETURN c.subcategory AS complication, count(DISTINCT s) AS n_surgeries
    """
    with driver.session() as session:
        bl_rows = [dict(r) for r in session.run(baseline_query)]
        baselines = {r["complication"]: r["baseline_pct"] for r in bl_rows}
        total_surgeries = bl_rows[0]["total"] if bl_rows else 1
        gateway_counts = {
            r["complication"]: r["n_surgeries"]
            for r in session.run(gateway_count_query)
        }

    for row in cascades:
        gateway_n = gateway_counts.get(row["gateway"], 0)
        baseline_rate = baselines.get(row["secondary"], 0) / 100.0
        if gateway_n > 0:
            cascade_rate = row["cascade_count"] / gateway_n
            row["cascade_rate_pct"] = round(cascade_rate * 100, 1)
            row["baseline_rate_pct"] = round(baseline_rate * 100, 1)
            row["risk_ratio"] = (
                round(cascade_rate / baseline_rate, 2) if baseline_rate > 0 else None
            )
        else:
            row["cascade_rate_pct"] = 0
            row["baseline_rate_pct"] = round(baseline_rate * 100, 1)
            row["risk_ratio"] = None

    return cascades


def q12_hidden_risk_factors(driver):
    """Non-Elixhauser ICD-10 codes as hidden risk factors."""
    orphan_query = """
    MATCH (p:Patient)-[dw:DIAGNOSED_WITH]->(dx:DiagnosisCode)
    WHERE NOT EXISTS { (dx)-[:MAPS_TO_COMORBIDITY]->() }
      AND NOT EXISTS { (dx)-[:MAPS_TO_COMPLICATION]->() }
    WITH dx.code AS icd10_code, collect(DISTINCT dw.surgery_id) AS exposed_ids
    WHERE size(exposed_ids) >= 20
    WITH icd10_code, exposed_ids, size(exposed_ids) AS n_exposed
    UNWIND exposed_ids AS sid
    OPTIONAL MATCH (s:Surgery {id: sid})-[:RESULTED_IN]->(c:Complication)
    WITH icd10_code, n_exposed,
         count(DISTINCT CASE WHEN c IS NOT NULL THEN sid END) AS exposed_complicated
    RETURN icd10_code, n_exposed, exposed_complicated,
           n_exposed - exposed_complicated AS exposed_no_complication,
           round(exposed_complicated * 100.0 / n_exposed, 1) AS exposed_complication_pct
    ORDER BY exposed_complication_pct DESC
    LIMIT 50
    """
    with driver.session() as session:
        rows = [dict(r) for r in session.run(orphan_query)]

    # Overall baseline complication rate
    baseline_q = """
    MATCH (s:Surgery)
    WITH count(s) AS total
    OPTIONAL MATCH (s2:Surgery)-[:RESULTED_IN]->(c:Complication)
    WITH total, count(DISTINCT s2) AS complicated
    RETURN total, complicated,
           round(complicated * 100.0 / total, 1) AS baseline_pct
    """
    with driver.session() as session:
        bl = session.run(baseline_q).single()
        total = bl["total"]
        total_complicated = bl["complicated"]
        baseline_pct = bl["baseline_pct"]

    for r in rows:
        n_exp = r["n_exposed"]
        a = r["exposed_complicated"]
        n_unexp = total - n_exp
        c_unexp = total_complicated - a
        r["unexposed_complicated"] = c_unexp
        r["unexposed_total"] = n_unexp
        unexp_pct = round(c_unexp * 100.0 / n_unexp, 1) if n_unexp > 0 else 0
        r["unexposed_complication_pct"] = unexp_pct
        r["risk_difference_pp"] = round(r["exposed_complication_pct"] - unexp_pct, 1)
        r["baseline_pct"] = baseline_pct

    return rows


def q13_vital_destabilization(driver):
    """Preop-to-postop vital sign destabilization × any complication."""
    query = """
    MATCH (s:Surgery)-[pre:HAD_PREOP_VITAL]->(vt:VitalType),
          (s)-[post:HAD_POSTOP_VITAL]->(vt)
    WHERE vt.name IN ['SBP', 'DBP']
      AND pre.value IS NOT NULL AND post.value IS NOT NULL
    WITH s, vt.name AS vital, post.value - pre.value AS delta,
         CASE vt.name
             WHEN 'SBP' THEN
                 CASE
                     WHEN post.value - pre.value < -30 THEN 'Large drop (>30)'
                     WHEN post.value - pre.value < -15 THEN 'Moderate drop (15-30)'
                     WHEN post.value - pre.value > 30 THEN 'Large rise (>30)'
                     WHEN post.value - pre.value > 15 THEN 'Moderate rise (15-30)'
                     ELSE 'Stable (±15)'
                 END
             WHEN 'DBP' THEN
                 CASE
                     WHEN post.value - pre.value < -20 THEN 'Large drop (>20)'
                     WHEN post.value - pre.value < -10 THEN 'Moderate drop (10-20)'
                     WHEN post.value - pre.value > 20 THEN 'Large rise (>20)'
                     WHEN post.value - pre.value > 10 THEN 'Moderate rise (10-20)'
                     ELSE 'Stable (±10)'
                 END
         END AS change_category
    OPTIONAL MATCH (s)-[:RESULTED_IN]->(c:Complication)
    WITH vital, change_category,
         count(DISTINCT s) AS total,
         count(DISTINCT CASE WHEN c IS NOT NULL THEN s END) AS complicated,
         round(avg(delta), 1) AS avg_delta
    RETURN vital, change_category, total, complicated,
           round(complicated * 100.0 / total, 1) AS complication_pct,
           avg_delta
    ORDER BY vital, complication_pct DESC
    """
    with driver.session() as session:
        return [dict(r) for r in session.run(query)]


def q13b_vital_destabilization_specific(driver):
    """Vital sign destabilization × specific complication types."""
    # Get complication rates per type for destabilized vs stable patients
    query = """
    MATCH (s:Surgery)-[pre:HAD_PREOP_VITAL]->(vt:VitalType),
          (s)-[post:HAD_POSTOP_VITAL]->(vt)
    WHERE vt.name IN ['SBP', 'DBP']
      AND pre.value IS NOT NULL AND post.value IS NOT NULL
    WITH s, vt.name AS vital,
         CASE
             WHEN vt.name = 'SBP' AND abs(post.value - pre.value) > 30 THEN 'Destabilized'
             WHEN vt.name = 'DBP' AND abs(post.value - pre.value) > 20 THEN 'Destabilized'
             ELSE 'Stable'
         END AS stability
    WITH vital, stability, s
    OPTIONAL MATCH (s)-[:RESULTED_IN]->(c:Complication)
    WITH vital, stability,
         count(DISTINCT s) AS group_total,
         count(DISTINCT CASE WHEN c IS NOT NULL THEN s END) AS any_complicated,
         c.subcategory AS complication,
         count(DISTINCT s) AS n_with_comp
    RETURN vital, stability, group_total, complication, n_with_comp,
           round(n_with_comp * 100.0 / group_total, 1) AS rate_pct
    ORDER BY vital, complication, stability
    """
    # Simpler approach: two separate queries — totals per group, then complication counts
    totals_query = """
    MATCH (s:Surgery)-[pre:HAD_PREOP_VITAL]->(vt:VitalType),
          (s)-[post:HAD_POSTOP_VITAL]->(vt)
    WHERE vt.name IN ['SBP', 'DBP']
      AND pre.value IS NOT NULL AND post.value IS NOT NULL
    WITH s, vt.name AS vital,
         CASE
             WHEN vt.name = 'SBP' AND abs(post.value - pre.value) > 30 THEN 'Destabilized'
             WHEN vt.name = 'DBP' AND abs(post.value - pre.value) > 20 THEN 'Destabilized'
             ELSE 'Stable'
         END AS stability
    RETURN vital, stability, count(DISTINCT s) AS group_total
    ORDER BY vital, stability
    """
    comp_query = """
    MATCH (s:Surgery)-[pre:HAD_PREOP_VITAL]->(vt:VitalType),
          (s)-[post:HAD_POSTOP_VITAL]->(vt),
          (s)-[:RESULTED_IN]->(c:Complication)
    WHERE vt.name IN ['SBP', 'DBP']
      AND pre.value IS NOT NULL AND post.value IS NOT NULL
    WITH s, vt.name AS vital,
         CASE
             WHEN vt.name = 'SBP' AND abs(post.value - pre.value) > 30 THEN 'Destabilized'
             WHEN vt.name = 'DBP' AND abs(post.value - pre.value) > 20 THEN 'Destabilized'
             ELSE 'Stable'
         END AS stability,
         c.subcategory AS complication
    RETURN vital, stability, complication, count(DISTINCT s) AS n_with_comp
    ORDER BY vital, complication, stability
    """
    with driver.session() as session:
        totals = {
            (r["vital"], r["stability"]): r["group_total"]
            for r in session.run(totals_query)
        }
        comp_rows = [dict(r) for r in session.run(comp_query)]

    # Build output with risk ratios per complication type
    results = []
    comp_data = {}
    for r in comp_rows:
        key = (r["vital"], r["complication"])
        if key not in comp_data:
            comp_data[key] = {}
        group_total = totals.get((r["vital"], r["stability"]), 1)
        comp_data[key][r["stability"]] = {
            "n_with_comp": r["n_with_comp"],
            "group_total": group_total,
            "rate_pct": round(r["n_with_comp"] * 100.0 / group_total, 1),
        }

    for (vital, complication), stab_dict in sorted(comp_data.items()):
        destab = stab_dict.get("Destabilized", {})
        stable = stab_dict.get("Stable", {})
        if not destab or not stable:
            continue
        d_rate = destab["rate_pct"]
        s_rate = stable["rate_pct"]
        risk_ratio = round(d_rate / s_rate, 2) if s_rate > 0 else None
        results.append({
            "vital": vital,
            "complication": complication,
            "destab_total": destab["group_total"],
            "destab_n": destab["n_with_comp"],
            "destab_rate_pct": d_rate,
            "stable_total": stable["group_total"],
            "stable_n": stable["n_with_comp"],
            "stable_rate_pct": s_rate,
            "risk_ratio": risk_ratio,
            "rate_diff_pp": round(d_rate - s_rate, 1),
        })

    results.sort(key=lambda x: x.get("risk_ratio") or 0, reverse=True)
    return results


# ── Registry ────────────────────────────────────────────────────────────────

DISCOVERY_QUERIES = [
    (
        "1. LOS Drivers: Comorbidity Pairs Predicting Prolonged Stay",
        "Which comorbidity combinations predict length of stay > 5 days?",
        q1_los_drivers,
    ),
    (
        "2. Multi-Level vs Single-Level Outcomes by Approach",
        "Does surgical complexity (multi-level fusion) affect complication rates "
        "differently across surgical approaches?",
        q2_multilevel_vs_single,
    ),
    (
        "3. Opioid-Comorbidity Interaction Effects",
        "Among preop opioid users, which comorbidities amplify complication risk "
        "beyond the baseline opioid user rate?",
        q3_opioid_comorbidity_interaction,
    ),
    (
        "4. Revision Surgery Timing Patterns",
        "What approach and comorbidity patterns predict early (<90d) vs late (>1yr) "
        "revision surgery?",
        q4_revision_timing,
    ),
    (
        "5. Lab Abnormality -> Complication Pathways",
        "Which abnormal preop labs (low albumin, high creatinine, etc.) are "
        "associated with specific post-operative complications?",
        q5_lab_complication_pathways,
    ),
    (
        "6. Surgical Complexity Score vs Outcomes",
        "Does the number of CPT codes billed or presence of osteotomy correlate "
        "with complication rates, revision rates, and length of stay?",
        q6_surgical_complexity,
    ),
    (
        "7. Repeat Surgery Outcomes (1st vs 2nd vs 3rd+ Fusion)",
        "How do complication and revision rates change for patients undergoing "
        "repeat lumbar fusion surgery?",
        q7_repeat_surgery_outcomes,
    ),
    (
        "8. Approach-Specific Complication Signatures",
        "What is each surgical approach's unique complication profile? "
        "Which complications are disproportionately associated with each approach?",
        q8_approach_complication_signatures,
    ),
    (
        "9. Medication Protection/Risk Analysis",
        "Do preop medication classes (opioids, steroids, anticoagulants, GLP-1) "
        "increase or decrease complication and 90-day readmission rates vs baseline?",
        q9_medication_protection,
    ),
    (
        "10. Demographic Disparity in Outcomes",
        "Do complication and revision rates vary by sex and race when controlling "
        "for comorbidity burden?",
        q10_demographic_disparity,
    ),
    (
        "11. Complication Temporal Cascades — Gateway Complications",
        "When a patient develops multiple complications, does Complication A on day X "
        "systematically precede Complication B on day Y? Which complications act as "
        "'gateways' that dramatically increase the probability of secondary complications?",
        q11_complication_cascades,
    ),
    (
        "12. Non-Elixhauser ICD-10 Codes as Hidden Risk Factors",
        "Among the ~4,060 diagnosis codes that fall OUTSIDE the 38 Elixhauser comorbidity "
        "categories, which are independently associated with higher (or lower) complication rates?",
        q12_hidden_risk_factors,
    ),
    (
        "13. Preop-to-Postop Vital Sign Destabilization × Any Complication",
        "Does the magnitude of blood pressure change (preop → postop) predict "
        "complication occurrence? Which destabilization thresholds matter?",
        q13_vital_destabilization,
    ),
    (
        "13b. Vital Sign Destabilization × Specific Complication Types",
        "Among hemodynamically destabilized patients (SBP Δ>30 or DBP Δ>20), "
        "which specific complication types occur at elevated rates?",
        q13b_vital_destabilization_specific,
    ),
]


# ── DOCX generation ─────────────────────────────────────────────────────────


def _set_cell_shading(cell, hex_color):
    """Set background shading on a table cell."""
    from docx.oxml.ns import qn
    from lxml import etree

    shading = etree.SubElement(cell._tc.get_or_add_tcPr(), qn("w:shd"))
    shading.set(qn("w:fill"), hex_color)
    shading.set(qn("w:val"), "clear")


def _add_styled_table(doc, df, title):
    """Add a formatted table to the document from a DataFrame."""
    if df.empty:
        doc.add_paragraph("(no results)")
        return

    # Truncate wide tables
    if len(df) > 30:
        df = df.head(30)

    table = doc.add_table(rows=1, cols=len(df.columns))
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = True

    # Header row
    header_row = table.rows[0]
    for i, col in enumerate(df.columns):
        cell = header_row.cells[i]
        cell.text = str(col)
        for paragraph in cell.paragraphs:
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            for run in paragraph.runs:
                run.bold = True
                run.font.size = Pt(8)
                run.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
                run.font.name = "Calibri"
        _set_cell_shading(cell, "2E75B6")

    # Data rows
    for row_idx, (_, row) in enumerate(df.iterrows()):
        data_row = table.add_row()
        for col_idx, value in enumerate(row):
            cell = data_row.cells[col_idx]
            cell.text = str(value) if value is not None else ""
            for paragraph in cell.paragraphs:
                for run in paragraph.runs:
                    run.font.size = Pt(8)
                    run.font.name = "Calibri"
        if row_idx % 2 == 1:
            for cell in data_row.cells:
                _set_cell_shading(cell, "D9E2F3")


def generate_docx(results, output_path):
    """Generate a .docx report from query results."""
    doc = Document()

    # Set default font
    style = doc.styles["Normal"]
    font = style.font
    font.name = "Calibri"
    font.size = Pt(10)

    # Title
    title = doc.add_heading("Knowledge Graph Discovery Findings", level=0)
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER

    # Subtitle
    subtitle = doc.add_paragraph()
    subtitle.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = subtitle.add_run(
        f"Lumbar Fusion Neo4j Knowledge Graph\n"
        f"Generated: {datetime.now().strftime('%B %d, %Y at %H:%M')}\n"
        f"Dataset: 5% sample (4,560 patients, 3,971 surgeries)"
    )
    run.font.size = Pt(10)
    run.font.color.rgb = RGBColor(0x66, 0x66, 0x66)

    doc.add_paragraph()

    # Summary box
    summary = doc.add_paragraph()
    run = summary.add_run("Summary: ")
    run.bold = True
    summary.add_run(
        f"{len(results)} discovery queries were run against the Neo4j knowledge graph "
        "to identify novel patterns in surgical outcomes, comorbidity interactions, "
        "complication cascades, hidden risk factors, hemodynamic destabilization, and "
        "demographic disparities. Each query leverages multi-hop graph traversals that "
        "are difficult to express in flat SQL."
    )

    doc.add_page_break()

    # Each query section
    for title_text, question, df, rows in results:
        doc.add_heading(title_text, level=1)

        q_para = doc.add_paragraph()
        run = q_para.add_run("Clinical Question: ")
        run.bold = True
        run.font.size = Pt(10)
        q_para.add_run(question).font.size = Pt(10)

        doc.add_paragraph()

        n_para = doc.add_paragraph()
        run = n_para.add_run(f"Results: {len(df)} rows returned")
        run.font.size = Pt(9)
        run.font.color.rgb = RGBColor(0x66, 0x66, 0x66)

        _add_styled_table(doc, df, title_text)

        doc.add_paragraph()
        doc.add_page_break()

    doc.save(str(output_path))
    return output_path


# ── CLI ─────────────────────────────────────────────────────────────────────


def _print_results(title, question, rows):
    """Print query results to console."""
    print(f"\n{'=' * 70}")
    print(f"  {title}")
    print(f"  Q: {question}")
    print(f"{'=' * 70}")
    if rows:
        df = pd.DataFrame(rows)
        print(df.to_string(index=False))
    else:
        print("  (no results)")
    print()


def main():
    parser = add_target_arg()
    parser.description = (
        "Run 13 discovery queries (+ 13b) against the lumbar fusion "
        "knowledge graph and generate a .docx summary."
    )
    parser.add_argument(
        "--query",
        type=int,
        default=None,
        help=f"Run a single query by number (1-{len(DISCOVERY_QUERIES)}).",
    )
    parser.add_argument(
        "--no-docx",
        action="store_true",
        help="Print results to console only; skip .docx generation.",
    )
    parser.add_argument(
        "--output",
        type=str,
        default=None,
        help="Custom output path for the .docx file.",
    )
    args = parser.parse_args()

    cfg = get_neo4j_config(args.target)
    driver = GraphDatabase.driver(cfg["uri"], auth=(cfg["user"], cfg["password"]))

    try:
        driver.verify_connectivity()
        print(f"Connected to Neo4j ({args.target}).\n")

        if args.query is not None:
            if args.query < 1 or args.query > len(DISCOVERY_QUERIES):
                print(f"Invalid query number. Choose 1-{len(DISCOVERY_QUERIES)}.")
                return
            title, question, func = DISCOVERY_QUERIES[args.query - 1]
            rows = func(driver)
            _print_results(title, question, rows)
            return

        # Run all queries
        all_results = []
        for title, question, func in DISCOVERY_QUERIES:
            print(f"Running: {title} ...", end=" ", flush=True)
            rows = func(driver)
            df = pd.DataFrame(rows) if rows else pd.DataFrame()
            print(f"{len(rows)} rows")
            _print_results(title, question, rows)
            all_results.append((title, question, df, rows))

        # Generate DOCX
        if not args.no_docx:
            OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
            if args.output:
                out_path = Path(args.output)
            else:
                out_path = OUTPUT_DIR / f"discovery_findings_{date.today().isoformat()}.docx"
            generate_docx(all_results, out_path)
            print(f"\nDOCX report saved to: {out_path}")

    finally:
        driver.close()


if __name__ == "__main__":
    main()
