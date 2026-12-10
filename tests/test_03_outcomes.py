"""Runs 01, 02 and 03 on the synthetic sandbox and checks 03 against the planted ground truth.

    .venv/bin/python tests/test_03_outcomes.py
"""
import csv
import math
import os
import subprocess
import sys
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "code" / "dev")]
import make_synthetic as syn  # noqa: E402

DEV_CFG = ROOT / "dev_data" / "config.dev.json"
OUT = ROOT / "dev_data" / "output"
PHI = OUT / "intermediate_phi"
results = []


def check(name, ok, detail=""):
    results.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {name}{'' if ok else f'  -> {detail}'}")


def same(a, b):
    if isinstance(a, float) or isinstance(b, float):
        return a is not None and b is not None and math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-9)
    return a == b


syn.main()
for script in ("01_cohort.py", "02_covariates.py", "03_outcomes.py"):
    r = subprocess.run([sys.executable, str(ROOT / "code" / script)], env={**os.environ, "CLIF_CONFIG": str(DEV_CFG)},
                       capture_output=True, text=True)
    check(f"{script} exits 0", r.returncode == 0, r.stderr[-2000:])
    if r.returncode:
        sys.exit(1)

con = duckdb.connect()
rel = con.execute(f"SELECT * FROM read_parquet('{PHI / '03_outcomes/analytic.parquet'}')")
cols = [d[0] for d in rel.description]
got = {(row[cols.index("cohort_definition")], row[cols.index("patient_id")]): dict(zip(cols, row))
       for row in rel.fetchall()}
cohort = con.execute(f"SELECT cohort_definition, patient_id FROM read_parquet('{PHI / '01_cohort/cohort.parquet'}')").fetchall()
check("one analytic row per cohort row", sorted(got) == sorted(cohort), (len(got), len(cohort)))
covariate_cols = [d[0] for d in con.execute(
    f"SELECT * FROM read_parquet('{PHI / '02_covariates/covariates.parquet'}') LIMIT 0").description]
check("analytic carries every covariate column", set(covariate_cols) <= set(cols), set(covariate_cols) - set(cols))

for key, expected in syn.OUTCOMES.items():
    g = got.get(key)
    if g is None:
        check(f"{key[0]}: {key[1]} outcomes", False, "missing row")
        continue
    bad = {k: (g.get(k, "<no column>"), v) for k, v in expected.items() if not same(g.get(k), v)}
    check(f"{key[0]}: {key[1]} outcomes", not bad, bad)

timeline = dict(con.execute(f"""
    SELECT hours_from_t0, phosphate_mg_dl FROM read_parquet('{PHI / '03_outcomes/phosphate_timeline.parquet'}')
    WHERE cohort_definition = 'primary' AND patient_id = 'p01'""").fetchall())
check("primary: p01 phosphate timeline", sorted(timeline) == sorted(syn.TIMELINE_P01)
      and all(same(timeline[h], v) for h, v in syn.TIMELINE_P01.items()), timeline)

with open(OUT / "final_no_phi/03_outcomes/counts.csv") as f:
    counts = {row["step"]: row["n"] for row in csv.DictReader(f)}
thr = 11
for label, n in syn.OUTCOME_COUNTS.items():
    want = f"<{thr}" if 0 < n < thr else str(n)
    note = f" (true {n}, suppressed)" if want != str(n) else ""
    check(f"count {label} = {want}{note}", counts.get(label) == want, counts.get(label))

print(f"\n{sum(results)} passed, {len(results) - sum(results)} failed")
sys.exit(0 if all(results) else 1)
