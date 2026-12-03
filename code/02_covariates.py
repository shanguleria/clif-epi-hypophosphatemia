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
6. crrt_dose             modality; initial dose; time-weighted dose over each window, mL/kg/h
   infusion              continuous TPN and insulin rates and how long each holds
7. medications           TPN, insulin infusion, intermittent insulin and total insulin units, phosphate window
8. phosphate_repletion   any, mmol, mmol by route: lookback before t0 to the phosphate window end; and before t0 alone
9. enteral_nutrition     any enteral nutrition in the phosphate window
10. crrt_fluid_at_t0     the site's CRRT fluid in use on t0's date, and whether it contains phosphate
11. daily_fluids         input, output and net per 24 h block from t0 (saved as its own file)
12. fluid_balance        net balance over the blocks before t0

13. covariates           1, 2, 4 and 6–10, 12 joined on (cohort_definition, patient_id)
"""
from datetime import timedelta

from utils import Step

step = Step(__file__, tables=["hospitalization", "patient", "vitals", "hospital_diagnosis",
                              "renal_replacement_therapy", "medication_admin_continuous",
                              "medication_admin_intermittent", "input", "output"],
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
    )
    SELECT c.cohort_definition, c.patient_id, m.crrt_modality,
           f.dose_rate_ml_hr / s.weight_kg AS crrt_dose_initial,
           {window_columns}
    FROM cohort c
    JOIN body_size s USING (cohort_definition, patient_id)
    LEFT JOIN first_record m USING (cohort_definition, patient_id)
    LEFT JOIN first_rate f USING (cohort_definition, patient_id)
    LEFT JOIN by_window w USING (cohort_definition, patient_id)
    GROUP BY c.cohort_definition, c.patient_id, m.crrt_modality, f.dose_rate_ml_hr, s.weight_kg
""")

step.lookup("infusion_med", {"med_category": "VARCHAR", "kind": "VARCHAR"},
            [(m, "tpn") for m in meds["tpn_categories"]]
            + [(m, "insulin") for m in meds["insulin_infusion_categories"]])
step.lookup("intermittent_med", {"med_category": "VARCHAR", "kind": "VARCHAR"},
            [(m, "tpn") for m in meds["tpn_categories"]]
            + [(m, "insulin") for m in meds["insulin_intermittent_categories"]])

# A not-administered row (e.g. stopped) sets the rate to 0 until the next row.
step.table("infusion", """
    SELECT c.cohort_definition, c.patient_id, k.kind, m.admin_dttm AS rate_from,
           CASE WHEN m.mar_action_group = $given THEN m.med_dose ELSE 0 END AS rate,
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
           coalesce(t.mmol_before_t0, 0) > 0 AS phos_repletion_before_t0,
           coalesce(t.mmol_before_t0, 0) AS phos_repletion_mmol_before_t0
    FROM cohort c
    LEFT JOIN totals t USING (cohort_definition, patient_id)
""", lookback=timedelta(hours=repletion["lookback_before_t0_hours"]), group=repletion["med_group"],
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

step.lookup("crrt_fluid", {"fluid": "VARCHAR", "contains_phosphate": "BOOLEAN",
                           "start_date": "VARCHAR", "end_date": "VARCHAR"},
            [(f["name"], f["contains_phosphate"], f["start_date"], f.get("end_date"))
             for f in step.cfg.get("crrt_fluids", [])])
# A fluid is in use from start_date up to, but not including, end_date (open when end_date is null).
step.table("crrt_fluid_at_t0", """
    WITH t0_date AS (
        SELECT cohort_definition, patient_id, CAST(timezone($tz, t0) AS DATE) AS t0_date FROM cohort
    )
    SELECT d.cohort_definition, d.patient_id,
           string_agg(f.fluid, '; ' ORDER BY f.fluid) AS crrt_fluid,
           bool_or(f.contains_phosphate) AS crrt_fluid_contains_phosphate
    FROM t0_date d
    LEFT JOIN crrt_fluid f ON d.t0_date >= CAST(f.start_date AS DATE)
                          AND (f.end_date IS NULL OR d.t0_date < CAST(f.end_date AS DATE))
    GROUP BY d.cohort_definition, d.patient_id
""", tz=step.cfg["timezone"])

step.table("daily_fluids", """
    WITH days AS (
        SELECT cohort_definition, patient_id, hospitalization_id, t0, admission_dttm, discharge_dttm,
               unnest(range(-($before::BIGINT), CAST(floor(epoch(crrt_end - t0) / 86400) AS BIGINT) + 1)) AS day
        FROM cohort
    ), bounds AS (
        SELECT *, t0 + to_hours(24 * day) AS day_start, t0 + to_hours(24 * (day + 1)) AS day_end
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
""", before=fluids["days_before_t0"], unit=fluids["output_unit"])

step.table("fluid_balance", """
    SELECT cohort_definition, patient_id, sum(net_ml) AS net_balance_before_t0_ml
    FROM daily_fluids
    WHERE day < 0
    GROUP BY cohort_definition, patient_id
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
    JOIN crrt_fluid_at_t0 USING (cohort_definition, patient_id)
    JOIN fluid_balance USING (cohort_definition, patient_id)
    ORDER BY cohort_definition, patient_id
""")
step.save("daily_fluids")

counts = {}
definitions = [row[0] for row in step.con.execute("SELECT DISTINCT cohort_definition FROM cohort ORDER BY 1").fetchall()]
for name in definitions:
    where = "WHERE cohort_definition = $name"
    counts[f"{name}.patients"] = step.count(f"covariates {where}", name=name)
    for source in ("before_t0", "first_recorded"):
        counts[f"{name}.weight_source.{source}"] = step.count(
            f"covariates {where} AND weight_source = $source", name=name, source=source)
    for column in step.columns("covariates"):
        if column not in ("cohort_definition", "patient_id"):
            counts[f"{name}.missing.{column}"] = step.count(f"covariates {where} AND {column} IS NULL", name=name)
step.finish("covariates", counts=counts)
