"""Connection settings template.

Copy this file to `config.py` (which is gitignored) and fill in your
environment. The recommended way to supply secrets is via environment
variables, not by editing this file in place.

Required environment variables
------------------------------
NEO4J_PASSWORD
    Password for the Neo4j database that will hold the constructed
    knowledge graph. Set this even if you are using the Neo4j default
    user — the loader will refuse to connect without it.

DUCKDB_PATH or MERGED_CSV_PATH
    Path to your cohort data source. At least one of these must be set
    for the ETL pipeline to find input rows. If both are set, the
    loader will prefer DUCKDB_PATH.

Optional environment variables
------------------------------
PG_PASSWORD
    Password for an optional PostgreSQL source. Only required if you
    choose `--source postgres` for the loader; the DuckDB / CSV path
    is the default and does not need this variable.

V4_CSV_PATH
    Path to an optional supplemental CSV (e.g., derived risk-composite
    variables computed outside the main extract). Leave unset if you
    do not have this file; the loader will skip the Phase 11 property
    enrichment that depends on it.

Single Neo4j target
-------------------
This template ships with a single Neo4j target (`desktop_100pct`)
pointing at a local Neo4j 5.x instance. The full repository historically
supported additional targets (a 5%-sample DBMS on port 7687 and an
Aura cloud instance); those have been removed from this template
because the published methodology operates on the full cohort only.
If you need additional targets, add them to `_NEO4J_TARGETS` below.
"""

import argparse
import os
from pathlib import Path


# ── PostgreSQL (optional alternative source) ────────────────────────────────
PG = {
    "host": os.environ.get("PG_HOST", "localhost"),
    "port": int(os.environ.get("PG_PORT", "5432")),
    "dbname": os.environ.get("PG_DBNAME", "Lumbar"),
    "user": os.environ.get("PG_USER", "postgres"),
    "password": os.environ.get("PG_PASSWORD"),
}


# ── DuckDB / CSV (default cohort source) ────────────────────────────────────
# Both default to None so that the loader fails fast with a clear error
# rather than silently reading from a stale hardcoded path. Set the
# environment variable for whichever source you intend to use.
DUCKDB_PATH = os.environ.get("DUCKDB_PATH")
MERGED_CSV_PATH = os.environ.get("MERGED_CSV_PATH")
V4_CSV_PATH = os.environ.get("V4_CSV_PATH")


# ── Neo4j targets ───────────────────────────────────────────────────────────
NEO4J_DESKTOP_100PCT = {
    "uri": os.environ.get("NEO4J_URI", "bolt://localhost:7687"),
    "user": os.environ.get("NEO4J_USER", "neo4j"),
    "password": os.environ.get("NEO4J_PASSWORD"),
}


_NEO4J_TARGETS = {
    "desktop_100pct": NEO4J_DESKTOP_100PCT,
}


def get_neo4j_config(target: str = "desktop_100pct") -> dict:
    """Return Neo4j connection dict for the given target.

    Raises ValueError if the target is unknown, and RuntimeError if the
    selected target has no password (i.e., NEO4J_PASSWORD is unset).
    """
    if target not in _NEO4J_TARGETS:
        raise ValueError(
            f"Unknown Neo4j target '{target}'. Valid: {list(_NEO4J_TARGETS)}"
        )
    cfg = _NEO4J_TARGETS[target]
    if not cfg.get("password"):
        raise RuntimeError(
            f"Neo4j target '{target}' has no password. "
            "Set the NEO4J_PASSWORD environment variable before running."
        )
    return cfg


def add_target_arg(parser=None):
    """Add --target argument to an argparse parser."""
    if parser is None:
        parser = argparse.ArgumentParser()
    parser.add_argument(
        "--target",
        choices=list(_NEO4J_TARGETS),
        default="desktop_100pct",
        help="Neo4j target. Only 'desktop_100pct' is shipped in the public release.",
    )
    return parser


def add_source_arg(parser=None):
    """Add --source argument for choosing the source dataset/DB."""
    if parser is None:
        parser = argparse.ArgumentParser()
    parser.add_argument(
        "--source",
        choices=["postgres", "duckdb"],
        default="duckdb",
        help="Data source: 'duckdb' (default; reads DUCKDB_PATH) or 'postgres'.",
    )
    return parser
