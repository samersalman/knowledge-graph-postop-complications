"""Before running, copy `config.example.py` to `config.py` and fill in credentials (or set the matching environment variables).

Discovery Cypher queries against the 100% full-cohort lumbar fusion KG.

Port of queries.py adapted for the larger DBMS at bolt://localhost:7688
(target: desktop_100pct). Key differences vs the 5% version:

    * Tighter variable-length paths (bounded {1,3} at most).
    * LIMIT clauses added defensively on any RETURN that could explode.
    * Per-query 300 s timeout via tx.timeout.
    * Revision window boolean flags on FOLLOWED_BY_REVISION
      (within_30d / within_90d / within_2y / within_10y, plus
      fusion_revision / any_revision type flags).
    * HAD_PREOP_MED.windows is now a LIST[String] — use
      ANY(w IN r.windows WHERE w = '180d') instead of equality.
    * MedicationClass has 19 classes; LabTest has 14; VitalType has 6.
    * Surgery nodes carry ~180 merged_dataset.csv (V3/V4) properties.

Output format (banners / pretty-printed DataFrames) matches queries.py so
5%- and 100%-graph reports are directly comparable.
"""

import argparse
import time

import pandas as pd
from neo4j import GraphDatabase

from config import add_target_arg, get_neo4j_config

# Per-query timeout in milliseconds (used via tx.timeout).
QUERY_TIMEOUT_MS = 300_000


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _run_read(driver, cypher, params=None, timeout_ms=QUERY_TIMEOUT_MS):
    """Run a read-only Cypher statement inside a bounded transaction.

    Uses session.execute_read + tx.timeout so the query is capped at
    `timeout_ms` ms on the server. Returns a list[dict] of records.
    """
    params = params or {}

    def _work(tx):
        tx.timeout = timeout_ms
        result = tx.run(cypher, **params)
        return [dict(r) for r in result]

    with driver.session() as session:
        return session.execute_read(_work)


def _run_read_paths(driver, cypher, params=None, timeout_ms=QUERY_TIMEOUT_MS):
    """Same as _run_read but returns raw records so paths can be introspected."""
    params = params or {}

    def _work(tx):
        tx.timeout = timeout_ms
        result = tx.run(cypher, **params)
        # Materialize path relationships into plain dicts while we still hold tx.
        rows = []
        for record in result:
            path = record["path"]
            for rel in path.relationships:
                rows.append(
                    {
                        "start": dict(rel.start_node),
                        "rel": rel.type,
                        "end": dict(rel.end_node),
                    }
                )
        return rows

    with driver.session() as session:
        return session.execute_read(_work)


# ---------------------------------------------------------------------------
# Query functions
# ---------------------------------------------------------------------------


def comorbidity_cooccurrence(driver):
    """1. Comorbidity co-occurrence network."""
    cypher = """
    MATCH (s:Surgery)-[:HAS_COMORBIDITY]->(c1:Comorbidity),
          (s)-[:HAS_COMORBIDITY]->(c2:Comorbidity)
    WHERE elementId(c1) < elementId(c2)
    RETURN c1.name AS cmr1,
           c2.name AS cmr2,
           count(s) AS shared_surgeries
    ORDER BY shared_surgeries DESC
    LIMIT 20
    """
    return _run_read(driver, cypher)


def comorbidity_complication_pathways(driver):
    """2. Comorbidity -> Complication pathways (top 30 edges)."""
    cypher = """
    MATCH (cmr:Comorbidity)<-[:HAS_COMORBIDITY]-(s:Surgery)-[:RESULTED_IN]->(comp:Complication)
    WITH cmr.name AS comorbidity,
         comp.subcategory AS complication,
         count(DISTINCT s) AS affected
    RETURN comorbidity, complication, affected
    ORDER BY affected DESC
    LIMIT 30
    """
    return _run_read(driver, cypher)


def complication_cooccurrence(driver):
    """3. Complication co-occurrence (cascade detection)."""
    cypher = """
    MATCH (s:Surgery)-[:RESULTED_IN]->(c1:Complication),
          (s)-[:RESULTED_IN]->(c2:Complication)
    WHERE elementId(c1) < elementId(c2)
    RETURN c1.subcategory AS comp1,
           c2.subcategory AS comp2,
           count(s) AS co_occurrence
    ORDER BY co_occurrence DESC
    LIMIT 20
    """
    return _run_read(driver, cypher)


def approach_comorbidity_revision(driver):
    """4. Approach + comorbidity -> 90-day revision rate.

    Uses the new FOLLOWED_BY_REVISION.within_90d boolean rather than
    computing the window in Python. Requires >=25 surgeries per cell
    (stricter than the 5% graph's >=10) to survive the larger N.
    """
    cypher = """
    MATCH (s:Surgery)-[:VIA_APPROACH]->(a:SurgicalApproach),
          (s)-[:HAS_COMORBIDITY]->(cmr:Comorbidity)
    OPTIONAL MATCH (s)-[r:FOLLOWED_BY_REVISION]->(rev:Surgery)
      WHERE r.within_90d = true
    WITH a.name AS approach,
         cmr.name AS comorbidity,
         count(DISTINCT s) AS total,
         count(DISTINCT rev) AS revisions_90d
    WHERE total >= 25
    RETURN approach,
           comorbidity,
           total,
           revisions_90d,
           round(revisions_90d * 100.0 / total, 2) AS revision_pct_90d
    ORDER BY revision_pct_90d DESC
    LIMIT 20
    """
    return _run_read(driver, cypher)


def patient_similarity(driver):
    """5. Patient similarity (shared comorbidity profile).

    Bumps the shared-comorbidity threshold to >=8 because the 100% graph
    has ~25x more patient pairs than the 5% version.
    """
    cypher = """
    MATCH (p1:Patient)-[:HAD_SURGERY]->(s1:Surgery)-[:HAS_COMORBIDITY]->(c:Comorbidity)
          <-[:HAS_COMORBIDITY]-(s2:Surgery)<-[:HAD_SURGERY]-(p2:Patient)
    WHERE elementId(p1) < elementId(p2)
    WITH p1, p2, count(DISTINCT c) AS shared
    WHERE shared >= 8
    RETURN p1.patient_id AS patient_a,
           p2.patient_id AS patient_b,
           shared
    ORDER BY shared DESC
    LIMIT 20
    """
    return _run_read(driver, cypher)


def high_risk_subgroups(driver):
    """6. High-risk subgroups (>=2 complications) crossed with preop meds.

    Uses the new HAD_PREOP_MED.windows LIST property — filters to
    medications with a 180d exposure window. If the loader emits
    `windows` as a scalar string rather than LIST[String], this
    query will return 0 rows (see top-of-file note for T4 loader).
    """
    cypher = """
    MATCH (s:Surgery)-[:HAS_COMORBIDITY]->(cmr:Comorbidity),
          (s)-[:RESULTED_IN]->(comp:Complication)
    OPTIONAL MATCH (s)-[hm:HAD_PREOP_MED]->(med:MedicationClass)
      WHERE ANY(w IN hm.windows WHERE w = '180d')
    WITH s,
         collect(DISTINCT cmr.name) AS comorbidities,
         collect(DISTINCT comp.subcategory) AS complications,
         collect(DISTINCT med.name) AS preop_meds_180d
    WHERE size(complications) >= 2
    RETURN comorbidities,
           complications,
           preop_meds_180d,
           count(s) AS surgeries
    ORDER BY surgeries DESC
    LIMIT 20
    """
    return _run_read(driver, cypher)


def patient_subgraph(driver, patient_id):
    """7. Single-patient visual subgraph, bounded to 1..3 hops.

    The 5% version used [*1..2]; at 100% we allow one more hop to reach
    Comorbidity / Complication nodes via Surgery, but cap there to avoid
    path explosion. LIMIT 200 rels on the return.
    """
    cypher = """
    MATCH path = (p:Patient)-[*1..3]->(n)
    WHERE p.patient_id = $pid
    RETURN path
    LIMIT 200
    """
    return _run_read_paths(driver, cypher, params={"pid": patient_id})


def readmission_pathways(driver):
    """8. Readmission pathways — comorbidities associated with readmissions."""
    cypher = """
    MATCH (s:Surgery)-[r:READMITTED_VIA]->(e:Encounter),
          (s)-[:HAS_COMORBIDITY]->(c:Comorbidity)
    WITH c.name AS comorbidity,
         count(DISTINCT s) AS readmitted_surgeries,
         collect(DISTINCT e.type) AS readmission_types,
         avg(r.days_after) AS avg_days_to_readmission
    WHERE readmitted_surgeries >= 20
    RETURN comorbidity,
           readmitted_surgeries,
           readmission_types,
           round(avg_days_to_readmission, 1) AS avg_days
    ORDER BY readmitted_surgeries DESC
    LIMIT 20
    """
    return _run_read(driver, cypher)


def vitals_vs_complications(driver):
    """9. Preop vitals (BMI/SBP/DBP) vs 30-day complication rates.

    Limits the vital set to the three classic cardiometabolic vitals
    even though the 100% graph also has temperature / heart_rate /
    respiratory_rate — those don't fit the clinical category logic
    below. Output schema matches the 5% query.
    """
    cypher = """
    MATCH (s:Surgery)-[v:HAD_PREOP_VITAL]->(vt:VitalType)
    WHERE vt.name IN ['BMI', 'SBP', 'DBP']
    OPTIONAL MATCH (s)-[:RESULTED_IN]->(c:Complication)
    WITH s,
         vt.name AS vital,
         v.value AS val,
         count(DISTINCT c) > 0 AS had_complication
    WITH vital,
         CASE
             WHEN vital = 'BMI' AND val >= 30 THEN 'Obese (>=30)'
             WHEN vital = 'BMI' AND val >= 25 THEN 'Overweight (25-30)'
             WHEN vital = 'BMI' THEN 'Normal (<25)'
             WHEN vital = 'SBP' AND val >= 140 THEN 'Hypertensive (>=140)'
             WHEN vital = 'SBP' THEN 'Normal (<140)'
             WHEN vital = 'DBP' AND val >= 90 THEN 'Hypertensive (>=90)'
             WHEN vital = 'DBP' THEN 'Normal (<90)'
         END AS category,
         had_complication
    WHERE category IS NOT NULL
    WITH vital,
         category,
         count(*) AS total_surgeries,
         sum(CASE WHEN had_complication THEN 1 ELSE 0 END) AS complicated
    RETURN vital,
           category,
           total_surgeries,
           complicated,
           round(complicated * 100.0 / total_surgeries, 2) AS complication_pct
    ORDER BY vital, complication_pct DESC
    LIMIT 50
    """
    return _run_read(driver, cypher)


# ---------------------------------------------------------------------------
# Query registry and CLI plumbing
# ---------------------------------------------------------------------------

QUERIES = [
    ("1. Comorbidity Co-occurrence Network", comorbidity_cooccurrence),
    ("2. Comorbidity -> Complication Pathways", comorbidity_complication_pathways),
    ("3. Complication Co-occurrence (Cascade Detection)", complication_cooccurrence),
    ("4. Approach + Comorbidity -> 90-Day Revision Rate", approach_comorbidity_revision),
    ("5. Patient Similarity (Shared Comorbidity Profile)", patient_similarity),
    ("6. High-Risk Subgroups (>=2 Complications) + Preop Meds", high_risk_subgroups),
    ("7. Readmission Pathways", readmission_pathways),
    ("8. Vitals vs Complication Rates", vitals_vs_complications),
]


def _print_results(title, rows, elapsed_s=None):
    """Print a titled DataFrame table with optional timing banner."""
    print(f"\n{'=' * 70}")
    print(f"  {title}")
    if elapsed_s is not None:
        print(f"  (runtime: {elapsed_s:.2f} s, rows: {len(rows)})")
    print(f"{'=' * 70}")
    if rows:
        df = pd.DataFrame(rows)
        # pandas can truncate long lists; widen display.
        with pd.option_context("display.max_colwidth", 120, "display.width", 200):
            print(df.to_string(index=False))
    else:
        print("  (no results)")
    print()


def _run_one(driver, idx, title, func):
    """Run a single registered query with banner + timing."""
    print(f"\n>>> Running query {idx}: {title}")
    start = time.perf_counter()
    try:
        rows = func(driver)
    except Exception as exc:
        elapsed = time.perf_counter() - start
        print(
            f"  ! Query {idx} failed after {elapsed:.2f} s: "
            f"{type(exc).__name__}: {exc}"
        )
        return
    elapsed = time.perf_counter() - start
    _print_results(title, rows, elapsed_s=elapsed)


def run_all(driver, patient_id=None):
    """Run all 9 queries and pretty-print results."""
    for idx, (title, func) in enumerate(QUERIES, start=1):
        _run_one(driver, idx, title, func)

    # Query 9 (patient subgraph) is parameterized — only run if --patient-id given.
    if patient_id is not None:
        print(f"\n>>> Running query 9: Patient Subgraph (patient_id={patient_id})")
        start = time.perf_counter()
        try:
            rows = patient_subgraph(driver, patient_id)
        except Exception as exc:
            elapsed = time.perf_counter() - start
            print(
                f"  ! Query 9 failed after {elapsed:.2f} s: "
                f"{type(exc).__name__}: {exc}"
            )
            return
        elapsed = time.perf_counter() - start
        _print_results(
            f"9. Patient Subgraph (patient_id={patient_id})",
            rows,
            elapsed_s=elapsed,
        )
    else:
        print("\n  [Query 9 skipped -- pass --patient-id to inspect a single patient]\n")


def run_single(driver, query_num, patient_id=None):
    """Run exactly one query (1-based) and print results."""
    if query_num == 9:
        if patient_id is None:
            print(
                "Query 9 (patient subgraph) requires --patient-id. Aborting.",
                flush=True,
            )
            return
        print(f"\n>>> Running query 9: Patient Subgraph (patient_id={patient_id})")
        start = time.perf_counter()
        try:
            rows = patient_subgraph(driver, patient_id)
        except Exception as exc:
            elapsed = time.perf_counter() - start
            print(
                f"  ! Query 9 failed after {elapsed:.2f} s: "
                f"{type(exc).__name__}: {exc}"
            )
            return
        elapsed = time.perf_counter() - start
        _print_results(
            f"9. Patient Subgraph (patient_id={patient_id})",
            rows,
            elapsed_s=elapsed,
        )
        return

    if not 1 <= query_num <= len(QUERIES):
        raise ValueError(
            f"--query must be between 1 and 9 (got {query_num})."
        )
    title, func = QUERIES[query_num - 1]
    _run_one(driver, query_num, title, func)


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Run discovery Cypher queries against the 100%% full-cohort "
            "lumbar fusion KG."
        )
    )
    add_target_arg(parser)
    # Override the default target: this script is for the 100% DBMS.
    parser.set_defaults(target="desktop_100pct")
    parser.add_argument(
        "--query",
        type=int,
        default=None,
        help="Run only query N (1..9). Omit to run all.",
    )
    parser.add_argument(
        "--patient-id",
        default=None,
        help="Patient ID for query 9 (single-patient subgraph).",
    )
    args = parser.parse_args()

    cfg = get_neo4j_config(args.target)
    driver = GraphDatabase.driver(cfg["uri"], auth=(cfg["user"], cfg["password"]))

    try:
        driver.verify_connectivity()
        print(f"Connected to Neo4j ({args.target}) at {cfg['uri']}.")
        if args.query is not None:
            run_single(driver, args.query, patient_id=args.patient_id)
        else:
            run_all(driver, patient_id=args.patient_id)
    finally:
        driver.close()


if __name__ == "__main__":
    main()
