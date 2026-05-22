# Reproduction Guide

Three recipes are supported, in increasing order of effort and prerequisites. Recipe 1 requires only Python and the snapshot CSVs that ship with this repo and regenerates the subset of figures (and the presentation deck) whose inputs are committed under `data/`. Recipes 2 and 3 require Neo4j and your own EHR data and are intended for groups validating the methodology on an independent cohort — including the figures and tables that depend on the anchor-regression and component-validation outputs of the upstream V2 pipeline.

All paths below are relative to the repo root.

---

## Recipe 1 — Regenerate snapshot-backed figures from `data/` (no database required)

The aggregated outputs of the V2 pipeline that are stable enough to ship — centrality table, layer-A directed edge list and node list, community assignments, AKI ego-subgraph paths, cascade modifiers, and the cohort summary — are committed under `data/`. The build scripts whose inputs are limited to that snapshot run with no Neo4j or EHR access.

```bash
# 1. Create and activate a virtual environment
python -m venv .venv
source .venv/bin/activate     # Windows: .venv\Scripts\activate

# 2. Install pinned dependencies
pip install -r requirements.txt

# 3. Regenerate the snapshot-backed artifacts
python analysis/build_figure_1.py          # KG schematic (no CSV inputs)
python analysis/build_figure_2.py          # Network topology (layer_a_*.csv + centrality_table.csv)
python analysis/build_presentation.py      # Reframed deck (centrality_table.csv)
```

Figure PNGs land in `figures/` and the deck under `analysis/` (or its configured output folder). Each script is self-contained — it imports only from `data/` and writes only to its output folder, so the builders above can be run individually or in any order.

**What's NOT regenerable from this snapshot.** The following scripts depend on intermediate CSVs that are NOT committed to `data/` because they are the direct output of upstream statistical-validation scripts (V2 scripts 12–17 in `aki_study/`, which are outside the scope of this repo):

- `analysis/build_figure_3.py` — requires `source_anchor_adjusted_lr.csv`, `sink_anchor_adjusted_lr.csv`, `table3.csv` (anchor-adjusted logistic-regression outputs).
- `analysis/build_figure_4.py` — requires `all_components_validation.csv` (150 Bonferroni-significant cascade-validation rows).
- `analysis/build_table_1.py` — requires `table1_demographics.csv` (cohort demographic crosstab).
- `analysis/build_table_2.py` — requires `all_components_summary.json` (initiator/bridge/terminal counts).
- `analysis/build_table_3.py` — requires anchor LR and Fisher CSVs (`source_anchor_adjusted_lr.csv`, `source_anchor_fisher.csv`, `sink_anchor_adjusted_lr.csv`, `sink_anchor_fisher.csv`, `table3.csv`).
- `analysis/build_table_4.py`, `build_table_5.py`, `build_table_6.py` — all require `all_components_validation.csv` plus `all_components_summary.json`.

These artifacts are reproducible only by running the upstream V2 pipeline against an EHR-backed knowledge graph; if you have access to a comparable cohort, follow Recipes 2 and 3 to regenerate them. Otherwise the pre-built PNGs and DOCX files committed alongside `analysis/` are the reference renders used in the paper.

---

## Recipe 2 — Rebuild the graph from your own EHR data

This recipe reconstructs the knowledge graph end-to-end on an independent EHR extract. It is the path to take if you want to validate the cascade-discovery methodology against your own cohort.

### Prerequisites

- **Neo4j Desktop 5.x** with the APOC plugin installed and enabled. The 100% cohort DBMS in our setup is configured with heap 8 G and pagecache 4 G (`dbms.memory.heap.max_size=8G`, `dbms.memory.pagecache.size=4G`).
- **Python 3.11.**
- **An EHR source.** Either:
  - a DuckDB database with `trinetx.*` tables matching our column conventions, or
  - a PostgreSQL database with the equivalent schema.
  Both sources must expose patient, diagnosis, procedure, lab, medication, and encounter tables consistent with the conventions documented in [`docs/SCHEMA.md`](SCHEMA.md).

### Steps

```bash
# 1. Copy the config template and fill in your env vars
cp config.example.py config.py
# edit config.py — set NEO4J_URI, NEO4J_PASSWORD, DUCKDB_PATH or PG_* vars

# 2. Create the 12 uniqueness constraints on a fresh DBMS
python kg_construction/schema_100pct.py --target desktop_100pct

# 3. Run the 12-phase ETL (cohort temp table -> patient -> diagnosis -> comorbidity ->
#    complication -> CPT/approach/component -> revision edges -> labs -> meds ->
#    encounters -> Phase 11 V3/V4 derived properties -> Phase 12 complication enrichment)
python kg_construction/loader_100pct.py --target desktop_100pct --source duckdb

# 4. Validate the graph against runtime-computed expected counts
python kg_construction/verify_100pct.py --target desktop_100pct
```

**Expected wall time:** approximately 27 minutes on the full 110K-patient cohort, on a workstation with the heap/pagecache settings above and an SSD-backed Neo4j data directory.

The loader is idempotent on a fresh DBMS and per-phase resumable: pass `--phase N` to (re)run a single phase. Verifier output reports counts side-by-side with expected values and a tolerance band (exact for dictionary nodes, 2% for code-mapped relationships, 10% for derived properties); a clean run reports zero out-of-tolerance rows.

---

## Recipe 3 — Rerun the statistical validation

After Recipe 2 has populated the graph, the discovery and statistical-validation layers run on top of the same DBMS.

```bash
# 1. Run the 25 discovery queries (community detection, centrality, cascade
#    discovery, AKI ego subgraph, cascade modifiers) and write the DOCX report
python kg_construction/discovery_queries_100pct_v2.py --target desktop_100pct

# 2. Cross-check the v5 figures/tables against the regenerated data/ snapshots
python analysis/verify_v5.py
```

`discovery_queries_100pct_v2.py` writes a `.docx` of the 25-query results to its own `output/` folder; `verify_v5.py` reads `data/centrality_table.csv`, `data/community_assignments.csv`, and the cohort summary, and prints a verification report — every figure and table in the paper should be reproducible from these snapshots alone.

---

## Troubleshooting

### Neo4j port conflict (`ServiceUnavailable: Failed to establish connection`)

The parent `knowledge-graph-lumbar/` repo uses **two** DBMSes that both default to `bolt://localhost:7687`. Only one can bind at a time. If you also have the 5% sample DBMS configured, stop it first via Neo4j Desktop (or change the 100% DBMS to a non-default port like `bolt://localhost:7688` in its `neo4j.conf` and update `config.py` accordingly).

### `ModuleNotFoundError: No module named 'neo4j'` (or pandas, scipy, …)

You forgot to activate the virtual environment. Run:

```bash
source .venv/bin/activate     # macOS/Linux
.venv\Scripts\activate        # Windows
```

and confirm `which python` (or `where python` on Windows) points inside `.venv/`. If the venv is missing entirely, re-run step 1 of Recipe 1 first.
