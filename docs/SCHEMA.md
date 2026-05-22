# Knowledge Graph Schema

This document describes the labeled property graph (Neo4j 5.x) underlying the KG-COMP analysis of post-operative complications after elective lumbar spinal fusion. The graph represents patients, surgeries, the codes that describe them (diagnoses, comorbidities, procedures, approaches, components), the pre-operative clinical context (labs, medications), and the post-operative complication events that result. Each surgery is the central hub linking demographics, pre-operative risk factors, and downstream outcomes; the directional `Surgery -[:RESULTED_IN]-> Complication` edges form the substrate that the Layer A cascade network is projected from.

The schema shown here is scope-limited to the 10 node types and 13 edge types used in the KG-COMP paper. The parent graph in `knowledge-graph-lumbar/` additionally carries `Encounter` and `VitalType` nodes (with `HAD_ENCOUNTER`, `READMITTED_VIA`, `HAD_PREOP_VITAL`, `HAD_POSTOP_VITAL` edges) for utilization / vital-signs analyses; those are intentionally omitted below because they are not consumed by this paper.

## Diagram

```mermaid
graph TD

    %% ── Demographics ──
    Patient["Patient<br>─────────<br>patient_id<br>sex<br>race<br>ethnicity<br>year_of_birth"]

    %% ── Surgical ──
    Surgery["Surgery<br>─────────<br>id<br>surgery_date<br>cpt_list<br>los_days<br>+ V3/V4 derived props"]
    CPTCode["CPTCode<br>─────────<br>code<br>approach<br>component<br>role"]
    SurgicalApproach["SurgicalApproach<br>─────────<br>name"]
    SurgicalComponent["SurgicalComponent<br>─────────<br>name"]

    %% ── Clinical ──
    DiagnosisCode["DiagnosisCode<br>─────────<br>code"]
    Comorbidity["Comorbidity<br>─────────<br>name<br>description"]

    %% ── Outcomes ──
    Complication["Complication<br>─────────<br>subcategory<br>category<br>description"]

    %% ── Clinical Measures ──
    LabTest["LabTest<br>─────────<br>name<br>loinc_code"]
    MedicationClass["MedicationClass<br>─────────<br>name<br>rxnorm_codes"]

    %% Patient relationships
    Patient -- "HAD_SURGERY" --> Surgery
    Patient -- "DIAGNOSED_WITH<br>{date, days_before_surgery}" --> DiagnosisCode

    %% Surgery core relationships
    Surgery -- "HAS_COMORBIDITY" --> Comorbidity
    Surgery -- "RESULTED_IN<br>{days_after, first_postop_day, icd10_code, all_icd10_codes}" --> Complication
    Surgery -- "USED_PROCEDURE<br>{role}" --> CPTCode
    Surgery -- "VIA_APPROACH" --> SurgicalApproach
    Surgery -- "INCLUDED_COMPONENT" --> SurgicalComponent
    Surgery -- "FOLLOWED_BY_REVISION<br>{within_30d, within_90d, within_2y, within_10y}" --> Surgery

    %% Surgery clinical measure relationships
    Surgery -- "HAD_PREOP_LAB<br>{value, days_before, units}" --> LabTest
    Surgery -- "HAD_PREOP_MED<br>{windows}" --> MedicationClass

    %% Code mapping relationships
    DiagnosisCode -- "MAPS_TO_COMORBIDITY" --> Comorbidity
    DiagnosisCode -- "MAPS_TO_COMPLICATION" --> Complication
    Complication -- "CONTRIBUTED_CODE" --> DiagnosisCode
    CPTCode -- "BELONGS_TO" --> SurgicalApproach
    CPTCode -- "BELONGS_TO" --> SurgicalComponent

    %% Styles — Demographics blue
    style Patient fill:#4A90D9,stroke:#2C5F8A,color:#FFFFFF,stroke-width:2px

    %% Surgical — green
    style Surgery fill:#27AE60,stroke:#1E8449,color:#FFFFFF,stroke-width:2px
    style CPTCode fill:#2ECC71,stroke:#1E8449,color:#FFFFFF,stroke-width:2px
    style SurgicalApproach fill:#2ECC71,stroke:#1E8449,color:#FFFFFF,stroke-width:2px
    style SurgicalComponent fill:#2ECC71,stroke:#1E8449,color:#FFFFFF,stroke-width:2px

    %% Clinical — orange
    style DiagnosisCode fill:#E67E22,stroke:#A35B17,color:#FFFFFF,stroke-width:2px
    style Comorbidity fill:#F39C12,stroke:#A35B17,color:#FFFFFF,stroke-width:2px

    %% Outcomes — red
    style Complication fill:#E74C3C,stroke:#A93226,color:#FFFFFF,stroke-width:2px

    %% Clinical Measures — purple
    style LabTest fill:#8E44AD,stroke:#6C3483,color:#FFFFFF,stroke-width:2px
    style MedicationClass fill:#9B59B6,stroke:#6C3483,color:#FFFFFF,stroke-width:2px
```

A rendered PNG (`schema_diagram.png`) of the full schema is available in the parent `knowledge-graph-lumbar/` repo and is reproduced as Figure A1 of the Supplementary Methods.

## Node inventory

Counts are from the 100% full-cohort graph (`desktop_100pct` DBMS) sourced from DuckDB + the merged 98,839-surgery cohort table. Where the 100% counts are not separately tabulated, the 5% sample values are noted as such.

| Label             | Count (100% graph)         | Key property | Notes                                                                                  |
|-------------------|----------------------------|--------------|----------------------------------------------------------------------------------------|
| Patient           | ~82,000 (cohort-scoped)    | patient_id   | Loaded only for patients in the analytic cohort, not all 110,993 source rows.          |
| Surgery           | 98,839                     | id           | `id = {patient_id}_{surgery_date}`. Carries ~180 V3/V4 derived properties (Phase 11).  |
| DiagnosisCode     | 8,741 (5% sample value)    | code         | Normalized ICD-10 (`UPPER(TRIM(c))` with `.` removed). Pool extends modestly at 100%.  |
| Comorbidity       | 38                         | name         | Elixhauser categories (e.g. `CMR_OBESE`); fixed dictionary.                            |
| Complication      | 37                         | subcategory  | Post-operative complication categories; fixed dictionary.                              |
| CPTCode           | 54                         | code         | Lumbar-fusion CPT codes from the curated `cpt_lumbar_map`.                             |
| SurgicalApproach  | 11                         | name         | Posterior, anterior, lateral, etc.; derived from CPT mapping.                          |
| SurgicalComponent | 6                          | name         | Decompression, instrumentation, interbody, etc.; derived from CPT mapping.             |
| LabTest           | 18                         | name         | Expanded from 10 (5% graph) to 18 (100% graph) via `lab_lumbar_map`. LOINC-coded.      |
| MedicationClass   | 19                         | name         | Expanded from 4 (5% graph) to 19 (100% graph): opioids, gabapentinoids, NSAIDs, etc.   |

## Edge inventory

| Type                  | Pattern                                | Semantics                                                                                                       |
|-----------------------|----------------------------------------|-----------------------------------------------------------------------------------------------------------------|
| HAD_SURGERY           | (Patient) -> (Surgery)                 | One edge per surgery a patient underwent.                                                                       |
| DIAGNOSED_WITH        | (Patient) -> (DiagnosisCode)           | Patient ever received this ICD-10 code. Properties: `date`, `days_before_surgery`.                              |
| HAS_COMORBIDITY       | (Surgery) -> (Comorbidity)             | Elixhauser flag positive within the 365-day pre-operative lookback window.                                       |
| RESULTED_IN           | (Surgery) -> (Complication)            | Complication observed post-op. Properties: `days_after`, `first_postop_day`, `icd10_code`, `all_icd10_codes`.    |
| USED_PROCEDURE        | (Surgery) -> (CPTCode)                 | CPT billed for this surgery. Property: `role` (primary / secondary).                                            |
| VIA_APPROACH          | (Surgery) -> (SurgicalApproach)        | Surgical approach derived from CPT.                                                                             |
| INCLUDED_COMPONENT    | (Surgery) -> (SurgicalComponent)       | Surgical component derived from CPT.                                                                            |
| FOLLOWED_BY_REVISION  | (Surgery) -> (Surgery)                 | Same patient, later fusion. Properties: `within_30d`, `within_90d`, `within_2y`, `within_10y`, `fusion_revision`.|
| HAD_PREOP_LAB         | (Surgery) -> (LabTest)                 | Most-recent pre-op lab value. Properties: `value`, `days_before`, `units`.                                      |
| HAD_PREOP_MED         | (Surgery) -> (MedicationClass)         | Active pre-op medication class. Property: `windows: LIST<STRING>` (e.g. `["180d","90d","30d"]`).                |
| MAPS_TO_COMORBIDITY   | (DiagnosisCode) -> (Comorbidity)       | Static dictionary edge from `elixhauser_icd10_map`.                                                             |
| MAPS_TO_COMPLICATION  | (DiagnosisCode) -> (Complication)      | Prefix-match (`LIKE code || '%'`) from `complications_icd10_map`.                                               |
| CONTRIBUTED_CODE      | (Complication) -> (DiagnosisCode)      | Cohort-level support set: which ICD-10 codes actually fired this complication in this cohort.                   |
| BELONGS_TO            | (CPTCode) -> (SurgicalApproach \| SurgicalComponent) | Static CPT-to-approach / CPT-to-component mapping. Dual-target edge type.                            |

## Uniqueness constraints

Twelve uniqueness constraints are created at graph build time, one per node-type key, plus a composite key for the Surgery node. They are defined declaratively in `kg_construction/schema_100pct.py`.

| # | Node label         | Property         |
|---|--------------------|------------------|
| 1 | Patient            | patient_id       |
| 2 | Surgery            | id               |
| 3 | DiagnosisCode      | code             |
| 4 | Comorbidity        | name             |
| 5 | Complication       | subcategory      |
| 6 | CPTCode            | code             |
| 7 | SurgicalApproach   | name             |
| 8 | SurgicalComponent  | name             |
| 9 | LabTest            | name             |
| 10| MedicationClass    | name             |
| 11| Encounter          | encounter_id     |
| 12| VitalType          | name             |

Constraints 11 and 12 exist on the parent graph but are not exercised by this paper (no Encounter or VitalType nodes are consumed).

For the executable schema definitions — including the exact Cypher `CREATE CONSTRAINT` statements and any composite indexes — see [`kg_construction/schema_100pct.py`](../kg_construction/schema_100pct.py).
