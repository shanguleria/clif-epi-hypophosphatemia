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


RESP_SETTINGS = ["fio2_set", "lpm_set", "peep_set", "tidal_volume_set", "resp_rate_set", "resp_rate_obs",
                 "pressure_support_set", "peak_inspiratory_pressure_set"]
resp = []


def add_resp(hid, at, device=None, name=None, mode=None, mode_name=None, tracheostomy=None, **settings):
    resp.append(dict(hospitalization_id=hid, recorded_dttm=t(at), device_name=name, device_id="vent-001",
                     device_category=device, mode_name=mode_name, mode_category=mode, tracheostomy=tracheostomy,
                     **{s: settings.get(s) for s in RESP_SETTINGS}))


def s(h):
    """The hourly waterfall scaffold row in hour h (HH:59:59)."""
    return h + 3599 / 3600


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
# Initial dose = median of the record doses in the first 3 h, else the first record's.
# p15 (t0 100, CRRT end 110, weight 72) 360 mL/h charted first, then 1440: median of 360, 1440, 1440, 1440
#     (hours 100-103) = 1440, so 20 mL/kg/h (the first record alone would give 5). Time-weighted over every
#     window: (360 + 9 x 1440) / 10 h = 1332 mL/h, 18.5
# p17 primary (t0 50, CRRT end 60, weight 65) no rate until hour 54, then 1300 mL/h: nothing in the first 3 h,
#     so the first record's 20; 20 over every window
for row in rrt:
    if row["hospitalization_id"] == "h15":
        row["pre_filter_replacement_fluid_rate"] = 360.0 if row["recorded_dttm"] == t(100) else 1440.0
    if row["hospitalization_id"] == "h17" and row["mode_category"] == "cvvhdf" and row["recorded_dttm"] >= t(54):
        row["dialysate_flow_rate"] = 1300.0
# Exposures: any use in the 72 h before t0, and hours from t0 to the first use in the phosphate window (0 when
# already running at t0). Planted above: p01 insulin infusion from 5 (before t0, running at t0), phosphate at 2
# (before t0) and 40 (30 h), enteral nutrition at 20 (10 h); p03 phosphate at 15 (5 h); p05 TPN from 40
# (before t0, running at t0).
# p01 (t0 10, window to 108) hydrocortisone IV at 4 (before t0), dexamethasone enteral at 30 (20 h). Topical
#     hydrocortisone (route), inhaled budesonide and fludrocortisone (not in the steroid list) do not count
add_dose("h01", 4, "hydrocortisone", "steroid", "iv", 50.0, "mg")
add_dose("h01", 30, "dexamethasone", "steroid", "enteral", 6.0, "mg")
add_dose("h01", 15, "hydrocortisone", "steroid", "topical", 1.0, "mg")
add_dose("h01", 16, "budesonide", "respiratory", "inhaled", 0.5, "mg")
add_dose("h01", 12, "fludrocortisone", "steroid", "enteral", 0.1, "mg")
# p05 (t0 50) continuous albuterol from 45, still running at t0: before t0, and from hour 0
add_infusion("h05", 45, "albuterol", 10.0, "mg/hr")
# p11 (t0 10, window to 68) prednisolone at 0 (before t0); albuterol not given at 15; levalbuterol at 20 (10 h)
add_dose("h11", 0, "prednisolone", "steroid", "enteral", 40.0, "mg")
add_dose("h11", 15, "albuterol", "respiratory", "inhaled", 2.5, "mg", action="not_administered")
add_dose("h11", 20, "levalbuterol", "respiratory", "inhaled", 1.25, "mg")
# p15 (t0 100, window to 158) methylprednisolone 80 h before t0 (outside the lookback) and after the window
add_dose("h15", 20, "methylprednisolone", "steroid", "iv", 125.0, "mg")
add_dose("h15", 200, "methylprednisolone", "steroid", "iv", 125.0, "mg")
# Albumin: plasma, the last in the 72 h before t0 (t0 included). p01 3.0 at 0 and 2.5 at 8: 2.5; a urine albumin
#     at 9 (mg/dl: blanked as the wrong unit) and 2.0 after t0 do not count. p05 3.4 and 3.2 both at t0 (50):
#     the lower, 3.2. p15 2.8 at 20, outside the lookback: missing
add_lab("h01", 0, "albumin", 3.0, unit="g/dl"); add_lab("h01", 8, "albumin", 2.5, unit="g/dl")
add_lab("h01", 9, "albumin", 30.0, unit="mg/dl", specimen="urine"); add_lab("h01", 12, "albumin", 2.0, unit="g/dl")
add_lab("h05", 50, "albumin", 3.4, unit="g/dl"); add_lab("h05", 50, "albumin", 3.2, unit="g/dl")
add_lab("h15", 20, "albumin", 2.8, unit="g/dl")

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

# 02 stage 4: the waterfall, IMV at t0, P/F and S/F (window = 24 h before t0; FiO2 from the latest
# waterfall row in the 4 h before each value). h07a, h09 and h11 use only clifpy's rules, so the test also
# checks them against clifpy itself; h10 is clifpy's trach-collar rule (see WATERFALL_CLIFPY_SAME); h12 and
# h13 test the departures.
# p07 (t0 10): IMV at 2; a mode-only row at 4.5 -> IMV ("vent a", the only named IMV device); an unlabeled
#     row at 6.25 with PEEP, rate and VT beside IMV -> IMV; nasal cannula at 12. IMV at t0.
#     PaO2 80 at 8 and 70 at 9.5, FiO2 0.4 carried from 4.5: P/F 200, 175. SpO2 95 at 9: S/F 237.5; 99 at 8.5
#     is above the S/F cut-off
add_resp("h07a", 2, "imv", "vent a", "acvc", "ac/vc", fio2_set=0.5, peep_set=8, resp_rate_set=16,
         tidal_volume_set=450)
add_resp("h07a", 4.5, mode="acvc", fio2_set=0.4)
add_resp("h07a", 6.25, peep_set=8, resp_rate_set=16, tidal_volume_set=450)
add_resp("h07a", 12, "nasal_cannula", "nc", lpm_set=2)
add_lab("h07a", 8, "po2_arterial", 80.0, unit="mmhg"); add_lab("h07a", 9.5, "po2_arterial", 70.0, unit="mmhg")
add_vital("h07a", 9, "spo2", 95.0); add_vital("h07a", 8.5, "spo2", 99.0)
# p09 (t0 10): NIPPV in ps_or_cpap at 3 (VT blanked: PS is set); an unlabeled row at 4 with PIP and PS
#     beside NIPPV -> NIPPV "bipap"; at 5 a NIPPV row and an unlabeled row share the time (NIPPV dropped);
#     nasal cannula with PEEP at 6 loses its device (so NIPPV carries on, in a new device-name block, FiO2
#     restarts); at 7 nasal cannula and an unlabeled row share the time (unlabeled dropped). Not IMV at t0.
#     SpO2 91 at 4.5 (FiO2 0.6 carried): S/F 151.7; 93 at 5.5 (0.5 charted): 186; 92 at 6.5: no FiO2
add_resp("h09", 3, "nippv", "bipap", "ps_or_cpap", "cpap", fio2_set=0.6, peak_inspiratory_pressure_set=15,
         pressure_support_set=10, tidal_volume_set=500)
add_resp("h09", 4, peak_inspiratory_pressure_set=14, pressure_support_set=9)
add_resp("h09", 5, "nippv", "bipap", fio2_set=0.55); add_resp("h09", 5, fio2_set=0.5)
add_resp("h09", 6, "nasal_cannula", "nc", lpm_set=4, peep_set=5)
add_resp("h09", 7, "nasal_cannula", "nc", lpm_set=3); add_resp("h09", 7, fio2_set=0.3)
add_vital("h09", 4.5, "spo2", 91.0); add_vital("h09", 5.5, "spo2", 93.0); add_vital("h09", 6.5, "spo2", 92.0)
# p10 (t0 105): IMV with a trach and no device name at 85, trach collar at 90 and 92. The mode carries into
#     the trach-collar rows, but FiO2 restarts at every trach-collar row, scaffold rows included.
#     SpO2 96 at 91: no FiO2; 90 at 92.5 (0.35 charted): S/F 257.1. Not IMV at t0
add_resp("h10", 85, "imv", None, "acvc", "ac/vc", tracheostomy=1, fio2_set=0.5, peep_set=5)
add_resp("h10", 90, "trach_collar"); add_resp("h10", 92, "trach_collar", fio2_set=0.35)
add_vital("h10", 91, "spo2", 96.0); add_vital("h10", 92.5, "spo2", 90.0)
# p11 (t0 10): room air at 3 and 8 with no FiO2: 0.21 on every row. SpO2 96 at 5: S/F 457.1 (room-air
#     default). PaO2 85 at 2, before any respiratory row: no FiO2
add_resp("h11", 3, "room_air", "ra"); add_resp("h11", 8, "room_air", "ra")
add_lab("h11", 2, "po2_arterial", 85.0, unit="mmhg"); add_vital("h11", 5, "spo2", 96.0)
# p12 (t0 70), departures: prvc with no device -> IMV; FiO2 charted as 40 -> 0.40. IMV at t0.
#     PaO2 90 at 55 (0.45 carried): P/F 200; 100 at 65.5 (0.4 charted): 250
add_resp("h12", 50, mode="prvc", mode_name="prvc", fio2_set=0.45, peep_set=5)
add_resp("h12", 65, mode="prvc", mode_name="prvc", fio2_set=40.0)
add_lab("h12", 55, "po2_arterial", 90.0, unit="mmhg"); add_lab("h12", 65.5, "po2_arterial", 100.0, unit="mmhg")
# p13 (t0 70), departure: IMV with no device name at 50, T-piece at 56. FiO2 restarts at the T-piece.
#     PaO2 90 at 52 (0.6 carried): P/F 150. SpO2 94 at 56.5: no FiO2 (clifpy would carry 0.6). Not IMV at t0
add_resp("h13", 50, "imv", None, "acvc", "ac/vc", fio2_set=0.6, peep_set=5)
add_resp("h13", 56, "t_piece")
add_lab("h13", 52, "po2_arterial", 90.0, unit="mmhg"); add_vital("h13", 56.5, "spo2", 94.0)
# p03: PaO2 with no respiratory support charted at all: no FiO2
add_lab("h03", 8, "po2_arterial", 90.0, unit="mmhg")

# 03 stage 1: phosphate outcomes over the phosphate window (from t0, both ends included).
# p01 (t0 10, window to 108) 3.0 at 20; 2.2 and 2.6 at 30 (same time: the lower, so low); 1.4 at 105; 1.0 at
#     120 is after the window. Held: 20-30 (10 h), 30-102 (72 h cap), 105-108 (3 h): 85 h observed, 75 low.
#     Low at 20 h, severe at 95 h; no draw within 72 h of the first low, inside the window: no recheck
add_phos("h01", 20, 3.0); add_phos("h01", 30, 2.2); add_phos("h01", 30, 2.6); add_phos("h01", 105, 1.4)
add_phos("h01", 120, 1.0)
# p05 (t0 50, window to 118) 3.2 at 60, exactly 2.5 at 80 (not low): 58 h observed, none low
add_phos("h05", 60, 3.2); add_phos("h05", 80, 2.5)
# p07 (t0 10, window to 68) 2.0 at 12, then nothing in the window: 56 h low; the window ends before 72 h after
#     the low draw, so whether it was rechecked is unknown
add_phos("h07a", 12, 2.0)
# p11 (t0 10, window to 68): 2.4 at t0 and 1.9 at 15 (already planted for 01): low at 0 h, rechecked at 15
# Repletion during CRRT. p01 (CRRT 10-60, 3 started days): 30 + 8 mmol (planted for 02) -> 38 / 3.
# p03 (CRRT 10-20, 1 day): 10 mmol at 15 counts; 5 mmol at 30 is after CRRT end but in the 02 window
add_dose("h03", 15, "sodium_phosphate", "phosphate_repletion", "iv", 10.0, "mmol")
add_dose("h03", 30, "sodium_phosphate", "phosphate_repletion", "iv", 5.0, "mmol")

# 03 stage 2: respiratory outcomes. New IMV rows use the device name "vent a", so 02's most common named IMV
# device stays "vent a". Admission is hour 0 for all of these; the trach-on-admission cut-off is hour 24.
airway = []


def add_airway(hid, at, category):
    airway.append(dict(hospitalization_id=hid, airway_id=f"{hid}-{len(airway)}", placed_dttm=t(at), removed_dttm=None,
                       airway_category=category, airway_size=7.5, is_cuffed=1))


def set_discharge(hid, category):
    next(h for h in hosp if h["hospitalization_id"] == hid)["discharge_category"] = category


# p01 (t0 10) IMV at 5, extubated at 20, reintubated at 40 (inside 48 h: not a success), extubated at 60 for
#     good. Intubated 5 h before t0; 10 + 20 = 30 h on IMV after t0. Competing risk: extubated at 60 (50 h after t0)
add_resp("h01", 5, "imv", "vent a"); add_resp("h01", 20, "nasal_cannula", "nc")
add_resp("h01", 40, "imv", "vent a"); add_resp("h01", 60, "nasal_cannula", "nc")
# p03 (t0 10, ICU from 2) intubated at 1, before ICU arrival, 9 h before t0. Trach at 198 (airway) or 200
#     (respiratory_support), trach collar at 250. Competing risk: trach first. VFD: 240 h on IMV after t0
add_resp("h03", 1, "imv", "vent a"); add_resp("h03", 200, "imv", "vent a", tracheostomy=1)
add_resp("h03", 250, "trach_collar", tracheostomy=1)
add_airway("h03", 1, "ett"); add_airway("h03", 198, "trach")
# p05 (t0 50) nasal cannula after t0, new IMV at 80 still on at the last row (120), discharged alive to an
#     LTACH. Not on IMV at t0, so in neither the VFD nor the competing-risk set
add_resp("h05", 51, "nasal_cannula", "nc"); add_resp("h05", 80, "imv", "vent a"); add_resp("h05", 120, "imv", "vent a")
set_discharge("h05", "ltach")
# p10 (t0 105) trach at 84 (airway) or 85 (respiratory_support, planted for 02): after the cut-off, before t0.
#     IMV 85-90, off IMV before t0: not in the VFD set
add_airway("h10", 60, "ett"); add_airway("h10", 84, "trach")
# p12 (t0 70) IMV from 50 to the end of its respiratory data, discharged home at 400: censored, VFD 0
# p13 (t0 70) IMV 50-56, liberated to T-piece before t0: not in the VFD set
# p14 (t0 80, ICU from 70) IMV at 75, extubated at 380, died at 400 (inside 48 h): not a success; VFD 0
add_resp("h14", 75, "imv", "vent a"); add_resp("h14", 380, "nasal_cannula", "nc"); set_discharge("h14", "expired")
# p15 (t0 100) IMV at 90, extubated at 370, discharged home at 400 (inside 48 h, alive): a success at 370
add_resp("h15", 90, "imv", "vent a"); add_resp("h15", 370, "nasal_cannula", "nc")
# p16 (with_avvh, t0 10) IMV at 100, 90 h after t0: new IMV, not in the VFD set
add_resp("h16", 100, "imv", "vent a"); add_resp("h16", 120, "nasal_cannula", "nc")
# p17 trach before admission (airway) / trach collar with a trach at hour 1: trach on admission, excluded from
#     VFD and competing risk. IMV at 40: on IMV at primary t0 (50); new IMV after with_avvh t0 (10)
add_resp("h17", 1, "trach_collar", "tc", tracheostomy=1); add_resp("h17", 40, "imv", "vent a", tracheostomy=1)
add_airway("h17", -100, "trach")
# An NPA never counts as a trach
add_airway("h01", 15, "npa")

# 03 stage 3: in-hospital death, at discharge (hour 400) and at the last vital sign.
# p09 hospice, last vital at 395: 5 h before discharge. p14 (expired, planted above) has a vital at 401, after
# discharge. p16 (with_avvh only) expired with no vitals at all
set_discharge("h09", "hospice"); add_vital("h09", 390, "heart_rate", 80.0); add_vital("h09", 395, "heart_rate", 60.0)
add_vital("h14", 401, "heart_rate", 0.0)
set_discharge("h16", "expired")

# Site CRRT fluid with phosphate (config.dev.json) from 2025-01-02, by t0's local date. t0 at hour 10 is
# 2025-01-01 in US/Central; hour 50 and later are 2025-01-02 or later.
CRRT_FLUID_PHOSPHATE_PERIODS = [{"start_date": "2025-01-02", "end_date": None}]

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
_EXPOSURES_NONE = {**{f"{x}_before_t0": False for x in ("tpn", "insulin", "enteral_nutrition", "phos_repletion",
                                                         "steroids", "albuterol")},
                   **{f"{x}_hours_to_start": None for x in ("tpn", "insulin", "enteral_nutrition", "phos_repletion",
                                                            "steroids", "albuterol")},
                   "steroids": False, "albuterol": False}
_STAGE2_NONE = dict(crrt_dose_initial=None, crrt_dose_initial_source=None, crrt_dose_24h=None, crrt_dose_48h=None,
                    crrt_dose_72h=None, tpn=False, insulin_infusion=False, insulin_intermittent=False, insulin_units=0,
                    phos_repletion=False, phos_repletion_mmol=0, phos_repletion_mmol_iv=0,
                    phos_repletion_mmol_enteral=0, phos_repletion_mmol_before_t0=0,
                    enteral_nutrition=False, net_balance_before_t0_ml=None, **_EXPOSURES_NONE)
_FLUID_A = dict(crrt_fluid_contains_phosphate=False)
_FLUID_B = dict(crrt_fluid_contains_phosphate=True)
_STAGE2 = {
    "p01": dict(crrt_modality="cvvhdf", crrt_dose_initial=25.0, crrt_dose_initial_source="initial_window",
                crrt_dose_24h=25.0, crrt_dose_48h=31.25, crrt_dose_72h=31.5, insulin_infusion=True,
                insulin_intermittent=True, insulin_units=90.0, insulin_before_t0=True, insulin_hours_to_start=0.0,
                phos_repletion=True, phos_repletion_mmol=53.0, phos_repletion_mmol_iv=45.0,
                phos_repletion_mmol_enteral=8.0, phos_repletion_before_t0=True, phos_repletion_mmol_before_t0=15.0,
                phos_repletion_hours_to_start=30.0, enteral_nutrition=True, enteral_nutrition_hours_to_start=10.0,
                steroids_before_t0=True, steroids_hours_to_start=20.0, steroids=True,
                net_balance_before_t0_ml=-300.0, **_FLUID_A),
    "p03": dict(crrt_modality="cvvhd", phos_repletion=True, phos_repletion_mmol=15.0, phos_repletion_mmol_iv=15.0,
                phos_repletion_hours_to_start=5.0, **_FLUID_A),
    "p05": dict(crrt_modality="cvvhdf", tpn=True, tpn_before_t0=True, tpn_hours_to_start=0.0,
                albuterol_before_t0=True, albuterol_hours_to_start=0.0, albuterol=True, **_FLUID_B),
    "p11": dict(crrt_modality="cvvh", steroids_before_t0=True, albuterol_hours_to_start=10.0, albuterol=True,
                **_FLUID_A),
    "p13": dict(crrt_modality="cvvh", **_FLUID_B),
    "p15": dict(crrt_modality="cvvh", crrt_dose_initial=20.0, crrt_dose_initial_source="initial_window",
                crrt_dose_24h=18.5, crrt_dose_48h=18.5, crrt_dose_72h=18.5, **_FLUID_B),
}
for (_d, _pid), _v in COVARIATES.items():
    _v.update({**_STAGE2_NONE, **_STAGE2.get(_pid, {})})
COVARIATES[("primary", "p17")].update(crrt_modality="cvvhdf", crrt_dose_initial=20.0,
                                      crrt_dose_initial_source="first_record", crrt_dose_24h=20.0, crrt_dose_48h=20.0,
                                      crrt_dose_72h=20.0, **_FLUID_B)
COVARIATES[("with_avvh", "p17")].update(crrt_modality="avvh", **_FLUID_A)
_STAGE3_NONE = dict(map_min=None, nee_max=0, ecmo=False, bilirubin_total=None, bilirubin_total_source=None, inr=None,
                    inr_source=None, albumin=None, creatinine_baseline=None, creatinine_peak=None, kdigo_stage=None)
_STAGE3 = {
    "p01": dict(map_min=55.0, nee_max=0.4, ecmo=True, bilirubin_total=2.5, bilirubin_total_source="window", inr=1.4,
                inr_source="window", albumin=2.5, creatinine_baseline=2.0, creatinine_peak=5.0),
    "p03": dict(nee_max=None, creatinine_baseline=3.0, creatinine_peak=4.2, kdigo_stage=3),
    "p05": dict(nee_max=0.1, bilirubin_total=2.2, bilirubin_total_source="fallback", albumin=3.2,
                creatinine_baseline=1.0, creatinine_peak=2.1, kdigo_stage=2),
    "p11": dict(creatinine_baseline=4.5, creatinine_peak=4.5, kdigo_stage=0),
    "p13": dict(nee_max=None, creatinine_baseline=1.0, creatinine_peak=1.35, kdigo_stage=1),
    "p15": dict(nee_max=None, bilirubin_total=3.0, bilirubin_total_source="fallback", inr=1.5, inr_source="window"),
}
for (_d, _pid), _v in COVARIATES.items():
    _v.update({**_STAGE3_NONE, **_STAGE3.get(_pid, {})})
COVARIATES[("primary", "p17")].update(creatinine_baseline=1.0, creatinine_peak=3.2, kdigo_stage=3)
COVARIATES[("with_avvh", "p17")].update(creatinine_baseline=1.0, creatinine_peak=1.0, kdigo_stage=0)
_STAGE4_NONE = dict(imv_at_t0=False, pf_min=None, pf_fio2_source=None, sf_min=None, sf_fio2_source=None)
_STAGE4 = {
    "p07": dict(imv_at_t0=True, pf_min=70 / 0.4, pf_fio2_source="carried_forward", sf_min=95 / 0.4,
                sf_fio2_source="carried_forward"),
    "p09": dict(sf_min=91 / 0.6, sf_fio2_source="carried_forward"),
    "p10": dict(sf_min=90 / 0.35, sf_fio2_source="charted"),
    "p11": dict(sf_min=96 / 0.21, sf_fio2_source="room_air_default"),
    "p12": dict(imv_at_t0=True, pf_min=90 / 0.45, pf_fio2_source="carried_forward"),
    "p13": dict(pf_min=90 / 0.6, pf_fio2_source="carried_forward"),
    # IMV charted before t0 for the 03 respiratory outcomes
    "p01": dict(imv_at_t0=True), "p03": dict(imv_at_t0=True), "p15": dict(imv_at_t0=True),
}
for _d in ("primary", "with_avvh"):
    for _pid in ("p07", "p09", "p10", "p12"):
        COVARIATES.setdefault((_d, _pid), {})
for (_d, _pid), _v in COVARIATES.items():
    _v.update({**_STAGE4_NONE, **_STAGE4.get(_pid, {})})
COVARIATES[("primary", "p17")]["imv_at_t0"] = True

# (hospitalization_id, hour) -> expected resp_waterfall values. s(h) is the scaffold row in hour h.
WATERFALL = {
    ("h07a", 4.5): dict(device_category="imv", device_name="vent a", mode_name="ac/vc", fio2_set=0.4,
                        fio2_source="charted"),
    ("h07a", 6.25): dict(device_category="imv", device_name="vent a", fio2_set=0.4, fio2_source="carried_forward",
                         fio2_observed_hour=4.5),
    ("h07a", s(11)): dict(device_category="imv", mode_category="acvc", fio2_set=0.4),
    ("h09", 3): dict(device_category="nippv", tidal_volume_set=None),
    ("h09", 4): dict(device_category="nippv", device_name="bipap", mode_category="ps_or_cpap", fio2_set=0.6,
                     fio2_source="carried_forward"),
    ("h09", 5): dict(device_category="nippv", fio2_set=0.5, fio2_source="charted"),
    ("h09", 6): dict(device_category="nippv", device_name="nc", mode_category=None, fio2_set=None, peep_set=5.0),
    ("h09", 7): dict(device_category="nasal_cannula", fio2_set=None, lpm_set=3.0, peep_set=5.0),
    ("h10", s(89)): dict(device_category="imv", fio2_set=0.5, fio2_source="carried_forward", tracheostomy=1),
    ("h10", s(90)): dict(device_category="trach_collar", mode_category="acvc", fio2_set=None, fio2_source=None,
                         tracheostomy=1),
    ("h10", 92): dict(device_category="trach_collar", fio2_set=0.35, fio2_source="charted"),
    ("h10", s(92)): dict(device_category="trach_collar", fio2_set=None),
    ("h11", s(4)): dict(device_category="room_air", fio2_set=0.21, fio2_source="room_air_default"),
    ("h12", 50): dict(device_category="imv", device_name="vent a", mode_category="prvc"),
    ("h12", 65): dict(device_category="imv", fio2_set=0.4, fio2_source="charted"),
    ("h13", s(55)): dict(device_category="imv", fio2_set=0.6, fio2_source="carried_forward"),
    ("h13", 56): dict(device_category="t_piece", mode_category="acvc", fio2_set=None, fio2_source=None),
}
# Rows the waterfall must hold exactly one of (the other row at that time was dropped).
WATERFALL_ONE_ROW = [("h09", 5), ("h09", 7)]
# Hospitalizations using only clifpy's rules: the port must match clifpy 0.4.9 on every row. Not h10: with
# pandas >= 2, clifpy's trach-collar fill (groupby(breaker).apply) adds the group key to the index, the result
# no longer aligns, and every setting in the block is blanked, charted values included.
WATERFALL_CLIFPY_SAME = ["h07a", "h09", "h11"]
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
    "outliers.labs.albumin.wrong_unit": 1,
    "primary.crrt_dose_initial_source.first_record": 1,
    "with_avvh.crrt_dose_initial_source.first_record": 0,
    **{f"{d}.{k}": n for d in ("primary", "with_avvh") for k, n in {
        "tpn_before_t0": 1, "steroids_before_t0": 2, "steroids_after_t0": 1, "albuterol_before_t0": 1,
        "albuterol_after_t0": 2, "phos_repletion_after_t0": 2}.items()},
    "outliers.respiratory_support.fio2_set.rescaled": 1,
    "outliers.respiratory_support.fio2_set.out_of_range": 0,
    **{f"{d}.{k}": n for d in ("primary", "with_avvh") for k, n in {
        "sf_spo2_above_cutoff": 1,
        "pf_pairs.charted": 1, "pf_pairs.carried_forward": 4, "pf_pairs.room_air_default": 0, "pf_pairs.no_fio2": 2,
        "sf_pairs.charted": 2, "sf_pairs.carried_forward": 2, "sf_pairs.room_air_default": 1, "sf_pairs.no_fio2": 3,
    }.items()},
    "primary.no_resp_support_before_t0": 1,
    "with_avvh.no_resp_support_before_t0": 2,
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

# 03 ground truth: (cohort_definition, patient_id) -> expected outcomes. Baseline = last plasma phosphate in
# the 72 h before t0 (outliers blanked; p11's urine value and the draw at t0 do not count).
_BASELINE = {"p01": 3.5, "p05": 3.0, "p07": 3.0, "p09": 3.0, "p10": 3.0, "p12": 3.0, "p13": 3.0, "p14": 3.0,
             "p16": 3.0, "p17": 3.0}
_UNMEASURED = dict(phosphate_measured_after_t0=False, n_phosphate_after_t0=0, phosphate_nadir=None, hypophos=None,
                   severe_hypophos=None, hours_to_hypophos=None, hours_to_severe_hypophos=None, days_hypophos=None,
                   days_severe_hypophos=None, hours_phosphate_observed=0.0, hours_hypophosphatemic=None,
                   no_recheck_after_low=None)
# Days = 24 h blocks from t0 with a low draw. p01: lows at 20 and 30 (block 0) and 105 (block 3, severe)
_MEASURED = {
    "p01": dict(n_phosphate_after_t0=3, phosphate_nadir=1.4, hypophos=True, severe_hypophos=True, hours_to_hypophos=20.0,
                hours_to_severe_hypophos=95.0, days_hypophos=2, days_severe_hypophos=1, hours_phosphate_observed=85.0,
                hours_hypophosphatemic=75.0, no_recheck_after_low=True),
    "p05": dict(n_phosphate_after_t0=2, phosphate_nadir=2.5, hypophos=False, severe_hypophos=False, days_hypophos=0,
                days_severe_hypophos=0, hours_phosphate_observed=58.0, hours_hypophosphatemic=0.0),
    "p07": dict(n_phosphate_after_t0=1, phosphate_nadir=2.0, hypophos=True, severe_hypophos=False, hours_to_hypophos=2.0,
                days_hypophos=1, days_severe_hypophos=0, hours_phosphate_observed=56.0, hours_hypophosphatemic=56.0),
    "p11": dict(n_phosphate_after_t0=2, phosphate_nadir=1.9, hypophos=True, severe_hypophos=False, hours_to_hypophos=0.0,
                days_hypophos=1, days_severe_hypophos=0, hours_phosphate_observed=58.0, hours_hypophosphatemic=58.0,
                no_recheck_after_low=False),
}
_REPLETION_DURING_CRRT = {"p01": 38.0, "p03": 10.0}


def _outcomes(pid, cohort_row):
    _, t0, crrt_end, window_end, *_ = cohort_row
    rrt_days = max(1, -(-(crrt_end - t0) // 24))
    mmol = _REPLETION_DURING_CRRT.get(pid, 0.0)
    measured = {**_UNMEASURED, **({"phosphate_measured_after_t0": True, **_MEASURED[pid]} if pid in _MEASURED else {})}
    return dict(phosphate_baseline=_BASELINE.get(pid), phosphate_window_hours=float(window_end - t0),
                phosphate_window_days=max(1, -(-(window_end - t0) // 24)), **measured,
                rrt_days=rrt_days, phos_repletion_mmol_during_crrt=mmol, phos_repletion_mmol_per_rrt_day=mmol / rrt_days)


OUTCOMES = {(d, pid): _outcomes(pid, row) for d, rows in EXPECTED["cohort"].items() for pid, row in rows.items()}

# Stage 2. Hours are from t0. new_imv_after_t0 is missing for patients on IMV at t0. VFD and competing risk:
# on IMV at t0, no trach on admission; VFD counts IMV hours from t0 to t0 + 28 d. Intubation = start of the IMV
# episode in progress at t0. p01 IMV 10-20 and 40-60 after t0: 30 h; p03 10-250 (liberated to trach collar):
# 240 h; p07 10-12: 2 h; p15 100-370: 270 h; p12 discharged on IMV and p14 died: 0. p05 (new IMV after t0), p10
# and p13 (off IMV before t0) are not in the VFD cohort.
_RESP_NONE = dict(trach_source="airway", new_imv_after_t0=False, hours_to_new_imv=None, trach_on_admission=False,
                  trach_before_t0=False, hours_to_trach=None, vfd_eligible=False, intubation_hours_from_t0=None,
                  vfd28=None, cr_eligible=False, cr_event=None, cr_hours=None)


def _vfd(imv_hours):
    return dict(vfd_eligible=True, vfd28=28 - imv_hours / 24 if imv_hours is not None else 0)


def _cr(event, hours, intubation):
    return dict(new_imv_after_t0=None, cr_eligible=True, cr_event=event, cr_hours=hours,
                intubation_hours_from_t0=intubation)


_RESP = {
    "p01": {**_vfd(30), **_cr("extubated", 50.0, -5.0)},
    "p03": {**_vfd(240), **_cr("trach", 188.0, -9.0), "hours_to_trach": 188.0},
    "p05": {"new_imv_after_t0": True, "hours_to_new_imv": 30.0},
    "p07": {**_vfd(2), **_cr("extubated", 2.0, -8.0)},
    "p10": {"trach_before_t0": True, "hours_to_trach": -21.0},
    "p12": {**_vfd(None), **_cr("censored", 330.0, -20.0)},
    "p14": {**_vfd(None), **_cr("died", 320.0, -5.0)},
    "p15": {**_vfd(270), **_cr("extubated", 270.0, -10.0)},
}
for (_d, _pid), _v in OUTCOMES.items():
    _v.update({**_RESP_NONE, **_RESP.get(_pid, {})})
OUTCOMES[("primary", "p17")].update(trach_on_admission=True, new_imv_after_t0=None, intubation_hours_from_t0=-10.0)
OUTCOMES[("with_avvh", "p17")].update(trach_on_admission=True, new_imv_after_t0=True, hours_to_new_imv=30.0)
OUTCOMES[("with_avvh", "p16")].update(new_imv_after_t0=True, hours_to_new_imv=90.0)
# First successful extubation after t0, within follow-up. p01 counts its second extubation (the first was
# followed by reintubation); p03 is liberated to trach collar after the trach that was its competing event;
# p10 and p13 are extubated before t0; p14 died within 48 h; p05, p12 and p17 are still on IMV at the end of
# their respiratory data.
_EXTUBATION = {"p01": 50.0, "p03": 240.0, "p07": 2.0, "p15": 270.0, "p16": 110.0}
for (_d, _pid), _v in OUTCOMES.items():
    _v.update(hours_to_extubation_after_t0=_EXTUBATION.get(_pid))
# Stage 3. Hours from t0; length of stay in days. ICU stays end at 300 except p10 (120); discharge is at 400
# except p01 (1000); admission at 0.
_DEATHS = {"p09": dict(death_hours_from_t0=390.0, death_last_vital_hours_from_t0=385.0, death_time_gap_hours=5.0),
           "p14": dict(death_hours_from_t0=320.0, death_last_vital_hours_from_t0=321.0, death_time_gap_hours=-1.0),
           "p16": dict(death_hours_from_t0=390.0)}
for (_d, _pid), _v in OUTCOMES.items():
    _row = EXPECTED["cohort"][_d][_pid]
    _v.update({"in_hospital_death": _pid in _DEATHS, "death_hours_from_t0": None,
               "death_last_vital_hours_from_t0": None, "death_time_gap_hours": None, **_DEATHS.get(_pid, {})},
              icu_los_days=((120 if _pid == "p10" else 300) - _row[5]) / 24,
              hospital_los_days=(1000 if _pid == "p01" else 400) / 24)

# A site without the airway table: trach times come from respiratory_support.tracheostomy instead
NO_AIRWAY_OUTCOMES = {
    ("primary", "p03"): dict(trach_source="respiratory_support", hours_to_trach=190.0, cr_event="trach", cr_hours=190.0),
    ("primary", "p10"): dict(trach_source="respiratory_support", hours_to_trach=-20.0, trach_before_t0=True),
    ("primary", "p17"): dict(trach_source="respiratory_support", trach_on_admission=True, hours_to_trach=None),
}
# ("primary", "p01") phosphate timeline: hours from t0 -> value (the 72 h lookback to the window end)
TIMELINE_P01 = {-5.0: 3.5, 10.0: 3.0, 20.0: 2.2, 95.0: 1.4}
OUTCOME_COUNTS = {
    **{f"{d}.{k}": n for d in ("primary", "with_avvh") for k, n in {
        "hypophos": 3, "severe_hypophos": 1, "no_recheck_after_low.true": 1,
        "no_recheck_after_low.window_too_short": 1, "phos_repletion_during_crrt": 2}.items()},
    "primary.patients": 12, "primary.phosphate_not_measured_after_t0": 8,
    "with_avvh.patients": 13, "with_avvh.phosphate_not_measured_after_t0": 9,
    **{f"{d}.{k}": n for d in ("primary", "with_avvh") for k, n in {
        "trach_on_admission": 1, "trach_before_t0": 1, "vfd_eligible": 6, "cr_eligible": 6,
        "cr_event.extubated": 3, "cr_event.died": 1, "cr_event.trach": 1, "cr_event.censored": 1}.items()},
    "primary.new_imv_after_t0": 1, "with_avvh.new_imv_after_t0": 3,
    "primary.trach_source.airway": 12, "with_avvh.trach_source.airway": 13,
    **{f"{d}.{k}": n for d in ("primary", "with_avvh") for k, n in {
        "death_last_vital_after_discharge": 1, "death.hospice": 1}.items()},
    "primary.in_hospital_death": 2, "primary.death.expired": 1, "primary.death_without_vitals": 0,
    "with_avvh.in_hospital_death": 3, "with_avvh.death.expired": 2, "with_avvh.death_without_vitals": 1,
}


def main():
    data = DEV / "clif"
    data.mkdir(parents=True, exist_ok=True)
    for name, rows in [("hospitalization", hosp), ("adt", adt), ("renal_replacement_therapy", rrt), ("labs", labs),
                       ("patient", list(patients.values())), ("vitals", vitals), ("hospital_diagnosis", dx),
                       ("medication_admin_continuous", med_continuous),
                       ("medication_admin_intermittent", med_intermittent),
                       ("input", fluid_in), ("output", fluid_out), ("mcs", mcs), ("airway", airway)]:
        pd.DataFrame(rows).to_parquet(data / f"clif_{name}.parquet", index=False)
    pd.DataFrame(resp).astype({**{c: "float64" for c in RESP_SETTINGS}, "tracheostomy": "Int64"}).to_parquet(
        data / "clif_respiratory_support.parquet", index=False)
    (DEV / "config.dev.json").write_text(json.dumps({
        "site": "SYNTHETIC", "data_directory": str(data), "filetype": "parquet", "timezone": "US/Central",
        "clif_version": "3.0.0", "small_cell_threshold": 11, "redact_site_names": [], "output_root": "output",
        "crrt_fluid_phosphate_periods": CRRT_FLUID_PHOSPHATE_PERIODS,
    }, indent=2) + "\n")
    print(f"wrote synthetic CLIF 3.0 tables to {data}")


if __name__ == "__main__":
    main()
