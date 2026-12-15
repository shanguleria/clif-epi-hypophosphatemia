# clif-epi-hypophosphatemia

Epidemiology of hypophosphatemia in adults receiving continuous renal replacement therapy (CRRT) in the ICU, built on CLIF.

## Objective

Describe the incidence and timing of hypophosphatemia (< 2.5 mg/dL) and severe hypophosphatemia
(< 1.5 mg/dL) after CRRT start, the characteristics of patients who develop it, phosphate repletion,
and clinical outcomes (IMV after CRRT start, VFD-28, extubation, tracheostomy, ICU LOS, in-hospital
mortality). The pipeline is **descriptive**. Python steps build a one-row-per-patient analytic
dataset, and R steps produce the descriptive tables and models.

## Required CLIF tables and fields

CLIF spec version: **3.0** (unreleased). Table and vocabulary names are pinned to branch `3.0` at
commit `3ee2e02` of `Common-Longitudinal-ICU-data-Format/CLIF` (`clif_spec_ref` in
`config/definitions.yaml`). CLIF 3.0 values are lowercase snake_case.

Used by `01_cohort`:

| Table | Fields | Categorical values used |
|---|---|---|
| `hospitalization` | `patient_id`, `hospitalization_id`, `admission_dttm`, `discharge_dttm`, `age_at_admission`, `discharge_category` | |
| `adt` | `hospitalization_id`, `in_dttm`, `out_dttm`, `location_category` | `location_category = icu`; `procedural`, `radiology` bridge ICU rows |
| `renal_replacement_therapy` | `hospitalization_id`, `recorded_dttm`, `mode_category` | `mode_category` ∈ {`cvvh`, `cvvhd`, `cvvhdf`}; `avvh` in the sensitivity cohort |
| `labs` | `hospitalization_id`, `lab_category`, `lab_value_numeric`, `reference_unit`, `lab_collect_dttm`, `lab_specimen_category` | `lab_category = phosphate`, `lab_specimen_category = plasma_blood` |

Added by `02_covariates` (demographics, body size, comorbidity; CRRT, medications and fluids;
severity; respiratory):

| Table | Fields | Categorical values used |
|---|---|---|
| `patient` | `patient_id`, `sex_category`, `race_category`, `ethnicity_category` | reported as is |
| `vitals` | `hospitalization_id`, `recorded_dttm`, `vital_category`, `vital_value` | `weight_kg`, `height_cm`, `map`, `spo2` |
| `hospital_diagnosis` | `hospitalization_id`, `diagnosis_code`, `diagnosis_code_format`, `poa_present` | `diagnosis_code_format = ICD10CM`, `poa_present = 1` |
| `renal_replacement_therapy` | adds `dialysate_flow_rate`, `pre_filter_replacement_fluid_rate`, `post_filter_replacement_fluid_rate` | dose = their sum ÷ weight |
| `medication_admin_continuous` | `hospitalization_id`, `admin_dttm`, `med_category`, `med_dose`, `med_dose_unit`, `mar_action_group` | `tpn`, `insulin_regular`, `albuterol`; vasopressors `norepinephrine`, `epinephrine`, `phenylephrine`, `dopamine`, `vasopressin`, `angiotensin_ii`; `mar_action_group` ∈ {`administered`, `not_administered`} |
| `medication_admin_intermittent` | `hospitalization_id`, `admin_dttm`, `med_category`, `med_group`, `med_route_category`, `med_dose`, `med_dose_unit`, `mar_action_group` | `tpn`, `insulin_*` (9 categories), `med_group = phosphate_repletion` (routes `iv`, `enteral`); steroids `hydrocortisone`, `dexamethasone`, `methylprednisolone`, `prednisone`, `prednisolone` (routes `iv`, `im`, `enteral`); `albuterol`, `levalbuterol` |
| `input` | `hospitalization_id`, `recorded_dttm`, `input_category`, `input_volume` | `enteral_nutrition`; all categories for fluid balance |
| `output` | `hospitalization_id`, `recorded_dttm`, `output_category`, `output_value`, `output_unit` | all rows in `mL` for fluid balance |
| `labs` | as in 01 | `creatinine` and `albumin` (`plasma_blood`), `bilirubin_total`, `inr`, `po2_arterial` |
| `mcs` *(optional)* | `hospitalization_id`, `recorded_dttm`, `support_category` | `support_category = ecmo`. A site without this table gets ECMO as missing |
| `respiratory_support` | `hospitalization_id`, `recorded_dttm`, `device_name`, `device_category`, `mode_name`, `mode_category`, `tracheostomy`, `fio2_set`, `lpm_set`, `peep_set`, `tidal_volume_set`, `resp_rate_set`, `resp_rate_obs`, `pressure_support_set`, `peak_inspiratory_pressure_set` | `device_category` ∈ {`imv`, `nippv`, `nasal_cannula`, `room_air`, `trach_collar`, `t_piece`}; `mode_category` ∈ {`acvc`, `simv`, `pressure_control`, `prvc`, `aprv`, `volume_support`, `ps_or_cpap`} |

`03_outcomes` reads `labs` (plasma `phosphate`, as in 01) and `medication_admin_intermittent`
(`med_group = phosphate_repletion`, as in 02), plus 02's respiratory waterfall, and adds:

| Table | Fields | Categorical values used |
|---|---|---|
| `airway` *(optional)* | `hospitalization_id`, `placed_dttm`, `airway_category` | `airway_category = trach`. A site without this table takes trach times from `respiratory_support.tracheostomy` |

In-hospital death is `hospitalization.discharge_category` ∈ {`expired`, `hospice`}, timed at `discharge_dttm`. A second
death time, the last `vitals` row with a value (any category), is carried for sensitivity analysis.

**Respiratory waterfall.** `code/resp_waterfall.py` is a DuckDB port of clifpy 0.4.9's
`process_resp_support_waterfall` (forward fill only), because clifpy compares against CLIF 2.1 spellings
and can't load 3.0 tables. It adds hourly rows, infers missing devices from modes and settings, and
carries settings forward within each device and mode block. It departs from clifpy, by study decision, in
four ways: IMV is also inferred from `prvc`, `aprv` and `volume_support`; FiO2 restarts at `t_piece` rows
as well as `trach_collar`; clifpy's T-piece relabel is dropped; and FiO2 charted as a percent is rescaled
per row. Rows sharing a time are ordered explicitly, so the output is repeatable. Each row records where
its FiO2 came from (`charted`, `room_air_default`, `carried_forward`). The test checks the port against
clifpy itself on the synthetic patients that use only clifpy's rules.

## Cohort identification

- **Population:** hospitalizations with `age_at_admission` ≥ 18.
- **Index:** each patient's earliest CRRT episode (`cvvh`/`cvvhd`/`cvvhdf`) whose first record falls
  within an ICU stay. Episodes are built from qualifying-mode records only, and a gap of 24 h or more
  starts a new episode. ICU stays are ICU `adt` rows merged across gaps of 6 h or less, or across a
  gap of any length spent only in `procedural` or `radiology` locations. **t0** is the episode's
  first record.
- **Unit of analysis:** one row per patient. This is the patient's first hospitalization with CRRT
  started in the ICU, and the ICU stay in which it started.
- **Sensitivity cohort:** the same rules with `avvh` added to the qualifying modes. Both cohorts are
  in one file, distinguished by `cohort_definition` (`primary`, `with_avvh`), and counted separately.
  Definitions come from `cohort.crrt_modes` in `config/definitions.yaml`.
- **Outcome windows:**
  - *Phosphate outcomes* (hypophosphatemia incidence, repletion): t0 to the earliest of CRRT end +
    48 h, ICU-stay end and hospital discharge (`phosphate_window_end`).
  - *Longer-term outcomes* (mortality, extubation, tracheostomy): t0 to the earlier of t0 + 28 days
    and hospital discharge (`followup_end`). In-hospital death is a discharge.
- **Exclusion:** any `plasma_blood` phosphate < 2.5 mg/dL collected in the 72 h before t0. Patients
  with no phosphate in that window are kept and flagged (`has_baseline_phosphate = false`).
- **Outputs:** patient-level parquet in `output/intermediate_phi/`. In `output/final_no_phi/`:
  small-cell-suppressed CSV counts, a provenance JSON per step, and logs.

**Outliers.** The loader sets values outside the ranges in `outlier_ranges`
(`config/definitions.yaml`) to NULL before any step sees them, and keeps the row. For labs it also
blanks values whose `reference_unit` differs from the expected unit. Vasopressors have a range per
dose unit, and a dose in any other unit is blanked. FiO2 above 1 is read as a percent and divided by
100 before its range is checked. The ranges are clifpy 0.4.9's
(`schemas/outlier_config.yaml`) where clifpy has one, reimplemented because clifpy can't load CLIF 3.0
tables. Medication, input and output ranges clifpy lacks were set by the study team. Each
step's `counts.csv` reports the number of values blanked per table and category.

All thresholds, windows and vocabularies live in `config/definitions.yaml`. Every key in that file is
read by some step, and `tests/test_all.py` fails if one is not.

**Definitions register (local).** The study team keeps a private register,
`config/definitions_register.yaml` (gitignored), that traces every cohort rule, covariate and outcome to
the study brief, the decisions behind it, the config keys it uses, the code that computes it, the
analytic columns it owns and the synthetic patients that test it. It names keys, never values: values
live only in `definitions.yaml`. Where the register is present, `tests/test_99_definitions_register.py`
fails when a config key or analytic column has no owner or when the brief has changed since the register
was reviewed. Where it is absent (other sites), the test is skipped.

## Configuration

```bash
cp config/config.example.json config/config.json
```

Edit `config/config.json`:

| Key | Meaning |
|---|---|
| `site` | Site identifier written into shareable outputs |
| `data_directory` | Absolute path to this site's CLIF tables (`clif_<table>.<filetype>`) |
| `filetype` | `parquet` or `csv` |
| `timezone` | Site timezone. Used to localize `*_dttm` columns stored without a timezone |
| `clif_version` | CLIF **spec** version of the site's tables. Must be 3.x: the pipeline refuses other major versions |
| `small_cell_threshold` | Counts from 1 to this value minus 1 are suppressed, and they block a `git push` |
| `redact_site_names` | Names that must never appear in pushed files (pre-push check) |
| `dataset_version` | *Optional.* ETL or dataset release, recorded in provenance |
| `output_root` | *Optional.* Output folder, relative to the config file. Default: the project's `output/` |
| `crrt_fluid_phosphate_periods` | *Optional.* Date ranges when this site's CRRT fluid contained phosphate. See [CRRT fluids](#crrt-fluids) |

### CRRT fluids

CLIF 3.0 records the potassium and calcium content of CRRT fluid but not its phosphate content.
Each site therefore lists in `config/config.json` the date ranges when its CRRT fluid contained phosphate:

```json
"crrt_fluid_phosphate_periods": [
  {"start_date": "2022-07-01", "end_date": null}
]
```

- `02_covariates` checks each patient's CRRT start date, in the site timezone, against these ranges.
  It writes `crrt_fluid_contains_phosphate`: true inside a range, false outside one.
- `end_date: null` means the range is still open. The end date itself is excluded.
- `[]` means the site's fluid never contained phosphate during the study period.
- If the key is absent, the pipeline still runs and the column is missing.

Ask the site's CRRT pharmacist or nephrology team when, if ever, the site used a phosphate-containing
fluid.

`config/definitions.yaml` holds the study definitions and is identical at every site. Do not edit it
per site.

### Where outputs land

```
output/
├── intermediate_phi/<NN_step>/   patient-level working files; never shared, never committed
└── final_no_phi/<NN_step>/       aggregate, PHI-free outputs; the set to share
    └── logs/                     run logs, safe to share
```

Each numbered script writes only to its own `<NN_step>/` subfolder in each tree.

## Prerequisites

- Python 3.10+ and R 4.x with `jsonlite` (`arrow` too, once `04_descriptive` reads the analytic dataset)

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt          # Windows: .venv\Scripts\pip install -r requirements.txt
```

## Running the pipeline

macOS / Linux:

```bash
./run_pipeline.sh
```

Windows (PowerShell):

```powershell
.\run_pipeline.ps1
```

### Testing on synthetic data

`code/dev/make_synthetic.py` writes hand-built CLIF 3.0 fixtures to `dev_data/`, one patient per edge
case. The test runs the pipeline on those fixtures and checks every result against the known answer.

```bash
.venv/bin/python tests/test_all.py                 # Windows: .venv\Scripts\python tests\test_all.py
```

When every test passes, `test_all.py` runs `code/dev/describe_outputs.py`, which writes `docs/definitions.md`:
each definition with its provenance (where the register is present), current config values and analytic
columns (type, synthetic examples), plus the other patient-level tables. It also writes CSV copies of the
synthetic tables to `docs/synthetic_outputs/`. It reads only `dev_data/output`.

## Pipeline steps

| Step | Language | Description |
|---|---|---|
| `01_cohort` | Python | Index CRRT episode, t0, phosphate and 28-day outcome windows, pre-CRRT hypophosphatemia exclusion, CONSORT counts |
| `02_covariates` | Python | Covariates at t0, one row per cohort row: demographics, weight/height/BMI, ESRD and Charlson from present-on-admission ICD-10-CM codes; CRRT modality and dose (initial = median over the first 3 h), TPN, insulin, enteral nutrition, phosphate repletion, systemic steroids and albuterol (each also as any use in the 72 h before t0 and hours from t0 to first use), phosphate in the site CRRT fluid, and a daily fluid table (`daily_fluids.parquet`); MAP, norepinephrine equivalents, ECMO, bilirubin, INR, albumin and KDIGO stage before t0; IMV at t0 and the lowest P/F and S/F before t0. Also saves the respiratory waterfall (`resp_waterfall.parquet`) for 03 |
| `03_outcomes` | Python | Writes the analytic dataset (`analytic.parquet`: cohort + covariates + outcomes, one row per `cohort_definition` and patient). Phosphate: baseline value; over the phosphate window, hypophosphatemia and severe hypophosphatemia (missing when no phosphate is drawn), hours to each, days with each, nadir, hours hypophosphatemic (each value held to the next draw, at most 72 h), a no-recheck-after-low flag, and phosphate repletion per CRRT day; a long `phosphate_timeline.parquet`. Respiratory: new IMV after CRRT start, time of successful extubation (48 h off IMV, from CRRT start), tracheostomy (on admission, before t0, or event time), VFD-28 and competing-risk columns for patients on IMV at CRRT start (from CRRT start; extubation, death or trach), with intubation time. Hospital: in-hospital death timed at discharge and at the last vital sign, ICU length of stay (merged index stay) and hospital length of stay |
| `04_descriptive` | R | *Stub.* Descriptive tables and models from the analytic dataset |

## Project structure

```
clif-epi-hypophosphatemia/
├── README.md
├── requirements.txt
├── run_pipeline.sh / run_pipeline.ps1
├── config/
│   ├── config.example.json
│   └── definitions.yaml           shared study definitions, pinned CLIF 3.0 ref
├── code/
│   ├── utils.py / utils.R
│   ├── clif_load.py               DuckDB views over CLIF tables
│   ├── resp_waterfall.py          respiratory-support waterfall (clifpy port, CLIF 3.0 values)
│   ├── 01_cohort.py
│   ├── 02_covariates.py
│   ├── 03_outcomes.py
│   ├── 04_descriptive.R
│   └── dev/
│       ├── make_synthetic.py      synthetic CLIF 3.0 fixtures
│       └── describe_outputs.py    definitions reference from the synthetic run
├── tests/
│   ├── test_all.py                runs every step's test, then checks every definition is used
│   ├── test_01_cohort.py
│   ├── test_02_covariates.py
│   ├── test_03_outcomes.py
│   └── test_99_definitions_register.py   the local register against config, code and the brief
├── docs/                          planning notes and guides; local only, gitignored
├── references/                    literature PDFs; local only, gitignored
└── output/
    ├── intermediate_phi/
    └── final_no_phi/
```

## Data safety

Patient-level files stay in `output/intermediate_phi/`, which git ignores. A pre-push hook blocks
any push containing an `intermediate_phi` file, a data file outside `output/final_no_phi/`, or a
count below `small_cell_threshold`. `dev_data/` holds only synthetic data and is also ignored.
