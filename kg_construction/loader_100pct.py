"""Before running, copy `config.example.py` to `config.py` and fill in credentials (or set the matching environment variables).

loader_100pct.py  --  Full-cohort ETL pipeline: DuckDB + merged CSVs -> Neo4j.

Builds the 100% knowledge graph on the `desktop_100pct` Neo4j DBMS
(bolt://localhost:7688). 12 phases, fully idempotent — safe to re-run.

Data sources
------------
  1. DuckDB file ``100-percent-projects/lumbar_fusion_trinetx.duckdb``
     (access via `source_adapter.DuckDBSource` through `get_source('duckdb')`).
  2. Merged per-surgery dataset
     ``100-percent-projects/Data/merged_dataset.csv`` (98,839 rows keyed
     on (patient_id, surgery_date); materialized as the `surgeries_cohort`
     TEMP table inside the DuckDB connection).
  3. Supplemental V4 variables
     ``100-percent-projects/Data/supplemental_v4_variables_full.csv``
     (small CSV, 20 columns — joined onto merged_dataset for Phase 11
     property enrichment).

Usage
-----
    python loader_100pct.py                             # all phases
    python loader_100pct.py --target desktop_100pct     # explicit target
    python loader_100pct.py --phase 3 --phase 4         # specific phases
    python loader_100pct.py --phase 12                  # cascade timing only

All phases are idempotent: nodes use MERGE on the uniqueness-constrained
key property; edges use MERGE or are pre-deleted before CREATE where
a fresh relationship write is required.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from datetime import datetime
from typing import Any, Optional

import pandas as pd
from neo4j import GraphDatabase

import config
from source_adapter import DuckDBSource, get_source


# ── Constants ──────────────────────────────────────────────────────────────

BATCH_SIZE = 1000

# ICD-10 normalizer (SQL expression; matches 5% graph convention).
ICD10_CLEAN = "REPLACE(UPPER(TRIM(d.code)), '.', '')"

# Merged_dataset.csv columns that identify a medication class exposure.
# Each entry: (class_name, list_of_boolean_columns, list_of_window_labels).
# The boolean column with value 1/True means "exposure present in that
# pre-op window"; we aggregate windows into a LIST[String] per surgery.
#
# NOTE: GLP1 has no merged-CSV column in this cohort — we still create
# the MedicationClass node so queries_100pct's count is stable, but emit
# zero HAD_PREOP_MED edges for it.
MEDICATION_CLASS_WINDOWS: list[tuple[str, list[tuple[str, str]]]] = [
    ("Opioids", [
        ("opioids_preop_180d", "180d"),
        ("opioids_preop_90d",  "90d"),
        ("opioids_preop_30d",  "30d"),
        ("opioids_preop_24h",  "24h"),
    ]),
    ("Steroids", [
        ("steroids_preop_180d", "180d"),
        ("steroids_preop_90d",  "90d"),
        ("steroids_preop_30d",  "30d"),
        ("steroids_preop_24h",  "24h"),
    ]),
    ("Anticoagulants", [
        ("anticoagulant_preop_180d",       "180d"),
        ("anticoagulant_preop_90d",        "90d"),
        ("anticoagulant_preop_30d",        "30d"),
        ("anticoagulant_preop_24h",        "24h"),
        ("anticoagulant_warfarin_doac_30d", "30d_warfarin_doac"),
    ]),
    ("GLP1", []),  # No merged-CSV column exists for GLP1 exposure.
    ("Gabapentinoid", [
        ("gabapentinoid_preop_180d", "180d"),
        ("gabapentinoid_preop_30d",  "30d"),
    ]),
    ("NSAID", [
        ("nsaid_preop_180d", "180d"),
        ("nsaid_preop_30d",  "30d"),
    ]),
    ("MuscleRelaxant",  [("muscle_relaxant_preop_30d", "30d")]),
    ("Benzodiazepine",  [
        ("benzodiazepine_preop_180d", "180d"),
        ("benzodiazepine_preop_30d",  "30d"),
    ]),
    ("Antidepressant", [("antidepressant_preop_180d", "180d")]),
    ("PPI",            [("ppi_preop_180d",           "180d")]),
    ("Bisphosphonate", [("bisphosphonate_preop_365d", "365d")]),
    ("Antiplatelet",   [("antiplatelet_preop_30d",   "30d")]),
    ("Statin",         [("statin_preop_180d",        "180d")]),
    ("Insulin",        [("insulin_preop_180d",       "180d")]),
    ("VitaminD",       [("vitamin_d_preop_180d",     "180d")]),
    ("Metformin",      [("metformin_preop_180d",     "180d")]),
    ("Antibiotic",     [("antibiotic_preop_30d",     "30d")]),
    ("BetaBlocker",    [("beta_blocker_preop_180d",  "180d")]),
    ("ACE_ARB",        [("ace_arb_preop_180d",       "180d")]),
]

# ── Vital types (6) — Phase 10 ─────────────────────────────────────────────
# LOINC codes:
#   SBP   8480-6    DBP   8462-4    BMI         39156-5
#   Temp  8310-5    HR    8867-4    RespRate    9279-1
# queries_100pct.py only filters on BMI/SBP/DBP but the schema expects 6
# VitalType nodes total; we create all six unconditionally and emit edges
# where the corresponding rows exist in "Vital_signs".
VITAL_TYPES = [
    {"name": "SBP",             "loinc_code": "8480-6",
     "description": "Systolic Blood Pressure",  "units": "mmHg"},
    {"name": "DBP",             "loinc_code": "8462-4",
     "description": "Diastolic Blood Pressure", "units": "mmHg"},
    {"name": "BMI",             "loinc_code": "39156-5",
     "description": "Body Mass Index",          "units": "kg/m2"},
    {"name": "Temperature",     "loinc_code": "8310-5",
     "description": "Body Temperature",         "units": "degC"},
    {"name": "HeartRate",       "loinc_code": "8867-4",
     "description": "Heart Rate",               "units": "bpm"},
    {"name": "RespiratoryRate", "loinc_code": "9279-1",
     "description": "Respiratory Rate",         "units": "breaths/min"},
]
VITAL_LOINC_TO_NAME: dict[str, str] = {v["loinc_code"]: v["name"] for v in VITAL_TYPES}

# ── Phase 11 property casting rules ────────────────────────────────────────
# Column-name prefixes → Python cast kind.
BOOL_PREFIXES = (
    "cmr_", "infect_", "infefct_", "cdvs_", "throm_", "renal_", "bleed_",
    "neuro_", "resp_", "gi_", "msk_", "pressure_", "revision_",
    "readmission_", "emergency_", "dx_", "preop_", "has_", "fusion_",
    "first_", "previous_", "any_", "transfusion_", "prior_",
    "marital_status_", "smoking_", "psi_", "opioid_escalation",
    "encounter_burst_", "preop_anesthesia_eval",
)

# Explicit column-name sets.
INT_COLUMNS = {
    "age_at_surgery", "year_of_birth",
    "postop_los_days", "length_of_stay_days",
    "fusion_surgery_number",
    "dx_ckd_stage", "dx_concurrent_diagnoses_count",
    "preop_total_distinct_meds",
    "opioid_rx_count_12m",
    "pt_encounters_12m", "mental_health_encounters_12m",
    "days_since_first_back_pain", "n_distinct_spine_dx",
    "n_prior_spine_procedures",
    "n_non_spine_procedures_12m",
    "corticosteroid_injection_12m",
    "ed_visits_12m_preop", "inpatient_admits_12m_preop",
    "outpatient_visits_12m_preop", "total_encounters_12m_preop",
}
INT_PREFIXES = ("n_", "days_since_")
INT_SUFFIXES = ("_12m", "_count", "_counts")

FLOAT_COLUMNS = {
    "hgb", "hct", "wbc", "creatinine", "platelets",
    "sodium", "potassium", "calcium", "albumin", "prealbumin",
    "pt", "inr", "aptt", "transferrin", "lymphocytes",
    "hba1c", "tsh", "calcidiol",
    "bmi", "sbp", "dbp",
    "crp", "esr", "glucose", "bun", "alk_phos", "iron",
    "ferritin", "magnesium",
    "temperature_preop", "heart_rate_preop", "respiratory_rate_preop",
}

# Columns to skip entirely in Phase 11 (already on the node, or redundant).
SKIP_PROPERTY_COLUMNS = {
    "patient_id", "surgery_date",
    # These are the Phase 3 shape-derived cpt_list / component flags
    # already set on the Surgery node; merged_dataset contains the same
    # values, so we keep Phase 3's version authoritative.
}

# Sentinel numeric values to scrub before writing (clinical outliers).
POTASSIUM_SENTINEL = 9999999.0


# ── Logging helper ─────────────────────────────────────────────────────────

def log(msg: str) -> None:
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)


# ── Cypher runner ──────────────────────────────────────────────────────────

def run_cypher_batched(
    neo_session,
    cypher: str,
    rows: list[dict[str, Any]],
    batch_size: int = BATCH_SIZE,
) -> int:
    """Execute a Cypher UNWIND statement in batches. Returns total rows sent."""
    total = len(rows)
    if total == 0:
        return 0
    for start in range(0, total, batch_size):
        batch = rows[start : start + batch_size]
        neo_session.run(cypher, batch=batch)
    return total


# ── Phase 11 casters ───────────────────────────────────────────────────────

def _is_bool_column(col: str) -> bool:
    return col.startswith(BOOL_PREFIXES)


def _is_int_column(col: str) -> bool:
    if col in INT_COLUMNS:
        return True
    if col.startswith(INT_PREFIXES):
        return True
    if col.endswith(INT_SUFFIXES):
        return True
    return False


def _is_float_column(col: str) -> bool:
    return col in FLOAT_COLUMNS


def _cast_value(col: str, val: Any) -> Any:
    """Cast a merged-CSV cell to the right Python type per Phase 11 rules.

    Returns None if the value is missing or invalid — caller should drop
    the key when the result is None.
    """
    # Missing → None (drop).
    if val is None:
        return None
    if isinstance(val, float) and pd.isna(val):
        return None
    # pandas sometimes surfaces "nan" / "NaN" strings from CSVs.
    if isinstance(val, str) and val.strip().lower() in ("nan", "none", ""):
        return None

    # Potassium sentinel.
    if col == "potassium":
        try:
            fv = float(val)
            if fv == POTASSIUM_SENTINEL:
                return None
            return fv
        except (TypeError, ValueError):
            return None

    # Precedence: exact-match float/int columns > bool prefix > int prefix
    # > string fallback.  Exact matches take priority because some columns
    # (e.g. `dx_ckd_stage`) would otherwise be swallowed by a bool prefix.
    if _is_float_column(col):
        try:
            fv = float(val)
            if pd.isna(fv):
                return None
            return fv
        except (TypeError, ValueError):
            return None

    if col in INT_COLUMNS:
        try:
            fv = float(val)
            if pd.isna(fv):
                return None
            return int(fv)
        except (TypeError, ValueError):
            return None

    if _is_bool_column(col):
        if isinstance(val, bool):
            return val
        if isinstance(val, (int, float)):
            return bool(int(val)) if not pd.isna(val) else None
        s = str(val).strip().lower()
        if s in ("1", "true", "t", "yes", "y"):
            return True
        if s in ("0", "false", "f", "no", "n"):
            return False
        return None

    if _is_int_column(col):
        try:
            fv = float(val)
            if pd.isna(fv):
                return None
            return int(fv)
        except (TypeError, ValueError):
            return None

    # Fallback: keep as string.
    s = str(val)
    if s.lower() in ("nan", "none"):
        return None
    return s


# ── Phase 1: Reference nodes ───────────────────────────────────────────────

def phase1_reference_nodes(src, neo_session) -> None:
    t0 = time.time()
    log("Phase 1: Reference nodes — starting")

    # Comorbidity nodes (~38-39)
    # NB: We write 5%-style table names throughout — DuckDBSource.rewrite()
    # maps them onto the `trinetx.*` / `mappings.*` schemas automatically.
    rows = src.fetch_dicts("""
        SELECT DISTINCT cmr AS name, cmr_description AS description
        FROM elixhauser_icd10_map
        WHERE cmr IS NOT NULL
    """)
    run_cypher_batched(neo_session, """
        UNWIND $batch AS row
        MERGE (c:Comorbidity {name: row.name})
        SET c.description = row.description
    """, rows)
    log(f"  Comorbidity nodes: {len(rows)}")

    # Complication nodes
    rows = src.fetch_dicts("""
        SELECT DISTINCT subcategory,
                        complication_category AS category,
                        ANY_VALUE(description) AS description
        FROM complications_icd10_map
        WHERE subcategory IS NOT NULL
        GROUP BY subcategory, complication_category
    """)
    run_cypher_batched(neo_session, """
        UNWIND $batch AS row
        MERGE (c:Complication {subcategory: row.subcategory})
        SET c.category = row.category,
            c.description = row.description
    """, rows)
    log(f"  Complication nodes: {len(rows)}")

    # CPTCode nodes (54)
    rows = src.fetch_dicts("""
        SELECT cpt_code AS code, approach, component, role, level_indicator
        FROM cpt_lumbar_map
    """)
    run_cypher_batched(neo_session, """
        UNWIND $batch AS row
        MERGE (c:CPTCode {code: row.code})
        SET c.approach        = row.approach,
            c.component       = row.component,
            c.role            = row.role,
            c.level_indicator = row.level_indicator
    """, rows)
    log(f"  CPTCode nodes: {len(rows)}")

    # SurgicalApproach nodes
    rows = src.fetch_dicts("""
        SELECT DISTINCT approach AS name
        FROM cpt_lumbar_map
        WHERE approach IS NOT NULL
    """)
    run_cypher_batched(neo_session, """
        UNWIND $batch AS row
        MERGE (:SurgicalApproach {name: row.name})
    """, rows)
    log(f"  SurgicalApproach nodes: {len(rows)}")

    # SurgicalComponent nodes
    rows = src.fetch_dicts("""
        SELECT DISTINCT component AS name
        FROM cpt_lumbar_map
        WHERE component IS NOT NULL
    """)
    run_cypher_batched(neo_session, """
        UNWIND $batch AS row
        MERGE (:SurgicalComponent {name: row.name})
    """, rows)
    log(f"  SurgicalComponent nodes: {len(rows)}")

    # LabTest nodes — exclude BMI/SBP/DBP (those are VitalType).
    # lab_lumbar_map has 1..N rows per lab (different LOINC variants); we
    # keep one MERGE per distinct `lab` name, picking the first LOINC code
    # deterministically so the loader is idempotent.
    rows = src.fetch_dicts("""
        SELECT lab AS name,
               MIN(loinc_code)      AS loinc_code,
               ANY_VALUE(lab_description) AS description
        FROM lab_lumbar_map
        WHERE lab IS NOT NULL
          AND lab NOT IN ('BMI', 'SBP', 'DBP')
        GROUP BY lab
    """)
    run_cypher_batched(neo_session, """
        UNWIND $batch AS row
        MERGE (l:LabTest {name: row.name})
        SET l.loinc_code  = row.loinc_code,
            l.description = row.description
    """, rows)
    log(f"  LabTest nodes: {len(rows)}")

    # MedicationClass nodes (19, hardcoded).
    med_rows = [{"name": name} for name, _ in MEDICATION_CLASS_WINDOWS]
    run_cypher_batched(neo_session, """
        UNWIND $batch AS row
        MERGE (m:MedicationClass {name: row.name})
    """, med_rows)
    log(f"  MedicationClass nodes: {len(med_rows)}")

    # VitalType nodes (6).
    run_cypher_batched(neo_session, """
        UNWIND $batch AS row
        MERGE (v:VitalType {name: row.name})
        SET v.loinc_code  = row.loinc_code,
            v.description = row.description,
            v.units       = row.units
    """, VITAL_TYPES)
    log(f"  VitalType nodes: {len(VITAL_TYPES)}")

    # Structural BELONGS_TO edges: CPTCode → Approach / Component.
    rows = src.fetch_dicts("""
        SELECT cpt_code AS code, approach, component
        FROM cpt_lumbar_map
    """)
    run_cypher_batched(neo_session, """
        UNWIND $batch AS row
        MATCH (c:CPTCode {code: row.code})
        MATCH (a:SurgicalApproach {name: row.approach})
        MERGE (c)-[:BELONGS_TO]->(a)
    """, [r for r in rows if r.get("approach")])
    run_cypher_batched(neo_session, """
        UNWIND $batch AS row
        MATCH (c:CPTCode {code: row.code})
        MATCH (sc:SurgicalComponent {name: row.component})
        MERGE (c)-[:BELONGS_TO]->(sc)
    """, [r for r in rows if r.get("component")])
    log(f"  Structural BELONGS_TO edges: {len(rows)} rows (approach + component)")

    # DiagnosisCode → Comorbidity mapping edges.
    rows = src.fetch_dicts("""
        SELECT DISTINCT icd10_code AS code, cmr AS comorbidity_name
        FROM elixhauser_icd10_map
        WHERE icd10_code IS NOT NULL
    """)
    # First MERGE the DiagnosisCode nodes, then the MAPS_TO_COMORBIDITY edges.
    code_dicts = [{"code": r["code"]} for r in rows]
    run_cypher_batched(neo_session, """
        UNWIND $batch AS row
        MERGE (:DiagnosisCode {code: row.code})
    """, code_dicts)
    run_cypher_batched(neo_session, """
        UNWIND $batch AS row
        MATCH (d:DiagnosisCode {code: row.code})
        MATCH (c:Comorbidity {name: row.comorbidity_name})
        MERGE (d)-[:MAPS_TO_COMORBIDITY]->(c)
    """, rows)
    log(f"  DiagnosisCode → Comorbidity mappings: {len(rows)}")

    # DiagnosisCode → Complication mapping edges.
    rows = src.fetch_dicts("""
        SELECT DISTINCT icd10_code_clean AS code, subcategory
        FROM complications_icd10_map
        WHERE icd10_code_clean IS NOT NULL
    """)
    code_dicts = [{"code": r["code"]} for r in rows]
    run_cypher_batched(neo_session, """
        UNWIND $batch AS row
        MERGE (:DiagnosisCode {code: row.code})
    """, code_dicts)
    run_cypher_batched(neo_session, """
        UNWIND $batch AS row
        MATCH (d:DiagnosisCode {code: row.code})
        MATCH (c:Complication {subcategory: row.subcategory})
        MERGE (d)-[:MAPS_TO_COMPLICATION]->(c)
    """, rows)
    log(f"  DiagnosisCode → Complication mappings: {len(rows)}")

    log(f"Phase 1 complete in {time.time() - t0:.1f}s")


# ── Phase 2: Patient nodes ────────────────────────────────────────────────

def phase2_patients(src, neo_session) -> None:
    t0 = time.time()
    log("Phase 2: Patient nodes — starting")

    # Only load patients who appear in the surgery cohort (not the full 112K
    # — we don't want orphan Patient nodes).
    rows = src.fetch_dicts("""
        SELECT DISTINCT
               p.patient_id,
               p.sex,
               p.race,
               p.ethnicity,
               p.marital_status,
               p.year_of_birth,
               p.month_year_death,
               p.death_date_source_id,
               p.patient_regional_location
        FROM "Patient" p
        JOIN surgeries_cohort sc ON sc.patient_id = p.patient_id
    """)

    run_cypher_batched(neo_session, """
        UNWIND $batch AS row
        MERGE (p:Patient {patient_id: row.patient_id})
        SET p.sex              = row.sex,
            p.race             = row.race,
            p.ethnicity        = row.ethnicity,
            p.marital_status   = row.marital_status,
            p.year_of_birth    = row.year_of_birth,
            p.deceased         = CASE WHEN row.month_year_death IS NOT NULL
                                      AND row.month_year_death <> ''
                                      THEN true ELSE false END,
            p.death_source     = row.death_date_source_id,
            p.regional_location = row.patient_regional_location
    """, rows)

    log(f"Phase 2 complete: {len(rows)} patients in {time.time() - t0:.1f}s")


# ── Phase 3: Surgery nodes ─────────────────────────────────────────────────

def phase3_surgeries(src, neo_session) -> int:
    """Create Surgery nodes from `surgeries_cohort` + CPT-derived edges."""
    t0 = time.time()
    log("Phase 3: Surgery nodes — starting")

    rows = src.fetch_dicts("""
        SELECT
            patient_id,
            CAST(surgery_date AS VARCHAR) AS surgery_date_str,
            CAST(surgery_date AS DATE)    AS surgery_date,
            complete_surgery_cpt_list,
            CAST(n_cpt_codes AS INTEGER)          AS n_cpt_codes,
            CAST(fusion_surgery_number AS INTEGER) AS fusion_surgery_number,
            CAST(fusion_single_level AS INTEGER)  AS fusion_single_level,
            CAST(fusion_multi_level AS INTEGER)   AS fusion_multi_level,
            CAST(fusion_posterior AS INTEGER)     AS fusion_posterior,
            CAST(fusion_anterior AS INTEGER)      AS fusion_anterior,
            CAST(fusion_lateral AS INTEGER)       AS fusion_lateral,
            CAST(has_instrumentation AS INTEGER)  AS has_instrumentation,
            CAST(has_osteotomy AS INTEGER)        AS has_osteotomy,
            CAST(has_decompression AS INTEGER)    AS has_decompression,
            CAST(has_interbody AS INTEGER)        AS has_interbody,
            CAST(has_graft AS INTEGER)            AS has_graft
        FROM surgeries_cohort
    """)

    # Produce surgery_id early so Cypher can use a single key lookup later.
    for r in rows:
        r["id"] = f"{r['patient_id']}_{r['surgery_date_str']}"

    run_cypher_batched(neo_session, """
        UNWIND $batch AS row
        MERGE (s:Surgery {id: row.id})
        SET s.patient_id            = row.patient_id,
            s.surgery_date          = date(row.surgery_date_str),
            s.cpt_list              = row.complete_surgery_cpt_list,
            s.n_cpt_codes           = row.n_cpt_codes,
            s.fusion_surgery_number = row.fusion_surgery_number,
            s.fusion_single_level   = coalesce(row.fusion_single_level   = 1, false),
            s.fusion_multi_level    = coalesce(row.fusion_multi_level    = 1, false),
            s.fusion_posterior      = coalesce(row.fusion_posterior      = 1, false),
            s.fusion_anterior       = coalesce(row.fusion_anterior       = 1, false),
            s.fusion_lateral        = coalesce(row.fusion_lateral        = 1, false),
            s.has_instrumentation   = coalesce(row.has_instrumentation   = 1, false),
            s.has_osteotomy         = coalesce(row.has_osteotomy         = 1, false),
            s.has_decompression     = coalesce(row.has_decompression     = 1, false),
            s.has_interbody         = coalesce(row.has_interbody         = 1, false),
            s.has_graft             = coalesce(row.has_graft             = 1, false)
    """, rows)
    log(f"  Surgery nodes: {len(rows)}")

    # Patient → Surgery edges.
    run_cypher_batched(neo_session, """
        UNWIND $batch AS row
        MATCH (p:Patient {patient_id: row.patient_id})
        MATCH (s:Surgery {id: row.id})
        MERGE (p)-[:HAD_SURGERY]->(s)
    """, rows)
    log(f"  HAD_SURGERY edges: {len(rows)}")

    # ── Surgery-level CPT / approach / component edges ──────────────────
    # Pull procedures performed ON the surgery date, joined to the lumbar
    # CPT map, restricted to (patient_id, surgery_date) in surgeries_cohort.
    cpt_rows = src.fetch_dicts("""
        SELECT DISTINCT
            sc.patient_id,
            CAST(sc.surgery_date AS VARCHAR) AS surgery_date_str,
            m.cpt_code,
            m.role,
            m.approach,
            m.component
        FROM surgeries_cohort sc
        JOIN "Procedure" pr
            ON pr.patient_id = sc.patient_id
           AND pr.code_system = 'CPT'
           AND pr.date IS NOT NULL
           AND pr.date <> ''
           AND strptime(pr.date, '%Y%m%d')::DATE = sc.surgery_date
        JOIN cpt_lumbar_map m
            ON m.cpt_code = pr.code
    """)
    for r in cpt_rows:
        r["id"] = f"{r['patient_id']}_{r['surgery_date_str']}"

    # USED_PROCEDURE
    run_cypher_batched(neo_session, """
        UNWIND $batch AS row
        MATCH (s:Surgery {id: row.id})
        MATCH (c:CPTCode {code: row.cpt_code})
        MERGE (s)-[r:USED_PROCEDURE]->(c)
        SET r.role = row.role
    """, cpt_rows)
    log(f"  USED_PROCEDURE edges: {len(cpt_rows)}")

    # VIA_APPROACH — only FUSION ANCHOR rows define the surgical approach.
    approach_rows = [
        r for r in cpt_rows
        if r.get("component") == "FUSION"
        and r.get("role") == "ANCHOR"
        and r.get("approach")
    ]
    run_cypher_batched(neo_session, """
        UNWIND $batch AS row
        MATCH (s:Surgery {id: row.id})
        MATCH (a:SurgicalApproach {name: row.approach})
        MERGE (s)-[:VIA_APPROACH]->(a)
    """, approach_rows)
    log(f"  VIA_APPROACH edges: {len(approach_rows)}")

    # INCLUDED_COMPONENT — all distinct components per surgery.
    component_rows = [r for r in cpt_rows if r.get("component")]
    run_cypher_batched(neo_session, """
        UNWIND $batch AS row
        MATCH (s:Surgery {id: row.id})
        MATCH (sc:SurgicalComponent {name: row.component})
        MERGE (s)-[:INCLUDED_COMPONENT]->(sc)
    """, component_rows)
    log(f"  INCLUDED_COMPONENT edges: {len(component_rows)}")

    log(f"Phase 3 complete in {time.time() - t0:.1f}s")
    return len(rows)


# ── Phase 4: Comorbidities ─────────────────────────────────────────────────

def phase4_comorbidities(src, neo_session) -> None:
    t0 = time.time()
    log("Phase 4: Comorbidities — starting")

    # HAS_COMORBIDITY edges (365-day lookback).
    rows = src.fetch_dicts(f"""
        SELECT DISTINCT
            sc.patient_id,
            CAST(sc.surgery_date AS VARCHAR) AS surgery_date_str,
            em.cmr AS comorbidity_name
        FROM surgeries_cohort sc
        JOIN "Diagnosis" d
            ON d.patient_id = sc.patient_id
           AND d.code_system = 'ICD-10-CM'
           AND d.date IS NOT NULL
           AND d.date <> ''
           AND strptime(d.date, '%Y%m%d')::DATE <  sc.surgery_date
           AND strptime(d.date, '%Y%m%d')::DATE >= sc.surgery_date - INTERVAL 365 DAY
        JOIN elixhauser_icd10_map em
            ON em.icd10_code = {ICD10_CLEAN}
    """)
    for r in rows:
        r["id"] = f"{r['patient_id']}_{r['surgery_date_str']}"

    run_cypher_batched(neo_session, """
        UNWIND $batch AS row
        MATCH (s:Surgery {id: row.id})
        MATCH (c:Comorbidity {name: row.comorbidity_name})
        MERGE (s)-[:HAS_COMORBIDITY]->(c)
    """, rows)
    log(f"  HAS_COMORBIDITY edges: {len(rows)}")

    # DIAGNOSED_WITH — Patient → DiagnosisCode, with date property.
    dx_rows = src.fetch_dicts(f"""
        SELECT DISTINCT
            sc.patient_id,
            CAST(sc.surgery_date AS VARCHAR) AS surgery_date_str,
            {ICD10_CLEAN} AS icd10_clean,
            d.date AS dx_date_raw,
            CAST(sc.surgery_date - strptime(d.date, '%Y%m%d')::DATE AS INTEGER) AS days_before_surgery
        FROM surgeries_cohort sc
        JOIN "Diagnosis" d
            ON d.patient_id = sc.patient_id
           AND d.code_system = 'ICD-10-CM'
           AND d.date IS NOT NULL
           AND d.date <> ''
           AND strptime(d.date, '%Y%m%d')::DATE <  sc.surgery_date
           AND strptime(d.date, '%Y%m%d')::DATE >= sc.surgery_date - INTERVAL 365 DAY
    """)

    # MERGE all distinct DiagnosisCode nodes first.
    unique_codes = list({
        r["icd10_clean"] for r in dx_rows
        if r.get("icd10_clean")
    })
    run_cypher_batched(neo_session, """
        UNWIND $batch AS row
        MERGE (:DiagnosisCode {code: row.code})
    """, [{"code": c} for c in unique_codes])
    log(f"  DiagnosisCode nodes MERGEd: {len(unique_codes)}")

    # Normalize dx_date from YYYYMMDD → ISO string on the client side.
    def _iso(raw):
        if not raw or len(raw) != 8:
            return None
        return f"{raw[0:4]}-{raw[4:6]}-{raw[6:8]}"

    for r in dx_rows:
        r["dx_date_iso"] = _iso(r.get("dx_date_raw"))
        r["id"] = f"{r['patient_id']}_{r['surgery_date_str']}"

    # DIAGNOSED_WITH edges — one per distinct (patient, dx_code, dx_date,
    # surgery) tuple. At full-cohort scale this is tens of millions of rows;
    # we rely on batched UNWIND to keep memory bounded.
    run_cypher_batched(neo_session, """
        UNWIND $batch AS row
        MATCH (p:Patient {patient_id: row.patient_id})
        MATCH (d:DiagnosisCode {code: row.icd10_clean})
        MERGE (p)-[rel:DIAGNOSED_WITH {
            surgery_id: row.id,
            date: row.dx_date_iso
        }]->(d)
        SET rel.days_before_surgery = row.days_before_surgery
    """, [r for r in dx_rows if r.get("icd10_clean") and r.get("dx_date_iso")])
    log(f"  DIAGNOSED_WITH edges: {len(dx_rows)}")

    log(f"Phase 4 complete in {time.time() - t0:.1f}s")


# ── Phase 5: 30-day Complications ──────────────────────────────────────────

def phase5_complications(src, neo_session) -> None:
    t0 = time.time()
    log("Phase 5: 30-day Complications — starting")

    rows = src.fetch_dicts(f"""
        SELECT DISTINCT
            sc.patient_id,
            CAST(sc.surgery_date AS VARCHAR) AS surgery_date_str,
            mc.subcategory,
            {ICD10_CLEAN} AS icd10_clean,
            CAST(strptime(d.date, '%Y%m%d')::DATE - sc.surgery_date AS INTEGER) AS days_after
        FROM surgeries_cohort sc
        JOIN "Diagnosis" d
            ON d.patient_id = sc.patient_id
           AND d.code_system = 'ICD-10-CM'
           AND d.date IS NOT NULL
           AND d.date <> ''
           AND strptime(d.date, '%Y%m%d')::DATE >= sc.surgery_date
           AND strptime(d.date, '%Y%m%d')::DATE <= sc.surgery_date + INTERVAL 30 DAY
        JOIN complications_icd10_map mc
            ON {ICD10_CLEAN} LIKE (mc.icd10_code_clean || '%')
    """)
    for r in rows:
        r["id"] = f"{r['patient_id']}_{r['surgery_date_str']}"

    # We want exactly one RESULTED_IN edge per (surgery, complication).
    # Keep the earliest occurrence's days_after + icd10 code as starter
    # properties; Phase 12 will enrich with the full cascade aggregate.
    # To make this a single Cypher MERGE we aggregate in Python first.
    best: dict[tuple[str, str], dict[str, Any]] = {}
    for r in rows:
        key = (r["id"], r["subcategory"])
        if key not in best or (
            r.get("days_after") is not None
            and r["days_after"] < best[key].get("days_after", 10**9)
        ):
            best[key] = r

    run_cypher_batched(neo_session, """
        UNWIND $batch AS row
        MATCH (s:Surgery {id: row.id})
        MATCH (c:Complication {subcategory: row.subcategory})
        MERGE (s)-[rel:RESULTED_IN]->(c)
        SET rel.days_after  = row.days_after,
            rel.icd10_code  = row.icd10_clean
    """, list(best.values()))

    log(
        f"Phase 5 complete: {len(best)} RESULTED_IN edges "
        f"({len(rows)} raw dx-match rows) in {time.time() - t0:.1f}s"
    )


# ── Phase 6: Revision surgeries ───────────────────────────────────────────

def phase6_revisions(src, neo_session) -> None:
    """Link each index surgery to its earliest revision surgery (if any).

    Output contract (see queries_100pct.py):
      - FOLLOWED_BY_REVISION edge between two Surgery nodes when the
        revision is also in surgeries_cohort; else properties-only
        write on the index Surgery node.
      - Edge properties: days_after (int), type ('fusion' | 'any'),
                         within_30d (bool), within_90d (bool),
                         within_2y  (bool), within_10y (bool),
                         fusion_revision (bool), any_revision (bool).
    """
    t0 = time.time()
    log("Phase 6: Revision surgeries — starting")

    # Candidate revisions: any lumbar FUSION or DECOMPRESSION anchor
    # procedure done by the same patient AFTER the index surgery,
    # capped at 10 years out.
    rows = src.fetch_dicts("""
        WITH candidates AS (
            SELECT
                sc.patient_id,
                CAST(sc.surgery_date AS VARCHAR) AS index_date_str,
                sc.surgery_date                  AS index_date,
                strptime(pr.date, '%Y%m%d')::DATE AS candidate_date,
                m2.domain
            FROM surgeries_cohort sc
            JOIN "Procedure" pr
                ON pr.patient_id = sc.patient_id
               AND pr.code_system = 'CPT'
               AND pr.date IS NOT NULL
               AND pr.date <> ''
               AND strptime(pr.date, '%Y%m%d')::DATE >  sc.surgery_date
               AND strptime(pr.date, '%Y%m%d')::DATE <= sc.surgery_date + INTERVAL 3650 DAY
            JOIN complete_cpt_map m2
                ON m2.cpt_code = pr.code
               AND m2.domain IN ('FUSION', 'DECOMPRESSION')
               AND m2.role = 'ANCHOR'
               AND m2.region IN ('LUMBAR', 'LUMBOSACRAL')
        )
        SELECT
            patient_id,
            index_date_str,
            MIN(candidate_date) AS revision_date,
            CAST(MIN(candidate_date) - index_date AS INTEGER) AS days_after,
            MAX(CASE WHEN domain = 'FUSION' THEN 1 ELSE 0 END) AS any_fusion_revision
        FROM candidates
        GROUP BY patient_id, index_date_str, index_date
    """)

    # Post-process in Python: window flags, revision_id, etc.
    def _window_flags(days):
        if days is None:
            return (False, False, False, False)
        return (days <= 30, days <= 90, days <= 730, days <= 3650)

    linked: list[dict[str, Any]] = []
    prop_only: list[dict[str, Any]] = []

    # To decide whether the target revision surgery exists as a Surgery
    # node, fetch the set of known Surgery ids once.
    known_ids: set[str] = set()
    for rec in neo_session.run("MATCH (s:Surgery) RETURN s.id AS id"):
        known_ids.add(rec["id"])

    for r in rows:
        rev_date = r.get("revision_date")
        if rev_date is None:
            continue
        # revision_date is a datetime.date from DuckDB.
        rev_date_str = rev_date.isoformat()
        revision_id = f"{r['patient_id']}_{rev_date_str}"

        fusion_rev = bool(r.get("any_fusion_revision") or 0)
        rev_type = "fusion" if fusion_rev else "any"
        within_30d, within_90d, within_2y, within_10y = _window_flags(r["days_after"])

        payload = {
            "patient_id":      r["patient_id"],
            "index_id":        f"{r['patient_id']}_{r['index_date_str']}",
            "revision_id":     revision_id,
            "revision_date":   rev_date_str,
            "days_after":      r["days_after"],
            "type":            rev_type,
            "within_30d":      within_30d,
            "within_90d":      within_90d,
            "within_2y":       within_2y,
            "within_10y":      within_10y,
            "fusion_revision": fusion_rev,
            "any_revision":    True,
        }
        if revision_id in known_ids:
            linked.append(payload)
        else:
            prop_only.append(payload)

    if linked:
        run_cypher_batched(neo_session, """
            UNWIND $batch AS row
            MATCH (s1:Surgery {id: row.index_id})
            MATCH (s2:Surgery {id: row.revision_id})
            MERGE (s1)-[rel:FOLLOWED_BY_REVISION]->(s2)
            SET rel.days_after      = row.days_after,
                rel.type            = row.type,
                rel.within_30d      = row.within_30d,
                rel.within_90d      = row.within_90d,
                rel.within_2y       = row.within_2y,
                rel.within_10y      = row.within_10y,
                rel.fusion_revision = row.fusion_revision,
                rel.any_revision    = row.any_revision
        """, linked)
    log(f"  FOLLOWED_BY_REVISION edges (Surgery→Surgery): {len(linked)}")

    if prop_only:
        run_cypher_batched(neo_session, """
            UNWIND $batch AS row
            MATCH (s:Surgery {id: row.index_id})
            SET s.revision_date           = row.revision_date,
                s.revision_days_after     = row.days_after,
                s.revision_type           = row.type,
                s.revision_within_30d     = row.within_30d,
                s.revision_within_90d     = row.within_90d,
                s.revision_within_2y      = row.within_2y,
                s.revision_within_10y     = row.within_10y,
                s.revision_is_fusion      = row.fusion_revision
        """, prop_only)
    log(f"  Revision property-only writes: {len(prop_only)}")

    log(f"Phase 6 complete in {time.time() - t0:.1f}s")


# ── Phase 7: Preoperative labs ────────────────────────────────────────────

def phase7_labs(src, neo_session) -> None:
    t0 = time.time()
    log("Phase 7: Preop labs — starting")

    rows = src.fetch_dicts("""
        WITH ranked_labs AS (
            SELECT
                sc.patient_id,
                sc.surgery_date,
                lm.lab AS lab_name,
                TRY_CAST(lr.lab_result_num_val AS DOUBLE) AS value,
                lr.units_of_measure AS units,
                CAST(sc.surgery_date - strptime(lr.date, '%Y%m%d')::DATE AS INTEGER) AS days_before,
                ROW_NUMBER() OVER (
                    PARTITION BY sc.patient_id, sc.surgery_date, lm.lab
                    ORDER BY strptime(lr.date, '%Y%m%d')::DATE DESC
                ) AS rn
            FROM surgeries_cohort sc
            JOIN "Lab_results" lr
                ON lr.patient_id = sc.patient_id
               AND lr.code_system = 'LOINC'
               AND lr.date IS NOT NULL
               AND lr.date <> ''
               AND strptime(lr.date, '%Y%m%d')::DATE <= sc.surgery_date
               AND strptime(lr.date, '%Y%m%d')::DATE >= sc.surgery_date - INTERVAL 90 DAY
               AND TRY_CAST(lr.lab_result_num_val AS DOUBLE) IS NOT NULL
            JOIN lab_lumbar_map lm
                ON lm.loinc_code = lr.code
            WHERE lm.lab NOT IN ('BMI', 'SBP', 'DBP')
        )
        SELECT
            patient_id,
            CAST(surgery_date AS VARCHAR) AS surgery_date_str,
            lab_name,
            value,
            units,
            days_before
        FROM ranked_labs
        WHERE rn = 1
    """)
    for r in rows:
        r["id"] = f"{r['patient_id']}_{r['surgery_date_str']}"
        # Scrub the potassium 9999999 sentinel.
        if r["lab_name"] == "Potassium" and r.get("value") == POTASSIUM_SENTINEL:
            r["value"] = None

    # Drop rows where value ended up None after sentinel scrubbing.
    rows = [r for r in rows if r.get("value") is not None]

    run_cypher_batched(neo_session, """
        UNWIND $batch AS row
        MATCH (s:Surgery {id: row.id})
        MATCH (l:LabTest {name: row.lab_name})
        MERGE (s)-[rel:HAD_PREOP_LAB]->(l)
        SET rel.value       = row.value,
            rel.days_before = row.days_before,
            rel.units       = row.units
    """, rows)
    log(f"Phase 7 complete: {len(rows)} HAD_PREOP_LAB edges in {time.time() - t0:.1f}s")


# ── Phase 8: Preoperative medications (from merged CSV) ───────────────────

def phase8_medications(src, neo_session) -> None:
    """Create HAD_PREOP_MED edges keyed by the merged-CSV boolean columns.

    Per med class, aggregate all preop-window columns that equal 1 on a
    given (patient_id, surgery_date) into a LIST[String] property named
    `windows`.  queries_100pct.py uses
        ANY(w IN r.windows WHERE w = '180d')
    so the LIST[String] type matters.

    A MedicationClass with no merged-CSV columns (GLP1) has zero edges.
    """
    t0 = time.time()
    log("Phase 8: Preop medications (from merged CSV) — starting")

    # Build DuckDB SQL to collect all exposure rows in one pass.
    # Pivot-style: for each class emit one row per (pid, surgery_date, class, window)
    # where the underlying bool column is truthy.
    unions: list[str] = []
    for class_name, windows in MEDICATION_CLASS_WINDOWS:
        for col, label in windows:
            unions.append(f"""
                SELECT patient_id,
                       CAST(surgery_date AS VARCHAR) AS surgery_date_str,
                       '{class_name}' AS med_class,
                       '{label}'      AS window_label
                FROM surgeries_cohort
                WHERE "{col}" IS NOT NULL
                  AND CAST("{col}" AS DOUBLE) = 1
            """)

    if not unions:
        log("  No medication class columns configured — nothing to load")
        return

    sql = " UNION ALL ".join(unions)
    raw = src.fetch_dicts(sql)

    # Aggregate windows per (pid, surgery_date, class) in Python.
    agg: dict[tuple[str, str, str], list[str]] = {}
    for r in raw:
        key = (r["patient_id"], r["surgery_date_str"], r["med_class"])
        agg.setdefault(key, []).append(r["window_label"])

    edge_rows: list[dict[str, Any]] = []
    for (pid, sdate, mclass), windows in agg.items():
        edge_rows.append({
            "id": f"{pid}_{sdate}",
            "med_class": mclass,
            "windows": sorted(set(windows)),
        })

    run_cypher_batched(neo_session, """
        UNWIND $batch AS row
        MATCH (s:Surgery {id: row.id})
        MATCH (m:MedicationClass {name: row.med_class})
        MERGE (s)-[rel:HAD_PREOP_MED]->(m)
        SET rel.windows = row.windows
    """, edge_rows)

    # Report which med classes got edges / which did not.
    classes_with_edges = {r["med_class"] for r in edge_rows}
    classes_no_edges = [
        name for name, _ in MEDICATION_CLASS_WINDOWS
        if name not in classes_with_edges
    ]
    log(f"  HAD_PREOP_MED edges: {len(edge_rows)}")
    if classes_no_edges:
        log(f"  Classes without merged-CSV columns (zero edges): {classes_no_edges}")

    log(f"Phase 8 complete in {time.time() - t0:.1f}s")


# ── Phase 9: Encounters ───────────────────────────────────────────────────

def phase9_encounters(src, neo_session) -> None:
    """Load Encounter nodes + HAD_ENCOUNTER / READMITTED_VIA edges.

    Step A  Index-surgery encounter (on surgery_date).
    Step B  Readmissions: encounters STRICTLY AFTER the surgery_date
            by same patient (unbounded window on desktop).
    Step C  Any remaining encounters for surgery patients → Patient
            node via HAD_ENCOUNTER.
    """
    t0 = time.time()
    log("Phase 9: Encounters — starting")

    # ── Step A: index-surgery encounters ─────────────────────────────
    idx_rows = src.fetch_dicts("""
        SELECT DISTINCT
            sc.patient_id,
            CAST(sc.surgery_date AS VARCHAR) AS surgery_date_str,
            pr.encounter_id,
            e.start_date AS start_date_raw,
            e.end_date   AS end_date_raw,
            e.type,
            CASE
                WHEN e.start_date IS NOT NULL AND e.start_date <> ''
                 AND e.end_date   IS NOT NULL AND e.end_date   <> ''
                THEN CAST(
                    strptime(e.end_date, '%Y%m%d')::DATE
                    - strptime(e.start_date, '%Y%m%d')::DATE
                    AS INTEGER
                )
                ELSE NULL
            END AS los_days
        FROM surgeries_cohort sc
        JOIN "Procedure" pr
            ON pr.patient_id = sc.patient_id
           AND pr.code_system = 'CPT'
           AND pr.date IS NOT NULL
           AND pr.date <> ''
           AND strptime(pr.date, '%Y%m%d')::DATE = sc.surgery_date
        JOIN cpt_lumbar_map m ON m.cpt_code = pr.code
        JOIN "Encounter" e ON e.encounter_id = pr.encounter_id
        WHERE pr.encounter_id IS NOT NULL
          AND pr.encounter_id <> ''
    """)

    def _iso(raw):
        if not raw or len(raw) != 8:
            return None
        return f"{raw[0:4]}-{raw[4:6]}-{raw[6:8]}"

    for r in idx_rows:
        r["id"] = f"{r['patient_id']}_{r['surgery_date_str']}"
        r["start_date"] = _iso(r.get("start_date_raw"))
        r["end_date"]   = _iso(r.get("end_date_raw"))

    index_enc_ids = {r["encounter_id"] for r in idx_rows if r.get("encounter_id")}

    run_cypher_batched(neo_session, """
        UNWIND $batch AS row
        MERGE (e:Encounter {encounter_id: row.encounter_id})
        SET e.start_date = CASE WHEN row.start_date IS NOT NULL
                                THEN date(row.start_date) END,
            e.end_date   = CASE WHEN row.end_date   IS NOT NULL
                                THEN date(row.end_date)   END,
            e.type       = row.type
        WITH e, row
        MATCH (s:Surgery {id: row.id})
        MERGE (s)-[:HAD_ENCOUNTER]->(e)
        SET s.los_days = row.los_days
    """, idx_rows)
    log(f"  Index encounters: {len(idx_rows)}")

    # ── Step B: readmission-style encounters (post-op, unbounded on desktop) ──
    readmit_rows = src.fetch_dicts("""
        SELECT DISTINCT
            sc.patient_id,
            CAST(sc.surgery_date AS VARCHAR) AS surgery_date_str,
            e.encounter_id,
            e.start_date AS start_date_raw,
            e.end_date   AS end_date_raw,
            e.type,
            CAST(
                strptime(e.start_date, '%Y%m%d')::DATE - sc.surgery_date
                AS INTEGER
            ) AS days_after
        FROM surgeries_cohort sc
        JOIN "Encounter" e
            ON e.patient_id = sc.patient_id
           AND e.start_date IS NOT NULL
           AND e.start_date <> ''
           AND strptime(e.start_date, '%Y%m%d')::DATE > sc.surgery_date
        WHERE e.encounter_id IS NOT NULL
          AND e.encounter_id <> ''
    """)

    # Filter out encounters already loaded as index-surgery encounters.
    readmit_rows = [r for r in readmit_rows if r["encounter_id"] not in index_enc_ids]
    for r in readmit_rows:
        r["id"] = f"{r['patient_id']}_{r['surgery_date_str']}"
        r["start_date"] = _iso(r.get("start_date_raw"))
        r["end_date"]   = _iso(r.get("end_date_raw"))

    run_cypher_batched(neo_session, """
        UNWIND $batch AS row
        MERGE (e:Encounter {encounter_id: row.encounter_id})
        SET e.start_date = CASE WHEN row.start_date IS NOT NULL
                                THEN date(row.start_date) END,
            e.end_date   = CASE WHEN row.end_date   IS NOT NULL
                                THEN date(row.end_date)   END,
            e.type       = row.type
        WITH e, row
        MATCH (s:Surgery {id: row.id})
        MERGE (s)-[rel:READMITTED_VIA]->(e)
        SET rel.days_after = row.days_after
    """, readmit_rows)
    log(f"  Readmission encounters: {len(readmit_rows)}")

    loaded_enc_ids = index_enc_ids | {
        r["encounter_id"] for r in readmit_rows if r.get("encounter_id")
    }

    # ── Step C: remaining encounters for surgery patients ────────────
    remaining_rows = src.fetch_dicts("""
        SELECT DISTINCT
            e.patient_id,
            e.encounter_id,
            e.start_date AS start_date_raw,
            e.end_date   AS end_date_raw,
            e.type
        FROM (SELECT DISTINCT patient_id FROM surgeries_cohort) sp
        JOIN "Encounter" e ON e.patient_id = sp.patient_id
        WHERE e.encounter_id IS NOT NULL
          AND e.encounter_id <> ''
    """)
    remaining_rows = [
        r for r in remaining_rows if r["encounter_id"] not in loaded_enc_ids
    ]
    for r in remaining_rows:
        r["start_date"] = _iso(r.get("start_date_raw"))
        r["end_date"]   = _iso(r.get("end_date_raw"))

    run_cypher_batched(neo_session, """
        UNWIND $batch AS row
        MERGE (e:Encounter {encounter_id: row.encounter_id})
        SET e.start_date = CASE WHEN row.start_date IS NOT NULL
                                THEN date(row.start_date) END,
            e.end_date   = CASE WHEN row.end_date   IS NOT NULL
                                THEN date(row.end_date)   END,
            e.type       = row.type
        WITH e, row
        MATCH (p:Patient {patient_id: row.patient_id})
        MERGE (p)-[:HAD_ENCOUNTER]->(e)
    """, remaining_rows)
    log(f"  Remaining patient encounters: {len(remaining_rows)}")

    log(f"Phase 9 complete in {time.time() - t0:.1f}s")


# ── Phase 10: Vital signs (6 types) ───────────────────────────────────────

def phase10_vitals(src, neo_session) -> None:
    t0 = time.time()
    log("Phase 10: Vital signs — starting")

    # Build a LOINC → VitalType CASE expression for DuckDB.
    case_fragments = "\n                ".join(
        f"WHEN '{loinc}' THEN '{name}'"
        for loinc, name in VITAL_LOINC_TO_NAME.items()
    )
    case_expr = f"CASE vs.code\n                {case_fragments}\n            END"
    loinc_in_list = ", ".join(f"'{c}'" for c in VITAL_LOINC_TO_NAME.keys())

    # ── Preop vitals: most recent reading in 90-day window ───────────
    preop_rows = src.fetch_dicts(f"""
        WITH ranked_vitals AS (
            SELECT
                sc.patient_id,
                sc.surgery_date,
                {case_expr} AS vital_name,
                TRY_CAST(vs.value AS DOUBLE) AS value,
                vs.units_of_measure AS units,
                CAST(sc.surgery_date - strptime(vs.date, '%Y%m%d')::DATE AS INTEGER) AS days_before,
                ROW_NUMBER() OVER (
                    PARTITION BY sc.patient_id, sc.surgery_date, vs.code
                    ORDER BY strptime(vs.date, '%Y%m%d')::DATE DESC
                ) AS rn
            FROM surgeries_cohort sc
            JOIN "Vital_signs" vs
                ON vs.patient_id = sc.patient_id
               AND vs.date IS NOT NULL
               AND vs.date <> ''
               AND strptime(vs.date, '%Y%m%d')::DATE <  sc.surgery_date
               AND strptime(vs.date, '%Y%m%d')::DATE >= sc.surgery_date - INTERVAL 90 DAY
            WHERE vs.code IN ({loinc_in_list})
              AND regexp_matches(vs.value, '^[0-9]+(\\.[0-9]+)?$')
        )
        SELECT
            patient_id,
            CAST(surgery_date AS VARCHAR) AS surgery_date_str,
            vital_name, value, units, days_before
        FROM ranked_vitals
        WHERE rn = 1
    """)
    for r in preop_rows:
        r["id"] = f"{r['patient_id']}_{r['surgery_date_str']}"

    run_cypher_batched(neo_session, """
        UNWIND $batch AS row
        MATCH (s:Surgery {id: row.id})
        MATCH (v:VitalType {name: row.vital_name})
        MERGE (s)-[rel:HAD_PREOP_VITAL]->(v)
        SET rel.value       = row.value,
            rel.days_before = row.days_before,
            rel.units       = row.units
    """, preop_rows)

    # Surface preop BMI/SBP/DBP onto Surgery node as convenience properties.
    run_cypher_batched(neo_session, """
        UNWIND $batch AS row
        MATCH (s:Surgery {id: row.id})
        SET s.preop_sbp = CASE WHEN row.vital_name = 'SBP'
                                THEN row.value ELSE s.preop_sbp END,
            s.preop_dbp = CASE WHEN row.vital_name = 'DBP'
                                THEN row.value ELSE s.preop_dbp END,
            s.preop_bmi = CASE WHEN row.vital_name = 'BMI'
                                THEN row.value ELSE s.preop_bmi END
    """, preop_rows)
    log(f"  HAD_PREOP_VITAL edges: {len(preop_rows)}")

    # ── Postop vitals: first reading in 30-day post-op window ────────
    postop_rows = src.fetch_dicts(f"""
        WITH ranked_vitals AS (
            SELECT
                sc.patient_id,
                sc.surgery_date,
                {case_expr} AS vital_name,
                TRY_CAST(vs.value AS DOUBLE) AS value,
                vs.units_of_measure AS units,
                CAST(strptime(vs.date, '%Y%m%d')::DATE - sc.surgery_date AS INTEGER) AS days_after,
                ROW_NUMBER() OVER (
                    PARTITION BY sc.patient_id, sc.surgery_date, vs.code
                    ORDER BY strptime(vs.date, '%Y%m%d')::DATE ASC
                ) AS rn
            FROM surgeries_cohort sc
            JOIN "Vital_signs" vs
                ON vs.patient_id = sc.patient_id
               AND vs.date IS NOT NULL
               AND vs.date <> ''
               AND strptime(vs.date, '%Y%m%d')::DATE >  sc.surgery_date
               AND strptime(vs.date, '%Y%m%d')::DATE <= sc.surgery_date + INTERVAL 30 DAY
            WHERE vs.code IN ({loinc_in_list})
              AND regexp_matches(vs.value, '^[0-9]+(\\.[0-9]+)?$')
        )
        SELECT
            patient_id,
            CAST(surgery_date AS VARCHAR) AS surgery_date_str,
            vital_name, value, units, days_after
        FROM ranked_vitals
        WHERE rn = 1
    """)
    for r in postop_rows:
        r["id"] = f"{r['patient_id']}_{r['surgery_date_str']}"

    run_cypher_batched(neo_session, """
        UNWIND $batch AS row
        MATCH (s:Surgery {id: row.id})
        MATCH (v:VitalType {name: row.vital_name})
        MERGE (s)-[rel:HAD_POSTOP_VITAL]->(v)
        SET rel.value      = row.value,
            rel.days_after = row.days_after,
            rel.units      = row.units
    """, postop_rows)
    log(f"  HAD_POSTOP_VITAL edges: {len(postop_rows)}")

    log(f"Phase 10 complete in {time.time() - t0:.1f}s")


# ── Phase 11: Surgery property enrichment ─────────────────────────────────

def phase11_surgery_properties(src, neo_session) -> None:
    """Enrich each Surgery node with ~180 merged-CSV + V4 properties.

    Reads merged_dataset.csv via pandas (already loaded into the DuckDB
    surgeries_cohort by now, but pandas handles type casting + sentinel
    scrubbing more cleanly than running the logic in SQL).
    """
    t0 = time.time()
    log("Phase 11: Surgery property enrichment — starting")

    merged_path = config.MERGED_CSV_PATH
    v4_path = config.V4_CSV_PATH

    if not os.path.exists(merged_path):
        raise FileNotFoundError(f"Merged CSV missing: {merged_path}")
    log(f"  Reading merged_dataset.csv")
    merged = pd.read_csv(merged_path, low_memory=False)

    v4 = None
    if os.path.exists(v4_path):
        log(f"  Reading supplemental_v4_variables_full.csv")
        v4 = pd.read_csv(v4_path, low_memory=False)
        # Some v4 columns already exist in the merged CSV — drop the
        # duplicates from v4 before the merge so merged takes precedence.
        dup_cols = [c for c in v4.columns
                    if c in merged.columns and c not in ("patient_id", "surgery_date")]
        if dup_cols:
            v4 = v4.drop(columns=dup_cols)
        merged = merged.merge(v4, on=["patient_id", "surgery_date"], how="left")
    else:
        log(f"  V4 CSV missing — skipping supplemental merge")

    # Build the row list.  For each row: id, plus {col: cast_value} dict.
    all_columns = [c for c in merged.columns if c not in SKIP_PROPERTY_COLUMNS]

    rows: list[dict[str, Any]] = []
    n_bad_surg_date = 0
    for rec in merged.to_dict(orient="records"):
        sdate = rec.get("surgery_date")
        if sdate is None or (isinstance(sdate, float) and pd.isna(sdate)):
            n_bad_surg_date += 1
            continue
        sdate_str = str(sdate)[:10]  # 'YYYY-MM-DD'
        props: dict[str, Any] = {}
        for col in all_columns:
            val = rec.get(col)
            cast = _cast_value(col, val)
            if cast is None:
                continue
            props[col] = cast
        if not props:
            continue
        rows.append({
            "id":   f"{rec['patient_id']}_{sdate_str}",
            "props": props,
        })
    if n_bad_surg_date:
        log(f"  Skipped {n_bad_surg_date} rows with missing surgery_date")
    log(f"  Prepared {len(rows)} surgery property updates "
        f"({len(all_columns)} columns considered)")

    run_cypher_batched(neo_session, """
        UNWIND $batch AS row
        MATCH (s:Surgery {id: row.id})
        SET s += row.props
    """, rows)

    log(f"Phase 11 complete in {time.time() - t0:.1f}s")


# ── Phase 12: Complication cascade timing ─────────────────────────────────

def phase12_complication_cascade(src, neo_session) -> None:
    """Aggregate per-(surgery, complication) timing + ICD-10 list.

    Ported (trimmed) from
      100-percent-projects/SQL-Pipeline/remote-extract-1/cascade/
      extraction_complication_timing.sql
    — the "per-(surgery, complication) first_postop_day + icd10_codes"
    portion only.  Translated from PostgreSQL to DuckDB:

      * ``NULLIF(d.date, '')::date``  →  ``strptime(d.date, '%Y%m%d')::DATE``
        (only when the column is non-null AND non-empty; DuckDB's strptime
        errors on empty input).
      * ``INTERVAL '30 days'``  →  ``INTERVAL 30 DAY``.
      * ``STRING_AGG(... '; ' ORDER BY ...)`` → DuckDB STRING_AGG syntax
        is identical but we split on ';' later in Python.
      * ``\\copy`` CSV export step is dropped — we write directly to Neo4j.
      * ``CREATE TEMP TABLE`` intermediates are unnecessary because we
        already have ``surgeries_cohort``.  We inline the logic as a
        single CTE.

    Output: enriches each existing RESULTED_IN edge with
      ``first_postop_day``  (int ≥ 0)
      ``n_dx_codes``        (int)
      ``all_icd10_codes``   (LIST[String])
    """
    t0 = time.time()
    log("Phase 12: Complication cascade timing — starting")

    rows = src.fetch_dicts(f"""
        WITH dx30 AS (
            SELECT
                sc.patient_id,
                sc.surgery_date,
                mc.subcategory,
                {ICD10_CLEAN} AS icd10_clean,
                CAST(
                    strptime(d.date, '%Y%m%d')::DATE - sc.surgery_date
                    AS INTEGER
                ) AS days_after
            FROM surgeries_cohort sc
            JOIN "Diagnosis" d
                ON d.patient_id = sc.patient_id
               AND d.code_system = 'ICD-10-CM'
               AND d.date IS NOT NULL
               AND d.date <> ''
               AND strptime(d.date, '%Y%m%d')::DATE >= sc.surgery_date
               AND strptime(d.date, '%Y%m%d')::DATE <= sc.surgery_date + INTERVAL 30 DAY
            JOIN complications_icd10_map mc
                ON {ICD10_CLEAN} LIKE (mc.icd10_code_clean || '%')
        )
        SELECT
            patient_id,
            CAST(surgery_date AS VARCHAR) AS surgery_date_str,
            subcategory,
            MIN(days_after)             AS first_postop_day,
            COUNT(DISTINCT icd10_clean) AS n_dx_codes,
            STRING_AGG(DISTINCT icd10_clean, ';' ORDER BY icd10_clean)
                AS icd10_codes_list
        FROM dx30
        GROUP BY patient_id, surgery_date, subcategory
    """)

    for r in rows:
        r["id"] = f"{r['patient_id']}_{r['surgery_date_str']}"
        codes = r.pop("icd10_codes_list", "") or ""
        r["all_icd10_codes"] = [c for c in codes.split(";") if c]

    n_written = run_cypher_batched(neo_session, """
        UNWIND $batch AS row
        MATCH (s:Surgery {id: row.id})-[rel:RESULTED_IN]->
              (c:Complication {subcategory: row.subcategory})
        SET rel.first_postop_day = row.first_postop_day,
            rel.n_dx_codes       = row.n_dx_codes,
            rel.all_icd10_codes  = row.all_icd10_codes
    """, rows)

    log(
        f"Phase 12 complete: {n_written} cascade rows written "
        f"(RESULTED_IN edge enrichments) in {time.time() - t0:.1f}s"
    )


# ── Orchestration ──────────────────────────────────────────────────────────

ALL_PHASES = {
    1:  ("Reference nodes",         phase1_reference_nodes),
    2:  ("Patient nodes",           phase2_patients),
    3:  ("Surgery nodes",           phase3_surgeries),
    4:  ("Comorbidities",           phase4_comorbidities),
    5:  ("30-day complications",    phase5_complications),
    6:  ("Revisions",               phase6_revisions),
    7:  ("Preop labs",              phase7_labs),
    8:  ("Preop medications",       phase8_medications),
    9:  ("Encounters",              phase9_encounters),
    10: ("Vital signs",             phase10_vitals),
    11: ("Surgery property merge",  phase11_surgery_properties),
    12: ("Complication cascade",    phase12_complication_cascade),
}


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Full-cohort ETL for the 100%% Lumbar Fusion knowledge graph."
        )
    )
    parser.add_argument(
        "--target",
        default="desktop_100pct",
        choices=["desktop_100pct", "desktop"],
        help="Neo4j target (default: desktop_100pct).",
    )
    parser.add_argument(
        "--phase",
        type=int,
        action="append",
        default=None,
        help="Run specific phase(s) only. Repeat for multiple, e.g. "
             "--phase 3 --phase 4. Default: all.",
    )
    parser.add_argument(
        "--merged-csv",
        default=None,
        help=f"Override merged_dataset.csv path (default: {config.MERGED_CSV_PATH}).",
    )
    return parser.parse_args()


def main() -> int:
    args = _parse_args()

    phases_to_run = sorted(args.phase) if args.phase else sorted(ALL_PHASES.keys())

    neo_cfg = config.get_neo4j_config(args.target)
    log(
        f"Connecting: DuckDB={config.DUCKDB_PATH}, "
        f"Neo4j={neo_cfg['uri']} (target={args.target})"
    )

    neo_driver = GraphDatabase.driver(
        neo_cfg["uri"], auth=(neo_cfg["user"], neo_cfg["password"])
    )

    t_start = time.time()
    log(f"Phases to run: {phases_to_run}")

    try:
        with get_source("duckdb") as src:
            # Materialize surgeries_cohort once per run (TEMP table — tied to
            # the single DuckDB connection the adapter holds).
            n = src.build_surgeries_cohort(args.merged_csv)
            log(f"surgeries_cohort materialized: {n:,} rows")

            with neo_driver.session() as neo_session:
                for p in phases_to_run:
                    if p not in ALL_PHASES:
                        log(f"Unknown phase {p} — skipping")
                        continue
                    name, func = ALL_PHASES[p]
                    log(f"── Phase {p}: {name} ───────────────────────")
                    func(src, neo_session)

        log(f"All requested phases complete in {time.time() - t_start:.1f}s")
        return 0

    except Exception as exc:
        log(f"ERROR: {type(exc).__name__}: {exc}")
        raise
    finally:
        neo_driver.close()
        log("Neo4j driver closed")


if __name__ == "__main__":
    sys.exit(main())
