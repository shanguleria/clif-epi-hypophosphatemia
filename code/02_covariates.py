"""Covariates: one row per cohort patient (per cohort definition), describing them at t0.

Stage 1: demographics, body size and comorbidity.
1. demographics          age, sex, race, ethnicity
   body_size_vitals      weight and height rows with a value (outliers already blanked by the loader)
2. body_size             weight (last in the lookback before t0, else first recorded), height, BMI
3. diagnosis_poa         present-on-admission ICD-10-CM codes on the index hospitalization, undotted
   esrd_code, charlson_code, charlson_hierarchy   code lists from definitions.yaml
4. comorbidity           ESRD flag and Charlson index; missing when the hospitalization has no codes
5. covariates            1, 2 and 4 joined on (cohort_definition, patient_id)
"""
from datetime import timedelta

from utils import Step

step = Step(__file__, tables=["hospitalization", "patient", "vitals", "hospital_diagnosis"],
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

step.table("covariates", """
    SELECT *
    FROM demographics
    JOIN body_size USING (cohort_definition, patient_id)
    JOIN comorbidity USING (cohort_definition, patient_id)
    ORDER BY cohort_definition, patient_id
""")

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
