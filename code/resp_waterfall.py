"""Respiratory-support waterfall: clifpy 0.4.9 `process_resp_support_waterfall` (forward fill only),
ported to DuckDB and CLIF 3.0 values, for the cohort's hospitalizations. Builds the table `resp_waterfall`.

   resp_charted        respiratory_support rows of cohort hospitalizations, labels lower-cased
Phase 0  resp_scaffold  one empty row at HH:59:59 for each hour from the first to the last charted hour
Phase 1  resp_inferred  (a) a mode with no device or device name -> IMV; (b) an unlabeled row beside IMV with
                        PEEP, rate and tidal volume set -> IMV; (c) the same for NIPPV with PIP and PS
         resp_one_per_time  (d) duplicate times: drop NIPPV rows, then unlabeled rows; (e) nasal cannula with
                        PEEP loses its device; drop empty rows; one row per time
         resp_cleaned   the charted rows and the scaffold, numbered in time order (`seq`)
Phase 2  resp_device, resp_device_name, resp_mode, resp_mode_name   each label carried forward within its
                        parent block, then numbered into blocks of its own
Phase 3  resp_room_air  room-air FiO2; tidal-volume clean-up; where each FiO2 came from
         resp_filled    numbers each run of rows between fill-break device rows (`fill_block`)
         resp_waterfall settings carried forward within each mode_name block, restarting at every row on a
                        fill-break device; tracheostomy carried forward
clifpy's Phase 4 (drop duplicate rows) never removes a row here: rows are already one per time and type.

Departures from clifpy, all in definitions.yaml `respiratory`: more modes infer IMV; FiO2 also restarts at
t_piece; the T-piece -> "blow by" relabel is dropped (t_piece is a 3.0 device). FiO2 percent is rescaled per
row in the loader. clifpy keeps the "first" of rows sharing a time in pandas order; here the order is explicit.
"""


def carried(column, within):
    """`column` carried forward (last non-empty value so far) within the `within` partition."""
    return (f"last_value({column} IGNORE NULLS) OVER (PARTITION BY {within} ORDER BY seq "
            f"ROWS UNBOUNDED PRECEDING)")


def build_waterfall(step):
    resp = step.defs("respiratory")
    fill = resp["fill_columns"]
    imv, nippv = resp["imv_device_category"], resp["nippv_device_category"]

    step.table("resp_charted", f"""
        SELECT hospitalization_id, recorded_dttm,
               lower(device_category) AS device_category, lower(device_name) AS device_name,
               lower(mode_category) AS mode_category, lower(mode_name) AS mode_name,
               tracheostomy, {', '.join(fill)}
        FROM respiratory_support
        WHERE hospitalization_id IN (SELECT hospitalization_id FROM cohort)
          AND recorded_dttm IS NOT NULL
    """)

    step.table("resp_scaffold", """
        WITH bounds AS (
            SELECT hospitalization_id, date_trunc('hour', min(recorded_dttm)) AS first_hour,
                   date_trunc('hour', max(recorded_dttm)) AS last_hour
            FROM resp_charted
            GROUP BY hospitalization_id
        )
        SELECT hospitalization_id, hour + INTERVAL '59 minutes 59 seconds' AS recorded_dttm
        FROM (SELECT hospitalization_id, unnest(generate_series(first_hour, last_hour, INTERVAL 1 HOUR)) AS hour
              FROM bounds)
    """)

    def most_common_name(category, default):
        row = step.con.execute("""
            SELECT device_name FROM resp_charted
            WHERE device_category = $category AND device_name IS NOT NULL
            GROUP BY device_name ORDER BY count(*) DESC, device_name LIMIT 1""", {"category": category}).fetchone()
        return row[0] if row else default

    imv_name = most_common_name(imv, resp["default_imv_device_name"])
    nippv_name = most_common_name(nippv, resp["default_nippv_device_name"])
    step.lookup("imv_inference_mode", {"mode_category": "VARCHAR"}, [(m,) for m in resp["imv_inference_modes"]])

    # Rows sharing a time are ordered labeled first, then by value, so lag/lead and "keep first" repeat.
    tie = ", ".join(f"{c} NULLS LAST" for c in
                    ["device_category", "device_name", "mode_category", "mode_name", "tracheostomy", *fill])
    neighbours = "lag(device_category) OVER beside AS prev_device, lead(device_category) OVER beside AS next_device"
    beside = f"WINDOW beside AS (PARTITION BY hospitalization_id ORDER BY recorded_dttm, {tie})"
    step.table("resp_inferred", f"""
        WITH from_mode AS (
            SELECT * REPLACE (
                CASE WHEN device_category IS NULL AND device_name IS NULL
                          AND mode_category IN (SELECT mode_category FROM imv_inference_mode)
                     THEN $imv ELSE device_category END AS device_category,
                CASE WHEN device_category IS NULL AND device_name IS NULL
                          AND mode_category IN (SELECT mode_category FROM imv_inference_mode)
                     THEN $imv_name ELSE device_name END AS device_name)
            FROM resp_charted
        ), imv_like AS (
            SELECT *, device_category IS NULL AND (prev_device = $imv OR next_device = $imv)
                      AND peep_set > $above AND resp_rate_set > $above AND tidal_volume_set > $above AS inferred
            FROM (SELECT *, {neighbours} FROM from_mode {beside})
        ), from_imv AS (
            SELECT * EXCLUDE (prev_device, next_device, inferred) REPLACE (
                CASE WHEN inferred THEN $imv ELSE device_category END AS device_category,
                CASE WHEN inferred THEN $imv_name ELSE device_name END AS device_name)
            FROM imv_like
        ), nippv_like AS (
            SELECT *, device_category IS NULL AND (prev_device = $nippv OR next_device = $nippv)
                      AND peak_inspiratory_pressure_set > $above AND pressure_support_set > $above AS inferred
            FROM (SELECT *, {neighbours} FROM from_imv {beside})
        )
        SELECT * EXCLUDE (prev_device, next_device, inferred) REPLACE (
            CASE WHEN inferred THEN $nippv ELSE device_category END AS device_category,
            CASE WHEN inferred THEN coalesce(device_name, $nippv_name) ELSE device_name END AS device_name)
        FROM nippv_like
    """, imv=imv, nippv=nippv, imv_name=imv_name, nippv_name=nippv_name, above=resp["inference_setting_above"])

    labels = ["device_category", "device_name", "mode_category", "mode_name", "tracheostomy", *fill]
    # Window counts and parameterized filters are separate statements: DuckDB 1.5.3 raised an internal
    # error ("unordered_map::at: key not found") on the single-statement form.
    sharing_time = "count(*) OVER (PARTITION BY hospitalization_id, recorded_dttm) AS n"
    step.table("resp_counted", f"SELECT *, {sharing_time} FROM resp_inferred")
    step.table("resp_no_nippv_duplicate", """
        SELECT * EXCLUDE (n) FROM resp_counted
        WHERE NOT (n > 1 AND device_category IS NOT NULL AND device_category = $nippv)
    """, nippv=nippv)
    step.table("resp_recounted", f"SELECT *, {sharing_time} FROM resp_no_nippv_duplicate")
    step.table("resp_guarded", """
        SELECT * EXCLUDE (n) REPLACE (
            CASE WHEN device_category = $guard AND peep_set > 0 THEN NULL ELSE device_category END AS device_category)
        FROM resp_recounted
        WHERE NOT (n > 1 AND device_category IS NULL)
    """, guard=resp["peep_guard_device_category"])
    step.table("resp_one_per_time", f"""
        SELECT hospitalization_id, recorded_dttm, {', '.join(labels)}
        FROM resp_guarded
        WHERE NOT ({' AND '.join(f'{c} IS NULL' for c in labels)})
        QUALIFY row_number() OVER (PARTITION BY hospitalization_id, recorded_dttm ORDER BY {tie}) = 1
    """)

    step.table("resp_cleaned", f"""
        WITH with_scaffold AS (
            SELECT *, false AS is_scaffold FROM resp_one_per_time
            UNION ALL
            SELECT hospitalization_id, recorded_dttm, {', '.join(f'NULL AS {c}' for c in labels)}, true
            FROM resp_scaffold
        )
        SELECT *, row_number() OVER (PARTITION BY hospitalization_id ORDER BY recorded_dttm, is_scaffold) AS seq
        FROM with_scaffold
    """)

    def carry_then_number(source, target, column, within, block):
        step.table(target, f"""
            SELECT * EXCLUDE (changed),
                   sum(changed::INTEGER) OVER (PARTITION BY hospitalization_id ORDER BY seq
                                               ROWS UNBOUNDED PRECEDING) AS {block}
            FROM (SELECT *, coalesce({column}, 'missing') IS DISTINCT FROM
                            lag(coalesce({column}, 'missing')) OVER (PARTITION BY hospitalization_id ORDER BY seq)
                            AS changed
                  FROM (SELECT * REPLACE ({carried(column, within)} AS {column}) FROM {source}))
        """)

    carry_then_number("resp_cleaned", "resp_device", "device_category", "hospitalization_id",
                      "device_category_block")
    carry_then_number("resp_device", "resp_device_name", "device_name",
                      "hospitalization_id, device_category_block", "device_block")
    carry_then_number("resp_device_name", "resp_mode", "mode_category", "hospitalization_id, device_block",
                      "mode_category_block")
    carry_then_number("resp_mode", "resp_mode_name", "mode_name", "hospitalization_id, mode_category_block",
                      "mode_name_block")

    step.lookup("fill_break_device", {"device_category": "VARCHAR"},
                [(d,) for d in resp["fill_break_device_categories"]])
    step.table("resp_room_air", """
        SELECT * REPLACE (
            CASE WHEN device_category = $room_air AND fio2_set IS NULL THEN $room_air_fio2 ELSE fio2_set END
                AS fio2_set,
            CASE WHEN (mode_category = $tv_mode AND pressure_support_set IS NOT NULL)
                      OR (mode_category IS NULL AND contains(device_name, $trach))
                      OR (mode_category = $tv_mode AND contains(device_name, $trach))
                 THEN NULL ELSE tidal_volume_set END AS tidal_volume_set),
               CASE WHEN fio2_set IS NOT NULL THEN 'charted'
                    WHEN device_category = $room_air THEN 'room_air_default' END AS fio2_source
        FROM resp_mode_name
    """, room_air=resp["room_air_device_category"], room_air_fio2=resp["room_air_fio2"],
               tv_mode=resp["tidal_volume_cleanup_mode_category"], trach=resp["trach_device_name_contains"])
    step.table("resp_filled", """
        SELECT *,
               sum(CASE WHEN device_category IN (SELECT device_category FROM fill_break_device) THEN 1 ELSE 0 END)
                   OVER (PARTITION BY hospitalization_id, mode_name_block ORDER BY seq ROWS UNBOUNDED PRECEDING)
                   AS fill_block
        FROM resp_room_air
    """)

    within = "hospitalization_id, mode_name_block, fill_block"
    settings = ",\n               ".join(f"{carried(c, within)} AS {c}" for c in fill)
    step.table("resp_waterfall", f"""
        SELECT hospitalization_id, recorded_dttm, seq, is_scaffold, device_category, device_name,
               mode_category, mode_name, {carried('tracheostomy', 'hospitalization_id')} AS tracheostomy,
               {settings},
               CASE WHEN fio2_source IS NOT NULL THEN fio2_source
                    WHEN {carried('fio2_set', within)} IS NOT NULL THEN 'carried_forward' END AS fio2_source,
               {carried('CASE WHEN fio2_set IS NOT NULL THEN recorded_dttm END', within)} AS fio2_observed_dttm,
               device_category_block, device_block, mode_category_block, mode_name_block
        FROM resp_filled
        ORDER BY hospitalization_id, seq
    """)
