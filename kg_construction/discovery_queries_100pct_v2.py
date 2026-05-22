"""Before running, copy `config.example.py` to `config.py` and fill in credentials (or set the matching environment variables).

discovery_queries_100pct_v2.py -- Expanded discovery-query suite for the 100%
full-cohort Neo4j knowledge graph (bolt://localhost:7688).

Forks the 5% sample's `discovery_queries_v2.py` and adds ~12 NEW research
queries that can ONLY be answered on the 100% graph because they depend on
V3/V4 Surgery-node properties and expanded MedicationClass nodes (Phase 11
of the 100% loader).

All 5%-era queries (Q1-Q13b) are re-included verbatim so the DOCX report has
the same section order as the 5% version (for direct head-to-head comparison).
The new 100%-only queries are numbered Q14-Q25.

Usage:
    python discovery_queries_100pct_v2.py                         # all queries, DOCX
    python discovery_queries_100pct_v2.py --query 14              # single query
    python discovery_queries_100pct_v2.py --no-docx               # console only
    python discovery_queries_100pct_v2.py --target desktop_100pct # explicit target
"""

import argparse
from datetime import date, datetime
from pathlib import Path

import pandas as pd
from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt, RGBColor
from neo4j import GraphDatabase

from config import get_neo4j_config

# Re-use the 5% query functions verbatim so the DOCX sections match 1:1.
from discovery_queries_v2 import (
    q1_los_drivers,
    q2_multilevel_vs_single,
    q3_opioid_comorbidity_interaction,
    q4_revision_timing,
    q5_lab_complication_pathways,
    q6_surgical_complexity,
    q7_repeat_surgery_outcomes,
    q8_approach_complication_signatures,
    q9_medication_protection,
    q10_demographic_disparity,
    q11_complication_cascades,
    q12_hidden_risk_factors,
    q13_vital_destabilization,
    q13b_vital_destabilization_specific,
)

OUTPUT_DIR = Path(__file__).parent / "output"


# ── Utility ─────────────────────────────────────────────────────────────────


def _rel_risk(exposed_n, exposed_events, unexposed_n, unexposed_events):
    """Simple relative-risk calculator with None-safety."""
    if exposed_n == 0 or unexposed_n == 0:
        return None
    er = exposed_events / exposed_n
    ur = unexposed_events / unexposed_n
    if ur == 0:
        return None
    return round(er / ur, 2)


# ── NEW 100%-only queries (Q14-Q25) ─────────────────────────────────────────


def q14_glp1_revision_windows(driver):
    """
    GLP-1 preop exposure × revision windows.

    Prevalence of revision_any_within_90d / 90d_to_2y / 2y_to_10y among
    Surgeries whose Patient had HAD_PREOP_MED to MedicationClass 'GLP1'
    within 180d preop.

    Clinical rationale: GLP-1 receptor agonists are increasingly used for
    weight loss and diabetes; their impact on instrumented-fusion durability
    and revision risk is unknown.
    """
    query = """
    MATCH (s:Surgery)
    OPTIONAL MATCH (s)-[m:HAD_PREOP_MED]->(mc:MedicationClass {name: 'GLP1'})
    WITH s, CASE
             WHEN m IS NOT NULL AND (
                 '180d' IN coalesce(m.windows, [])
                 OR coalesce(m.preop_180d, false) = true
             ) THEN 'GLP1_exposed'
             ELSE 'Unexposed'
         END AS exposure
    WITH exposure,
         count(s) AS total,
         sum(CASE WHEN s.revision_any_within_90d = true THEN 1 ELSE 0 END) AS rev_90d,
         sum(CASE WHEN s.revision_any_90d_to_2y = true THEN 1 ELSE 0 END) AS rev_90d_2y,
         sum(CASE WHEN s.revision_any_2y_to_10y = true THEN 1 ELSE 0 END) AS rev_2y_10y,
         sum(CASE WHEN s.revision_fusion_within_90d = true THEN 1 ELSE 0 END) AS fus_rev_90d
    RETURN exposure, total, rev_90d, rev_90d_2y, rev_2y_10y, fus_rev_90d,
           round(rev_90d * 100.0 / total, 2)     AS rev_90d_pct,
           round(rev_90d_2y * 100.0 / total, 2)  AS rev_90d_2y_pct,
           round(rev_2y_10y * 100.0 / total, 2)  AS rev_2y_10y_pct,
           round(fus_rev_90d * 100.0 / total, 2) AS fusion_rev_90d_pct
    ORDER BY exposure DESC
    """
    with driver.session() as session:
        rows = [dict(r) for r in session.run(query)]

    if len(rows) == 2:
        exp = next(r for r in rows if r["exposure"] == "GLP1_exposed")
        unexp = next(r for r in rows if r["exposure"] == "Unexposed")
        for r in rows:
            r["rr_rev_any_90d"] = _rel_risk(
                exp["total"], exp["rev_90d"],
                unexp["total"], unexp["rev_90d"],
            )
            r["rr_rev_any_2y_10y"] = _rel_risk(
                exp["total"], exp["rev_2y_10y"],
                unexp["total"], unexp["rev_2y_10y"],
            )
    return rows


def q15_opioid_escalation_readmission(driver):
    """
    Opioid escalation → 30-90d readmission.

    Clinical rationale: V4-defined opioid-escalation (increase in Rx strength
    or count across preop window) is a hypothesized marker of destabilized
    chronic pain patients who may re-present after discharge.
    """
    query = """
    MATCH (s:Surgery)
    WHERE s.opioid_escalation IS NOT NULL
    WITH CASE WHEN s.opioid_escalation = true THEN 'Escalated' ELSE 'Stable' END AS group_,
         count(s) AS total,
         sum(CASE WHEN s.readmission_30d = true THEN 1 ELSE 0 END) AS readm_30d,
         sum(CASE WHEN s.readmission_30d_to_90d = true THEN 1 ELSE 0 END) AS readm_30_90d,
         sum(CASE WHEN s.any_complication_30d_mapped = true THEN 1 ELSE 0 END) AS any_comp
    RETURN group_, total, readm_30d, readm_30_90d, any_comp,
           round(readm_30d    * 100.0 / total, 2) AS readm_30d_pct,
           round(readm_30_90d * 100.0 / total, 2) AS readm_30_90d_pct,
           round(any_comp     * 100.0 / total, 2) AS any_comp_30d_pct
    ORDER BY group_
    """
    with driver.session() as session:
        rows = [dict(r) for r in session.run(query)]
    if len(rows) == 2:
        esc = next(r for r in rows if r["group_"] == "Escalated")
        stb = next(r for r in rows if r["group_"] == "Stable")
        for r in rows:
            r["rr_readm_30_90d"] = _rel_risk(
                esc["total"], esc["readm_30_90d"],
                stb["total"], stb["readm_30_90d"],
            )
    return rows


def q16_encounter_burst_complication(driver):
    """
    Encounter burst (30d preop) → 30-day complication.

    Clinical rationale: an unusual spike in pre-operative encounters may
    reflect acute decompensation that elevates peri-operative risk.
    """
    query = """
    MATCH (s:Surgery)
    WHERE s.encounter_burst_30d IS NOT NULL
    WITH CASE WHEN s.encounter_burst_30d = true THEN 'Burst' ELSE 'No burst' END AS group_,
         count(s) AS total,
         sum(CASE WHEN s.any_complication_30d_mapped = true THEN 1 ELSE 0 END) AS comp,
         avg(s.length_of_stay_days) AS avg_los
    RETURN group_, total, comp,
           round(comp * 100.0 / total, 2) AS complication_30d_pct,
           round(avg_los, 2) AS avg_los_days
    ORDER BY group_
    """
    with driver.session() as session:
        rows = [dict(r) for r in session.run(query)]
    if len(rows) == 2:
        b = next(r for r in rows if r["group_"] == "Burst")
        nb = next(r for r in rows if r["group_"] == "No burst")
        for r in rows:
            r["rr_complication"] = _rel_risk(
                b["total"], b["comp"], nb["total"], nb["comp"],
            )
    return rows


def q17_days_since_back_pain_quartile(driver):
    """
    Quartile of days_since_first_back_pain → complication & long-term revision.

    Clinical rationale: chronicity of the underlying pain syndrome may
    modify both peri-operative complication risk and long-term revision.
    """
    query = """
    MATCH (s:Surgery)
    WHERE s.days_since_first_back_pain IS NOT NULL
    WITH percentileCont(s.days_since_first_back_pain, 0.25) AS q1,
         percentileCont(s.days_since_first_back_pain, 0.50) AS q2,
         percentileCont(s.days_since_first_back_pain, 0.75) AS q3
    MATCH (s:Surgery)
    WHERE s.days_since_first_back_pain IS NOT NULL
    WITH s, q1, q2, q3,
         CASE
             WHEN s.days_since_first_back_pain <= q1 THEN '1. Q1 (shortest)'
             WHEN s.days_since_first_back_pain <= q2 THEN '2. Q2'
             WHEN s.days_since_first_back_pain <= q3 THEN '3. Q3'
             ELSE '4. Q4 (longest)'
         END AS quartile
    WITH quartile,
         count(s) AS total,
         round(avg(s.days_since_first_back_pain), 0) AS avg_days,
         sum(CASE WHEN s.any_complication_30d_mapped = true THEN 1 ELSE 0 END) AS comp_30d,
         sum(CASE WHEN s.revision_any_2y_to_10y = true THEN 1 ELSE 0 END) AS rev_2y_10y,
         sum(CASE WHEN s.revision_any_within_90d = true THEN 1 ELSE 0 END) AS rev_90d
    RETURN quartile, total, avg_days, comp_30d, rev_90d, rev_2y_10y,
           round(comp_30d    * 100.0 / total, 2) AS comp_30d_pct,
           round(rev_90d     * 100.0 / total, 2) AS rev_any_90d_pct,
           round(rev_2y_10y  * 100.0 / total, 2) AS rev_any_2y_10y_pct
    ORDER BY quartile
    """
    with driver.session() as session:
        return [dict(r) for r in session.run(query)]


def q18_psi_approach_interaction(driver):
    """
    PSI_any_preop × approach flag → any 30-day complication.

    Clinical rationale: patient-safety-indicator history may interact with
    approach (posterior vs ALIF vs combined AP) to identify high-risk dyads.
    """
    query = """
    MATCH (s:Surgery)
    WHERE s.psi_any_preop IS NOT NULL
    WITH s,
         CASE
             WHEN s.combined_ap = true      THEN 'combined_ap'
             WHEN s.alif = true             THEN 'alif'
             WHEN s.plif_tlif = true        THEN 'plif_tlif'
             WHEN s.plf = true              THEN 'plf'
             WHEN s.fusion_posterior = true THEN 'fusion_posterior'
             ELSE 'other'
         END AS approach,
         CASE WHEN s.psi_any_preop = true THEN 'PSI+' ELSE 'PSI-' END AS psi_group
    WITH approach, psi_group,
         count(s) AS total,
         sum(CASE WHEN s.any_complication_30d_mapped = true THEN 1 ELSE 0 END) AS comp
    WHERE total >= 20
    RETURN approach, psi_group, total, comp,
           round(comp * 100.0 / total, 2) AS complication_30d_pct
    ORDER BY approach, psi_group
    """
    with driver.session() as session:
        return [dict(r) for r in session.run(query)]


def q19_corticosteroid_injection_revision(driver):
    """
    Preop corticosteroid injections (12m) → revision windows.

    Clinical rationale: prior epidural/facet injections may indicate more
    recalcitrant disease and could be associated with higher revision rates.
    """
    query = """
    MATCH (s:Surgery)
    WHERE s.corticosteroid_injection_12m IS NOT NULL
    WITH CASE
             WHEN s.corticosteroid_injection_12m = true OR
                  s.corticosteroid_injection_12m > 0 THEN 'Exposed'
             ELSE 'Unexposed'
         END AS group_,
         count(s) AS total,
         sum(CASE WHEN s.revision_any_within_90d = true THEN 1 ELSE 0 END) AS rev_90d,
         sum(CASE WHEN s.revision_any_90d_to_2y = true THEN 1 ELSE 0 END) AS rev_90d_2y,
         sum(CASE WHEN s.revision_any_2y_to_10y = true THEN 1 ELSE 0 END) AS rev_2y_10y
    RETURN group_, total, rev_90d, rev_90d_2y, rev_2y_10y,
           round(rev_90d    * 100.0 / total, 2) AS rev_any_90d_pct,
           round(rev_90d_2y * 100.0 / total, 2) AS rev_any_90d_2y_pct,
           round(rev_2y_10y * 100.0 / total, 2) AS rev_any_2y_10y_pct
    ORDER BY group_ DESC
    """
    with driver.session() as session:
        rows = [dict(r) for r in session.run(query)]
    if len(rows) == 2:
        e = next(r for r in rows if r["group_"] == "Exposed")
        u = next(r for r in rows if r["group_"] == "Unexposed")
        for r in rows:
            r["rr_rev_any_90d"] = _rel_risk(
                e["total"], e["rev_90d"], u["total"], u["rev_90d"],
            )
            r["rr_rev_any_2y_10y"] = _rel_risk(
                e["total"], e["rev_2y_10y"], u["total"], u["rev_2y_10y"],
            )
    return rows


def q20_prior_spine_procedures_revision(driver):
    """
    n_prior_spine_procedures → revision windows (Pearson-like via Cypher).

    Clinical rationale: prior spine surgery burden is a dominant predictor of
    future revision; quantifying the gradient at population scale is novel.
    """
    bucket_query = """
    MATCH (s:Surgery)
    WHERE s.n_prior_spine_procedures IS NOT NULL
    WITH CASE
             WHEN s.n_prior_spine_procedures = 0 THEN '0'
             WHEN s.n_prior_spine_procedures = 1 THEN '1'
             WHEN s.n_prior_spine_procedures = 2 THEN '2'
             WHEN s.n_prior_spine_procedures <= 4 THEN '3-4'
             ELSE '5+'
         END AS n_prior,
         count(s) AS total,
         sum(CASE WHEN s.revision_any_within_90d = true THEN 1 ELSE 0 END) AS r90,
         sum(CASE WHEN s.revision_any_90d_to_2y = true THEN 1 ELSE 0 END) AS r90_2y,
         sum(CASE WHEN s.revision_any_2y_to_10y = true THEN 1 ELSE 0 END) AS r2y_10y
    RETURN n_prior, total, r90, r90_2y, r2y_10y,
           round(r90    * 100.0 / total, 2) AS rev_any_90d_pct,
           round(r90_2y * 100.0 / total, 2) AS rev_any_90d_2y_pct,
           round(r2y_10y* 100.0 / total, 2) AS rev_any_2y_10y_pct
    ORDER BY n_prior
    """
    corr_query = """
    MATCH (s:Surgery)
    WHERE s.n_prior_spine_procedures IS NOT NULL
    WITH collect({n: toFloat(s.n_prior_spine_procedures),
                  r90: CASE WHEN s.revision_any_within_90d = true THEN 1.0 ELSE 0.0 END,
                  r10y: CASE WHEN s.revision_any_2y_to_10y = true THEN 1.0 ELSE 0.0 END}) AS rows
    WITH rows, size(rows) AS N,
         reduce(s=0.0, r IN rows | s + r.n)   AS sum_n,
         reduce(s=0.0, r IN rows | s + r.r90) AS sum_y90,
         reduce(s=0.0, r IN rows | s + r.r10y)AS sum_y10y,
         reduce(s=0.0, r IN rows | s + r.n * r.n)   AS sum_nn,
         reduce(s=0.0, r IN rows | s + r.n * r.r90) AS sum_ny90,
         reduce(s=0.0, r IN rows | s + r.n * r.r10y)AS sum_ny10y,
         reduce(s=0.0, r IN rows | s + r.r90  * r.r90)  AS sum_y90y90,
         reduce(s=0.0, r IN rows | s + r.r10y * r.r10y) AS sum_y10y10y
    WITH N, sum_n, sum_y90, sum_y10y, sum_nn, sum_ny90, sum_ny10y,
         sum_y90y90, sum_y10y10y,
         (N * sum_nn   - sum_n * sum_n) AS var_n_num,
         (N * sum_y90y90 - sum_y90 * sum_y90) AS var_y90_num,
         (N * sum_y10y10y - sum_y10y * sum_y10y) AS var_y10y_num
    RETURN N,
           CASE WHEN var_n_num > 0 AND var_y90_num > 0
                THEN (N * sum_ny90 - sum_n * sum_y90) /
                     sqrt(var_n_num * var_y90_num)
                ELSE NULL END AS corr_n_rev90d,
           CASE WHEN var_n_num > 0 AND var_y10y_num > 0
                THEN (N * sum_ny10y - sum_n * sum_y10y) /
                     sqrt(var_n_num * var_y10y_num)
                ELSE NULL END AS corr_n_rev2y10y
    """
    with driver.session() as session:
        buckets = [dict(r) for r in session.run(bucket_query)]
        corr = session.run(corr_query).single()
    if corr and buckets:
        c90 = corr["corr_n_rev90d"]
        c10 = corr["corr_n_rev2y10y"]
        for r in buckets:
            r["pearson_r_prior_vs_rev90d"] = (
                round(c90, 3) if c90 is not None else None
            )
            r["pearson_r_prior_vs_rev2y10y"] = (
                round(c10, 3) if c10 is not None else None
            )
    return buckets


def q21_antidepressant_complication(driver):
    """
    Antidepressant_preop_180d → 30-day complication.

    Clinical rationale: serotonergic antidepressants have theoretical effects
    on platelet function, pain perception, and peri-operative bleeding —
    population-scale signal is needed.
    """
    query = """
    MATCH (s:Surgery)
    WHERE s.antidepressant_preop_180d IS NOT NULL
    WITH CASE WHEN s.antidepressant_preop_180d = true THEN 'Antidep+' ELSE 'Antidep-' END AS group_,
         count(s) AS total,
         sum(CASE WHEN s.any_complication_30d_mapped = true THEN 1 ELSE 0 END) AS comp,
         sum(CASE WHEN s.readmission_30d = true THEN 1 ELSE 0 END) AS readm_30d,
         avg(s.length_of_stay_days) AS avg_los
    RETURN group_, total, comp, readm_30d,
           round(comp      * 100.0 / total, 2) AS comp_30d_pct,
           round(readm_30d * 100.0 / total, 2) AS readm_30d_pct,
           round(avg_los, 2) AS avg_los_days
    ORDER BY group_
    """
    with driver.session() as session:
        rows = [dict(r) for r in session.run(query)]
    if len(rows) == 2:
        e = next(r for r in rows if r["group_"] == "Antidep+")
        u = next(r for r in rows if r["group_"] == "Antidep-")
        for r in rows:
            r["rr_complication"] = _rel_risk(
                e["total"], e["comp"], u["total"], u["comp"],
            )
    return rows


def q22_gabapentinoid_opioid_escalation(driver):
    """
    Gabapentinoid preop × opioid escalation co-exposure → complication.

    Clinical rationale: gabapentinoids are commonly layered on top of opioids
    in chronic-pain regimens; co-exposure with an escalating opioid trajectory
    may flag the most refractory pain phenotype.
    """
    query = """
    MATCH (s:Surgery)
    WHERE s.gabapentinoid_preop_30d IS NOT NULL
      AND s.opioid_escalation IS NOT NULL
    WITH CASE WHEN s.gabapentinoid_preop_30d = true THEN 'Gaba+' ELSE 'Gaba-' END AS gaba,
         CASE WHEN s.opioid_escalation = true THEN 'OpioidEsc+' ELSE 'OpioidEsc-' END AS esc,
         count(s) AS total,
         sum(CASE WHEN s.any_complication_30d_mapped = true THEN 1 ELSE 0 END) AS comp,
         sum(CASE WHEN s.readmission_30d = true THEN 1 ELSE 0 END) AS readm_30d
    WHERE total >= 20
    RETURN gaba, esc, total, comp, readm_30d,
           round(comp * 100.0 / total, 2) AS comp_30d_pct,
           round(readm_30d * 100.0 / total, 2) AS readm_30d_pct
    ORDER BY gaba DESC, esc DESC
    """
    with driver.session() as session:
        return [dict(r) for r in session.run(query)]


def q23_chronic_pain_opioid_outcome(driver):
    """
    Three-way: dx_chronic_pain × opioid_escalation → any 30-day complication.

    Clinical rationale: the clinical prior is that chronic pain + escalating
    opioids identifies the worst-prognosis pain phenotype — quantifying the
    interaction stratifies surgical candidacy.
    """
    query = """
    MATCH (s:Surgery)
    WHERE s.dx_chronic_pain IS NOT NULL AND s.opioid_escalation IS NOT NULL
    WITH CASE WHEN s.dx_chronic_pain = true THEN 'ChronicPain+' ELSE 'ChronicPain-' END AS cp,
         CASE WHEN s.opioid_escalation = true THEN 'OpioidEsc+' ELSE 'OpioidEsc-' END AS esc,
         count(s) AS total,
         sum(CASE WHEN s.any_complication_30d_mapped = true THEN 1 ELSE 0 END) AS comp,
         sum(CASE WHEN s.readmission_30d = true THEN 1 ELSE 0 END) AS readm_30d,
         sum(CASE WHEN s.revision_any_within_90d = true THEN 1 ELSE 0 END) AS rev_90d
    WHERE total >= 20
    RETURN cp, esc, total, comp, readm_30d, rev_90d,
           round(comp      * 100.0 / total, 2) AS comp_30d_pct,
           round(readm_30d * 100.0 / total, 2) AS readm_30d_pct,
           round(rev_90d   * 100.0 / total, 2) AS rev_any_90d_pct
    ORDER BY cp DESC, esc DESC
    """
    with driver.session() as session:
        return [dict(r) for r in session.run(query)]


def q24_preop_anesthesia_eval_los(driver):
    """
    Preop anesthesia evaluation → mean length of stay.

    Clinical rationale: formal preop anesthesia evaluation is a structural
    care-pathway marker; whether it translates to shorter LOS at the full-
    cohort level is an open operational question.
    """
    query = """
    MATCH (s:Surgery)
    WHERE s.preop_anesthesia_eval IS NOT NULL
      AND s.length_of_stay_days IS NOT NULL
      AND s.length_of_stay_days >= 0
      AND s.length_of_stay_days <= 60
    WITH CASE WHEN s.preop_anesthesia_eval = true THEN 'Eval+' ELSE 'Eval-' END AS group_,
         count(s) AS total,
         avg(s.length_of_stay_days) AS avg_los,
         percentileCont(s.length_of_stay_days, 0.5) AS median_los,
         percentileCont(s.length_of_stay_days, 0.9) AS p90_los,
         sum(CASE WHEN s.any_complication_30d_mapped = true THEN 1 ELSE 0 END) AS comp,
         sum(CASE WHEN s.readmission_30d = true THEN 1 ELSE 0 END) AS readm_30d
    RETURN group_, total,
           round(avg_los, 2)    AS avg_los_days,
           round(median_los, 2) AS median_los_days,
           round(p90_los, 2)    AS p90_los_days,
           round(comp      * 100.0 / total, 2) AS comp_30d_pct,
           round(readm_30d * 100.0 / total, 2) AS readm_30d_pct
    ORDER BY group_
    """
    with driver.session() as session:
        return [dict(r) for r in session.run(query)]


def q25_cascade_timing_distribution(driver):
    """
    Distribution of first_postop_day on RESULTED_IN edges by Complication.subcategory.

    Clinical rationale: understanding the temporal signature of each
    complication subcategory (e.g., wound dehiscence day 9, DVT day 4)
    informs post-discharge surveillance windows.
    """
    query = """
    MATCH (s:Surgery)-[r:RESULTED_IN]->(c:Complication)
    WHERE r.first_postop_day IS NOT NULL
    WITH c.subcategory AS complication,
         count(*) AS n_events,
         round(avg(r.first_postop_day), 2)               AS mean_day,
         round(percentileCont(r.first_postop_day, 0.25), 1) AS p25_day,
         round(percentileCont(r.first_postop_day, 0.5),  1) AS median_day,
         round(percentileCont(r.first_postop_day, 0.75), 1) AS p75_day,
         round(percentileCont(r.first_postop_day, 0.9),  1) AS p90_day,
         min(r.first_postop_day) AS min_day,
         max(r.first_postop_day) AS max_day
    WHERE n_events >= 20
    RETURN complication, n_events, min_day, p25_day, median_day, p75_day, p90_day, mean_day, max_day
    ORDER BY median_day ASC, n_events DESC
    """
    with driver.session() as session:
        return [dict(r) for r in session.run(query)]


# ── Registry ────────────────────────────────────────────────────────────────

DISCOVERY_QUERIES = [
    # ---- 5%-era queries (Q1-Q13b), re-run against the 100% graph ----------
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
        "Which abnormal preop labs are associated with specific post-operative complications?",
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
        "What is each surgical approach's unique complication profile?",
        q8_approach_complication_signatures,
    ),
    (
        "9. Medication Protection/Risk Analysis",
        "Do preop medication classes increase or decrease complication and 90-day readmission rates?",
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
        "Which complications act as 'gateways' that dramatically increase the "
        "probability of secondary complications?",
        q11_complication_cascades,
    ),
    (
        "12. Non-Elixhauser ICD-10 Codes as Hidden Risk Factors",
        "Which non-Elixhauser ICD-10 codes are independently associated with higher "
        "complication rates?",
        q12_hidden_risk_factors,
    ),
    (
        "13. Preop-to-Postop Vital Sign Destabilization × Any Complication",
        "Does BP change (preop → postop) predict complication occurrence?",
        q13_vital_destabilization,
    ),
    (
        "13b. Vital Sign Destabilization × Specific Complication Types",
        "Among hemodynamically destabilized patients, which specific complications "
        "occur at elevated rates?",
        q13b_vital_destabilization_specific,
    ),
    # ---- NEW 100%-only V3/V4-enriched queries (Q14-Q25) -------------------
    (
        "14. GLP-1 Preop Exposure × Revision Windows",
        "Among Surgeries whose Patient had a GLP-1 MedicationClass edge within 180d "
        "preop, what is the prevalence of 90d / 90d-2y / 2y-10y revision?",
        q14_glp1_revision_windows,
    ),
    (
        "15. Opioid Escalation → 30-90-Day Readmission",
        "Does V4 opioid_escalation = true confer excess 30-90-day readmission risk "
        "versus stable opioid exposure?",
        q15_opioid_escalation_readmission,
    ),
    (
        "16. Encounter Burst (30d) → 30-Day Complication",
        "Do Surgeries with a preop encounter_burst_30d flag have higher 30-day "
        "mapped complication rates than those without?",
        q16_encounter_burst_complication,
    ),
    (
        "17. Days Since First Back Pain — Quartile Analysis",
        "Does the chronicity of underlying back pain (quartile of "
        "days_since_first_back_pain) predict complications and long-term revision?",
        q17_days_since_back_pain_quartile,
    ),
    (
        "18. PSI_any_preop × Surgical Approach Interaction",
        "Does prior PSI (patient-safety-indicator) history interact with approach "
        "(posterior / ALIF / PLIF-TLIF / combined AP) to stratify complication risk?",
        q18_psi_approach_interaction,
    ),
    (
        "19. Preop Corticosteroid Injection (12m) → Revision",
        "Are preop corticosteroid injections (12m lookback) associated with higher "
        "90d / 90d-2y / 2y-10y revision rates?",
        q19_corticosteroid_injection_revision,
    ),
    (
        "20. N Prior Spine Procedures → Revision Gradient",
        "What is the dose-response gradient between n_prior_spine_procedures and "
        "each revision window? (Bucketed rates + Pearson r)",
        q20_prior_spine_procedures_revision,
    ),
    (
        "21. Antidepressant Preop (180d) → 30-Day Complication",
        "Does preop antidepressant exposure (180d) increase 30-day complication or "
        "readmission?",
        q21_antidepressant_complication,
    ),
    (
        "22. Gabapentinoid Preop × Opioid Escalation Co-Exposure",
        "What is the complication rate at the 2×2 intersection of preop "
        "gabapentinoid use and V4 opioid_escalation?",
        q22_gabapentinoid_opioid_escalation,
    ),
    (
        "23. Chronic Pain × Opioid Escalation — Three-Way Outcome",
        "Does dx_chronic_pain + opioid_escalation identify a super-high-risk "
        "phenotype for 30-day complications, readmission, and early revision?",
        q23_chronic_pain_opioid_outcome,
    ),
    (
        "24. Preop Anesthesia Evaluation → Length of Stay",
        "Do Surgeries with preop_anesthesia_eval = true have shorter mean / median "
        "LOS than those without?",
        q24_preop_anesthesia_eval_los,
    ),
    (
        "25. Complication Timing — First Postop Day Distribution",
        "For each Complication.subcategory, what is the distribution of "
        "first_postop_day on the RESULTED_IN edge? (Median day, P25, P75, P90)",
        q25_cascade_timing_distribution,
    ),
]


# ── DOCX generation ─────────────────────────────────────────────────────────


def _set_cell_shading(cell, hex_color):
    from docx.oxml.ns import qn
    from lxml import etree

    shading = etree.SubElement(cell._tc.get_or_add_tcPr(), qn("w:shd"))
    shading.set(qn("w:fill"), hex_color)
    shading.set(qn("w:val"), "clear")


def _add_styled_table(doc, df, title):
    if df.empty:
        doc.add_paragraph("(no results)")
        return

    if len(df) > 30:
        df = df.head(30)

    table = doc.add_table(rows=1, cols=len(df.columns))
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = True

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


def generate_docx(results, output_path, target_label):
    doc = Document()

    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(10)

    title = doc.add_heading(
        "Knowledge Graph Discovery Findings — 100% Full Cohort", level=0
    )
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER

    subtitle = doc.add_paragraph()
    subtitle.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = subtitle.add_run(
        f"Lumbar Fusion Neo4j Knowledge Graph ({target_label})\n"
        f"Generated: {datetime.now().strftime('%B %d, %Y at %H:%M')}\n"
        f"Dataset: 100% cohort (~112,032 patients, ~99,867 surgeries) — V3/V4 enriched"
    )
    run.font.size = Pt(10)
    run.font.color.rgb = RGBColor(0x66, 0x66, 0x66)

    doc.add_paragraph()

    summary = doc.add_paragraph()
    run = summary.add_run("Summary: ")
    run.bold = True
    summary.add_run(
        f"{len(results)} discovery queries were run against the 100% full-cohort "
        "Neo4j knowledge graph. Queries 1-13b replicate the 5%-sample analysis for "
        "direct head-to-head comparison; queries 14-25 leverage V3/V4 Surgery-node "
        "properties (opioid_escalation, encounter_burst_30d, psi_any_preop, "
        "days_since_first_back_pain, n_prior_spine_procedures, revision-window "
        "flags, first_postop_day on RESULTED_IN, expanded MedicationClass edges, "
        "V3 diagnoses) that are not available in the 5% graph."
    )

    doc.add_page_break()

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
    parser = argparse.ArgumentParser(
        description=(
            "Run 25 discovery queries (13 carry-over + 12 new V3/V4-enriched) "
            "against the 100% full-cohort lumbar fusion knowledge graph and "
            "generate a .docx summary."
        )
    )
    parser.add_argument(
        "--target",
        choices=["desktop", "desktop_100pct"],
        default="desktop_100pct",
        help="Neo4j target (default: desktop_100pct — bolt://localhost:7688).",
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

        all_results = []
        for title, question, func in DISCOVERY_QUERIES:
            print(f"Running: {title} ...", end=" ", flush=True)
            try:
                rows = func(driver)
            except Exception as exc:
                print(f"ERROR: {exc}")
                rows = []
            df = pd.DataFrame(rows) if rows else pd.DataFrame()
            print(f"{len(rows)} rows")
            _print_results(title, question, rows)
            all_results.append((title, question, df, rows))

        if not args.no_docx:
            OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
            if args.output:
                out_path = Path(args.output)
            else:
                ts = datetime.now().strftime("%Y%m%d_%H%M%S")
                out_path = OUTPUT_DIR / f"discovery_findings_100pct_{ts}.docx"
            generate_docx(all_results, out_path, args.target)
            print(f"\nDOCX report saved to: {out_path}")

    finally:
        driver.close()


if __name__ == "__main__":
    main()
