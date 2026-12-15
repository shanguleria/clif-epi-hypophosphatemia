"""Runs 01_cohort then 02_covariates on the synthetic sandbox and checks 02 against the planted ground truth.

    .venv/bin/python tests/test_02_covariates.py
"""
import csv
import json
import math
import os
import shutil
import subprocess
import sys
from pathlib import Path

import duckdb
import pandas as pd
from clifpy.utils.waterfall import process_resp_support_waterfall

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "code" / "dev")]
import make_synthetic as syn  # noqa: E402

DEV_CFG = ROOT / "dev_data" / "config.dev.json"
OUT = ROOT / "dev_data" / "output"
results = []


def check(name, ok, detail=""):
    results.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {name}{'' if ok else f'  -> {detail}'}")


def run_step(script, config=DEV_CFG):
    env = {**os.environ, "CLIF_CONFIG": str(config)}
    return subprocess.run([sys.executable, str(ROOT / "code" / script)], env=env, capture_output=True, text=True)


def same(a, b):
    if isinstance(a, float) or isinstance(b, float):
        return a is not None and b is not None and math.isclose(a, b, rel_tol=1e-9)
    return a == b


syn.main()
for script in ("01_cohort.py", "02_covariates.py"):
    r = run_step(script)
    check(f"{script} exits 0", r.returncode == 0, r.stderr[-2000:])
    if r.returncode:
        sys.exit(1)

con = duckdb.connect()
rows = con.execute(f"SELECT * FROM read_parquet('{OUT / 'intermediate_phi/02_covariates/covariates.parquet'}')").fetchall()
cols = [d[0] for d in con.description]
got = {(row[cols.index("cohort_definition")], row[cols.index("patient_id")]): dict(zip(cols, row)) for row in rows}
cohort = con.execute(f"SELECT cohort_definition, patient_id FROM read_parquet('{OUT / 'intermediate_phi/01_cohort/cohort.parquet'}')").fetchall()

check("one covariate row per cohort row", sorted(got) == sorted(cohort) and len(rows) == len(cohort),
      f"{len(rows)} covariate rows, {len(cohort)} cohort rows")
for key, expected in syn.COVARIATES.items():
    g = got.get(key)
    if g is None:
        check(f"{key[0]}: {key[1]} covariates", False, "missing row")
        continue
    bad = {k: (g[k], v) for k, v in expected.items() if not same(g[k], v)}
    check(f"{key[0]}: {key[1]} covariates", not bad, bad)

days = {row[0]: row[1:] for row in con.execute(f"""
    SELECT day, hours_in_hospital, input_ml, output_ml, net_ml
    FROM read_parquet('{OUT / 'intermediate_phi/02_covariates/daily_fluids.parquet'}')
    WHERE cohort_definition = 'primary' AND patient_id = 'p01'""").fetchall()}
check("primary: p01 daily fluid days", sorted(days) == sorted(syn.DAILY_FLUIDS_P01), sorted(days))
for day, expected in syn.DAILY_FLUIDS_P01.items():
    g = days.get(day)
    check(f"primary: p01 daily fluids day {day}", g is not None and all(same(a, b) for a, b in zip(g, expected)),
          (g, expected))

with open(OUT / "final_no_phi/02_covariates/counts.csv") as f:
    counts = {row["step"]: row["n"] for row in csv.DictReader(f)}
thr = 11
for label, n in syn.COVARIATE_COUNTS.items():
    want = f"<{thr}" if 0 < n < thr else str(n)
    note = f" (true {n}, suppressed)" if want != str(n) else ""
    check(f"count {label} = {want}{note}", counts.get(label) == want, counts.get(label))

# The respiratory waterfall: each planted rule, then the rows that use only clifpy's rules against clifpy.
WATERFALL_COLUMNS = ["device_category", "device_name", "mode_category", "mode_name", "tracheostomy",
                     *syn.RESP_SETTINGS]
wf = con.execute(f"""
    SELECT *, round(epoch(recorded_dttm))::BIGINT AS at, round(epoch(fio2_observed_dttm))::BIGINT AS observed_at
    FROM read_parquet('{OUT / 'intermediate_phi/02_covariates/resp_waterfall.parquet'}')""").df()


def at(hour):
    return round(syn.t(hour).timestamp())


def label(hour):
    whole = int(hour)
    seconds = round((hour - whole) * 3600)
    return f"hour {whole}" + (f" +{seconds // 60:02d}:{seconds % 60:02d}" if seconds else "")


def blank(v):
    return v is None or (not isinstance(v, str) and pd.isna(v))


def same_value(a, b):
    if blank(a) or blank(b):
        return blank(a) and blank(b)
    if isinstance(a, str) or isinstance(b, str):
        return a == b
    return math.isclose(float(a), float(b), rel_tol=1e-9)


for (hid, hour), expected in syn.WATERFALL.items():
    rows = wf[(wf.hospitalization_id == hid) & (wf["at"] == at(hour))]
    if len(rows) != 1:
        check(f"waterfall {hid} {label(hour)}", False, f"{len(rows)} rows")
        continue
    row = rows.iloc[0]
    want = {("observed_at" if k == "fio2_observed_hour" else k): (at(v) if k == "fio2_observed_hour" else v)
            for k, v in expected.items()}
    bad = {k: (row[k], v) for k, v in want.items() if not same_value(row[k], v)}
    check(f"waterfall {hid} {label(hour)}", not bad, bad)
for hid, hour in syn.WATERFALL_ONE_ROW:
    n = int(((wf.hospitalization_id == hid) & (wf["at"] == at(hour)) & ~wf.is_scaffold).sum())
    check(f"waterfall {hid} {label(hour)}: one row kept", n == 1, n)

# clifpy matches 2.1 spellings, so it gets a copy of the same rows with 3.0 values respelled.
TO_21 = {"imv": "IMV", "nippv": "NIPPV", "nasal_cannula": "Nasal Cannula", "room_air": "Room Air",
         "trach_collar": "Trach Collar", "acvc": "Assist Control-Volume Control",
         "ps_or_cpap": "Pressure Support/CPAP"}
raw = pd.read_parquet(ROOT / "dev_data/clif/clif_respiratory_support.parquet")
raw = raw[raw.hospitalization_id.isin(syn.WATERFALL_CLIFPY_SAME)].drop(columns="device_id")
unmapped = {v for c in ("device_category", "mode_category") for v in raw[c].dropna() if v not in TO_21}
check("clifpy copy: every 3.0 value respelled", not unmapped, unmapped)
for c in ("device_category", "mode_category"):
    raw[c] = raw[c].map(lambda v: TO_21.get(v, v))
clif = process_resp_support_waterfall(raw, verbose=False)
clif["at"] = clif.recorded_dttm.map(lambda x: round(x.timestamp()))
ours = wf[wf.hospitalization_id.isin(syn.WATERFALL_CLIFPY_SAME)].copy()
for c in ("device_category", "mode_category"):
    ours[c] = ours[c].map(lambda v: v if blank(v) else TO_21.get(v, v).lower())
key = ["hospitalization_id", "at", "is_scaffold"]
theirs = {tuple(r[k] for k in key): r for _, r in clif.iterrows()}
mine = {tuple(r[k] for k in key): r for _, r in ours.iterrows()}
check("clifpy: same rows", sorted(theirs) == sorted(mine),
      (len(theirs), len(mine), sorted(set(theirs) ^ set(mine))[:5]))
diffs = [(k, c, mine[k][c], theirs[k][c]) for k in sorted(set(theirs) & set(mine)) for c in WATERFALL_COLUMNS
         if not same_value(mine[k][c], theirs[k][c])]
check("clifpy: same values on every row", not diffs, diffs[:5])

# A site without the optional mcs table: 02 still runs, and ECMO is missing for everyone.
no_mcs = ROOT / "dev_data" / "no_mcs"
shutil.rmtree(no_mcs, ignore_errors=True)
shutil.copytree(ROOT / "dev_data" / "clif", no_mcs / "clif", ignore=shutil.ignore_patterns("clif_mcs.*"))
# The same run has no crrt_fluid_phosphate_periods: crrt_fluid_contains_phosphate is missing, not false.
cfg = {**json.loads(DEV_CFG.read_text()), "data_directory": str(no_mcs / "clif"), "output_root": "output"}
cfg.pop("crrt_fluid_phosphate_periods")
(no_mcs / "config.json").write_text(json.dumps(cfg))
for script in ("01_cohort.py", "02_covariates.py"):
    r = run_step(script, no_mcs / "config.json")
    check(f"without mcs: {script} exits 0", r.returncode == 0, r.stderr[-2000:])
ecmo = con.execute(f"SELECT count(*), count(ecmo), count(crrt_fluid_contains_phosphate) FROM read_parquet('{no_mcs / 'output/intermediate_phi/02_covariates/covariates.parquet'}')").fetchone()
check("without mcs: ecmo missing for every patient", ecmo[0] > 0 and ecmo[1] == 0, ecmo)
check("without phosphate fluid periods: crrt_fluid_contains_phosphate missing for every patient",
      ecmo[0] > 0 and ecmo[2] == 0, ecmo)
log = (no_mcs / "output/final_no_phi/logs/02_covariates.log").read_text()
check("without mcs: log says the table was not provided", "table mcs: not provided" in log)

print(f"\n{sum(results)} passed, {len(results) - sum(results)} failed")
sys.exit(0 if all(results) else 1)
