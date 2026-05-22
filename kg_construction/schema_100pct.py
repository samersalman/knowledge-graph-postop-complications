"""Before running, copy `config.example.py` to `config.py` and fill in credentials (or set the matching environment variables).

Create Neo4j constraints on the 100% full-cohort DBMS (lumbar_100pct_kg, port 7688).

Applies the same 12 uniqueness constraints as the 5% graph; idempotent.
"""

import argparse
import sys

from neo4j import GraphDatabase

from config import get_neo4j_config
from schema import CONSTRAINTS, create_constraints


def main():
    parser = argparse.ArgumentParser(
        description="Create Neo4j constraints on the 100% full-cohort DBMS."
    )
    parser.add_argument(
        "--target",
        choices=["desktop_100pct", "desktop"],
        default="desktop_100pct",
        help="Neo4j target (default: desktop_100pct)",
    )
    args = parser.parse_args()

    cfg = get_neo4j_config(args.target)
    print(f"Connecting to Neo4j ({args.target}): {cfg['uri']}")

    driver = GraphDatabase.driver(cfg["uri"], auth=(cfg["user"], cfg["password"]))
    try:
        driver.verify_connectivity()
        print("Connection verified.\n")
        create_constraints(driver)
        print(f"\nTotal constraints defined: {len(CONSTRAINTS)}")
    except Exception as exc:
        print(f"Connection failed: {exc}", file=sys.stderr)
        sys.exit(1)
    finally:
        driver.close()
        print("Driver closed.")


if __name__ == "__main__":
    main()
