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

Stage 2: respiratory, from the respiratory waterfall built in 02. "IMV" = device_category imv.
   imv_state, imv_state_lag   each waterfall row on IMV or not, and whether the row before it was
7. imv_episode            each run of IMV rows: start, and end at the first row off IMV (empty if IMV to the end
                          of the respiratory data, which then counts as IMV until discharge)
8. extubation             episode ends followed by no IMV for the extubation hours; a death inside them is not one
9. trach                  first trach evidence (airway table, else respiratory_support tracheostomy): on admission,
                          before t0, or the time of the trach event
10. new_imv               not on IMV at t0, IMV starting after t0 within follow-up
    vfd_day0              earliest IMV start in the index ICU stay (or in progress at ICU arrival) near t0
11. vfd                   ventilator-free days to day 28 from day 0; trach on admission excluded
12. competing_risk        on IMV at t0, no trach on admission: first of extubation, death, trach from t0, else
                          censored at follow-up end; hours on IMV before t0
13. extubation_time       first successful extubation: hours from VFD day 0 (VFD cohort), and hours from t0
                          (anyone, whatever came first in 12)

Stage 3: hospital.
   last_vital             each hospitalization's last recorded vital sign
14. hospital_outcomes     in-hospital death, timed at discharge and, to compare, at the last vital sign; ICU
                          and hospital length of stay

15. analytic              cohort, covariates and 2, 4-6, 9-14 joined on (cohort_definition, patient_id)
"""
from datetime import timedelta

from utils import Step

step = Step(__file__, tables=["labs", "medication_admin_intermittent", "airway", "vitals"],
            upstream={"cohort": "01_cohort", "covariates": "02_covariates", "resp_waterfall": "02_covariates"})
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

# Stage 2: respiratory.
death_categories = step.defs("outcomes.death_discharge_categories")
off_imv = timedelta(hours=step.defs("outcomes.respiratory.extubation_off_imv_hours"))

step.table("imv_state", """
    SELECT hospitalization_id, recorded_dttm, seq, coalesce(device_category = $imv, false) AS on_imv
    FROM resp_waterfall
""", imv=step.defs("respiratory.imv_device_category"))

step.table("imv_state_lag", """
    SELECT *, coalesce(lag(on_imv) OVER (PARTITION BY hospitalization_id ORDER BY seq), false) AS was_on_imv
    FROM imv_state
""")

# Same gaps-and-islands numbering as 01: every row that starts IMV opens a new episode.
step.table("imv_episode", """
    WITH numbered AS (
        SELECT *, sum(CASE WHEN on_imv AND NOT was_on_imv THEN 1 ELSE 0 END)
                      OVER (PARTITION BY hospitalization_id ORDER BY seq ROWS UNBOUNDED PRECEDING) AS episode_seq
        FROM imv_state_lag
    )
    SELECT hospitalization_id, episode_seq,
           min(recorded_dttm) FILTER (WHERE on_imv) AS imv_start,
           min(recorded_dttm) FILTER (WHERE NOT on_imv) AS imv_end
    FROM numbered
    WHERE episode_seq > 0
    GROUP BY hospitalization_id, episode_seq
""")

step.table("imv_episode_next", """
    SELECT *, lead(imv_start) OVER (PARTITION BY hospitalization_id ORDER BY episode_seq) AS next_imv_start
    FROM imv_episode
""")

step.table("discharge_status", """
    SELECT DISTINCT hospitalization_id, discharge_dttm, list_contains($death::VARCHAR[], discharge_category) AS died
    FROM cohort
""", death=death_categories)

step.table("extubation", """
    SELECT e.hospitalization_id, e.episode_seq, e.imv_end AS extubated_at
    FROM imv_episode_next e
    JOIN discharge_status d USING (hospitalization_id)
    WHERE e.imv_end IS NOT NULL
      AND (e.next_imv_start IS NULL OR e.next_imv_start > e.imv_end + $off::INTERVAL)
      AND NOT (d.died AND d.discharge_dttm <= e.imv_end + $off::INTERVAL)
""", off=off_imv)

# Site-level: a site with the airway table uses it for everyone; otherwise respiratory_support.
if step.loaded("airway"):
    trach_source = "airway"
    step.table("trach_evidence", """
        SELECT hospitalization_id, min(placed_dttm) AS trach_at
        FROM airway
        WHERE lower(airway_category) = $trach
        GROUP BY hospitalization_id
    """, trach=step.defs("outcomes.respiratory.trach_airway_category"))
else:
    trach_source = "respiratory_support"
    step.table("trach_evidence", """
        SELECT hospitalization_id, min(recorded_dttm) AS trach_at
        FROM resp_waterfall
        WHERE tracheostomy = 1
        GROUP BY hospitalization_id
    """)

step.table("trach", """
    SELECT c.cohort_definition, c.patient_id, $source::VARCHAR AS trach_source,
           coalesce(t.trach_at <= c.admission_dttm + $grace::INTERVAL, false) AS trach_on_admission,
           coalesce(t.trach_at > c.admission_dttm + $grace::INTERVAL AND t.trach_at < c.t0, false) AS trach_before_t0,
           CASE WHEN t.trach_at > c.admission_dttm + $grace::INTERVAL
                THEN epoch(t.trach_at - c.t0) / 3600 END AS hours_to_trach
    FROM cohort c
    LEFT JOIN trach_evidence t ON t.hospitalization_id = c.hospitalization_id
""", source=trach_source,
     grace=timedelta(hours=step.defs("outcomes.respiratory.trach_on_admission_within_hours")))

step.table("new_imv", """
    WITH first_after_t0 AS (
        SELECT c.cohort_definition, c.patient_id, min(e.imv_start) AS imv_start
        FROM cohort c
        JOIN imv_episode e ON e.hospitalization_id = c.hospitalization_id
                          AND e.imv_start > c.t0 AND e.imv_start <= c.followup_end
        GROUP BY c.cohort_definition, c.patient_id
    )
    SELECT c.cohort_definition, c.patient_id,
           CASE WHEN NOT v.imv_at_t0 THEN f.imv_start IS NOT NULL END AS new_imv_after_t0,
           CASE WHEN NOT v.imv_at_t0 THEN epoch(f.imv_start - c.t0) / 3600 END AS hours_to_new_imv
    FROM cohort c
    JOIN covariates v USING (cohort_definition, patient_id)
    LEFT JOIN first_after_t0 f USING (cohort_definition, patient_id)
""")

step.table("vfd_day0", """
    SELECT c.cohort_definition, c.patient_id, min(e.imv_start) AS day0
    FROM cohort c
    JOIN imv_episode e ON e.hospitalization_id = c.hospitalization_id
    WHERE (e.imv_start BETWEEN c.icu_in AND c.icu_out
           OR (e.imv_start < c.icu_in AND coalesce(e.imv_end > c.icu_in, true)))
      AND e.imv_start BETWEEN c.t0 - $within::INTERVAL AND c.t0 + $within::INTERVAL
    GROUP BY c.cohort_definition, c.patient_id
""", within=timedelta(hours=step.defs("outcomes.respiratory.vfd_intubation_within_hours_of_t0")))

vfd_days = step.defs("outcomes.respiratory.vfd_horizon_days")
step.table("vfd", """
    WITH base AS (
        SELECT c.cohort_definition, c.patient_id, c.hospitalization_id, c.t0, c.discharge_dttm, d.day0,
               d.day0 + $horizon::INTERVAL AS day_end, s.died
        FROM cohort c
        JOIN discharge_status s USING (hospitalization_id)
        JOIN vfd_day0 d USING (cohort_definition, patient_id)
        JOIN trach t USING (cohort_definition, patient_id)
        WHERE NOT t.trach_on_admission
    ), imv_hours AS (
        SELECT b.cohort_definition, b.patient_id,
               sum(epoch(least(coalesce(e.imv_end, b.discharge_dttm), b.day_end) - greatest(e.imv_start, b.day0))
                   / 3600) AS hours
        FROM base b
        JOIN imv_episode e ON e.hospitalization_id = b.hospitalization_id
                          AND e.imv_start < b.day_end AND coalesce(e.imv_end, b.discharge_dttm) > b.day0
        GROUP BY b.cohort_definition, b.patient_id
    ), liberated AS (
        SELECT DISTINCT b.cohort_definition, b.patient_id, true AS liberated
        FROM base b
        JOIN extubation x ON x.hospitalization_id = b.hospitalization_id
                         AND x.extubated_at > b.day0 AND x.extubated_at <= b.day_end
    ), discharged_on_imv AS (
        SELECT DISTINCT b.cohort_definition, b.patient_id, true AS discharged_on_imv
        FROM base b
        JOIN imv_episode e ON e.hospitalization_id = b.hospitalization_id AND e.imv_end IS NULL
        WHERE b.discharge_dttm <= b.day_end
    )
    SELECT c.cohort_definition, c.patient_id,
           b.day0 IS NOT NULL AS vfd_eligible,
           epoch(b.day0 - c.t0) / 3600 AS vfd_day0_hours_from_t0,
           CASE WHEN b.day0 IS NULL THEN NULL
                WHEN b.died AND b.discharge_dttm <= b.day_end THEN 0
                WHEN NOT coalesce(l.liberated, false) THEN 0
                WHEN coalesce(o.discharged_on_imv, false) THEN 0
                ELSE greatest(0, $days::DOUBLE - h.hours / 24) END AS vfd28
    FROM cohort c
    LEFT JOIN base b USING (cohort_definition, patient_id)
    LEFT JOIN imv_hours h USING (cohort_definition, patient_id)
    LEFT JOIN liberated l USING (cohort_definition, patient_id)
    LEFT JOIN discharged_on_imv o USING (cohort_definition, patient_id)
""", horizon=timedelta(days=vfd_days), days=vfd_days)

# Tie-break for events at the same time, load-bearing for determinism: died, then trach, then extubated.
step.table("competing_risk", """
    WITH base AS (
        SELECT c.cohort_definition, c.patient_id, c.hospitalization_id, c.t0, c.followup_end, c.discharge_dttm,
               s.died, t.hours_to_trach, true AS eligible
        FROM cohort c
        JOIN discharge_status s USING (hospitalization_id)
        JOIN covariates v USING (cohort_definition, patient_id)
        JOIN trach t USING (cohort_definition, patient_id)
        WHERE v.imv_at_t0 AND NOT t.trach_on_admission
    ), events AS (
        SELECT b.cohort_definition, b.patient_id, 'extubated' AS event, 3 AS priority,
               epoch(min(x.extubated_at) - any_value(b.t0)) / 3600 AS hours
        FROM base b
        JOIN extubation x ON x.hospitalization_id = b.hospitalization_id
                         AND x.extubated_at > b.t0 AND x.extubated_at <= b.followup_end
        GROUP BY b.cohort_definition, b.patient_id
        UNION ALL
        SELECT cohort_definition, patient_id, 'died', 1, epoch(discharge_dttm - t0) / 3600
        FROM base
        WHERE died AND discharge_dttm <= followup_end
        UNION ALL
        SELECT cohort_definition, patient_id, 'trach', 2, hours_to_trach
        FROM base
        WHERE hours_to_trach > 0 AND hours_to_trach <= epoch(followup_end - t0) / 3600
    ), first_event AS (
        SELECT * FROM events
        QUALIFY row_number() OVER (PARTITION BY cohort_definition, patient_id ORDER BY hours, priority) = 1
    ), imv_before_t0 AS (
        SELECT b.cohort_definition, b.patient_id, epoch(b.t0 - min(e.imv_start)) / 3600 AS hours
        FROM base b
        JOIN imv_episode e ON e.hospitalization_id = b.hospitalization_id AND e.imv_start <= b.t0
                          AND (e.imv_end IS NULL OR e.imv_end > b.t0)
        GROUP BY b.cohort_definition, b.patient_id, b.t0
    )
    SELECT c.cohort_definition, c.patient_id,
           coalesce(b.eligible, false) AS cr_eligible,
           CASE WHEN b.eligible THEN coalesce(f.event, 'censored') END AS cr_event,
           CASE WHEN b.eligible THEN coalesce(f.hours, epoch(b.followup_end - b.t0) / 3600) END AS cr_hours,
           i.hours AS imv_hours_before_t0
    FROM cohort c
    LEFT JOIN base b USING (cohort_definition, patient_id)
    LEFT JOIN first_event f USING (cohort_definition, patient_id)
    LEFT JOIN imv_before_t0 i USING (cohort_definition, patient_id)
""")

step.table("extubation_time", """
    WITH from_day0 AS (
        SELECT d.cohort_definition, d.patient_id, epoch(min(x.extubated_at) - any_value(d.day0)) / 3600 AS hours
        FROM vfd_day0 d
        JOIN cohort c USING (cohort_definition, patient_id)
        JOIN extubation x ON x.hospitalization_id = c.hospitalization_id
                         AND x.extubated_at > d.day0 AND x.extubated_at <= d.day0 + $horizon::INTERVAL
        GROUP BY d.cohort_definition, d.patient_id
    ), after_t0 AS (
        SELECT c.cohort_definition, c.patient_id, epoch(min(x.extubated_at) - any_value(c.t0)) / 3600 AS hours
        FROM cohort c
        JOIN extubation x ON x.hospitalization_id = c.hospitalization_id
                         AND x.extubated_at > c.t0 AND x.extubated_at <= c.followup_end
        GROUP BY c.cohort_definition, c.patient_id
    )
    SELECT c.cohort_definition, c.patient_id,
           CASE WHEN v.vfd_eligible THEN f.hours END AS hours_to_extubation_from_vfd_day0,
           a.hours AS hours_to_extubation_after_t0
    FROM cohort c
    JOIN vfd v USING (cohort_definition, patient_id)
    LEFT JOIN from_day0 f USING (cohort_definition, patient_id)
    LEFT JOIN after_t0 a USING (cohort_definition, patient_id)
""", horizon=timedelta(days=vfd_days))

# Stage 3: hospital. discharge_dttm is the death time used elsewhere; the last vital sign is an alternative
# for sensitivity analysis.
step.table("last_vital", """
    SELECT hospitalization_id, max(recorded_dttm) AS last_vital_at
    FROM vitals
    WHERE vital_value IS NOT NULL AND hospitalization_id IN (SELECT hospitalization_id FROM cohort)
    GROUP BY hospitalization_id
""")

step.table("hospital_outcomes", """
    SELECT c.cohort_definition, c.patient_id, s.died AS in_hospital_death,
           CASE WHEN s.died THEN epoch(c.discharge_dttm - c.t0) / 3600 END AS death_hours_from_t0,
           CASE WHEN s.died THEN epoch(v.last_vital_at - c.t0) / 3600 END AS death_last_vital_hours_from_t0,
           CASE WHEN s.died THEN epoch(c.discharge_dttm - v.last_vital_at) / 3600 END AS death_time_gap_hours,
           epoch(c.icu_out - c.icu_in) / 86400 AS icu_los_days,
           epoch(c.discharge_dttm - c.admission_dttm) / 86400 AS hospital_los_days
    FROM cohort c
    JOIN discharge_status s USING (hospitalization_id)
    LEFT JOIN last_vital v USING (hospitalization_id)
""")

OUTCOME_TABLES = ["phosphate_baseline", "phosphate_outcomes", "phosphate_recheck", "repletion_per_rrt_day",
                  "trach", "new_imv", "vfd", "competing_risk", "extubation_time", "hospital_outcomes"]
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
        f"{name}.new_imv_after_t0": step.count(f"analytic {where} AND new_imv_after_t0", name=name),
        f"{name}.trach_on_admission": step.count(f"analytic {where} AND trach_on_admission", name=name),
        f"{name}.trach_before_t0": step.count(f"analytic {where} AND trach_before_t0", name=name),
        f"{name}.trach_source.{trach_source}": step.count(f"analytic {where}", name=name),
        f"{name}.vfd_eligible": step.count(f"analytic {where} AND vfd_eligible", name=name),
        f"{name}.cr_eligible": step.count(f"analytic {where} AND cr_eligible", name=name),
        f"{name}.in_hospital_death": step.count(f"analytic {where} AND in_hospital_death", name=name),
        f"{name}.death_without_vitals":
            step.count(f"analytic {where} AND in_hospital_death AND death_last_vital_hours_from_t0 IS NULL", name=name),
        f"{name}.death_last_vital_after_discharge":
            step.count(f"analytic {where} AND death_time_gap_hours < 0", name=name),
    }
    for category in death_categories:
        counts[f"{name}.death.{category}"] = step.count(
            f"analytic {where} AND in_hospital_death AND discharge_category = $category", name=name, category=category)
    for event in ("extubated", "died", "trach", "censored"):
        counts[f"{name}.cr_event.{event}"] = step.count(f"analytic {where} AND cr_event = $event",
                                                        name=name, event=event)
    for column in outcome_columns:
        counts[f"{name}.missing.{column}"] = step.count(f"analytic {where} AND {column} IS NULL", name=name)
step.finish("analytic", counts=counts)
