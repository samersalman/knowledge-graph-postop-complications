# Complication Ranks — Composite Gateway-Centrality Score

Reference for the **"AKI: rank 13/38"** line on slide 12 (*"Layer C: AKI is a bridge"*) of `AKI_V2_Presentation.pptx`. Lists every complication in the cascade network with its rank, score, and gateway/bridge/terminal classification.

---

## What the rank means

Every post-operative complication in the cascade graph (`CompNode` / `PRECEDES`) is scored on a **Composite Gateway-Centrality Score** — an equally-weighted average of three min-max normalized metrics:

```
composite_gateway_score = mean( pagerank_norm, betweenness_norm, polarity_norm )
```

- **Rank 1** = most central node in the cascade network (top gateway / most-trafficked intermediary).
- **Rank 38** = least central node (rare, peripheral, low-traffic).
- **Higher score = more important to the cascade**, not "worse for the patient." A high-mortality complication (e.g. cardiac arrest, ARDS) can rank low here because it is rare and sits at the end of a chain rather than spawning others.

Source: `aki_study/scripts/14_centrality.py` lines 180–191.

## The three components

| Metric | What it captures | High value means |
|---|---|---|
| **PageRank** | Overall importance in the directed `PRECEDES` graph — a node is important if important nodes point to it. | Central to cascade flow (weighted by who points at it). |
| **Betweenness** | How often a node lies on the shortest path between two other complications. | Acts as a conduit — removing it breaks many cascade paths. |
| **Gateway Polarity** | `out_degree / (in_degree + out_degree)` on weighted edges. | **1.0** = pure gateway (only initiates), **0.5** = bridge (receives and propagates), **0.0** = pure terminal (only receives). |

**Polarity bands used in `14_centrality.py`:**

- **Gateway**: polarity > 0.6 → initiates downstream cascades.
- **Bridge**: 0.4 ≤ polarity ≤ 0.6 → receives upstream risk AND propagates it.
- **Terminal**: polarity < 0.4 → endpoint; receives cascade but rarely starts new chains.

---

## Full ranked table (all 38 complications)

| Rank | Complication | Category | N | PageRank | Betweenness | Polarity | Class | Composite |
|---:|---|---|---:|---:|---:|---:|---|---:|
| 1 | bleed_acute_blood_loss_anemia | Bleed | 16,720 | 1.844 | 8.98 | 0.753 | Gateway | **0.7839** |
| 2 | neuro_motor_sensory_deficit | Neurologic | 6,498 | 2.262 | 15.00 | 0.411 | Bridge | **0.7792** |
| 3 | neuro_postop_comp | Neurologic | 7,971 | 1.419 | 12.50 | 0.661 | Gateway | **0.7436** |
| 4 | msk_postop_comp | Musculoskeletal | 12,155 | 1.744 | 9.02 | 0.657 | Gateway | **0.7128** |
| 5 | cdvs_cardiac_arrhythmia | Cardiovascular | 8,124 | 1.659 | 9.99 | 0.627 | Gateway | **0.7039** |
| 6 | infect_UTI | Infectious | 3,688 | 1.916 | 14.19 | 0.322 | Terminal | **0.6561** |
| 7 | resp_failure_postop | Respiratory | 2,649 | 1.237 | 10.06 | 0.548 | Bridge | **0.5947** |
| 8 | infect_spine | Infectious | 2,541 | 1.532 | 8.00 | 0.530 | Bridge | **0.5829** |
| 9 | infect_sepsis | Infectious | 1,389 | 1.439 | 12.55 | 0.369 | Terminal | **0.5749** |
| 10 | cdvs_heart_failure | Cardiovascular | 3,770 | 1.124 | 8.98 | 0.574 | Bridge | **0.5690** |
| 11 | wound_dehiscence | Wound | 1,814 | 2.013 | 10.88 | 0.258 | Terminal | **0.5587** |
| 12 | infect_SSI | Infectious | 2,620 | 2.385 | 6.70 | 0.305 | Terminal | **0.5500** |
| **13** | **renal_new_AKI** | **Renal** | **3,696** | **1.426** | **6.13** | **0.529** | **Bridge** | **0.5245** |
| 14 | other_complications | other | 1,351 | 1.537 | 10.03 | 0.301 | Terminal | **0.4933** |
| 15 | device_comp | Device | 4,951 | 0.729 | 3.77 | 0.685 | Gateway | **0.4590** |
| 16 | infefct_pneumonia | Infectious | 1,326 | 0.934 | 9.99 | 0.386 | Terminal | **0.4515** |
| 17 | cdvs_acute_myocardial_infarction | Cardiovascular | 803 | 0.533 | 9.08 | 0.473 | Bridge | **0.4220** |
| 18 | throm_DVT | Thromboembolic | 1,836 | 1.123 | 4.91 | 0.409 | Bridge | **0.3805** |
| 19 | resp_general_comp | Respiratory | 894 | 0.510 | 4.76 | 0.538 | Bridge | **0.3607** |
| 20 | throm_PE | Thromboembolic | 1,250 | 0.807 | 3.98 | 0.454 | Bridge | **0.3384** |
| 21 | infect_device_related | Infectious | 834 | 1.271 | 5.63 | 0.239 | Terminal | **0.3182** |
| 22 | gi_postop_ileus | Gastrointestinal | 1,057 | 0.424 | 3.03 | 0.524 | Bridge | **0.3010** |
| 23 | neuro_nerve_comp | Neurologic | 1,839 | 0.520 | 1.94 | 0.451 | Bridge | **0.2479** |
| 24 | neuro_stroke | Neurologic | 654 | 0.448 | 2.68 | 0.438 | Bridge | **0.2456** |
| 25 | bleed_seroma | Bleed | 865 | 0.936 | 2.71 | 0.284 | Terminal | **0.2294** |
| 26 | throm_other | Thromboembolic | 467 | 0.689 | 3.89 | 0.284 | Terminal | **0.2180** |
| 27 | cdvs_cardiac_arrest | Cardiovascular | 118 | 0.200 | 0.22 | 0.546 | Bridge | **0.2178** |
| 28 | bleed_hematoma | Bleed | 634 | 0.582 | 1.16 | 0.407 | Bridge | **0.2140** |
| 29 | renal_new_dialysis_dependence | Renal | 185 | 0.218 | 0.03 | 0.519 | Bridge | **0.1998** |
| 30 | infect_septic_shock | Infectious | 254 | 0.474 | 2.97 | 0.334 | Terminal | **0.1946** |
| 31 | wound_non_infectious_comp | Wound | 629 | 0.848 | 0.61 | 0.263 | Terminal | **0.1567** |
| 32 | bleed_hemorrhage | Bleed | 204 | 0.314 | 0.89 | 0.379 | Terminal | **0.1507** |
| 33 | pressure_ulcer_stage_3 | Pressure Injury | 72 | 0.302 | 3.88 | 0.254 | Terminal | **0.1418** |
| 34 | cdvs_vessel_injury | Cardiovascular | 335 | 0.293 | 0.38 | 0.362 | Terminal | **0.1260** |
| 35 | resp_ARDS | Respiratory | 49 | 0.207 | 0.19 | 0.380 | Terminal | **0.1194** |
| 36 | pressure_ulcer_stage_4 | Pressure Injury | 26 | 0.187 | 0.60 | 0.265 | Terminal | **0.0579** |
| 37 | pressure_ulcer_unstageable | Pressure Injury | 83 | 0.253 | 1.63 | 0.201 | Terminal | **0.0527** |
| 38 | pressure_induced_deep_tissue_injury | Pressure Injury | 18 | 0.184 | 0.04 | 0.190 | Terminal | **0.0001** |

*Betweenness values are on the script's raw scale (not normalized); polarity is raw `out/(in+out)`; composite is averaged after min-max normalization of all three.*

---

## AKI spotlight (rank 13 / 38)

- **Composite score**: 0.5245 — mid-pack, clearly behind the top-tier gateways (rank 1 = 0.7839) but well above the terminal cluster.
- **Gateway polarity 0.5286** → **bridge**: in-degree 2,018, out-degree 2,263. AKI receives roughly as much upstream cascade as it propagates.
- **Upstream inflow**: dominated by `bleed_acute_blood_loss_anemia` (rank 1) and `cdvs_cardiac_arrhythmia` (rank 5).
- **Downstream outflow**: propagates to `infect_sepsis`, `infefct_pneumonia`, `infect_SSI`, `infect_device_related`.
- **Narrative on slide 12**: reframes AKI from a *renal endpoint* to a *critical propagation node* — treating AKI aggressively may break several downstream infection cascades, not just preserve renal function.

---

## Tier interpretation

- **Top 5 gateways (ranks 1–5)** — bleed, neuro, MSK, and arrhythmia complications. High volume, high out-degree, initiate most cascades. Intervention targets with the largest downstream payoff.
- **Middle tier (ranks 6–20)** — mix of bridges (AKI, resp_failure, heart_failure, DVT) and high-volume terminals (UTI, sepsis, SSI, pneumonia). Bridges are where a single well-placed intervention can short-circuit multi-step cascades.
- **Bottom tier (ranks 21–38)** — rare or endpoint complications (ARDS, cardiac_arrest, dialysis_dependence, pressure injuries). Severe clinically, but low cascade centrality because they terminate chains rather than propagate them.

---

## Source

- Script: `aki_study/scripts/14_centrality.py` — formula at lines 180–191, polarity bands at lines 251–268.
- Data: `aki_study/centrality_table.csv` (38 rows, ranked).
- Slide: `aki_study/presentation/AKI_V2_Presentation.pptx`, slide 12 ("Layer C: AKI is a bridge").
