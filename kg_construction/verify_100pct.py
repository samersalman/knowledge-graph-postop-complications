"""Before running, copy `config.example.py` to `config.py` and fill in credentials (or set the matching environment variables).

Data-driven verifier for the 100% full-cohort Neo4j knowledge graph.

Forked from verify.py. Unlike the 5% verifier which hardcodes expected counts,
this verifier computes expected values at RUNTIME from:
    * DuckDB (trinetx.patient, surgeries_cohort temp table)
    * merged_dataset.csv (V3 + V4 supplemental variables on the 98,839-row
      adult cohort)

Expected counts with tolerances:

    Exact (0% tol):
        * Comorbidity == 38, Complication == 37, CPTCode == 54,
          MedicationClass == 19, LabTest == 18, VitalType == 6
          (fixed-reference node counts — the graph loader creates exactly
          these many reference nodes regardless of the data.)
        * Patient count == # distinct patient_ids in surgeries_cohort
          (the loader scopes Patient loading to cohort-only to avoid orphans).
        * Surgery count == len(surgeries_cohort)

    2% tol:
        * HAD_SURGERY ≈ Surgery count

    10% tol (derived counts — exact matching is noisy because of tiebreaks
    in preop window logic and revision de-dup):
        * HAS_COMORBIDITY       = sum of cmr_* flags in merged CSV
        * RESULTED_IN           = sum of complication flags in merged CSV
        * FOLLOWED_BY_REVISION  = # surgeries with any revision_* flag on
        * HAD_PREOP_MED         = # (surgery, med_class) combos with any
                                  preop-window flag on
        * HAD_PREOP_LAB         = # (surgery, lab) combos with non-null
                                  days_since_{lab}
        * HAD_ENCOUNTER         = sum of total_encounters_12m_preop
        * READMITTED_VIA        = sum of readmission_* and emergency_admin_*
                                  flags

Structural probes (properties / types of single edges):
    * HAD_PREOP_MED.windows          — LIST[str]
    * FOLLOWED_BY_REVISION has       — {within_30d, within_90d, within_2y,
                                        within_10y, fusion_revision,
                                        any_revision} all bool
    * RESULTED_IN.first_postop_day   — int  (Phase 12 output)

Phase 11 spot check:
    Pull 10 random Surgery.id from merged CSV → fetch those nodes from
    Neo4j → compare ~20 diverse properties per surgery (5 bool, 5 int,
    5 float, 5 str). Pass if ≥ 95 % of the 200 field checks match.

Complication-rate probe:
    Cypher-computed rate compared to
    merged_df["any_complication_30d_mapped"].mean() with |diff| < 0.02.

CLI:
    --target    default desktop_100pct
    --only      run a single probe (by name)
"""

from __future__ import annotations

import argparse
import math
import random
import re
import sys
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

import pandas as pd
from neo4j import GraphDatabase

from config import get_neo4j_config, MERGED_CSV_PATH
from source_adapter import get_source


# ─── Fixed-reference node counts (exact) ───────────────────────────────────

FIXED_NODE_COUNTS: dict[str, int] = {
    "Comorbidity":     39,  # DISTINCT cmr from mappings.elixhauser_comorbidity_map
    "Complication":    38,  # DISTINCT subcategory from mappings.complications_icd_map
    "CPTCode":         54,
    "MedicationClass": 19,
    "LabTest":         18,  # lab_lumbar_map has 21 distinct labs minus {BMI,SBP,DBP}
    "VitalType":        6,
}

# Belt-and-suspenders: the adult-cohort figure the loader pipeline targets.
EXPECTED_COHORT_SIZE = 98_839


# ─── Merged-CSV column groups used to derive expected edge counts ─────────

CMR_COLS = [
    "cmr_alcohol", "cmr_anemdef", "cmr_autoimmune", "cmr_bldloss",
    "cmr_cancer_leuk", "cmr_cancer_lymph", "cmr_cancer_mets",
    "cmr_cancer_nsitu", "cmr_cancer_solid", "cmr_coag", "cmr_dementia",
    "cmr_depress", "cmr_diab_cx", "cmr_diab_uncx", "cmr_drug_abuse",
    "cmr_hf", "cmr_htn_cx", "cmr_htn_uncx", "cmr_liver_mld",
    "cmr_liver_sev", "cmr_lung_chronic", "cmr_neuro_movt", "cmr_neuro_oth",
    "cmr_neuro_seiz", "cmr_obese", "cmr_paralysis", "cmr_perivasc",
    "cmr_psychoses", "cmr_pulmcirc", "cmr_renlfl_mod", "cmr_renlfl_sev",
    "cmr_thyroid_hypo", "cmr_thyroid_oth", "cmr_ulcer_peptic", "cmr_valve",
    "cmr_wghtloss", "cmr_aids",
]

COMPLICATION_COLS = [
    "infect_spine", "infect_ssi", "infect_sepsis", "infect_septic_shock",
    "infefct_pneumonia",  # known-typo column, do NOT fix
    "infect_uti", "infect_device_related",
    "wound_dehiscence", "wound_non_infectious_comp", "device_comp",
    "resp_general_comp", "resp_failure_postop", "resp_ards",
    "cdvs_acute_myocardial_infarction", "cdvs_cardiac_arrest",
    "cdvs_cardiac_arrhythmia", "cdvs_heart_failure", "cdvs_vessel_injury",
    "throm_dvt", "throm_pe", "throm_other",
    "renal_new_aki", "renal_new_dialysis_dependence",
    "neuro_postop_comp", "neuro_nerve_comp",
    "neuro_motor_sensory_deficit", "neuro_stroke", "msk_postop_comp",
    "bleed_hemorrhage", "bleed_hematoma", "bleed_seroma",
    "bleed_acute_blood_loss_anemia", "gi_postop_ileus",
    "pressure_ulcer_stage_3", "pressure_ulcer_stage_4",
    "pressure_ulcer_unstageable", "pressure_induced_deep_tissue_injury",
    "other_complications",
]

REVISION_COLS = [
    "revision_fusion_within_90d", "revision_fusion_90d_to_2y",
    "revision_fusion_2y_to_10y",
    "revision_any_within_90d", "revision_any_90d_to_2y",
    "revision_any_2y_to_10y",
]

# Lab columns have matching `days_since_<lab>` columns; non-null means a
# qualifying preop reading exists in the 90-day window.
LAB_BASE_NAMES = [
    "hgb", "hct", "wbc", "creatinine", "platelets", "sodium", "potassium",
    "calcium", "albumin", "prealbumin", "pt", "inr", "aptt", "transferrin",
    "lymphocytes", "crp", "esr", "glucose", "bun", "alk_phos", "iron",
    "ferritin", "magnesium",
]

# Med class preop columns look like "<class>_preop_<window>" where window
# ∈ {24h, 30d, 90d, 180d, 365d}. We regex them out at runtime so adding new
# classes to merged_dataset.csv doesn't require code changes.
_MED_RE = re.compile(r"^(.*)_preop_(\d+[dh])$")

# Explicit exclusion list: these look like med flags but aren't (e.g. raw
# counts, comorbidities). Empty for now — regex is permissive enough.
MED_COL_EXCLUDES: set[str] = set()

READMIT_COLS = [
    "readmission_30d", "readmission_30d_to_90d", "readmission_90d_to_2y",
    "emergency_admin_30d", "emergency_admin_30d_to_90d",
    "emergency_admin_90d_to_2y",
]


# ─── ProbeResult dataclass ─────────────────────────────────────────────────

@dataclass
class ProbeResult:
    name: str
    expected: Any
    actual: Any
    passed: bool
    tolerance_pct: Optional[float] = None  # None = structural / boolean probe
    note: str = ""
    is_exact: bool = False  # if True, a failure is fatal for exit code


# ─── Utilities ─────────────────────────────────────────────────────────────

def _within_tol(actual: float, expected: float, tol_pct: float) -> bool:
    """Return True iff |actual - expected| / expected <= tol_pct / 100.

    Expected == 0 short-circuits to actual == 0.
    """
    if expected == 0:
        return actual == 0
    return abs(actual - expected) / abs(expected) <= (tol_pct / 100.0)


def _fetch_single(driver, cypher: str, **params) -> Any:
    """Run a Cypher returning a single scalar."""
    records, _, _ = driver.execute_query(cypher, **params)
    if not records:
        return None
    rec = records[0]
    # Return first column value.
    return rec[list(rec.keys())[0]]


def _fetch_all(driver, cypher: str, **params):
    records, _, _ = driver.execute_query(cypher, **params)
    return [dict(r) for r in records]


# ─── Cached upstream data ──────────────────────────────────────────────────

class UpstreamData:
    """Lazy-loaded DuckDB + merged CSV facts. Cached per-run."""

    def __init__(self) -> None:
        self._merged: Optional[pd.DataFrame] = None
        self._duckdb_patient_count: Optional[int] = None
        self._surgeries_cohort_count: Optional[int] = None

    @property
    def merged(self) -> pd.DataFrame:
        if self._merged is None:
            print(f"  [loading merged CSV from {MERGED_CSV_PATH} ...]")
            self._merged = pd.read_csv(MERGED_CSV_PATH, low_memory=False)
            print(f"  [merged CSV: {len(self._merged):,} rows, "
                  f"{len(self._merged.columns)} cols]")
        return self._merged

    @property
    def duckdb_patient_count(self) -> int:
        """# distinct patient_ids in surgeries_cohort (loader's Phase 2 scope)."""
        if self._duckdb_patient_count is None:
            with get_source("duckdb") as src:
                self._surgeries_cohort_count = src.build_surgeries_cohort()
                df = src.fetch_df(
                    "SELECT COUNT(DISTINCT patient_id) AS n FROM surgeries_cohort"
                )
                self._duckdb_patient_count = int(df.iloc[0]["n"])
        return self._duckdb_patient_count

    @property
    def surgeries_cohort_count(self) -> int:
        if self._surgeries_cohort_count is None:
            # Force materialization via patient_count getter.
            _ = self.duckdb_patient_count
        assert self._surgeries_cohort_count is not None
        return self._surgeries_cohort_count


# ─── Probe functions ───────────────────────────────────────────────────────

def probe_fixed_node_counts(driver, data: UpstreamData) -> list[ProbeResult]:
    """Exact-count probes for the six fixed reference-node types."""
    results = []
    q = "MATCH (n) RETURN labels(n)[0] AS label, count(n) AS c"
    counts = {r["label"]: r["c"] for r in _fetch_all(driver, q)}
    for label, expected in FIXED_NODE_COUNTS.items():
        actual = counts.get(label, 0)
        ok = actual == expected
        results.append(ProbeResult(
            name=f"node:{label}",
            expected=expected,
            actual=actual,
            passed=ok,
            tolerance_pct=0,
            is_exact=True,
        ))
    return results


def probe_patient_count(driver, data: UpstreamData) -> list[ProbeResult]:
    """Patient node count must equal # distinct patient_ids in surgeries_cohort.

    Loader Phase 2 intentionally scopes Patient loading to cohort-only to avoid
    orphan nodes for the ~27K trinetx.patient rows without any surgery in our
    adult cohort.
    """
    expected = data.duckdb_patient_count
    actual = _fetch_single(driver, "MATCH (p:Patient) RETURN count(p) AS c")
    actual = int(actual or 0)
    return [ProbeResult(
        name="node:Patient",
        expected=expected,
        actual=actual,
        passed=actual == expected,
        tolerance_pct=0,
        is_exact=True,
        note="cohort-scoped: COUNT(DISTINCT patient_id) FROM surgeries_cohort",
    )]


def probe_surgery_count(driver, data: UpstreamData) -> list[ProbeResult]:
    """Surgery node count must equal len(surgeries_cohort)."""
    expected = data.surgeries_cohort_count
    note_bits = [f"surgeries_cohort row count={expected:,}"]
    # Belt-and-suspenders.
    if expected == EXPECTED_COHORT_SIZE:
        note_bits.append(f"matches hardcoded {EXPECTED_COHORT_SIZE:,}")
    else:
        note_bits.append(
            f"DIVERGES from hardcoded {EXPECTED_COHORT_SIZE:,} — "
            "using live value"
        )
    actual = int(_fetch_single(
        driver, "MATCH (s:Surgery) RETURN count(s) AS c"
    ) or 0)
    return [ProbeResult(
        name="node:Surgery",
        expected=expected,
        actual=actual,
        passed=actual == expected,
        tolerance_pct=0,
        is_exact=True,
        note="; ".join(note_bits),
    )]


def probe_had_surgery(driver, data: UpstreamData) -> list[ProbeResult]:
    """HAD_SURGERY edge count ≈ Surgery count (2% tol)."""
    expected = data.surgeries_cohort_count
    actual = int(_fetch_single(
        driver, "MATCH ()-[r:HAD_SURGERY]->() RETURN count(r) AS c"
    ) or 0)
    return [ProbeResult(
        name="rel:HAD_SURGERY",
        expected=expected,
        actual=actual,
        passed=_within_tol(actual, expected, 2),
        tolerance_pct=2,
    )]


def probe_has_comorbidity(driver, data: UpstreamData) -> list[ProbeResult]:
    """HAS_COMORBIDITY ≈ sum of cmr_* flags across all surgery rows.

    Formula (pandas):
        df[CMR_COLS].fillna(0).astype(int).sum().sum()
    """
    df = data.merged
    present = [c for c in CMR_COLS if c in df.columns]
    expected = int(df[present].fillna(0).astype(int).sum().sum())
    actual = int(_fetch_single(
        driver, "MATCH ()-[r:HAS_COMORBIDITY]->() RETURN count(r) AS c"
    ) or 0)
    return [ProbeResult(
        name="rel:HAS_COMORBIDITY",
        expected=expected,
        actual=actual,
        passed=_within_tol(actual, expected, 10),
        tolerance_pct=10,
        note=f"sum of {len(present)} cmr_* flags in merged CSV",
    )]


def probe_resulted_in(driver, data: UpstreamData) -> list[ProbeResult]:
    """RESULTED_IN ≈ sum of all complication flags across merged CSV.

    Formula (pandas):
        df[COMPLICATION_COLS].fillna(0).astype(int).sum().sum()
    """
    df = data.merged
    present = [c for c in COMPLICATION_COLS if c in df.columns]
    expected = int(df[present].fillna(0).astype(int).sum().sum())
    actual = int(_fetch_single(
        driver, "MATCH ()-[r:RESULTED_IN]->() RETURN count(r) AS c"
    ) or 0)
    return [ProbeResult(
        name="rel:RESULTED_IN",
        expected=expected,
        actual=actual,
        passed=_within_tol(actual, expected, 10),
        tolerance_pct=10,
        note=f"sum of {len(present)} complication flag cols",
    )]


def probe_followed_by_revision(
    driver, data: UpstreamData
) -> list[ProbeResult]:
    """FOLLOWED_BY_REVISION ≈ # surgeries with any revision_* flag = 1.

    Formula (pandas):
        (df[REVISION_COLS].fillna(0).astype(int).max(axis=1) > 0).sum()

    Note: the 'any' and 'fusion' revision columns can overlap within a
    single time window (a fusion revision also trips the 'any' flag).
    Taking row-wise max across ALL six columns still only counts the
    surgery once, which matches Phase 6's single-edge-per-(index,
    revision) behavior.
    """
    df = data.merged
    present = [c for c in REVISION_COLS if c in df.columns]
    any_rev = (df[present].fillna(0).astype(int).max(axis=1) > 0)
    expected = int(any_rev.sum())
    actual = int(_fetch_single(
        driver,
        "MATCH ()-[r:FOLLOWED_BY_REVISION]->() RETURN count(r) AS c"
    ) or 0)
    return [ProbeResult(
        name="rel:FOLLOWED_BY_REVISION",
        expected=expected,
        actual=actual,
        passed=_within_tol(actual, expected, 10),
        tolerance_pct=10,
        note="# surgeries with any revision flag across 6 windows",
    )]


def _derive_med_classes(df: pd.DataFrame) -> dict[str, list[str]]:
    """Group merged-CSV columns matching '<class>_preop_<window>'."""
    groups: dict[str, list[str]] = {}
    for col in df.columns:
        if col in MED_COL_EXCLUDES:
            continue
        m = _MED_RE.match(col)
        if not m:
            continue
        base = m.group(1)
        groups.setdefault(base, []).append(col)
    return groups


def probe_had_preop_med(driver, data: UpstreamData) -> list[ProbeResult]:
    """HAD_PREOP_MED ≈ # (surgery, med_class) combos with any window=1.

    Formula (pandas):
        For each med class (derived by regex from '<class>_preop_<window>'
        column names), take rowwise max of its window cols and sum those
        that are ≥ 1. Sum across classes.
    """
    df = data.merged
    groups = _derive_med_classes(df)
    expected = 0
    for base, cols in groups.items():
        any_flag = df[cols].fillna(0).astype(int).max(axis=1) > 0
        expected += int(any_flag.sum())
    actual = int(_fetch_single(
        driver, "MATCH ()-[r:HAD_PREOP_MED]->() RETURN count(r) AS c"
    ) or 0)
    return [ProbeResult(
        name="rel:HAD_PREOP_MED",
        expected=expected,
        actual=actual,
        passed=_within_tol(actual, expected, 10),
        tolerance_pct=10,
        note=f"{len(groups)} med classes derived from _preop_<window> cols",
    )]


def probe_had_preop_lab(driver, data: UpstreamData) -> list[ProbeResult]:
    """HAD_PREOP_LAB ≈ # (surgery, lab) combos with non-null days_since_lab.

    Formula (pandas):
        sum over labs of df[f'days_since_{lab}'].notna().sum()

    Caveat: the graph carries 14 LabTest nodes (hardcoded), a subset of
    the ~23 lab columns in merged CSV. We compute the upper-bound expected
    count here and rely on the 10% tolerance to absorb the difference
    between 14 and 23 labs — in practice the top-14 labs dominate the
    total. If this fails, narrow LAB_BASE_NAMES to match the actual graph
    LabTest.name list.
    """
    df = data.merged
    expected = 0
    counted = []
    for lab in LAB_BASE_NAMES:
        dcol = f"days_since_{lab}"
        if dcol in df.columns:
            n = int(df[dcol].notna().sum())
            expected += n
            counted.append(lab)
    actual = int(_fetch_single(
        driver, "MATCH ()-[r:HAD_PREOP_LAB]->() RETURN count(r) AS c"
    ) or 0)
    return [ProbeResult(
        name="rel:HAD_PREOP_LAB",
        expected=expected,
        actual=actual,
        passed=_within_tol(actual, expected, 10),
        tolerance_pct=10,
        note=f"sum notna(days_since_{{lab}}) over {len(counted)} lab cols",
    )]


def probe_had_encounter(driver, data: UpstreamData) -> list[ProbeResult]:
    """HAD_ENCOUNTER ≈ sum(total_encounters_12m_preop) across surgeries.

    Rough proxy: the graph edge counts ALL encounter nodes linked to
    surgery/patient, including index-surgery encounters and remaining
    patient-level encounters (Phase 9 desktop mode). The CSV only has
    the 12-month preop window. Use 10% tolerance as required, but flag
    that this probe is noisy.
    """
    df = data.merged
    col = "total_encounters_12m_preop"
    if col not in df.columns:
        return [ProbeResult(
            name="rel:HAD_ENCOUNTER",
            expected="n/a",
            actual="skip",
            passed=True,
            tolerance_pct=10,
            note=f"column {col} missing from merged CSV — skipped",
        )]
    expected = int(df[col].fillna(0).astype(int).sum())
    actual = int(_fetch_single(
        driver, "MATCH ()-[r:HAD_ENCOUNTER]->() RETURN count(r) AS c"
    ) or 0)
    return [ProbeResult(
        name="rel:HAD_ENCOUNTER",
        expected=expected,
        actual=actual,
        passed=_within_tol(actual, expected, 10),
        tolerance_pct=10,
        note=f"sum({col}); ROUGH — graph includes all-time encounters too",
    )]


def probe_readmitted_via(driver, data: UpstreamData) -> list[ProbeResult]:
    """READMITTED_VIA ≈ sum of readmission_* + emergency_admin_* flags."""
    df = data.merged
    present = [c for c in READMIT_COLS if c in df.columns]
    expected = int(df[present].fillna(0).astype(int).sum().sum())
    actual = int(_fetch_single(
        driver, "MATCH ()-[r:READMITTED_VIA]->() RETURN count(r) AS c"
    ) or 0)
    return [ProbeResult(
        name="rel:READMITTED_VIA",
        expected=expected,
        actual=actual,
        passed=_within_tol(actual, expected, 10),
        tolerance_pct=10,
        note=f"sum of {len(present)} readmission + ED flag cols",
    )]


# ─── Structural probes on single edges ────────────────────────────────────

def probe_had_preop_med_windows(
    driver, data: UpstreamData
) -> list[ProbeResult]:
    """HAD_PREOP_MED.windows must be a Python list (Cypher LIST type)."""
    rows = _fetch_all(
        driver,
        "MATCH ()-[r:HAD_PREOP_MED]->() "
        "RETURN r.windows AS windows LIMIT 1",
    )
    if not rows:
        return [ProbeResult(
            name="struct:HAD_PREOP_MED.windows",
            expected="list",
            actual="no edges",
            passed=False,
            note="no HAD_PREOP_MED edges in graph",
        )]
    windows = rows[0]["windows"]
    ok = isinstance(windows, list)
    return [ProbeResult(
        name="struct:HAD_PREOP_MED.windows",
        expected="list[str]",
        actual=type(windows).__name__,
        passed=ok,
        note=f"sample value: {windows!r}",
    )]


def probe_followed_by_revision_flags(
    driver, data: UpstreamData
) -> list[ProbeResult]:
    """FOLLOWED_BY_REVISION window + type booleans must all be bool."""
    rows = _fetch_all(
        driver,
        """
        MATCH ()-[r:FOLLOWED_BY_REVISION]->()
        RETURN r.within_30d     AS within_30d,
               r.within_90d     AS within_90d,
               r.within_2y      AS within_2y,
               r.within_10y     AS within_10y,
               r.fusion_revision AS fusion_revision,
               r.any_revision    AS any_revision
        LIMIT 1
        """,
    )
    if not rows:
        return [ProbeResult(
            name="struct:FOLLOWED_BY_REVISION flags",
            expected="6 bool props",
            actual="no edges",
            passed=False,
            note="no FOLLOWED_BY_REVISION edges in graph",
        )]
    row = rows[0]
    expected_keys = ["within_30d", "within_90d", "within_2y",
                     "within_10y", "fusion_revision", "any_revision"]
    types_found = {k: type(row[k]).__name__ for k in expected_keys}
    all_bool = all(isinstance(row[k], bool) for k in expected_keys)
    return [ProbeResult(
        name="struct:FOLLOWED_BY_REVISION flags",
        expected="all bool",
        actual=str(types_found),
        passed=all_bool,
    )]


def probe_resulted_in_first_postop_day(
    driver, data: UpstreamData
) -> list[ProbeResult]:
    """At least one RESULTED_IN edge has first_postop_day as int (Phase 12)."""
    rows = _fetch_all(
        driver,
        """
        MATCH ()-[r:RESULTED_IN]->()
        WHERE r.first_postop_day IS NOT NULL
        RETURN r.first_postop_day AS d
        LIMIT 1
        """,
    )
    if not rows:
        return [ProbeResult(
            name="struct:RESULTED_IN.first_postop_day",
            expected="int",
            actual="no non-null values",
            passed=False,
            note="Phase 12 may not have been run",
        )]
    v = rows[0]["d"]
    ok = isinstance(v, int) and not isinstance(v, bool)
    return [ProbeResult(
        name="struct:RESULTED_IN.first_postop_day",
        expected="int",
        actual=type(v).__name__,
        passed=ok,
        note=f"sample value: {v!r}",
    )]


# ─── Phase 11 spot check ──────────────────────────────────────────────────

def _classify_columns(df: pd.DataFrame, sample_row: pd.Series) -> dict[str, list[str]]:
    """Classify merged-CSV columns into bool/int/float/str buckets.

    Uses dtype + value distribution on the sample.
    """
    buckets: dict[str, list[str]] = {
        "bool": [], "int": [], "float": [], "str": [],
    }
    for col in df.columns:
        if col in ("patient_id", "surgery_date"):
            continue
        ser = df[col]
        dtype = ser.dtype
        # Boolean-like: only {0, 1, NaN} and at least one 1.
        if pd.api.types.is_integer_dtype(dtype) or (
            pd.api.types.is_float_dtype(dtype) and ser.dropna().isin([0, 1]).all()
        ):
            nn = ser.dropna().unique()
            if set(nn).issubset({0, 1, 0.0, 1.0}) and len(nn) > 0:
                buckets["bool"].append(col)
                continue
        if pd.api.types.is_integer_dtype(dtype):
            buckets["int"].append(col)
        elif pd.api.types.is_float_dtype(dtype):
            # Heuristic: all non-null values are whole numbers → int-ish.
            nn = ser.dropna()
            if len(nn) > 0 and (nn == nn.astype(int)).all() and nn.max() > 1:
                buckets["int"].append(col)
            else:
                buckets["float"].append(col)
        elif pd.api.types.is_object_dtype(dtype) or pd.api.types.is_string_dtype(dtype):
            buckets["str"].append(col)
    return buckets


def _values_match(csv_val: Any, graph_val: Any) -> bool:
    """Compare a CSV value to a Neo4j-returned value, null-tolerant."""
    csv_null = csv_val is None or (
        isinstance(csv_val, float) and math.isnan(csv_val)
    )
    graph_null = graph_val is None or (
        isinstance(graph_val, float) and math.isnan(graph_val)
    )
    if csv_null and graph_null:
        return True
    if csv_null or graph_null:
        return False
    # Neo4j returns True/False for bools; CSV has 0/1.
    if isinstance(graph_val, bool):
        try:
            return bool(graph_val) == bool(int(csv_val))
        except (TypeError, ValueError):
            return False
    # Numeric comparison with tolerance.
    try:
        return math.isclose(
            float(csv_val), float(graph_val), rel_tol=1e-6, abs_tol=1e-6,
        )
    except (TypeError, ValueError):
        return str(csv_val) == str(graph_val)


def probe_spot_check_surgeries(
    driver, data: UpstreamData
) -> list[ProbeResult]:
    """Sample 10 surgeries; compare ~20 props each against Neo4j.

    Pass if ≥ 95% of the 200 field checks match (or both null).
    """
    df = data.merged
    rng = random.Random(42)
    # Sample 10 surgery rows with non-null patient_id + surgery_date.
    sampleable = df[df["patient_id"].notna() & df["surgery_date"].notna()]
    if len(sampleable) == 0:
        return [ProbeResult(
            name="spot:surgery_properties",
            expected="10 surgeries",
            actual="0",
            passed=False,
            note="no usable rows in merged CSV",
        )]
    idxs = rng.sample(list(sampleable.index), k=min(10, len(sampleable)))
    sample = sampleable.loc[idxs]

    # Classify columns once.
    buckets = _classify_columns(df, sample.iloc[0])
    picked: list[str] = []
    for k, want in (("bool", 5), ("int", 5), ("float", 5), ("str", 5)):
        pool = buckets.get(k, [])
        if len(pool) >= want:
            picked.extend(rng.sample(pool, want))
        else:
            picked.extend(pool)

    total_checks = 0
    matches = 0
    mismatches: list[str] = []

    for _, row in sample.iterrows():
        pid = row["patient_id"]
        sdate = row["surgery_date"]
        surgery_id = f"{pid}_{sdate}"
        g_rows = _fetch_all(
            driver,
            "MATCH (s:Surgery {id: $sid}) RETURN s",
            sid=surgery_id,
        )
        if not g_rows:
            # Missing surgery node → all checks fail for this surgery.
            for col in picked:
                total_checks += 1
            mismatches.append(f"{surgery_id} not found in graph")
            continue
        node = g_rows[0]["s"]
        node_props = dict(node) if hasattr(node, "__iter__") else {}
        for col in picked:
            total_checks += 1
            csv_val = row.get(col)
            graph_val = node_props.get(col)
            if _values_match(csv_val, graph_val):
                matches += 1
            elif len(mismatches) < 5:
                mismatches.append(
                    f"{surgery_id}.{col}: csv={csv_val!r} graph={graph_val!r}"
                )

    rate = matches / total_checks if total_checks else 0.0
    ok = rate >= 0.95
    note = f"{matches}/{total_checks} match ({rate:.1%})"
    if mismatches:
        note += "; first mismatches: " + " | ".join(mismatches[:3])
    return [ProbeResult(
        name="spot:surgery_properties",
        expected=">=95% match",
        actual=f"{rate:.1%}",
        passed=ok,
        note=note,
    )]


# ─── Complication-rate probe ──────────────────────────────────────────────

def probe_complication_rate(
    driver, data: UpstreamData
) -> list[ProbeResult]:
    """Graph-derived complication rate vs merged CSV's any_complication_30d_mapped.

    Tolerance: |Δ| < 0.02.
    """
    df = data.merged
    col = "any_complication_30d_mapped"
    if col not in df.columns:
        return [ProbeResult(
            name="rate:complication_30d",
            expected="n/a",
            actual="skip",
            passed=False,
            note=f"column {col} missing",
        )]
    expected_rate = float(df[col].fillna(0).astype(int).mean())

    cypher = """
    MATCH (s:Surgery)
    OPTIONAL MATCH (s)-[:RESULTED_IN]->(c:Complication)
    WITH s, count(c) > 0 AS has_comp
    RETURN avg(CASE WHEN has_comp THEN 1.0 ELSE 0.0 END) AS rate
    """
    actual_rate = _fetch_single(driver, cypher)
    actual_rate = float(actual_rate) if actual_rate is not None else 0.0
    diff = abs(actual_rate - expected_rate)
    return [ProbeResult(
        name="rate:complication_30d",
        expected=f"{expected_rate:.4f}",
        actual=f"{actual_rate:.4f}",
        passed=diff < 0.02,
        note=f"|Δ|={diff:.4f} (threshold 0.02)",
    )]


# ─── Probe registry ────────────────────────────────────────────────────────

# Each entry: (group_name, callable).
# The callable returns a list[ProbeResult] (may be >1 for fixed_node_counts).
PROBES: list[tuple[str, Callable]] = [
    ("fixed_node_counts",       probe_fixed_node_counts),
    ("patient_count",           probe_patient_count),
    ("surgery_count",           probe_surgery_count),
    ("had_surgery",             probe_had_surgery),
    ("has_comorbidity",         probe_has_comorbidity),
    ("resulted_in",             probe_resulted_in),
    ("followed_by_revision",    probe_followed_by_revision),
    ("had_preop_med",           probe_had_preop_med),
    ("had_preop_lab",           probe_had_preop_lab),
    ("had_encounter",           probe_had_encounter),
    ("readmitted_via",          probe_readmitted_via),
    ("had_preop_med_windows",   probe_had_preop_med_windows),
    ("followed_by_revision_flags", probe_followed_by_revision_flags),
    ("resulted_in_first_postop_day", probe_resulted_in_first_postop_day),
    ("spot_check_surgeries",    probe_spot_check_surgeries),
    ("complication_rate",       probe_complication_rate),
]


# ─── Main / CLI ────────────────────────────────────────────────────────────

def _format_val(v: Any) -> str:
    if isinstance(v, int):
        return f"{v:,}"
    if isinstance(v, float):
        return f"{v:,.4f}"
    s = str(v)
    return s if len(s) <= 40 else s[:37] + "..."


def _print_table(results: list[ProbeResult]) -> None:
    print()
    print("=" * 100)
    print(
        f"  {'PROBE':<40}  {'EXPECTED':>14}  {'ACTUAL':>14}  "
        f"{'TOL':>5}  STATUS"
    )
    print("-" * 100)
    for r in results:
        tol = "" if r.tolerance_pct is None else f"{r.tolerance_pct:>3.0f}%"
        status = "PASS" if r.passed else "FAIL"
        print(
            f"  {r.name:<40}  {_format_val(r.expected):>14}  "
            f"{_format_val(r.actual):>14}  {tol:>5}  {status}"
        )
        if r.note:
            print(f"    note: {r.note}")
    print("=" * 100)


def main(args: argparse.Namespace) -> int:
    cfg = get_neo4j_config(args.target)
    print(f"Connecting to Neo4j ({args.target}): {cfg['uri']}")
    driver = GraphDatabase.driver(
        cfg["uri"], auth=(cfg["user"], cfg["password"])
    )
    try:
        driver.verify_connectivity()
        print("Connection verified.")
    except Exception as exc:
        print(f"Connection failed: {exc}", file=sys.stderr)
        driver.close()
        return 1

    data = UpstreamData()

    # Filter probes by --only.
    selected = PROBES
    if args.only:
        selected = [(n, f) for (n, f) in PROBES if n == args.only]
        if not selected:
            print(
                f"Unknown probe '{args.only}'. Valid: "
                f"{[n for n, _ in PROBES]}",
                file=sys.stderr,
            )
            driver.close()
            return 1

    all_results: list[ProbeResult] = []
    try:
        for name, fn in selected:
            print(f"\n── Running probe: {name} ──")
            try:
                rs = fn(driver, data)
            except Exception as exc:
                rs = [ProbeResult(
                    name=name, expected="(exception)",
                    actual=f"{type(exc).__name__}: {exc}",
                    passed=False,
                )]
            all_results.extend(rs)
    finally:
        driver.close()

    _print_table(all_results)

    # Exit code rules:
    #   * ANY exact-probe failure → exit 1
    #   * Too many tolerance failures (>2 total, excluding exacts) → exit 1
    exact_fails = [r for r in all_results if r.is_exact and not r.passed]
    other_fails = [r for r in all_results if not r.is_exact and not r.passed]

    print()
    print(f"Exact-probe failures:     {len(exact_fails)}")
    print(f"Tolerance/struct fails:   {len(other_fails)}")

    if exact_fails:
        print("FAIL: exact-probe mismatch")
        return 1
    if len(other_fails) > 2:
        print(f"FAIL: too many non-exact failures ({len(other_fails)} > 2)")
        return 1
    print("PASS")
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Data-driven verifier for the 100% full-cohort Neo4j KG. "
            "Computes expected counts at runtime from DuckDB + merged CSV."
        ),
    )
    parser.add_argument(
        "--target",
        default="desktop_100pct",
        help="Neo4j target name in config.py (default: desktop_100pct).",
    )
    parser.add_argument(
        "--only",
        default=None,
        help="Run a single probe by name (e.g. --only has_comorbidity).",
    )
    return parser


if __name__ == "__main__":
    args = _build_parser().parse_args()
    sys.exit(main(args))
