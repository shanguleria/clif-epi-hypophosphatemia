"""Checks config/definitions_register.yaml (local, gitignored; skipped where absent) against definitions.yaml,
the code, the synthetic patients, the decision log and TASK.md, prints which register entries cover each
TASK.md bullet, and writes docs/definitions_register.md: each entry with the current values of its config keys.
Reads 03's synthetic log for the analytic columns, so it runs after the step tests (runs 01-03 if needed).

    .venv/bin/python tests/test_99_definitions_register.py
"""
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
REGISTER = ROOT / "config" / "definitions_register.yaml"
DEFINITIONS = ROOT / "config" / "definitions.yaml"
READABLE = ROOT / "docs" / "definitions_register.md"
ANALYTIC_LOG = ROOT / "dev_data" / "output" / "final_no_phi" / "logs" / "03_outcomes.log"
DECISION_LOG = ROOT / ".claude" / "claude-progress.md"
TASK = ROOT / "TASK.md"
results = []


def check(name, ok, detail=""):
    results.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {name}{'' if ok else f'  -> {detail}'}")


def get(node, dotted):
    for key in dotted.split("."):
        if not isinstance(node, dict) or key not in node:
            raise KeyError(dotted)
        node = node[key]
    return node


def leaves(node, prefix=""):
    if isinstance(node, dict):
        return {leaf for k, v in node.items() for leaf in leaves(v, f"{prefix}.{k}" if prefix else k)}
    return {prefix}



def task_bullets(text):
    """'<section heading> <n>[.<n>...]' for every bullet, numbered by position within its section."""
    section, counters, bullets = None, [], []
    for line in text.splitlines():
        heading = re.match(r"^#+\s+(.*)", line)
        if heading:
            section, counters = heading.group(1).strip(), []
            continue
        bullet = re.match(r"^( *)- ", line)
        if bullet and section:
            level = len(bullet.group(1)) // 4
            counters = counters[:level + 1] + [0] * (level + 1 - len(counters[:level + 1]))
            counters[level] += 1
            bullets.append(f"{section} {'.'.join(map(str, counters))}")
    return bullets


if not REGISTER.is_file():
    print("SKIP  no config/definitions_register.yaml here (it is local to the researcher)")
    sys.exit(0)

if not ANALYTIC_LOG.is_file():
    sys.path[:0] = [str(ROOT / "code" / "dev")]
    import make_synthetic as syn  # noqa: E402
    syn.main()
    for script in ("01_cohort.py", "02_covariates.py", "03_outcomes.py"):
        subprocess.run([sys.executable, str(ROOT / "code" / script)], check=True, capture_output=True,
                       env={**os.environ, "CLIF_CONFIG": str(ROOT / "dev_data" / "config.dev.json")})

register = yaml.safe_load(REGISTER.read_text())
config = yaml.safe_load(DEFINITIONS.read_text())
entries = register["definitions"]
ids = [e["id"] for e in entries]
check("entry ids are unique", len(ids) == len(set(ids)), sorted({i for i in ids if ids.count(i) > 1}))

# Config: values live only in definitions.yaml. Every key the register names exists there, and every
# definitions.yaml key is named by some entry.
claimed = {key for e in entries for key in e.get("config", [])}
missing_keys = []
for e in entries:
    for key in e.get("config", []):
        try:
            get(config, key)
        except KeyError:
            missing_keys.append((e["id"], key))
check("every config key the register names is in definitions.yaml", not missing_keys, missing_keys)
owned = claimed | set(register["not_definitions"])
unclaimed = sorted(k for k in leaves(config) if not any(k == c or k.startswith(c + ".") for c in owned))
check("every definitions.yaml key belongs to a register entry", not unclaimed, unclaimed)

# Columns: every analytic.parquet column belongs to exactly one entry, and every named column exists.
columns = [line.split()[1].rstrip(":") for line in ANALYTIC_LOG.read_text().splitlines() if line.startswith("column ")]
owners = {}
for e in entries:
    for column in e.get("columns", []):
        owners.setdefault(column, []).append(e["id"])
check("analytic columns found in 03's log", len(columns) > 0, ANALYTIC_LOG)
check("every analytic column belongs to a register entry", all(c in owners for c in columns),
      [c for c in columns if c not in owners])
check("no analytic column belongs to two entries", all(len(o) == 1 for o in owners.values()),
      {c: o for c, o in owners.items() if len(o) > 1})
check("every column the register names is in analytic.parquet", all(c in columns for c in owners),
      [c for c in owners if c not in columns])

# Code, synthetic patients, decisions.
missing_tables = []
for e in entries:
    path = ROOT / e["code"]["file"]
    source = path.read_text() if path.is_file() else ""
    missing_tables += [(e["id"], e["code"]["file"], t) for t in e["code"]["tables"] if f'"{t}"' not in source]
    if not path.is_file():
        missing_tables.append((e["id"], e["code"]["file"], "file missing"))
check("every table the register names is built in the file it names", not missing_tables, missing_tables)

synthetic = (ROOT / "code" / "dev" / "make_synthetic.py").read_text()
check("every entry names a synthetic patient that tests it", all(e.get("tests") for e in entries),
      [e["id"] for e in entries if not e.get("tests")])
check("every synthetic patient the register names exists",
      all(f'"{p}"' in synthetic for e in entries for p in e.get("tests", [])),
      [(e["id"], p) for e in entries for p in e.get("tests", []) if f'"{p}"' not in synthetic])

if DECISION_LOG.is_file():
    decisions = DECISION_LOG.read_text()
    unknown = [(e["id"], d) for e in entries for d in e.get("decisions", [])
               if not re.search(re.escape(d) + r"(?![\d′])", decisions)]
    check("every decision the register names is in the decision log", not unknown, unknown)
else:
    print("SKIP  decisions: no .claude/claude-progress.md here")

check("every entry citing no TASK.md bullet says why", all(e.get("task") or e.get("note") for e in entries),
      [e["id"] for e in entries if not (e.get("task") or e.get("note"))])

# TASK.md: unchanged since the register was reviewed, and every bullet accounted for.
notes = register["task_notes"]
cited = {}
for e in entries:
    for ref in e.get("task", []):
        cited.setdefault(ref, []).append(e["id"])
if TASK.is_file():
    fingerprint = hashlib.sha256(TASK.read_bytes()).hexdigest()
    check("TASK.md unchanged since the register was reviewed", fingerprint == register["task_md_sha256"],
          f"TASK.md is now {fingerprint}: re-review the register against it, then update task_md_sha256")
    bullets = task_bullets(TASK.read_text())
    check("every TASK.md bullet is cited by an entry or has a note",
          all(b in cited or b in notes for b in bullets), [b for b in bullets if b not in cited and b not in notes])
    check("every TASK.md reference in the register is a real bullet",
          all(r in bullets for r in {*cited, *notes}), sorted(r for r in {*cited, *notes} if r not in bullets))
    print("\nTASK.md coverage (bullet: status, register entries)")
    for b in bullets:
        status = notes[b]["status"] if b in notes else "covered"
        flag = "WARN" if status in ("partial", "not_covered") else "    "
        print(f"{flag}  {b}: {status}, {', '.join(cited.get(b, [])) or '-'}")
else:
    bullets = []
    print("SKIP  TASK.md checks: no TASK.md here (it is local to the researcher)")


def shown(key):
    try:
        value = get(config, key)
    except KeyError:
        return "**missing from definitions.yaml**"
    text = json.dumps(value)
    if len(text) <= 160:
        return f"`{text}`"
    size = f"{len(value)} entries" if isinstance(value, (dict, list)) else f"{len(text)} characters"
    return f"{size}; see `config/definitions.yaml`"


# The readable copy: register metadata beside the values definitions.yaml holds right now.
lines = ["# Definitions register", "",
         f"Generated by `tests/test_99_definitions_register.py` from `config/definitions_register.yaml` "
         f"(metadata) and `config/definitions.yaml` (values, definition_version {config['definition_version']}). "
         "Do not edit: change those files and rerun the test.", ""]
for kind in dict.fromkeys(e["kind"] for e in entries):
    lines += [f"## {kind.capitalize()}", ""]
    for e in (e for e in entries if e["kind"] == kind):
        lines += [f"### {e['id']}", ""]
        lines.append(f"- **TASK.md:** {'; '.join(e.get('task', [])) or 'not in TASK.md'}")
        if e.get("decisions"):
            lines.append(f"- **Decisions:** {', '.join(e['decisions'])}")
        if e.get("config"):
            lines.append("- **Config:**")
            lines += [f"  - `{key}` = {shown(key)}" for key in e["config"]]
        tables = ", ".join(f"`{t}`" for t in e["code"]["tables"])
        lines.append(f"- **Computed in:** `{e['code']['file']}`{f' ({tables})' if tables else ''}")
        if e.get("columns"):
            lines.append(f"- **Columns:** {', '.join(f'`{c}`' for c in e['columns'])}")
        lines.append(f"- **Tested by:** synthetic {', '.join(e.get('tests', []))}")
        if e.get("note"):
            lines.append(f"- **Note:** {e['note']}")
        lines.append("")
if bullets:
    lines += ["## TASK.md coverage", "", "| Bullet | Status | Entries | Note |", "|---|---|---|---|"]
    for b in bullets:
        note = notes.get(b, {})
        lines.append(f"| {b} | {note.get('status', 'covered')} | {', '.join(cited.get(b, [])) or '-'} | "
                     f"{note.get('note', '')} |")
READABLE.parent.mkdir(exist_ok=True)
READABLE.write_text("\n".join(lines) + "\n")
print(f"\nwrote {READABLE.relative_to(ROOT)}")

print(f"\n{sum(results)} passed, {len(results) - sum(results)} failed")
sys.exit(0 if all(results) else 1)
