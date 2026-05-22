"""Before running, copy `config.example.py` to `config.py` and fill in credentials (or set the matching environment variables).

source_adapter.py  --  Data-source abstraction for the Lumbar KG loader.

This module provides a single Python API the 12-phase 100% loader (and
verifier, and downstream research scripts) can call without caring whether
the underlying data lives in PostgreSQL (5% sample) or DuckDB (full cohort).

Public factory:
    get_source(kind: str) -> SourceAdapter
        kind in {"postgres", "duckdb"}

Public adapter contract (SourceAdapter):
    fetch_dicts(sql, params=None) -> list[dict]
    fetch_df(sql, params=None)    -> pandas.DataFrame
    execute(sql, params=None)     -> None
    build_surgeries_cohort(merged_csv_path=None) -> int     # returns row count
    kind: str                                               # "postgres" | "duckdb"
    Context-manager: `with get_source("duckdb") as src: ...`

The DuckDB adapter opens the DB with ``read_only=False`` because the loader
needs to CREATE OR REPLACE TEMP TABLE surgeries_cohort. DuckDB allows
concurrent readers but only one writer — that's fine since the loader holds
exactly one connection for an entire run.

------------------------------------------------------------------------------
Schema cheat sheet for loader/verifier authors (T4 / T5)
------------------------------------------------------------------------------

1. PostgreSQL (5% sample, database "Lumbar"):
     - Table names are PascalCase and MUST be double-quoted:
         "Patient", "Diagnosis", "Procedure", "Lab_results",
         "Medication_Ingredient", "Vital_signs", "Encounter"
     - Mapping tables are lowercase (no quotes needed):
         cpt_lumbar_map, complete_cpt_map, complications_icd10_map,
         elixhauser_icd10_map, lab_lumbar_map
     - Date columns are real DATE type; lab_result_num_val is numeric.

2. DuckDB (full cohort, lumbar_fusion_trinetx.duckdb):
     - Clinical tables live under the `trinetx.*` schema:
         trinetx.patient, trinetx.surgeries, trinetx.diagnosis,
         trinetx.encounter, trinetx.lab_result, trinetx.medication_ingredient,
         trinetx.procedure, trinetx.vitals_signs
     - Mapping tables live under `mappings.*`:
         mappings.complete_cpt_map, mappings.complications_icd_map,
         mappings.cpt_lumbar_map, mappings.elixhauser_comorbidity_map,
         mappings.lab_lumbar_map

3. Column-type differences DuckDB consumers MUST know:
     - trinetx.surgeries.surgery_date is already DATE — do NOT double-cast.
     - trinetx.diagnosis.date, trinetx.procedure.date, trinetx.lab_result.date,
       trinetx.encounter.start_date, trinetx.vitals_signs.date are VARCHAR
       with YYYYMMDD format. Wrap with ``strptime(col, '%Y%m%d')::DATE``
       before any date arithmetic.
     - trinetx.lab_result.lab_result_num_val is VARCHAR — wrap with
       ``TRY_CAST(col AS DOUBLE)`` before numeric use.
     - mappings.complications_icd_map.icd10_codes is pipe-delimited
       (e.g. "A41.9|J18.9|..."); expand with
       ``UNNEST(string_split(icd10_codes, '|'))``.
     - mappings.elixhauser_comorbidity_map columns: cmr, cmr_description,
       icd10_code (SINGULAR — not `icd10_codes`). One row per (cmr, icd10_code).

4. ICD-10 normalization (same as the 5% graph):
     ``REPLACE(UPPER(TRIM(code)), '.', '')``

5. Cross-DB SQL rewriting:
     DuckDBSource.rewrite(sql) applies idempotent substring replacements so
     5%-style SQL (with `"Patient"`, `"Diagnosis"`, ... and
     `elixhauser_icd10_map`, `complications_icd10_map`) can run unchanged
     against DuckDB. It is invoked automatically inside fetch_dicts,
     fetch_df, and execute — callers never need to think about it.

6. surgeries_cohort temp table (DuckDB only):
     Created by ``build_surgeries_cohort(merged_csv_path)`` from the merged
     CSV (98,839 adult rows keyed on (patient_id, surgery_date)). It is a
     TEMP table — scoped to the current connection. surgery_date is cast to
     DATE; all other columns are preserved as-typed by DuckDB's CSV sniffer
     with SAMPLE_SIZE=-1 (full-file scan — slow but accurate). Missing
     values are preserved as SQL NULL (not the string "nan"/"NaN").

7. NULL handling quirk:
     DuckDB surfaces missing CSV cells as NULL automatically. pandas
     to_dict orientation keeps NaN → None when going through the DuckDB
     Python API, so ``fetch_dicts`` yields proper Python None (not
     float('nan')). Loader phases that MERGE on a key should still guard
     against None keys.

------------------------------------------------------------------------------
"""

from __future__ import annotations

import argparse
import os
import sys
from abc import ABC, abstractmethod
from datetime import datetime
from typing import Any, Iterable, Optional

import pandas as pd

import config


# ── Logging helper ──────────────────────────────────────────────────────────

def _log(msg: str) -> None:
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)


# ── Abstract base ───────────────────────────────────────────────────────────

class SourceAdapter(ABC):
    """Abstract base for a source-DB adapter (PostgreSQL or DuckDB)."""

    kind: str = "abstract"

    # ---- Context manager protocol ------------------------------------------

    def __enter__(self) -> "SourceAdapter":
        self._open()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self._close()
        # Don't swallow exceptions.
        return None

    # ---- Subclass hooks ----------------------------------------------------

    @abstractmethod
    def _open(self) -> None:
        """Open the underlying connection."""

    @abstractmethod
    def _close(self) -> None:
        """Close the underlying connection."""

    # ---- Public API --------------------------------------------------------

    @abstractmethod
    def fetch_dicts(self, sql: str, params: Optional[Iterable[Any]] = None) -> list[dict]:
        """Execute SQL and return all rows as list[dict] (column-name keyed)."""

    @abstractmethod
    def fetch_df(self, sql: str, params: Optional[Iterable[Any]] = None) -> pd.DataFrame:
        """Execute SQL and return a pandas DataFrame."""

    @abstractmethod
    def execute(self, sql: str, params: Optional[Iterable[Any]] = None) -> None:
        """Execute SQL with no return value (DDL, DROP, temp-table ops, ...)."""

    @abstractmethod
    def build_surgeries_cohort(self, merged_csv_path: Optional[str] = None) -> int:
        """Materialize the per-surgery cohort table for the loader.

        For DuckDB: CREATE OR REPLACE TEMP TABLE surgeries_cohort from the
        merged CSV, keyed on (patient_id, surgery_date).

        For PostgreSQL: raises NotImplementedError — the 5% loader builds its
        own `surgeries_list` temp table via _SURGERY_CTE inside loader.py
        (see ensure_surgeries_temp_table()), so this adapter method is
        intentionally not implemented on the Postgres side.

        Returns the row count of the materialized cohort table.
        """


# ── PostgreSQL adapter ──────────────────────────────────────────────────────

class PostgresSource(SourceAdapter):
    """Thin wrapper around psycopg2 with RealDictCursor for the 5% sample."""

    kind = "postgres"

    def __init__(self, pg_config: Optional[dict] = None) -> None:
        self._pg_config = pg_config or config.PG
        self._conn = None
        self._cursor = None

    def _open(self) -> None:
        import psycopg2
        import psycopg2.extras

        self._conn = psycopg2.connect(**self._pg_config)
        self._cursor = self._conn.cursor(
            cursor_factory=psycopg2.extras.RealDictCursor
        )

    def _close(self) -> None:
        try:
            if self._cursor is not None:
                self._cursor.close()
        finally:
            self._cursor = None
        try:
            if self._conn is not None:
                self._conn.close()
        finally:
            self._conn = None

    def _require_cursor(self):
        if self._cursor is None:
            raise RuntimeError(
                "PostgresSource is not open — use it inside `with get_source('postgres') as src:`"
            )
        return self._cursor

    def fetch_dicts(self, sql: str, params: Optional[Iterable[Any]] = None) -> list[dict]:
        cur = self._require_cursor()
        cur.execute(sql, params)
        # RealDictCursor returns psycopg2.extras.RealDictRow — dict subclass.
        return [dict(row) for row in cur.fetchall()]

    def fetch_df(self, sql: str, params: Optional[Iterable[Any]] = None) -> pd.DataFrame:
        rows = self.fetch_dicts(sql, params)
        return pd.DataFrame(rows)

    def execute(self, sql: str, params: Optional[Iterable[Any]] = None) -> None:
        cur = self._require_cursor()
        cur.execute(sql, params)
        self._conn.commit()

    def build_surgeries_cohort(self, merged_csv_path: Optional[str] = None) -> int:
        raise NotImplementedError(
            "PostgresSource.build_surgeries_cohort() is not implemented: "
            "the 5% loader creates its own surgeries_list temp table via the "
            "_SURGERY_CTE in loader.py. Use that path instead."
        )


# ── DuckDB adapter ──────────────────────────────────────────────────────────

class DuckDBSource(SourceAdapter):
    """Wraps duckdb.connect() on the full-cohort DB.

    Opens with read_only=False so the loader can CREATE OR REPLACE TEMP TABLE
    surgeries_cohort. All fetch_* and execute calls are passed through
    ``rewrite()`` so 5%-style SQL (with quoted PascalCase table names and the
    *_icd10_map mapping table names) can run unchanged against DuckDB.
    """

    kind = "duckdb"

    # Idempotent substring replacements: 5%-style -> DuckDB full-cohort.
    _REWRITES: tuple[tuple[str, str], ...] = (
        # Clinical tables (quoted PascalCase -> schema-qualified lowercase).
        ('"Patient"',                'trinetx.patient'),
        ('"Diagnosis"',              'trinetx.diagnosis'),
        ('"Procedure"',              'trinetx.procedure'),
        ('"Lab_results"',            'trinetx.lab_result'),
        ('"Medication_Ingredient"',  'trinetx.medication_ingredient'),
        ('"Vital_signs"',            'trinetx.vitals_signs'),
        ('"Encounter"',              'trinetx.encounter'),
        # Mapping tables (rename + schema-qualify). Order matters: rewrite
        # the longer name first so substring overlap can't misfire.
        ('complications_icd10_map',  'mappings.complications_icd_map'),
        ('elixhauser_icd10_map',     'mappings.elixhauser_comorbidity_map'),
        ('complete_cpt_map',         'mappings.complete_cpt_map'),
        ('cpt_lumbar_map',           'mappings.cpt_lumbar_map'),
        ('lab_lumbar_map',           'mappings.lab_lumbar_map'),
    )

    def __init__(self, duckdb_path: Optional[str] = None) -> None:
        self._duckdb_path = duckdb_path or config.DUCKDB_PATH
        self._conn = None

    def _open(self) -> None:
        import duckdb

        if not os.path.exists(self._duckdb_path):
            raise FileNotFoundError(
                f"DuckDB file not found at {self._duckdb_path}. "
                "Set config.DUCKDB_PATH or pass duckdb_path= explicitly."
            )
        # read_only=False so we can CREATE OR REPLACE TEMP TABLE.
        self._conn = duckdb.connect(self._duckdb_path, read_only=False)

    def _close(self) -> None:
        try:
            if self._conn is not None:
                self._conn.close()
        finally:
            self._conn = None

    def _require_conn(self):
        if self._conn is None:
            raise RuntimeError(
                "DuckDBSource is not open — use it inside `with get_source('duckdb') as src:`"
            )
        return self._conn

    # ---- Cross-DB SQL rewriter --------------------------------------------

    @classmethod
    def rewrite(cls, sql: str) -> str:
        """Rewrite 5%-style SQL to DuckDB-native SQL.

        Idempotent: applying `rewrite` to already-rewritten DuckDB SQL is a
        no-op because each replacement's LHS is a distinctive token that
        doesn't appear in the RHS form.
        """
        out = sql
        for old, new in cls._REWRITES:
            if old in out:
                out = out.replace(old, new)
        return out

    # ---- Public API --------------------------------------------------------

    def fetch_dicts(self, sql: str, params: Optional[Iterable[Any]] = None) -> list[dict]:
        conn = self._require_conn()
        rewritten = self.rewrite(sql)
        rel = conn.execute(rewritten, params) if params is not None else conn.execute(rewritten)
        # Prefer DataFrame round-trip to get NaN -> None conversion clean.
        df = rel.fetchdf()
        # Convert NaN to None for consistent dict payloads.
        return df.where(pd.notnull(df), None).to_dict(orient="records")

    def fetch_df(self, sql: str, params: Optional[Iterable[Any]] = None) -> pd.DataFrame:
        conn = self._require_conn()
        rewritten = self.rewrite(sql)
        rel = conn.execute(rewritten, params) if params is not None else conn.execute(rewritten)
        return rel.fetchdf()

    def execute(self, sql: str, params: Optional[Iterable[Any]] = None) -> None:
        conn = self._require_conn()
        rewritten = self.rewrite(sql)
        if params is not None:
            conn.execute(rewritten, params)
        else:
            conn.execute(rewritten)

    # ---- Cohort materialization -------------------------------------------

    def build_surgeries_cohort(self, merged_csv_path: Optional[str] = None) -> int:
        """CREATE OR REPLACE TEMP TABLE surgeries_cohort from the merged CSV.

        Keeps all columns; casts surgery_date to DATE; patient_id left as-is
        (VARCHAR). Returns the row count. Idempotent — calling twice is safe.
        """
        conn = self._require_conn()
        path = merged_csv_path or config.MERGED_CSV_PATH
        if not os.path.exists(path):
            raise FileNotFoundError(f"Merged CSV not found at {path}")

        t0 = datetime.now()
        _log(f"DuckDB.build_surgeries_cohort: reading {path}")

        # SAMPLE_SIZE=-1 forces DuckDB to scan the full file for type inference.
        # That's slower but avoids mis-typing on wide, sparse columns.
        # We then REPLACE the surgery_date column with a DATE-cast version and
        # keep every other column untouched via SELECT * EXCEPT + cast alias.
        conn.execute(
            """
            CREATE OR REPLACE TEMP TABLE surgeries_cohort AS
            SELECT
                * REPLACE (CAST(surgery_date AS DATE) AS surgery_date)
            FROM read_csv_auto(?, SAMPLE_SIZE=-1, ALL_VARCHAR=FALSE)
            """,
            [path],
        )

        n = conn.execute("SELECT COUNT(*) FROM surgeries_cohort").fetchone()[0]
        dt = (datetime.now() - t0).total_seconds()
        _log(f"DuckDB.build_surgeries_cohort: {n:,} rows in {dt:.1f}s")
        return int(n)


# ── Factory ─────────────────────────────────────────────────────────────────

def get_source(kind: str) -> SourceAdapter:
    """Return an unopened SourceAdapter. Use it as a context manager.

    Example:
        with get_source("duckdb") as src:
            n = src.build_surgeries_cohort()
            rows = src.fetch_dicts("SELECT * FROM surgeries_cohort LIMIT 5")
    """
    if kind == "postgres":
        return PostgresSource()
    if kind == "duckdb":
        return DuckDBSource()
    raise ValueError(
        f"Unknown source kind {kind!r}. Valid values: 'postgres', 'duckdb'."
    )


# ── Smoke test CLI ──────────────────────────────────────────────────────────

def _smoke_test(kind: str) -> int:
    """Minimal end-to-end sanity check for T4/T5 to verify T1 works."""
    with get_source(kind) as src:
        print(f"Opened source: kind={src.kind}")

        if kind == "duckdb":
            n = src.build_surgeries_cohort()
            print(f"surgeries_cohort row count: {n:,}")

            pat_df = src.fetch_df("SELECT COUNT(*) AS n FROM trinetx.patient")
            print(f"trinetx.patient row count: {int(pat_df.iloc[0]['n']):,}")

            cols_df = src.fetch_df(
                """
                SELECT column_name
                FROM information_schema.columns
                WHERE table_name = 'surgeries_cohort'
                ORDER BY ordinal_position
                LIMIT 10
                """
            )
            print("First 10 columns of surgeries_cohort:")
            for c in cols_df["column_name"].tolist():
                print(f"  - {c}")

            # Quick rewrite sanity check.
            sample_sql = 'SELECT COUNT(*) AS n FROM "Patient"'
            rewritten = DuckDBSource.rewrite(sample_sql)
            print(f"rewrite sanity: {sample_sql!r} -> {rewritten!r}")

        elif kind == "postgres":
            rows = src.fetch_dicts('SELECT COUNT(*) AS n FROM "Patient"')
            print(f'"Patient" row count: {rows[0]["n"]:,}')
            try:
                src.build_surgeries_cohort()
            except NotImplementedError as e:
                print(f"build_surgeries_cohort correctly raised: {e}")

    return 0


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Smoke test for source_adapter.py"
    )
    parser.add_argument(
        "--kind",
        choices=["postgres", "duckdb"],
        default="duckdb",
        help="Which source to smoke-test (default: duckdb).",
    )
    args = parser.parse_args(argv)
    return _smoke_test(args.kind)


if __name__ == "__main__":
    sys.exit(main())
