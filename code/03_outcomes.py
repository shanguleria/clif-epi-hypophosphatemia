"""Outcomes: one row per cohort patient (per cohort definition), joined with the cohort and covariates into
the analytic dataset. "Phosphate window" = t0 to phosphate_window_end, both ends included.

Stage 1: phosphate.
1. phosphate_draws        plasma phosphate per collection time (the lowest value when several share a time),
                          from the lookback before t0 to the phosphate window end
2. phosphate_baseline     the last draw before t0, within the lookback
   phosphate_in_window    the draws in the phosphate window, each with the time of the next one
3. phosphate_held         each in-window draw held until the next draw, the window end or the hold cap
4. phosphate_outcomes     measured, hypophosphatemia and severe hypophosphatemia, hours to each, nadir, hours
                          low and hours observed; missing when nothing is drawn in the window
5. phosphate_recheck      after the first low draw, no further draw within the recheck hours; missing when
                          the window ends first
6. repletion_per_rrt_day  phosphate given t0 to CRRT end, per started block of CRRT days
   phosphate_timeline     every draw in 1, hours from t0 (saved as its own file)

7. analytic               cohort, covariates and 2, 4-6 joined on (cohort_definition, patient_id)
"""
from datetime import timedelta

from utils import Step

step = Step(__file__, tables=["labs", "medication_admin_intermittent"],
            upstream={"cohort": "01_cohort", "covariates": "02_covariates"})
phosphate = step.defs("phosphate")
low, severe = phosphate["hypophosphatemia_below_mg_dl"], phosphate["severe_hypophosphatemia_below_mg_dl"]

step.table("phosphate_draws", """
    SELECT c.cohort_definition, c.patient_id, l.lab_collect_dttm AS drawn_at, min(l.lab_value_numeric) AS value
    FROM cohort c
    JOIN labs l ON l.hospitalization_id = c.hospitalization_id
               AND l.lab_collect_dttm >= c.t0 - $lookback::INTERVAL
               AND l.lab_collect_dttm <= c.phosphate_window_end
    WHERE l.lab_category = $lab AND l.lab_specimen_category = $specimen AND l.lab_value_numeric IS NOT NULL
    GROUP BY c.cohort_definition, c.patient_id, l.lab_collect_dttm
""", lookback=timedelta(hours=phosphate["lookback_before_t0_hours"]), lab=phosphate["lab_category"],
     specimen=phosphate["specimen_category"])

step.table("phosphate_baseline", """
    WITH before_t0 AS (
        SELECT d.cohort_definition, d.patient_id, d.value
        FROM phosphate_draws d
        JOIN cohort c USING (cohort_definition, patient_id)
        WHERE d.drawn_at < c.t0
        QUALIFY row_number() OVER (PARTITION BY d.cohort_definition, d.patient_id ORDER BY d.drawn_at DESC) = 1
    )
    SELECT c.cohort_definition, c.patient_id, b.value AS phosphate_baseline
    FROM cohort c
    LEFT JOIN before_t0 b USING (cohort_definition, patient_id)
""")

step.table("phosphate_in_window", """
    SELECT d.cohort_definition, d.patient_id, d.drawn_at, d.value, c.phosphate_window_end AS window_end,
           lead(d.drawn_at) OVER (PARTITION BY d.cohort_definition, d.patient_id ORDER BY d.drawn_at) AS next_drawn_at
    FROM phosphate_draws d
    JOIN cohort c USING (cohort_definition, patient_id)
    WHERE d.drawn_at >= c.t0
""")

step.table("phosphate_held", """
    SELECT *,
           epoch(least(coalesce(next_drawn_at, window_end), window_end, drawn_at + $hold::INTERVAL) - drawn_at)
               / 3600 AS hours_held
    FROM phosphate_in_window
""", hold=timedelta(hours=step.defs("outcomes.phosphate.value_holds_max_hours")))

step.table("phosphate_outcomes", """
    WITH summary AS (
        SELECT cohort_definition, patient_id,
               count(*) AS n_draws,
               min(value) AS nadir,
               min(drawn_at) FILTER (WHERE value < $low) AS first_low_at,
               min(drawn_at) FILTER (WHERE value < $severe) AS first_severe_at,
               sum(hours_held) AS hours_observed,
               sum(hours_held) FILTER (WHERE value < $low) AS hours_low
        FROM phosphate_held
        GROUP BY cohort_definition, patient_id
    )
    SELECT c.cohort_definition, c.patient_id,
           coalesce(s.n_draws, 0) > 0 AS phosphate_measured_after_t0,
           coalesce(s.n_draws, 0) AS n_phosphate_after_t0,
           s.nadir AS phosphate_nadir,
           CASE WHEN s.n_draws > 0 THEN s.first_low_at IS NOT NULL END AS hypophos,
           CASE WHEN s.n_draws > 0 THEN s.first_severe_at IS NOT NULL END AS severe_hypophos,
           epoch(s.first_low_at - c.t0) / 3600 AS hours_to_hypophos,
           epoch(s.first_severe_at - c.t0) / 3600 AS hours_to_severe_hypophos,
           epoch(c.phosphate_window_end - c.t0) / 3600 AS phosphate_window_hours,
           coalesce(s.hours_observed, 0) AS hours_phosphate_observed,
           CASE WHEN s.n_draws > 0 THEN coalesce(s.hours_low, 0) END AS hours_hypophosphatemic
    FROM cohort c
    LEFT JOIN summary s USING (cohort_definition, patient_id)
""", low=low, severe=severe)

step.table("phosphate_recheck", """
    WITH first_low AS (
        SELECT cohort_definition, patient_id, min(drawn_at) AS low_at, any_value(window_end) AS window_end
        FROM phosphate_held
        WHERE value < $low
        GROUP BY cohort_definition, patient_id
    ), next_draw AS (
        SELECT f.cohort_definition, f.patient_id, f.low_at, f.window_end, min(h.drawn_at) AS next_at
        FROM first_low f
        LEFT JOIN phosphate_held h ON h.cohort_definition = f.cohort_definition AND h.patient_id = f.patient_id
                                  AND h.drawn_at > f.low_at
        GROUP BY f.cohort_definition, f.patient_id, f.low_at, f.window_end
    )
    SELECT c.cohort_definition, c.patient_id,
           CASE WHEN n.next_at <= n.low_at + $recheck::INTERVAL THEN false
                WHEN n.window_end >= n.low_at + $recheck::INTERVAL THEN true
           END AS no_recheck_after_low
    FROM cohort c
    LEFT JOIN next_draw n USING (cohort_definition, patient_id)
""", low=low, recheck=timedelta(hours=step.defs("outcomes.phosphate.recheck_within_hours")))

step.table("repletion_per_rrt_day", """
    WITH during_crrt AS (
        SELECT c.cohort_definition, c.patient_id, sum(m.med_dose) AS mmol
        FROM cohort c
        JOIN medication_admin_intermittent m ON m.hospitalization_id = c.hospitalization_id
                                            AND m.admin_dttm BETWEEN c.t0 AND c.crrt_end
        WHERE m.med_group = $group AND m.mar_action_group = $given AND m.med_dose > 0
        GROUP BY c.cohort_definition, c.patient_id
    ), days AS (
        SELECT cohort_definition, patient_id,
               greatest(1, ceil(epoch(crrt_end - t0) / 3600 / $day_hours))::INTEGER AS rrt_days
        FROM cohort
    )
    SELECT y.cohort_definition, y.patient_id, y.rrt_days,
           coalesce(d.mmol, 0) AS phos_repletion_mmol_during_crrt,
           coalesce(d.mmol, 0) / y.rrt_days AS phos_repletion_mmol_per_rrt_day
    FROM days y
    LEFT JOIN during_crrt d USING (cohort_definition, patient_id)
""", group=step.defs("covariates.phosphate_repletion.med_group"),
     given=step.defs("covariates.medications.administered_action_group"),
     day_hours=step.defs("outcomes.rrt_day_hours"))

step.table("phosphate_timeline", """
    SELECT d.cohort_definition, d.patient_id, d.drawn_at, epoch(d.drawn_at - c.t0) / 3600 AS hours_from_t0,
           d.value AS phosphate_mg_dl, d.drawn_at >= c.t0 AS in_window,
           d.value < $low AS hypophos, d.value < $severe AS severe_hypophos
    FROM phosphate_draws d
    JOIN cohort c USING (cohort_definition, patient_id)
    ORDER BY d.cohort_definition, d.patient_id, d.drawn_at
""", low=low, severe=severe)

OUTCOME_TABLES = ["phosphate_baseline", "phosphate_outcomes", "phosphate_recheck", "repletion_per_rrt_day"]
step.table("analytic", f"""
    SELECT *
    FROM cohort
    JOIN covariates USING (cohort_definition, patient_id)
    {' '.join(f'JOIN {t} USING (cohort_definition, patient_id)' for t in OUTCOME_TABLES)}
    ORDER BY cohort_definition, patient_id
""")
step.save("phosphate_timeline")

outcome_columns = [c for t in OUTCOME_TABLES for c in step.columns(t) if c not in ("cohort_definition", "patient_id")]
counts = {}
definitions = [row[0] for row in step.con.execute("SELECT DISTINCT cohort_definition FROM cohort ORDER BY 1").fetchall()]
for name in definitions:
    where = "WHERE cohort_definition = $name"
    counts |= {
        f"{name}.patients": step.count(f"analytic {where}", name=name),
        f"{name}.phosphate_not_measured_after_t0":
            step.count(f"analytic {where} AND NOT phosphate_measured_after_t0", name=name),
        f"{name}.hypophos": step.count(f"analytic {where} AND hypophos", name=name),
        f"{name}.severe_hypophos": step.count(f"analytic {where} AND severe_hypophos", name=name),
        f"{name}.no_recheck_after_low.true": step.count(f"analytic {where} AND no_recheck_after_low", name=name),
        f"{name}.no_recheck_after_low.window_too_short":
            step.count(f"analytic {where} AND hypophos AND no_recheck_after_low IS NULL", name=name),
        f"{name}.phos_repletion_during_crrt":
            step.count(f"analytic {where} AND phos_repletion_mmol_during_crrt > 0", name=name),
    }
    for column in outcome_columns:
        counts[f"{name}.missing.{column}"] = step.count(f"analytic {where} AND {column} IS NULL", name=name)
step.finish("analytic", counts=counts)
