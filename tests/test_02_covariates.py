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

# A site without the optional mcs table: 02 still runs, and ECMO is missing for everyone.
no_mcs = ROOT / "dev_data" / "no_mcs"
shutil.rmtree(no_mcs, ignore_errors=True)
shutil.copytree(ROOT / "dev_data" / "clif", no_mcs / "clif", ignore=shutil.ignore_patterns("clif_mcs.*"))
cfg = {**json.loads(DEV_CFG.read_text()), "data_directory": str(no_mcs / "clif"), "output_root": "output"}
(no_mcs / "config.json").write_text(json.dumps(cfg))
for script in ("01_cohort.py", "02_covariates.py"):
    r = run_step(script, no_mcs / "config.json")
    check(f"without mcs: {script} exits 0", r.returncode == 0, r.stderr[-2000:])
ecmo = con.execute(f"SELECT count(*), count(ecmo) FROM read_parquet('{no_mcs / 'output/intermediate_phi/02_covariates/covariates.parquet'}')").fetchone()
check("without mcs: ecmo missing for every patient", ecmo[0] > 0 and ecmo[1] == 0, ecmo)
log = (no_mcs / "output/final_no_phi/logs/02_covariates.log").read_text()
check("without mcs: log says the table was not provided", "table mcs: not provided" in log)

print(f"\n{sum(results)} passed, {len(results) - sum(results)} failed")
sys.exit(0 if all(results) else 1)
