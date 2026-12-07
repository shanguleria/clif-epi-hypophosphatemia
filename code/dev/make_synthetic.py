"""Hand-built CLIF 3.0 fixtures in dev_data/, one patient per edge case. No real data involved.

    .venv/bin/python code/dev/make_synthetic.py

EXPECTED (01) and COVARIATES (02) are the ground truth the tests check the pipeline against.
"""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
DEV = ROOT / "dev_data"
T = datetime(2025, 1, 1, tzinfo=timezone.utc)


def t(h):
    return T + timedelta(hours=h)


hosp, adt, rrt, labs, vitals, dx = [], [], [], [], [], []
med_continuous, med_intermittent, fluid_in, fluid_out, mcs = [], [], [], [], []
patients = {}


def add_hosp(pid, hid, age, admit=0, icu=((2, 300, "icu"),), disch=400):
    patients.setdefault(pid, dict(patient_id=pid, sex_category="male", race_category="white",
                                  ethnicity_category="non_hispanic"))
    hosp.append(dict(patient_id=pid, hospitalization_id=hid, admission_dttm=t(admit),
                     discharge_dttm=t(disch), age_at_admission=age, discharge_category="home"))
    adt.append(dict(hospitalization_id=hid, in_dttm=t(admit), out_dttm=t(icu[0][0]), location_category="ed"))
    for start, end, loc in icu:
        adt.append(dict(hospitalization_id=hid, in_dttm=t(start), out_dttm=t(end), location_category=loc))


def add_rrt(hid, start, end, mode, dialysate=None, pre=None, post=None):
    for h in range(start, end + 1):
        rrt.append(dict(hospitalization_id=hid, recorded_dttm=t(h), mode_category=mode, blood_flow_rate=200.0,
                        dialysate_flow_rate=dialysate, pre_filter_replacement_fluid_rate=pre,
                        post_filter_replacement_fluid_rate=post))


def add_lab(hid, at, category, value, unit="mg/dl", specimen="plasma_blood"):
    labs.append(dict(hospitalization_id=hid, lab_category=category, lab_value_numeric=value, reference_unit=unit,
                     lab_collect_dttm=t(at), lab_result_dttm=t(at + 1), lab_specimen_category=specimen))


def add_phos(hid, at, value, specimen="plasma_blood", unit="mg/dl"):
    add_lab(hid, at, "phosphate", value, unit, specimen)


def add_vital(hid, at, category, value):
    vitals.append(dict(hospitalization_id=hid, recorded_dttm=t(at), vital_category=category, vital_value=value))


def add_dx(hid, code, poa=1, code_format="ICD10CM"):
    dx.append(dict(hospitalization_id=hid, diagnosis_code=code, diagnosis_code_format=code_format,
                   diagnosis_primary=0, poa_present=poa))


def add_infusion(hid, at, category, rate, unit, action="administered"):
    med_continuous.append(dict(hospitalization_id=hid, admin_dttm=t(at), med_category=category, med_dose=rate,
                               med_dose_unit=unit, mar_action_group=action))


def add_dose(hid, at, category, group, route, dose, unit, action="administered"):
    med_intermittent.append(dict(hospitalization_id=hid, admin_dttm=t(at), med_category=category, med_group=group,
                                 med_route_category=route, med_dose=dose, med_dose_unit=unit,
                                 mar_action_group=action))


def add_input(hid, at, category, volume):
    fluid_in.append(dict(hospitalization_id=hid, recorded_dttm=t(at), input_category=category, input_volume=volume))


def add_output(hid, at, category, value, unit="mL"):
    fluid_out.append(dict(hospitalization_id=hid, recorded_dttm=t(at), output_category=category,
                          output_value=value, output_unit=unit))


def add_mcs(hid, at, support):
    mcs.append(dict(hospitalization_id=hid, recorded_dttm=t(at), support_category=support, setting_category="flow",
                    setting_value=4.0))


# p01 typical, long admission: included, baseline present, follow-up cut at t0 + 28 d
add_hosp("p01", "h01", 60, disch=1000); add_phos("h01", 5, 3.5)
add_rrt("h01", 10, 33, "cvvhdf", 1000.0, 500.0, 500.0); add_rrt("h01", 34, 60, "cvvhdf", 1500.0, 750.0, 750.0)
# p02 age 17: not adult
add_hosp("p02", "h02", 17); add_rrt("h02", 10, 20, "cvvh")
# p03 age exactly 18, no phosphate ever: included without baseline
add_hosp("p03", "h03", 18); add_rrt("h03", 10, 20, "cvvhd", 1800.0)
# p04 phosphate 2.2 before CRRT: excluded
add_hosp("p04", "h04", 50); add_rrt("h04", 10, 20, "cvvh"); add_phos("h04", 5, 2.2)
# p05 scuf first, cvvhdf later: index at the cvvhdf start
add_hosp("p05", "h05", 55); add_rrt("h05", 10, 20, "scuf"); add_rrt("h05", 50, 70, "cvvhdf"); add_phos("h05", 5, 3.0)
# p06 ihd only: never qualifies
add_hosp("p06", "h06", 70); add_rrt("h06", 10, 14, "ihd")
# p07 two hospitalizations with CRRT: only the first is the index
add_hosp("p07", "h07a", 45); add_rrt("h07a", 10, 20, "cvvh"); add_phos("h07a", 5, 3.0)
add_hosp("p07", "h07b", 45, admit=1000, icu=((1002, 1300, "icu"),), disch=1400); add_rrt("h07b", 1010, 1020, "cvvh")
# p08 CRRT starts on the ward before ICU admission: never qualifies
add_hosp("p08", "h08", 65, icu=((100, 300, "icu"),)); add_rrt("h08", 50, 60, "cvvh")
# p09 30 h gap splits CRRT: index episode ends before the gap
add_hosp("p09", "h09", 40); add_rrt("h09", 10, 20, "cvvh"); add_rrt("h09", 50, 60, "cvvh"); add_phos("h09", 5, 3.0)
# p10 contiguous ICU-to-ICU transfer merges into one stay; phosphate window cut at ICU discharge
add_hosp("p10", "h10", 72, icu=((2, 100, "icu"), (100, 120, "icu"), (120, 400, "ward")))
add_rrt("h10", 105, 118, "cvvhdf"); add_phos("h10", 100, 3.0)
# p11 low phosphate only in urine, at exactly t0, or after t0: not excluded, and no pre-t0 baseline
add_hosp("p11", "h11", 33); add_rrt("h11", 10, 20, "cvvh")
add_phos("h11", 5, 2.0, specimen="urine"); add_phos("h11", 10, 2.4); add_phos("h11", 15, 1.9)
# p12 10 h in the OR then radiology between ICU rows: bridged, one stay from hour 2
add_hosp("p12", "h12", 61, icu=((2, 50, "icu"), (50, 55, "procedural"), (55, 60, "radiology"), (60, 300, "icu")))
add_rrt("h12", 70, 80, "cvvh"); add_phos("h12", 65, 3.0)
# p13 4 h on the ward between ICU rows: within the 6 h gap, one stay from hour 2
add_hosp("p13", "h13", 62, icu=((2, 50, "icu"), (50, 54, "ward"), (54, 300, "icu")))
add_rrt("h13", 70, 80, "cvvh"); add_phos("h13", 65, 3.0)
# p14 OR then ward, 20 h out of the ICU: a new stay from hour 70
add_hosp("p14", "h14", 63, icu=((2, 50, "icu"), (50, 55, "procedural"), (55, 70, "ward"), (70, 300, "icu")))
add_rrt("h14", 80, 90, "cvvh"); add_phos("h14", 75, 3.0)
# p15 low phosphate 95 h before t0, outside the 72 h lookback: kept, no baseline
add_hosp("p15", "h15", 58); add_rrt("h15", 100, 110, "cvvh"); add_phos("h15", 5, 2.0)
# p16 avvh only: in the with_avvh cohort only
add_hosp("p16", "h16", 47); add_rrt("h16", 10, 20, "avvh"); add_phos("h16", 5, 3.0)
# p17 avvh, then cvvhdf after a 30 h gap: primary indexes at the cvvhdf start, with_avvh at the avvh start
add_hosp("p17", "h17", 52); add_rrt("h17", 10, 20, "avvh"); add_rrt("h17", 50, 60, "cvvhdf"); add_phos("h17", 5, 3.0)
# Phosphate outliers, blanked by the loader so they neither exclude nor count as a baseline:
# p03 out of range (still no baseline); p12 low value in mmol/l (not excluded); p13 out of range
add_phos("h03", 5, 99.0); add_phos("h12", 66, 0.8, unit="mmol/l"); add_phos("h13", 66, 25.0)

# 02 covariates. Patients not listed below have default demographics and no vitals or diagnoses.
# p01 weight and height before t0; MI, complicated + uncomplicated diabetes (hierarchy), ESRD via N18.6;
#     a metastatic code not present on admission (ignored)
patients["p01"].update(sex_category="female", race_category="black_or_african_american", ethnicity_category="hispanic")
add_vital("h01", 5, "weight_kg", 80.0); add_vital("h01", 5, "height_cm", 175.0)
add_dx("h01", "I21.4"); add_dx("h01", "E11.22"); add_dx("h01", "E11.9"); add_dx("h01", "N18.6"); add_dx("h01", "C78.00", poa=0)
# p05 implausible weight before t0 and implausible height (dropped); weight only after t0 (first recorded);
#     two heights (median); mild + severe liver disease (hierarchy); an ICD-9 code (ignored)
add_vital("h05", 45, "weight_kg", 1500.0); add_vital("h05", 100, "weight_kg", 90.0)
add_vital("h05", 3, "height_cm", 160.0); add_vital("h05", 4, "height_cm", 30.0); add_vital("h05", 120, "height_cm", 170.0)
add_dx("h05", "K70.30"); add_dx("h05", "K72.10"); add_dx("h05", "585.6", code_format="ICD9CM")
# p11 no patient row: demographics missing
del patients["p11"]
# p13 codes exist but none present on admission: Charlson 0 and ESRD false, not missing
add_dx("h13", "I21.4", poa=0)
# p15 weight outside the 72 h lookback, inside it, and after t0; no height; undotted and lower-case codes;
#     ESRD via Z99.2; malignancy + metastatic (hierarchy)
add_vital("h15", 5, "weight_kg", 70.0); add_vital("h15", 90, "weight_kg", 72.0); add_vital("h15", 105, "weight_kg", 74.0)
add_dx("h15", "Z992"); add_dx("h15", "c79.51"); add_dx("h15", "C34.90")
# p17 two weights between its two t0s: primary (t0 50) takes the later one, with_avvh (t0 10) has none
#     before t0 and takes the first recorded
add_vital("h17", 30, "weight_kg", 60.0); add_vital("h17", 45, "weight_kg", 65.0); add_vital("h17", 30, "height_cm", 180.0)

# 02 stage 2. p01 t0 10, CRRT end 60, phosphate window 10-108; weight 80.
# p01 CRRT 2000 mL/h for hours 10-33, 3000 mL/h for 34-60: dose 25 initial and over 24 h, 31.25 over
#     48 h, 31.5 over 72 h (cut at CRRT end: 24 h at 2000 + 26 h at 3000)
# p01 insulin infusion 2 u/h from before t0, 4 u/h at 20, stopped at 30, 1 u/h at 50 with no further row
#     (held 24 h): 20 + 40 + 24 = 84 u; lispro 6 u at 40 counts, 10 u after the window and a glargine dose
#     not given do not: 90 u in all. An intermittent TPN not given does not count
add_infusion("h01", 5, "insulin_regular", 2.0, "units/hr"); add_infusion("h01", 20, "insulin_regular", 4.0, "units/hr")
add_infusion("h01", 30, "insulin_regular", None, "units/hr", action="not_administered")
add_infusion("h01", 50, "insulin_regular", 1.0, "units/hr")
add_dose("h01", 40, "insulin_lispro", "endocrine", "subcutaneous", 6.0, "units")
add_dose("h01", 120, "insulin_lispro", "endocrine", "subcutaneous", 10.0, "units")
add_dose("h01", 45, "insulin_glargine", "endocrine", "subcutaneous", 20.0, "units", action="not_administered")
add_dose("h01", 20, "tpn", "fluids_electrolytes", "iv", 1000.0, "ml", action="not_administered")
# p01 phosphate: 15 mmol IV before t0, 30 IV and 8 enteral in the window; 15 after the window and 10 not
#     given do not count: 53 mmol (45 IV, 8 enteral), 15 before t0
add_dose("h01", 2, "potassium_phosphate", "phosphate_repletion", "iv", 15.0, "mmol")
add_dose("h01", 40, "sodium_phosphate", "phosphate_repletion", "iv", 30.0, "mmol")
add_dose("h01", 50, "potassium_sodium_phosphate", "phosphate_repletion", "enteral", 8.0, "mmol")
add_dose("h01", 115, "potassium_phosphate", "phosphate_repletion", "iv", 15.0, "mmol")
add_dose("h01", 60, "sodium_glycerophosphate", "phosphate_repletion", "iv", 10.0, "mmol", action="not_administered")
# p01 fluids: day -1 [-14, 10) urine 300; day 0 [10, 34) enteral 50 + RRT fluid 2000 in, UF 1500 out. A
#     stool count (occurrences) and a 20,000 mL UF row (outlier) are not counted
add_input("h01", 20, "enteral_nutrition", 50.0); add_input("h01", 30, "renal_replacement_fluids", 2000.0)
add_output("h01", 5, "urethral", 300.0); add_output("h01", 30, "ultrafiltration", 1500.0)
add_output("h01", 40, "stool", 1.0, unit="occurrences"); add_output("h01", 45, "ultrafiltration", 20000.0)
# p03 one CRRT rate out of range (blanked); no weight, so no dose
for row in rrt:
    if row["hospitalization_id"] == "h03" and row["recorded_dttm"] == t(15):
        row["dialysate_flow_rate"] = 50000.0
# p05 TPN infusion started before t0, held 24 h into the window; enteral free water is not enteral nutrition
add_infusion("h05", 40, "tpn", 80.0, "ml/hr"); add_input("h05", 60, "enteral_water", 100.0)
# p13 insulin infusion rate out of range (blanked): no insulin
add_infusion("h13", 80, "insulin_regular", 900.0, "units/hr")
# p15 phosphate dose out of range (blanked): no repletion
add_dose("h15", 95, "sodium_phosphate", "phosphate_repletion", "iv", 150.0, "mmol")

# 02 stage 3. Window = the 24 h before t0 (p01: hours -14 to 10, all of p01's admission before t0).
# p01 MAP 70, 55, a 300 outlier (blanked) and 40 after t0: lowest 55
add_vital("h01", 2, "map", 70.0); add_vital("h01", 8, "map", 55.0); add_vital("h01", 9, "map", 300.0)
add_vital("h01", 11, "map", 40.0)
# p01 NEE (weight 80): norepinephrine 0.1 mcg/kg/min at 2, 16 mcg/min (0.2) at 6; vasopressin 0.04 Units/min
#     (0.1) at 4, stopped at 7; angiotensin II 20 ng/kg/min (0.2) at 9; phenylephrine after t0 ignored.
#     Totals 0.1, 0.2, 0.3, 0.2, 0.4: highest 0.4
add_infusion("h01", 2, "norepinephrine", 0.1, "mcg/kg/min"); add_infusion("h01", 6, "norepinephrine", 16.0, "mcg/min")
add_infusion("h01", 4, "vasopressin", 0.04, "Units/min")
add_infusion("h01", 7, "vasopressin", None, "units/min", action="not_administered")
add_infusion("h01", 9, "angiotensin_ii", 20.0, "ng/kg/min"); add_infusion("h01", 12, "phenylephrine", 5.0, "mcg/kg/min")
# p05 (t0 50, window 26-50) norepinephrine 0.05 from hour 20, held into the window; dopamine 5 (0.05) at 30: 0.1
add_infusion("h05", 20, "norepinephrine", 0.05, "mcg/kg/min"); add_infusion("h05", 30, "dopamine", 5.0, "mcg/kg/min")
# Unknown vasopressor dose, so NEE missing: p03 mcg/min with no weight; p13 vasopressin out of range (blanked);
#     p15 norepinephrine in an unlisted unit (blanked)
add_infusion("h03", 5, "norepinephrine", 10.0, "mcg/min"); add_infusion("h13", 60, "vasopressin", 0.5, "units/min")
add_infusion("h15", 90, "norepinephrine", 5.0, "mcg/hr")
# ECMO: p01 in the window; p03 30 h before t0 (outside); p05 an LVAD (not ECMO)
add_mcs("h01", 5, "ecmo"); add_mcs("h03", -20, "ecmo"); add_mcs("h05", 40, "lvad")
# Bilirubin and INR. p01 bilirubin 1.2, 2.5 and 3.0 after t0: 2.5; INR 1.1 and 1.4 (no units): 1.4, both in
#     the window. p05 none in the window; two bilirubins at the same time in the 72 h fallback: the higher, 2.2.
#     p15 (t0 100) bilirubin 100 in the window (blanked), 4.0 at 40 and 3.0 at 60 in the fallback: 3.0;
#     9.0 at 20 is outside the fallback; INR 1.5 in the window
add_lab("h01", 2, "bilirubin_total", 1.2); add_lab("h01", 8, "bilirubin_total", 2.5)
add_lab("h01", 11, "bilirubin_total", 3.0)
add_lab("h01", 5, "inr", 1.1, unit="(no units)"); add_lab("h01", 9, "inr", 1.4, unit="(no units)")
add_lab("h05", 10, "bilirubin_total", 2.0); add_lab("h05", 10, "bilirubin_total", 2.2)
add_lab("h15", 95, "bilirubin_total", 100.0); add_lab("h15", 40, "bilirubin_total", 4.0)
add_lab("h15", 60, "bilirubin_total", 3.0); add_lab("h15", 20, "bilirubin_total", 9.0)
add_lab("h15", 90, "inr", 1.5, unit="(no units)")
# KDIGO from plasma creatinine, admission to t0 (lowest = baseline, highest = peak):
# p01 2.0 -> 5.0 but ESRD: stage missing, values kept
# p03 3.0 -> 4.2 in 6 h: ratio 1.4, but a 1.2 rise in 48 h and >= 4.0: stage 3
# p05 1.0, 1.2, 2.1: ratio 2.1, stage 2. A urine creatinine of 10 and a plasma value after t0 are ignored
# p11 a single 4.5: no rise, stage 0 (4.0 alone does not stage)
# p13 1.0 -> 1.35 in 40 h: ratio 1.35, rise 0.35, stage 1
# p17 1.0 at 5, 3.2 at 30: primary (t0 50) stage 3; with_avvh (t0 10) sees only 1.0, stage 0
# p12 only a 25 mg/dl creatinine (blanked): missing
add_lab("h01", 1, "creatinine", 2.0); add_lab("h01", 8, "creatinine", 5.0)
add_lab("h03", 2, "creatinine", 3.0); add_lab("h03", 8, "creatinine", 4.2)
add_lab("h05", 5, "creatinine", 1.0); add_lab("h05", 20, "creatinine", 1.2); add_lab("h05", 45, "creatinine", 2.1)
add_lab("h05", 30, "creatinine", 10.0, specimen="urine"); add_lab("h05", 60, "creatinine", 0.5)
add_lab("h11", 5, "creatinine", 4.5)
add_lab("h13", 10, "creatinine", 1.0); add_lab("h13", 50, "creatinine", 1.35)
add_lab("h17", 5, "creatinine", 1.0); add_lab("h17", 30, "creatinine", 3.2)
add_lab("h12", 60, "creatinine", 25.0)

# Site CRRT fluids (config.dev.json): fluid A until 2025-01-02, fluid B (phosphate) from then, by t0's
# local date. t0 at hour 10 is 2025-01-01 in US/Central; hour 50 and later are 2025-01-02 or later.
CRRT_FLUIDS = [
    {"name": "Fluid A", "contains_phosphate": False, "start_date": "2024-01-01", "end_date": "2025-01-02"},
    {"name": "Fluid B", "contains_phosphate": True, "start_date": "2025-01-02", "end_date": None},
]

_NONE = dict(weight_kg=None, weight_source=None, height_cm=None, bmi=None, esrd=None, charlson_index=None)
_DEFAULT = dict(sex_category="male", race_category="white", ethnicity_category="non_hispanic")
_SAME_IN_BOTH = {
    "p01": dict(age=60, sex_category="female", race_category="black_or_african_american", ethnicity_category="hispanic",
                weight_kg=80.0, weight_source="before_t0", height_cm=175.0, bmi=80 / 1.75 ** 2, esrd=True, charlson_index=5),
    "p03": dict(age=18, **_DEFAULT, **_NONE),
    "p05": dict(age=55, **_DEFAULT, weight_kg=90.0, weight_source="first_recorded", height_cm=165.0,
                bmi=90 / 1.65 ** 2, esrd=False, charlson_index=3),
    "p11": dict(age=33, sex_category=None, race_category=None, ethnicity_category=None, **_NONE),
    "p13": dict(age=62, **_DEFAULT, **{**_NONE, "esrd": False, "charlson_index": 0}),
    "p15": dict(age=58, **_DEFAULT, **{**_NONE, "weight_kg": 72.0, "weight_source": "before_t0",
                                       "esrd": True, "charlson_index": 8}),
}
_P17 = dict(age=52, **_DEFAULT, height_cm=180.0, esrd=None, charlson_index=None)
# (cohort_definition, patient_id): expected covariates
COVARIATES = {
    **{(d, pid): v for d in ("primary", "with_avvh") for pid, v in _SAME_IN_BOTH.items()},
    ("primary", "p17"): dict(**_P17, weight_kg=65.0, weight_source="before_t0", bmi=65 / 1.8 ** 2),
    ("with_avvh", "p17"): dict(**_P17, weight_kg=60.0, weight_source="first_recorded", bmi=60 / 1.8 ** 2),
}
_STAGE2_NONE = dict(crrt_dose_initial=None, crrt_dose_24h=None, crrt_dose_48h=None, crrt_dose_72h=None,
                    tpn=False, insulin_infusion=False, insulin_intermittent=False, insulin_units=0,
                    phos_repletion=False, phos_repletion_mmol=0, phos_repletion_mmol_iv=0,
                    phos_repletion_mmol_enteral=0, phos_repletion_before_t0=False, phos_repletion_mmol_before_t0=0,
                    enteral_nutrition=False, net_balance_before_t0_ml=None)
_FLUID_A = dict(crrt_fluid="Fluid A", crrt_fluid_contains_phosphate=False)
_FLUID_B = dict(crrt_fluid="Fluid B", crrt_fluid_contains_phosphate=True)
_STAGE2 = {
    "p01": dict(crrt_modality="cvvhdf", crrt_dose_initial=25.0, crrt_dose_24h=25.0, crrt_dose_48h=31.25,
                crrt_dose_72h=31.5, insulin_infusion=True, insulin_intermittent=True, insulin_units=90.0,
                phos_repletion=True, phos_repletion_mmol=53.0, phos_repletion_mmol_iv=45.0,
                phos_repletion_mmol_enteral=8.0, phos_repletion_before_t0=True, phos_repletion_mmol_before_t0=15.0,
                enteral_nutrition=True, net_balance_before_t0_ml=-300.0, **_FLUID_A),
    "p03": dict(crrt_modality="cvvhd", **_FLUID_A),
    "p05": dict(crrt_modality="cvvhdf", tpn=True, **_FLUID_B),
    "p11": dict(crrt_modality="cvvh", **_FLUID_A),
    "p13": dict(crrt_modality="cvvh", **_FLUID_B),
    "p15": dict(crrt_modality="cvvh", **_FLUID_B),
}
for (_d, _pid), _v in COVARIATES.items():
    _v.update({**_STAGE2_NONE, **_STAGE2.get(_pid, {})})
COVARIATES[("primary", "p17")].update(crrt_modality="cvvhdf", **_FLUID_B)
COVARIATES[("with_avvh", "p17")].update(crrt_modality="avvh", **_FLUID_A)
_STAGE3_NONE = dict(map_min=None, nee_max=0, ecmo=False, bilirubin_total=None, bilirubin_total_source=None, inr=None,
                    inr_source=None, creatinine_baseline=None, creatinine_peak=None, kdigo_stage=None)
_STAGE3 = {
    "p01": dict(map_min=55.0, nee_max=0.4, ecmo=True, bilirubin_total=2.5, bilirubin_total_source="window", inr=1.4,
                inr_source="window", creatinine_baseline=2.0, creatinine_peak=5.0),
    "p03": dict(nee_max=None, creatinine_baseline=3.0, creatinine_peak=4.2, kdigo_stage=3),
    "p05": dict(nee_max=0.1, bilirubin_total=2.2, bilirubin_total_source="fallback", creatinine_baseline=1.0,
                creatinine_peak=2.1, kdigo_stage=2),
    "p11": dict(creatinine_baseline=4.5, creatinine_peak=4.5, kdigo_stage=0),
    "p13": dict(nee_max=None, creatinine_baseline=1.0, creatinine_peak=1.35, kdigo_stage=1),
    "p15": dict(nee_max=None, bilirubin_total=3.0, bilirubin_total_source="fallback", inr=1.5, inr_source="window"),
}
for (_d, _pid), _v in COVARIATES.items():
    _v.update({**_STAGE3_NONE, **_STAGE3.get(_pid, {})})
COVARIATES[("primary", "p17")].update(creatinine_baseline=1.0, creatinine_peak=3.2, kdigo_stage=3)
COVARIATES[("with_avvh", "p17")].update(creatinine_baseline=1.0, creatinine_peak=1.0, kdigo_stage=0)
# ("primary", "p01") daily fluids: day -> (hours_in_hospital, input_ml, output_ml, net_ml)
DAILY_FLUIDS_P01 = {-3: (0, None, None, None), -2: (0, None, None, None), -1: (10, None, 300.0, -300.0),
                    0: (24, 2050.0, 1500.0, 550.0), 1: (24, None, None, None), 2: (24, None, None, None)}
COVARIATE_COUNTS = {
    "outliers.renal_replacement_therapy.dialysate_flow_rate.out_of_range": 1,
    "outliers.medication_admin_continuous.insulin_regular.out_of_range": 1,
    "outliers.medication_admin_intermittent.sodium_phosphate.out_of_range": 1,
    "outliers.output.output_value.out_of_range": 1,
    "outliers.vitals.weight_kg.out_of_range": 1,
    "outliers.vitals.height_cm.out_of_range": 1,
    "outliers.vitals.map.out_of_range": 1,
    "outliers.medication_admin_continuous.vasopressin.out_of_range": 1,
    "outliers.medication_admin_continuous.norepinephrine.wrong_unit": 1,
    "outliers.labs.bilirubin_total.out_of_range": 1,
    "outliers.labs.creatinine.out_of_range": 1,
    "primary.kdigo_stage.3": 2,
    "primary.bilirubin_total_source.fallback": 2,
    "primary.missing.nee_max": 3,
    "primary.patients": 12,
    "primary.weight_source.before_t0": 3,
    "primary.weight_source.first_recorded": 1,
    "primary.missing.weight_kg": 8,
    "primary.missing.charlson_index": 8,
    "with_avvh.patients": 13,
    "with_avvh.weight_source.before_t0": 2,
    "with_avvh.weight_source.first_recorded": 2,
    "with_avvh.missing.weight_kg": 9,
    "with_avvh.missing.charlson_index": 9,
}

# patient_id: (hospitalization_id, t0 h, crrt_end h, phosphate_window_end h, followup_end h,
#              icu_in h, has_baseline)
PRIMARY = {
    "p01": ("h01", 10, 60, 108, 682, 2, True),
    "p03": ("h03", 10, 20, 68, 400, 2, False),
    "p05": ("h05", 50, 70, 118, 400, 2, True),
    "p07": ("h07a", 10, 20, 68, 400, 2, True),
    "p09": ("h09", 10, 20, 68, 400, 2, True),
    "p10": ("h10", 105, 118, 120, 400, 2, True),
    "p11": ("h11", 10, 20, 68, 400, 2, False),
    "p12": ("h12", 70, 80, 128, 400, 2, True),
    "p13": ("h13", 70, 80, 128, 400, 2, True),
    "p14": ("h14", 80, 90, 138, 400, 70, True),
    "p15": ("h15", 100, 110, 158, 400, 2, False),
    "p17": ("h17", 50, 60, 108, 400, 2, True),
}

EXPECTED = {
    "counts": {
        "hospitalizations": 18,
        "adult_hospitalizations": 17,
        "primary.adult_hospitalizations_crrt_started_in_icu": 14,
        "primary.patients_index_hospitalization": 13,
        "primary.excluded_hypophosphatemia_before_crrt": 1,
        "primary.cohort_patients": 12,
        "primary.cohort_without_baseline_phosphate": 3,
        "with_avvh.adult_hospitalizations_crrt_started_in_icu": 15,
        "with_avvh.patients_index_hospitalization": 14,
        "with_avvh.excluded_hypophosphatemia_before_crrt": 1,
        "with_avvh.cohort_patients": 13,
        "with_avvh.cohort_without_baseline_phosphate": 3,
        "outliers.labs.phosphate.out_of_range": 2,
        "outliers.labs.phosphate.wrong_unit": 1,
    },
    "cohort": {
        "primary": PRIMARY,
        "with_avvh": {**PRIMARY,
                      "p16": ("h16", 10, 20, 68, 400, 2, True),
                      "p17": ("h17", 10, 20, 68, 400, 2, True)},
    },
}


def main():
    data = DEV / "clif"
    data.mkdir(parents=True, exist_ok=True)
    for name, rows in [("hospitalization", hosp), ("adt", adt), ("renal_replacement_therapy", rrt), ("labs", labs),
                       ("patient", list(patients.values())), ("vitals", vitals), ("hospital_diagnosis", dx),
                       ("medication_admin_continuous", med_continuous),
                       ("medication_admin_intermittent", med_intermittent),
                       ("input", fluid_in), ("output", fluid_out), ("mcs", mcs)]:
        pd.DataFrame(rows).to_parquet(data / f"clif_{name}.parquet", index=False)
    (DEV / "config.dev.json").write_text(json.dumps({
        "site": "SYNTHETIC", "data_directory": str(data), "filetype": "parquet", "timezone": "US/Central",
        "clif_version": "3.0.0", "small_cell_threshold": 11, "redact_site_names": [], "output_root": "output",
        "crrt_fluids": CRRT_FLUIDS,
    }, indent=2) + "\n")
    print(f"wrote synthetic CLIF 3.0 tables to {data}")


if __name__ == "__main__":
    main()
