"""Covariates: one row per cohort patient (per cohort definition), describing them at t0.

Stage 1: demographics, body size and comorbidity.
1. demographics          age, sex, race, ethnicity
   body_size_vitals      weight and height rows with a value (outliers already blanked by the loader)
2. body_size             weight (last in the lookback before t0, else first recorded), height, BMI
3. diagnosis_poa         present-on-admission ICD-10-CM codes on the index hospitalization, undotted
   esrd_code, charlson_code, charlson_hierarchy   code lists from definitions.yaml
4. comorbidity           ESRD flag and Charlson index; missing when the hospitalization has no codes

Stage 2: CRRT, medications and fluids. "Phosphate window" = t0 to phosphate_window_end.
   crrt_definition       qualifying modes per cohort definition, as in 01
   crrt_rates            index-episode CRRT records with their dose rate and how long it holds
6. crrt_dose             modality; initial dose (median over the first hours, else the first record);
                         time-weighted dose over each window, mL/kg/h
   infusion              continuous TPN, insulin, albuterol and vasopressor rates and how long each holds
7. medications           TPN, insulin infusion, intermittent insulin and total insulin units, phosphate window
8. phosphate_repletion   any, mmol, mmol by route: lookback before t0 to the phosphate window end; mmol before t0
9. enteral_nutrition     any enteral nutrition in the phosphate window
   exposure_use          each use of TPN, insulin, enteral nutrition, phosphate repletion, systemic steroids
                         and albuterol: an infusion interval or a point in time
10. exposures            for each: any use in the lookback before t0, hours from t0 to the first use in the
                         phosphate window; steroid and albuterol flags for the phosphate window
11. crrt_fluid_at_t0     whether the site's CRRT fluid contained phosphate on t0's date (site config)
12. daily_fluids         input, output and net per day block from t0 (saved as its own file)
13. fluid_balance        net balance over the blocks before t0

Stage 3: severity. "Window" = the severity window before t0.
14. map_before_t0        lowest MAP in the window
    nee_drug, dose_unit_conversion   Goradia weights and unit conversions from definitions.yaml
    vasopressor_rates    each vasopressor rate held in the window, as norepinephrine equivalents (NEE)
15. vasopressors         highest total NEE in the window; 0 with no vasopressor, missing if a dose is unknown
16. ecmo                 any ECMO record in the window; missing if the site has no mcs table
    severity_labs_long   bilirubin and INR: highest in the window, else the last in the fallback lookback
17. severity_labs        the same, one column per lab, with where each value came from
18. albumin              last plasma albumin in the lookback before t0
    creatinine_before_t0 plasma creatinine from admission to t0
19. kdigo                lowest and highest creatinine before t0 and the KDIGO stage they give

Stage 4: respiratory, over the same window.
    resp_waterfall       the respiratory-support waterfall (code/resp_waterfall.py; saved as its own file)
    resp_last_before_t0  the last waterfall row at or before t0
20. imv_at_t0            IMV in effect at t0; false with no respiratory support charted before t0
    oxygenation_measured PaO2 and SpO2 in the window
    oxygenation_pairs    each paired with the FiO2 of the latest waterfall row in the lookback; S/F only at
                         SpO2 up to the cut-off
21. oxygenation          lowest P/F and S/F, with where each one's FiO2 came from

22. covariates           1, 2, 4, 6–11, 13–21 joined on (cohort_definition, patient_id)
"""
from datetime import timedelta

from resp_waterfall import build_waterfall
from utils import Step

step = Step(__file__, tables=["hospitalization", "patient", "vitals", "hospital_diagnosis",
                              "renal_replacement_therapy", "medication_admin_continuous",
                              "medication_admin_intermittent", "input", "output", "labs", "mcs",
                              "respiratory_support"],
            upstream={"cohort": "01_cohort"})
covariates = step.defs("covariates")
body = covariates["body_size"]

step.table("demographics", """
    SELECT c.cohort_definition, c.patient_id, h.age_at_admission AS age,
           p.sex_category, p.race_category, p.ethnicity_category
    FROM cohort c
    JOIN hospitalization h ON h.hospitalization_id = c.hospitalization_id
    LEFT JOIN patient p ON p.patient_id = c.patient_id
""")

step.table("body_size_vitals", """
    SELECT hospitalization_id, vital_category, recorded_dttm, vital_value
    FROM vitals
    WHERE hospitalization_id IN (SELECT hospitalization_id FROM cohort)
      AND vital_category IN ($weight, $height)
      AND vital_value IS NOT NULL
""", weight=body["weight_vital_category"], height=body["height_vital_category"])

# Ties on recorded_dttm break on vital_value so the chosen weight is deterministic.
step.table("body_size", """
    WITH weights AS (
        SELECT c.cohort_definition, c.patient_id, v.recorded_dttm, v.vital_value,
               v.recorded_dttm BETWEEN c.t0 - $lookback::INTERVAL AND c.t0 AS in_lookback
        FROM cohort c
        JOIN body_size_vitals v ON v.hospitalization_id = c.hospitalization_id
        WHERE v.vital_category = $weight
    ), last_before_t0 AS (
        SELECT cohort_definition, patient_id, vital_value AS weight_kg
        FROM weights
        WHERE in_lookback
        QUALIFY row_number() OVER (PARTITION BY cohort_definition, patient_id
                                   ORDER BY recorded_dttm DESC, vital_value) = 1
    ), first_recorded AS (
        SELECT cohort_definition, patient_id, vital_value AS weight_kg
        FROM weights
        QUALIFY row_number() OVER (PARTITION BY cohort_definition, patient_id
                                   ORDER BY recorded_dttm, vital_value) = 1
    ), height AS (
        SELECT c.cohort_definition, c.patient_id, median(v.vital_value) AS height_cm
        FROM cohort c
        JOIN body_size_vitals v ON v.hospitalization_id = c.hospitalization_id
        WHERE v.vital_category = $height
        GROUP BY c.cohort_definition, c.patient_id
    )
    SELECT c.cohort_definition, c.patient_id,
           coalesce(b.weight_kg, f.weight_kg) AS weight_kg,
           CASE WHEN b.weight_kg IS NOT NULL THEN 'before_t0'
                WHEN f.weight_kg IS NOT NULL THEN 'first_recorded' END AS weight_source,
           h.height_cm,
           coalesce(b.weight_kg, f.weight_kg) / power(h.height_cm / 100, 2) AS bmi
    FROM cohort c
    LEFT JOIN last_before_t0 b USING (cohort_definition, patient_id)
    LEFT JOIN first_recorded f USING (cohort_definition, patient_id)
    LEFT JOIN height h USING (cohort_definition, patient_id)
""", weight=body["weight_vital_category"], height=body["height_vital_category"],
     lookback=timedelta(hours=body["weight_lookback_before_t0_hours"]))

step.table("diagnosis_poa", """
    SELECT DISTINCT hospitalization_id, replace(upper(trim(diagnosis_code)), '.', '') AS code
    FROM hospital_diagnosis
    WHERE poa_present = 1
      AND upper(diagnosis_code_format) = $code_format
      AND hospitalization_id IN (SELECT hospitalization_id FROM cohort)
""", code_format=covariates["diagnosis_code_format"])

step.lookup("esrd_code", {"code_prefix": "VARCHAR"}, [(code,) for code in covariates["esrd_codes"]])
step.lookup("charlson_code", {"condition": "VARCHAR", "weight": "INTEGER", "code_prefix": "VARCHAR"},
            [(condition, spec["weight"], code)
             for condition, spec in covariates["charlson"].items() for code in spec["codes"]])
step.lookup("charlson_hierarchy", {"milder": "VARCHAR", "more_severe": "VARCHAR"},
            [tuple(pair) for pair in covariates["charlson_hierarchy"]])

step.table("comorbidity", """
    WITH coded AS (
        SELECT DISTINCT hospitalization_id
        FROM hospital_diagnosis
        WHERE upper(diagnosis_code_format) = $code_format
    ), esrd AS (
        SELECT DISTINCT d.hospitalization_id
        FROM diagnosis_poa d
        JOIN esrd_code e ON starts_with(d.code, e.code_prefix)
    ), condition_present AS (
        SELECT DISTINCT d.hospitalization_id, c.condition, c.weight
        FROM diagnosis_poa d
        JOIN charlson_code c ON starts_with(d.code, c.code_prefix)
    ), condition_counted AS (
        SELECT p.*
        FROM condition_present p
        WHERE NOT EXISTS (
            SELECT 1
            FROM charlson_hierarchy hier
            JOIN condition_present severe ON severe.hospitalization_id = p.hospitalization_id
                                         AND severe.condition = hier.more_severe
            WHERE hier.milder = p.condition)
    ), charlson AS (
        SELECT hospitalization_id, sum(weight)::INTEGER AS charlson_index
        FROM condition_counted
        GROUP BY hospitalization_id
    )
    SELECT c.cohort_definition, c.patient_id,
           CASE WHEN k.hospitalization_id IS NULL THEN NULL ELSE e.hospitalization_id IS NOT NULL END AS esrd,
           CASE WHEN k.hospitalization_id IS NULL THEN NULL ELSE coalesce(ch.charlson_index, 0) END AS charlson_index
    FROM cohort c
    LEFT JOIN coded k ON k.hospitalization_id = c.hospitalization_id
    LEFT JOIN esrd e ON e.hospitalization_id = c.hospitalization_id
    LEFT JOIN charlson ch ON ch.hospitalization_id = c.hospitalization_id
""", code_format=covariates["diagnosis_code_format"])

# Stage 2: CRRT, medications and fluids.
dose = covariates["crrt_dose"]
meds = covariates["medications"]
repletion = covariates["phosphate_repletion"]
exposure_lookback = covariates["exposure_lookback_before_t0_hours"]
fluids = covariates["daily_fluids"]

step.lookup("crrt_definition", {"cohort_definition": "VARCHAR", "mode_category": "VARCHAR"},
            [(name, mode) for name, modes in step.defs("cohort.crrt_modes").items() for mode in modes])

# Ties on recorded_dttm break on the dialysate rate so the carried rate is deterministic.
step.table("crrt_rates", """
    SELECT c.cohort_definition, c.patient_id, r.recorded_dttm, r.mode_category,
           CASE WHEN coalesce(r.dialysate_flow_rate, r.pre_filter_replacement_fluid_rate,
                              r.post_filter_replacement_fluid_rate) IS NOT NULL
                THEN coalesce(r.dialysate_flow_rate, 0) + coalesce(r.pre_filter_replacement_fluid_rate, 0)
                     + coalesce(r.post_filter_replacement_fluid_rate, 0) END AS dose_rate_ml_hr,
           least(lead(r.recorded_dttm) OVER (PARTITION BY c.cohort_definition, c.patient_id
                                             ORDER BY r.recorded_dttm, r.dialysate_flow_rate),
                 r.recorded_dttm + $carry::INTERVAL, c.crrt_end) AS rate_until
    FROM cohort c
    JOIN renal_replacement_therapy r ON r.hospitalization_id = c.hospitalization_id
                                    AND r.recorded_dttm BETWEEN c.t0 AND c.crrt_end
    JOIN crrt_definition d ON d.cohort_definition = c.cohort_definition
                          AND d.mode_category = r.mode_category
""", carry=timedelta(hours=dose["rate_carry_forward_max_hours"]))

step.lookup("dose_window", {"window_hours": "INTEGER"}, [(int(h),) for h in dose["windows_hours"]])
window_columns = ",\n           ".join(
    f"max(w.mean_rate_ml_hr) FILTER (WHERE w.window_hours = {int(h)}) / s.weight_kg AS crrt_dose_{int(h)}h"
    for h in dose["windows_hours"])
step.table("crrt_dose", f"""
    WITH held AS (
        SELECT r.cohort_definition, r.patient_id, w.window_hours, r.dose_rate_ml_hr,
               epoch(least(r.rate_until, c.t0 + to_hours(w.window_hours)) - r.recorded_dttm) / 3600 AS hours
        FROM crrt_rates r
        JOIN cohort c USING (cohort_definition, patient_id)
        CROSS JOIN dose_window w
        WHERE r.dose_rate_ml_hr IS NOT NULL
          AND r.recorded_dttm < c.t0 + to_hours(w.window_hours)
    ), by_window AS (
        SELECT cohort_definition, patient_id, window_hours,
               sum(dose_rate_ml_hr * hours) / nullif(sum(hours), 0) AS mean_rate_ml_hr
        FROM held
        GROUP BY cohort_definition, patient_id, window_hours
    ), first_record AS (
        SELECT cohort_definition, patient_id, mode_category AS crrt_modality
        FROM crrt_rates
        QUALIFY row_number() OVER (PARTITION BY cohort_definition, patient_id
                                   ORDER BY recorded_dttm, mode_category) = 1
    ), first_rate AS (
        SELECT cohort_definition, patient_id, dose_rate_ml_hr
        FROM crrt_rates
        WHERE dose_rate_ml_hr IS NOT NULL
        QUALIFY row_number() OVER (PARTITION BY cohort_definition, patient_id
                                   ORDER BY recorded_dttm, dose_rate_ml_hr) = 1
    ), initial_window AS (
        SELECT r.cohort_definition, r.patient_id, median(r.dose_rate_ml_hr) AS dose_rate_ml_hr
        FROM crrt_rates r
        JOIN cohort c USING (cohort_definition, patient_id)
        WHERE r.dose_rate_ml_hr IS NOT NULL AND r.recorded_dttm <= c.t0 + to_hours({int(dose["initial_window_hours"])})
        GROUP BY r.cohort_definition, r.patient_id
    )
    SELECT c.cohort_definition, c.patient_id, m.crrt_modality,
           coalesce(i.dose_rate_ml_hr, f.dose_rate_ml_hr) / s.weight_kg AS crrt_dose_initial,
           CASE WHEN s.weight_kg IS NULL THEN NULL
                WHEN i.dose_rate_ml_hr IS NOT NULL THEN 'initial_window'
                WHEN f.dose_rate_ml_hr IS NOT NULL THEN 'first_record' END AS crrt_dose_initial_source,
           {window_columns}
    FROM cohort c
    JOIN body_size s USING (cohort_definition, patient_id)
    LEFT JOIN first_record m USING (cohort_definition, patient_id)
    LEFT JOIN first_rate f USING (cohort_definition, patient_id)
    LEFT JOIN initial_window i USING (cohort_definition, patient_id)
    LEFT JOIN by_window w USING (cohort_definition, patient_id)
    GROUP BY c.cohort_definition, c.patient_id, m.crrt_modality, f.dose_rate_ml_hr, i.dose_rate_ml_hr, s.weight_kg
""")

step.lookup("infusion_med", {"med_category": "VARCHAR", "kind": "VARCHAR"},
            [(m, "tpn") for m in meds["tpn_categories"]]
            + [(m, "insulin") for m in meds["insulin_infusion_categories"]]
            + [(m, "albuterol") for m in meds["albuterol_infusion_categories"]]
            + [(m, "vasoactive") for m in covariates["severity"]["norepinephrine_equivalents"]])
step.lookup("intermittent_med", {"med_category": "VARCHAR", "kind": "VARCHAR"},
            [(m, "tpn") for m in meds["tpn_categories"]]
            + [(m, "insulin") for m in meds["insulin_intermittent_categories"]]
            + [(m, "steroids") for m in meds["steroid_categories"]]
            + [(m, "albuterol") for m in meds["albuterol_intermittent_categories"]])
step.lookup("steroid_route", {"route": "VARCHAR"}, [(r,) for r in meds["steroid_routes"]])

# A not-administered row (e.g. stopped) sets the rate to 0 until the next row.
step.table("infusion", """
    SELECT c.cohort_definition, c.patient_id, k.kind, m.med_category, m.admin_dttm AS rate_from,
           CASE WHEN m.mar_action_group = $given THEN m.med_dose ELSE 0 END AS rate,
           lower(trim(m.med_dose_unit)) AS dose_unit,
           least(lead(m.admin_dttm) OVER (PARTITION BY c.cohort_definition, c.patient_id, m.med_category
                                          ORDER BY m.admin_dttm),
                 m.admin_dttm + $carry::INTERVAL) AS rate_until
    FROM cohort c
    JOIN medication_admin_continuous m ON m.hospitalization_id = c.hospitalization_id
    JOIN infusion_med k ON k.med_category = m.med_category
    WHERE m.mar_action_group IN ($given, $not_given)
""", given=meds["administered_action_group"], not_given=meds["not_administered_action_group"],
     carry=timedelta(hours=meds["infusion_carry_forward_max_hours"]))

step.table("medications", """
    WITH infused AS (
        SELECT i.cohort_definition, i.patient_id, i.kind, i.rate,
               epoch(least(i.rate_until, c.phosphate_window_end) - greatest(i.rate_from, c.t0)) / 3600 AS hours
        FROM infusion i
        JOIN cohort c USING (cohort_definition, patient_id)
    ), infused_in_window AS (
        SELECT cohort_definition, patient_id,
               bool_or(kind = 'tpn' AND rate > 0) AS tpn_infusion,
               bool_or(kind = 'insulin' AND rate > 0) AS insulin_infusion,
               sum(rate * hours) FILTER (WHERE kind = 'insulin') AS insulin_infusion_units
        FROM infused
        WHERE hours > 0
        GROUP BY cohort_definition, patient_id
    ), given_in_window AS (
        SELECT c.cohort_definition, c.patient_id,
               bool_or(k.kind = 'tpn') AS tpn_intermittent,
               bool_or(k.kind = 'insulin') AS insulin_intermittent,
               sum(m.med_dose) FILTER (WHERE k.kind = 'insulin') AS insulin_intermittent_units
        FROM cohort c
        JOIN medication_admin_intermittent m ON m.hospitalization_id = c.hospitalization_id
                                            AND m.admin_dttm BETWEEN c.t0 AND c.phosphate_window_end
        JOIN intermittent_med k ON k.med_category = m.med_category
        WHERE m.mar_action_group = $given AND m.med_dose > 0
        GROUP BY c.cohort_definition, c.patient_id
    )
    SELECT c.cohort_definition, c.patient_id,
           coalesce(i.tpn_infusion, false) OR coalesce(g.tpn_intermittent, false) AS tpn,
           coalesce(i.insulin_infusion, false) AS insulin_infusion,
           coalesce(g.insulin_intermittent, false) AS insulin_intermittent,
           coalesce(i.insulin_infusion_units, 0) + coalesce(g.insulin_intermittent_units, 0) AS insulin_units
    FROM cohort c
    LEFT JOIN infused_in_window i USING (cohort_definition, patient_id)
    LEFT JOIN given_in_window g USING (cohort_definition, patient_id)
""", given=meds["administered_action_group"])

step.table("phosphate_repletion", """
    WITH given AS (
        SELECT c.cohort_definition, c.patient_id, m.admin_dttm < c.t0 AS before_t0,
               m.med_route_category, m.med_dose
        FROM cohort c
        JOIN medication_admin_intermittent m
          ON m.hospitalization_id = c.hospitalization_id
         AND m.admin_dttm BETWEEN c.t0 - $lookback::INTERVAL AND c.phosphate_window_end
        WHERE m.med_group = $group AND m.mar_action_group = $given AND m.med_dose > 0
    ), totals AS (
        SELECT cohort_definition, patient_id,
               sum(med_dose) AS mmol,
               sum(med_dose) FILTER (WHERE med_route_category = $iv) AS mmol_iv,
               sum(med_dose) FILTER (WHERE med_route_category = $enteral) AS mmol_enteral,
               sum(med_dose) FILTER (WHERE before_t0) AS mmol_before_t0
        FROM given
        GROUP BY cohort_definition, patient_id
    )
    SELECT c.cohort_definition, c.patient_id,
           coalesce(t.mmol, 0) > 0 AS phos_repletion,
           coalesce(t.mmol, 0) AS phos_repletion_mmol,
           coalesce(t.mmol_iv, 0) AS phos_repletion_mmol_iv,
           coalesce(t.mmol_enteral, 0) AS phos_repletion_mmol_enteral,
           coalesce(t.mmol_before_t0, 0) AS phos_repletion_mmol_before_t0
    FROM cohort c
    LEFT JOIN totals t USING (cohort_definition, patient_id)
""", lookback=timedelta(hours=exposure_lookback), group=repletion["med_group"],
     given=meds["administered_action_group"], iv=repletion["route_iv"], enteral=repletion["route_enteral"])

step.lookup("enteral_category", {"input_category": "VARCHAR"},
            [(category,) for category in covariates["enteral_nutrition_categories"]])
step.table("enteral_nutrition", """
    SELECT c.cohort_definition, c.patient_id,
           EXISTS (SELECT 1
                   FROM input i
                   JOIN enteral_category e ON e.input_category = i.input_category
                   WHERE i.hospitalization_id = c.hospitalization_id
                     AND i.recorded_dttm BETWEEN c.t0 AND c.phosphate_window_end
                     AND i.input_volume > 0) AS enteral_nutrition
    FROM cohort c
""")

# Every use of each exposure: an infusion running at a positive rate (from, until), or a point in time.
step.table("exposure_use", """
    SELECT cohort_definition, patient_id, kind AS exposure, rate_from AS use_from, rate_until AS use_until
    FROM infusion
    WHERE kind IN ('tpn', 'insulin', 'albuterol') AND rate > 0
    UNION ALL
    SELECT c.cohort_definition, c.patient_id, k.kind, m.admin_dttm, m.admin_dttm
    FROM cohort c
    JOIN medication_admin_intermittent m ON m.hospitalization_id = c.hospitalization_id
    JOIN intermittent_med k ON k.med_category = m.med_category
    WHERE m.mar_action_group = $given AND m.med_dose > 0
      AND (k.kind <> 'steroids' OR m.med_route_category IN (SELECT route FROM steroid_route))
    UNION ALL
    SELECT c.cohort_definition, c.patient_id, 'phos_repletion', m.admin_dttm, m.admin_dttm
    FROM cohort c
    JOIN medication_admin_intermittent m ON m.hospitalization_id = c.hospitalization_id
    WHERE m.med_group = $group AND m.mar_action_group = $given AND m.med_dose > 0
    UNION ALL
    SELECT c.cohort_definition, c.patient_id, 'enteral_nutrition', i.recorded_dttm, i.recorded_dttm
    FROM cohort c
    JOIN input i ON i.hospitalization_id = c.hospitalization_id
    JOIN enteral_category e ON e.input_category = i.input_category
    WHERE i.input_volume > 0
""", given=meds["administered_action_group"], group=repletion["med_group"])

# A use counts in [start, end) when it overlaps it; a point use when start <= time < end. After t0 the
# window is t0 to phosphate_window_end, end included; a use already running at t0 starts at hour 0.
EXPOSURES = ["tpn", "insulin", "enteral_nutrition", "phos_repletion", "steroids", "albuterol"]
WINDOW_FLAGS = ["steroids", "albuterol"]
exposure_columns = ",\n           ".join(
    [f"coalesce(bool_or(e.before_t0) FILTER (WHERE e.exposure = '{x}'), false) AS {x}_before_t0" for x in EXPOSURES]
    + [f"min(e.hours_to_start) FILTER (WHERE e.exposure = '{x}') AS {x}_hours_to_start" for x in EXPOSURES]
    + [f"count(e.hours_to_start) FILTER (WHERE e.exposure = '{x}') > 0 AS {x}" for x in WINDOW_FLAGS])
step.table("exposures", f"""
    WITH timed AS (
        SELECT u.cohort_definition, u.patient_id, u.exposure,
               u.use_from < c.t0 AND (u.use_until > c.t0 - $lookback::INTERVAL
                                      OR u.use_from >= c.t0 - $lookback::INTERVAL) AS before_t0,
               CASE WHEN u.use_from <= c.phosphate_window_end AND (u.use_until > c.t0 OR u.use_from >= c.t0)
                    THEN epoch(greatest(u.use_from, c.t0) - c.t0) / 3600 END AS hours_to_start
        FROM exposure_use u
        JOIN cohort c USING (cohort_definition, patient_id)
    )
    SELECT c.cohort_definition, c.patient_id,
           {exposure_columns}
    FROM cohort c
    LEFT JOIN timed e USING (cohort_definition, patient_id)
    GROUP BY c.cohort_definition, c.patient_id
""", lookback=timedelta(hours=exposure_lookback))

# A period runs from start_date up to, but not including, end_date (open when end_date is null). Missing
# when the site gives no periods.
phosphate_periods = step.cfg.get("crrt_fluid_phosphate_periods")
step.lookup("phosphate_fluid_period", {"start_date": "VARCHAR", "end_date": "VARCHAR"},
            [(p["start_date"], p.get("end_date")) for p in phosphate_periods or []])
step.table("crrt_fluid_at_t0", """
    WITH t0_date AS (
        SELECT cohort_definition, patient_id, CAST(timezone($tz, t0) AS DATE) AS t0_date FROM cohort
    )
    SELECT d.cohort_definition, d.patient_id,
           CASE WHEN $known THEN EXISTS (SELECT 1 FROM phosphate_fluid_period p
                                        WHERE d.t0_date >= CAST(p.start_date AS DATE)
                                          AND (p.end_date IS NULL OR d.t0_date < CAST(p.end_date AS DATE)))
                END AS crrt_fluid_contains_phosphate
    FROM t0_date d
""", tz=step.cfg["timezone"], known=phosphate_periods is not None)

step.table("daily_fluids", """
    WITH days AS (
        SELECT cohort_definition, patient_id, hospitalization_id, t0, admission_dttm, discharge_dttm,
               unnest(range(-($before::BIGINT), CAST(floor(epoch(crrt_end - t0) / 3600 / $day_hours) AS BIGINT) + 1)) AS day
        FROM cohort
    ), bounds AS (
        SELECT *, t0 + to_hours($day_hours * day) AS day_start, t0 + to_hours($day_hours * (day + 1)) AS day_end
        FROM days
    ), fluid_in AS (
        SELECT b.cohort_definition, b.patient_id, b.day, sum(i.input_volume) AS input_ml
        FROM bounds b
        JOIN input i ON i.hospitalization_id = b.hospitalization_id
                    AND i.recorded_dttm >= b.day_start AND i.recorded_dttm < b.day_end
        GROUP BY b.cohort_definition, b.patient_id, b.day
    ), fluid_out AS (
        SELECT b.cohort_definition, b.patient_id, b.day, sum(o.output_value) AS output_ml
        FROM bounds b
        JOIN output o ON o.hospitalization_id = b.hospitalization_id
                     AND o.recorded_dttm >= b.day_start AND o.recorded_dttm < b.day_end
        WHERE lower(o.output_unit) = $unit
        GROUP BY b.cohort_definition, b.patient_id, b.day
    )
    SELECT b.cohort_definition, b.patient_id, b.day, b.day_start, b.day_end,
           greatest(0, epoch(least(b.day_end, b.discharge_dttm) - greatest(b.day_start, b.admission_dttm)) / 3600)
               AS hours_in_hospital,
           i.input_ml, o.output_ml,
           CASE WHEN i.input_ml IS NOT NULL OR o.output_ml IS NOT NULL
                THEN coalesce(i.input_ml, 0) - coalesce(o.output_ml, 0) END AS net_ml
    FROM bounds b
    LEFT JOIN fluid_in i USING (cohort_definition, patient_id, day)
    LEFT JOIN fluid_out o USING (cohort_definition, patient_id, day)
    ORDER BY b.cohort_definition, b.patient_id, b.day
""", before=fluids["days_before_t0"], unit=fluids["output_unit"], day_hours=step.defs("day_hours"))

step.table("fluid_balance", """
    SELECT cohort_definition, patient_id, sum(net_ml) AS net_balance_before_t0_ml
    FROM daily_fluids
    WHERE day < 0
    GROUP BY cohort_definition, patient_id
""")

# Stage 3: severity over the window before t0.
severity = covariates["severity"]
window = timedelta(hours=severity["window_before_t0_hours"])

step.table("map_before_t0", """
    SELECT c.cohort_definition, c.patient_id, min(v.vital_value) AS map_min
    FROM cohort c
    LEFT JOIN vitals v ON v.hospitalization_id = c.hospitalization_id
                      AND v.vital_category = $map
                      AND v.recorded_dttm BETWEEN c.t0 - $window::INTERVAL AND c.t0
    GROUP BY c.cohort_definition, c.patient_id
""", map=severity["map_vital_category"], window=window)

nee = severity["norepinephrine_equivalents"]
conversions = severity["dose_unit_conversions"]
vasopressor_ranges = step.defs("outlier_ranges.medication_admin_continuous.ranges")
for drug, spec in nee.items():
    convertible = {c["from"] for c in conversions if c["to"] == spec["reference_unit"]}
    unconvertible = set(vasopressor_ranges[drug]["units"]) - convertible
    if unconvertible:
        raise ValueError(f"{drug}: no conversion to {spec['reference_unit']} for {sorted(unconvertible)}")
step.lookup("nee_drug", {"med_category": "VARCHAR", "weight": "DOUBLE", "reference_unit": "VARCHAR"},
            [(drug, spec["weight"], spec["reference_unit"]) for drug, spec in nee.items()])
step.lookup("dose_unit_conversion", {"from_unit": "VARCHAR", "to_unit": "VARCHAR", "factor": "DOUBLE",
                                     "divide_by_weight": "BOOLEAN"},
            [(c["from"], c["to"], c["multiply"] / c["divide"], c["divide_by_weight"]) for c in conversions])

# nee is NULL for a rate the loader blanked, or one in mcg/min or mg/hr when weight is missing; the
# patient's NEE is then missing rather than understated.
step.table("vasopressor_rates", """
    SELECT i.cohort_definition, i.patient_id, i.med_category,
           greatest(i.rate_from, c.t0 - $window::INTERVAL) AS rate_from, least(i.rate_until, c.t0) AS rate_until,
           CASE WHEN i.rate = 0 THEN 0
                ELSE i.rate * u.factor * d.weight / CASE WHEN u.divide_by_weight THEN s.weight_kg ELSE 1 END
           END AS nee
    FROM infusion i
    JOIN cohort c USING (cohort_definition, patient_id)
    JOIN body_size s USING (cohort_definition, patient_id)
    JOIN nee_drug d ON d.med_category = i.med_category
    LEFT JOIN dose_unit_conversion u ON u.from_unit = i.dose_unit AND u.to_unit = d.reference_unit
    WHERE i.rate_from < c.t0 AND i.rate_until > c.t0 - $window::INTERVAL
""", window=window)

# The summed rate only changes when a rate starts, so its highest value is at one of those moments.
step.table("vasopressors", """
    WITH nee_at_each_start AS (
        SELECT s.cohort_definition, s.patient_id, s.rate_from AS at, sum(r.nee) AS nee
        FROM (SELECT DISTINCT cohort_definition, patient_id, rate_from FROM vasopressor_rates) s
        JOIN vasopressor_rates r ON r.cohort_definition = s.cohort_definition AND r.patient_id = s.patient_id
                                AND r.rate_from <= s.rate_from AND s.rate_from < r.rate_until
        GROUP BY s.cohort_definition, s.patient_id, s.rate_from
    ), unknown AS (
        SELECT DISTINCT cohort_definition, patient_id FROM vasopressor_rates WHERE nee IS NULL
    )
    SELECT c.cohort_definition, c.patient_id,
           CASE WHEN u.patient_id IS NULL THEN coalesce(max(n.nee), 0) END AS nee_max
    FROM cohort c
    LEFT JOIN nee_at_each_start n USING (cohort_definition, patient_id)
    LEFT JOIN unknown u USING (cohort_definition, patient_id)
    GROUP BY c.cohort_definition, c.patient_id, u.patient_id
""")

if step.loaded("mcs"):
    step.table("ecmo", """
        SELECT c.cohort_definition, c.patient_id,
               EXISTS (SELECT 1
                       FROM mcs m
                       WHERE m.hospitalization_id = c.hospitalization_id
                         AND m.support_category = $ecmo
                         AND m.recorded_dttm BETWEEN c.t0 - $window::INTERVAL AND c.t0) AS ecmo
        FROM cohort c
    """, ecmo=severity["ecmo_support_category"], window=window)
else:
    step.table("ecmo", "SELECT cohort_definition, patient_id, NULL::BOOLEAN AS ecmo FROM cohort")

step.lookup("severity_lab", {"lab_category": "VARCHAR"}, [(lab,) for lab in severity["labs"]])
# Ties on the last collect time break on the higher value.
step.table("severity_labs_long", """
    WITH drawn AS (
        SELECT c.cohort_definition, c.patient_id, l.lab_category, l.lab_collect_dttm, l.lab_value_numeric AS value,
               l.lab_collect_dttm >= c.t0 - $window::INTERVAL AS in_window
        FROM cohort c
        JOIN labs l ON l.hospitalization_id = c.hospitalization_id
                   AND l.lab_collect_dttm BETWEEN c.t0 - $fallback::INTERVAL AND c.t0
        JOIN severity_lab s ON s.lab_category = l.lab_category
        WHERE l.lab_value_numeric IS NOT NULL
    )
    SELECT cohort_definition, patient_id, lab_category,
           CASE WHEN bool_or(in_window) THEN max(value) FILTER (WHERE in_window)
                ELSE first(value ORDER BY lab_collect_dttm DESC, value DESC) END AS value,
           CASE WHEN bool_or(in_window) THEN 'window' ELSE 'fallback' END AS source
    FROM drawn
    GROUP BY cohort_definition, patient_id, lab_category
""", window=window, fallback=timedelta(hours=severity["lab_fallback_lookback_before_t0_hours"]))
lab_columns = ",\n           ".join(
    f"max(l.value) FILTER (WHERE l.lab_category = '{lab}') AS {lab}, "
    f"max(l.source) FILTER (WHERE l.lab_category = '{lab}') AS {lab}_source"
    for lab in severity["labs"])
step.table("severity_labs", f"""
    SELECT c.cohort_definition, c.patient_id,
           {lab_columns}
    FROM cohort c
    LEFT JOIN severity_labs_long l USING (cohort_definition, patient_id)
    GROUP BY c.cohort_definition, c.patient_id
""")

albumin = covariates["albumin"]
# Several results at the latest time: the lowest.
step.table("albumin", """
    WITH drawn AS (
        SELECT c.cohort_definition, c.patient_id, l.lab_collect_dttm AS collected, l.lab_value_numeric AS value
        FROM cohort c
        JOIN labs l ON l.hospitalization_id = c.hospitalization_id
                   AND l.lab_collect_dttm BETWEEN c.t0 - $lookback::INTERVAL AND c.t0
        WHERE l.lab_category = $lab AND l.lab_specimen_category = $specimen AND l.lab_value_numeric IS NOT NULL
    ), latest AS (
        SELECT cohort_definition, patient_id, max(collected) AS collected
        FROM drawn
        GROUP BY cohort_definition, patient_id
    )
    SELECT c.cohort_definition, c.patient_id, min(d.value) AS albumin
    FROM cohort c
    LEFT JOIN latest t USING (cohort_definition, patient_id)
    LEFT JOIN drawn d ON d.cohort_definition = t.cohort_definition AND d.patient_id = t.patient_id
                     AND d.collected = t.collected
    GROUP BY c.cohort_definition, c.patient_id
""", lookback=timedelta(hours=albumin["lookback_before_t0_hours"]), lab=albumin["lab_category"],
     specimen=albumin["specimen_category"])

kdigo = severity["kdigo"]
step.table("creatinine_before_t0", """
    SELECT c.cohort_definition, c.patient_id, l.lab_collect_dttm AS collected, l.lab_value_numeric AS value
    FROM cohort c
    JOIN labs l ON l.hospitalization_id = c.hospitalization_id
               AND l.lab_category = $creatinine
               AND l.lab_specimen_category = $specimen
               AND l.lab_collect_dttm BETWEEN c.admission_dttm AND c.t0
    WHERE l.lab_value_numeric IS NOT NULL
""", creatinine=kdigo["creatinine_lab_category"], specimen=kdigo["specimen_category"])

step.table("kdigo", """
    WITH range_before_t0 AS (
        SELECT cohort_definition, patient_id, min(value) AS baseline, max(value) AS peak
        FROM creatinine_before_t0
        GROUP BY cohort_definition, patient_id
    ), rose AS (
        SELECT DISTINCT a.cohort_definition, a.patient_id
        FROM creatinine_before_t0 a
        JOIN creatinine_before_t0 b USING (cohort_definition, patient_id)
        WHERE b.collected > a.collected
          AND b.collected <= a.collected + $rise_within::INTERVAL
          AND b.value - a.value >= $rise
    ), criteria AS (
        SELECT c.cohort_definition, c.patient_id, k.baseline, k.peak, m.esrd,
               k.peak >= $ratio_1 * k.baseline OR r.patient_id IS NOT NULL AS stage_1_met
        FROM cohort c
        JOIN comorbidity m USING (cohort_definition, patient_id)
        LEFT JOIN range_before_t0 k USING (cohort_definition, patient_id)
        LEFT JOIN rose r USING (cohort_definition, patient_id)
    )
    SELECT cohort_definition, patient_id, baseline AS creatinine_baseline, peak AS creatinine_peak,
           CASE WHEN esrd OR peak IS NULL THEN NULL
                WHEN peak >= $ratio_3 * baseline THEN 3
                WHEN stage_1_met AND peak >= $absolute_3 THEN 3
                WHEN peak >= $ratio_2 * baseline THEN 2
                WHEN stage_1_met THEN 1
                ELSE 0 END AS kdigo_stage
    FROM criteria
""", rise_within=timedelta(hours=kdigo["stage_1_rise_within_hours"]), rise=kdigo["stage_1_rise_mg_dl"],
     ratio_1=kdigo["stage_1_ratio"], ratio_2=kdigo["stage_2_ratio"], ratio_3=kdigo["stage_3_ratio"],
     absolute_3=kdigo["stage_3_creatinine_mg_dl"])

# Stage 4: respiratory, over the same window before t0.
oxygenation = covariates["oxygenation"]
build_waterfall(step)

step.table("resp_last_before_t0", """
    SELECT c.cohort_definition, c.patient_id, w.device_category
    FROM cohort c
    JOIN resp_waterfall w ON w.hospitalization_id = c.hospitalization_id AND w.recorded_dttm <= c.t0
    QUALIFY row_number() OVER (PARTITION BY c.cohort_definition, c.patient_id ORDER BY w.seq DESC) = 1
""")
# No respiratory_support row before t0 counts as not on IMV.
step.table("imv_at_t0", """
    SELECT c.cohort_definition, c.patient_id, coalesce(l.device_category = $imv, false) AS imv_at_t0
    FROM cohort c
    LEFT JOIN resp_last_before_t0 l USING (cohort_definition, patient_id)
""", imv=step.defs("respiratory.imv_device_category"))

step.table("oxygenation_measured", """
    SELECT c.cohort_definition, c.patient_id, c.hospitalization_id, 'pf' AS ratio,
           l.lab_collect_dttm AS measured_dttm, l.lab_value_numeric AS value
    FROM cohort c
    JOIN labs l ON l.hospitalization_id = c.hospitalization_id
               AND l.lab_category = $pao2
               AND l.lab_collect_dttm BETWEEN c.t0 - $window::INTERVAL AND c.t0
    WHERE l.lab_value_numeric IS NOT NULL
    UNION ALL
    SELECT c.cohort_definition, c.patient_id, c.hospitalization_id, 'sf', v.recorded_dttm, v.vital_value
    FROM cohort c
    JOIN vitals v ON v.hospitalization_id = c.hospitalization_id
                 AND v.vital_category = $spo2
                 AND v.recorded_dttm BETWEEN c.t0 - $window::INTERVAL AND c.t0
    WHERE v.vital_value IS NOT NULL
""", pao2=oxygenation["pao2_lab_category"], spo2=oxygenation["spo2_vital_category"], window=window)

# Each value pairs only with the FiO2 in effect at its own time: the latest waterfall row in the lookback.
step.table("oxygenation_pairs", """
    SELECT m.*, w.fio2_set AS fio2, w.fio2_source
    FROM (SELECT *, row_number() OVER () AS measurement
          FROM oxygenation_measured
          WHERE ratio = 'pf' OR value <= $sf_max) m
    LEFT JOIN resp_waterfall w ON w.hospitalization_id = m.hospitalization_id
                              AND w.recorded_dttm BETWEEN m.measured_dttm - $lookback::INTERVAL AND m.measured_dttm
    QUALIFY row_number() OVER (PARTITION BY m.measurement ORDER BY w.seq DESC NULLS LAST) = 1
""", sf_max=oxygenation["sf_max_spo2"], lookback=timedelta(hours=oxygenation["fio2_lookback_hours"]))

# Ties on the lowest ratio break on the earlier measurement.
step.table("oxygenation", """
    WITH worst AS (
        SELECT cohort_definition, patient_id, ratio, value / fio2 AS ratio_value, fio2_source
        FROM oxygenation_pairs
        WHERE fio2 IS NOT NULL
        QUALIFY row_number() OVER (PARTITION BY cohort_definition, patient_id, ratio
                                   ORDER BY value / fio2, measured_dttm, fio2_source) = 1
    )
    SELECT c.cohort_definition, c.patient_id,
           max(w.ratio_value) FILTER (WHERE w.ratio = 'pf') AS pf_min,
           max(w.fio2_source) FILTER (WHERE w.ratio = 'pf') AS pf_fio2_source,
           max(w.ratio_value) FILTER (WHERE w.ratio = 'sf') AS sf_min,
           max(w.fio2_source) FILTER (WHERE w.ratio = 'sf') AS sf_fio2_source
    FROM cohort c
    LEFT JOIN worst w USING (cohort_definition, patient_id)
    GROUP BY c.cohort_definition, c.patient_id
""")

step.table("covariates", """
    SELECT *
    FROM demographics
    JOIN body_size USING (cohort_definition, patient_id)
    JOIN comorbidity USING (cohort_definition, patient_id)
    JOIN crrt_dose USING (cohort_definition, patient_id)
    JOIN medications USING (cohort_definition, patient_id)
    JOIN phosphate_repletion USING (cohort_definition, patient_id)
    JOIN enteral_nutrition USING (cohort_definition, patient_id)
    JOIN exposures USING (cohort_definition, patient_id)
    JOIN crrt_fluid_at_t0 USING (cohort_definition, patient_id)
    JOIN fluid_balance USING (cohort_definition, patient_id)
    JOIN map_before_t0 USING (cohort_definition, patient_id)
    JOIN vasopressors USING (cohort_definition, patient_id)
    JOIN ecmo USING (cohort_definition, patient_id)
    JOIN severity_labs USING (cohort_definition, patient_id)
    JOIN albumin USING (cohort_definition, patient_id)
    JOIN kdigo USING (cohort_definition, patient_id)
    JOIN imv_at_t0 USING (cohort_definition, patient_id)
    JOIN oxygenation USING (cohort_definition, patient_id)
    ORDER BY cohort_definition, patient_id
""")
step.save("daily_fluids")
step.save("resp_waterfall")

counts = {}
definitions = [row[0] for row in step.con.execute("SELECT DISTINCT cohort_definition FROM cohort ORDER BY 1").fetchall()]
for name in definitions:
    where = "WHERE cohort_definition = $name"
    counts[f"{name}.patients"] = step.count(f"covariates {where}", name=name)
    for source in ("before_t0", "first_recorded"):
        counts[f"{name}.weight_source.{source}"] = step.count(
            f"covariates {where} AND weight_source = $source", name=name, source=source)
    counts[f"{name}.crrt_dose_initial_source.first_record"] = step.count(
        f"covariates {where} AND crrt_dose_initial_source = 'first_record'", name=name)
    for x in EXPOSURES:
        counts[f"{name}.{x}_before_t0"] = step.count(f"covariates {where} AND {x}_before_t0", name=name)
        counts[f"{name}.{x}_after_t0"] = step.count(f"covariates {where} AND {x}_hours_to_start IS NOT NULL",
                                                   name=name)
    for lab in severity["labs"]:
        counts[f"{name}.{lab}_source.fallback"] = step.count(
            f"covariates {where} AND {lab}_source = 'fallback'", name=name)
    for stage in range(4):
        counts[f"{name}.kdigo_stage.{stage}"] = step.count(f"covariates {where} AND kdigo_stage = $stage",
                                                          name=name, stage=stage)
    counts[f"{name}.no_resp_support_before_t0"] = step.count(
        f"cohort {where} AND patient_id NOT IN (SELECT patient_id FROM resp_last_before_t0 {where})", name=name)
    counts[f"{name}.sf_spo2_above_cutoff"] = step.count(
        f"oxygenation_measured {where} AND ratio = 'sf' AND value > $sf_max", name=name,
        sf_max=oxygenation["sf_max_spo2"])
    for ratio in ("pf", "sf"):
        for source in ("charted", "room_air_default", "carried_forward"):
            counts[f"{name}.{ratio}_pairs.{source}"] = step.count(
                f"oxygenation_pairs {where} AND ratio = $ratio AND fio2_source = $source",
                name=name, ratio=ratio, source=source)
        counts[f"{name}.{ratio}_pairs.no_fio2"] = step.count(
            f"oxygenation_pairs {where} AND ratio = $ratio AND fio2 IS NULL", name=name, ratio=ratio)
    for column in step.columns("covariates"):
        if column not in ("cohort_definition", "patient_id"):
            counts[f"{name}.missing.{column}"] = step.count(f"covariates {where} AND {column} IS NULL", name=name)
step.finish("covariates", counts=counts)
