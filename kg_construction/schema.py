"""Constraint DDL for the 5%-sample lumbar fusion Neo4j knowledge graph.

Defines the 12 uniqueness constraints (one per labeled node type) and exposes
``CONSTRAINTS`` / ``create_constraints(driver)`` for reuse. The 100% loader's
``schema_100pct.py`` imports both symbols so the two graphs share an identical
constraint footprint.

Before running, copy ``config.example.py`` to ``config.py`` and fill in
credentials (or set the matching environment variables).
"""

import argparse
import sys

from neo4j import GraphDatabase

from config import add_target_arg, get_neo4j_config

# Each tuple: (constraint_name, cypher_statement)
CONSTRAINTS = [
    (
        "patient_id",
        "CREATE CONSTRAINT patient_id IF NOT EXISTS "
        "FOR (p:Patient) REQUIRE p.patient_id IS UNIQUE",
    ),
    (
        "surgery_id",
        "CREATE CONSTRAINT surgery_id IF NOT EXISTS "
        "FOR (s:Surgery) REQUIRE s.id IS UNIQUE",
    ),
    (
        "dx_code",
        "CREATE CONSTRAINT dx_code IF NOT EXISTS "
        "FOR (d:DiagnosisCode) REQUIRE d.code IS UNIQUE",
    ),
    (
        "cmr_name",
        "CREATE CONSTRAINT cmr_name IF NOT EXISTS "
        "FOR (c:Comorbidity) REQUIRE c.name IS UNIQUE",
    ),
    (
        "comp_sub",
        "CREATE CONSTRAINT comp_sub IF NOT EXISTS "
        "FOR (c:Complication) REQUIRE c.subcategory IS UNIQUE",
    ),
    (
        "cpt",
        "CREATE CONSTRAINT cpt IF NOT EXISTS "
        "FOR (c:CPTCode) REQUIRE c.code IS UNIQUE",
    ),
    (
        "approach",
        "CREATE CONSTRAINT approach IF NOT EXISTS "
        "FOR (a:SurgicalApproach) REQUIRE a.name IS UNIQUE",
    ),
    (
        "component",
        "CREATE CONSTRAINT component IF NOT EXISTS "
        "FOR (c:SurgicalComponent) REQUIRE c.name IS UNIQUE",
    ),
    (
        "lab",
        "CREATE CONSTRAINT lab IF NOT EXISTS "
        "FOR (l:LabTest) REQUIRE l.name IS UNIQUE",
    ),
    (
        "med",
        "CREATE CONSTRAINT med IF NOT EXISTS "
        "FOR (m:MedicationClass) REQUIRE m.name IS UNIQUE",
    ),
    (
        "encounter_id",
        "CREATE CONSTRAINT encounter_id IF NOT EXISTS "
        "FOR (e:Encounter) REQUIRE e.encounter_id IS UNIQUE",
    ),
    (
        "vital_type",
        "CREATE CONSTRAINT vital_type IF NOT EXISTS "
        "FOR (v:VitalType) REQUIRE v.name IS UNIQUE",
    ),
]


def create_constraints(driver):
    """Run all constraint statements against Neo4j."""
    total = len(CONSTRAINTS)
    for i, (name, cypher) in enumerate(CONSTRAINTS, 1):
        print(f"[{i}/{total}] Creating constraint: {name} ...", end=" ")
        try:
            driver.execute_query(cypher)
            print("OK")
        except Exception as exc:
            print(f"FAILED — {exc}")

    print(f"\nDone. {total} constraint statements executed.")


def main():
    parser = argparse.ArgumentParser(
        description="Create Neo4j constraints for the lumbar fusion knowledge graph."
    )
    add_target_arg(parser)
    args = parser.parse_args()

    cfg = get_neo4j_config(args.target)
    print(f"Connecting to Neo4j ({args.target}): {cfg['uri']}")

    driver = GraphDatabase.driver(cfg["uri"], auth=(cfg["user"], cfg["password"]))

    try:
        driver.verify_connectivity()
        print("Connection verified.\n")
        create_constraints(driver)
    except Exception as exc:
        print(f"Connection failed: {exc}", file=sys.stderr)
        sys.exit(1)
    finally:
        driver.close()
        print("Driver closed.")


if __name__ == "__main__":
    main()
