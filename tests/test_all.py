"""Runs every tests/test_NN_*.py in order, then checks that each definitions.yaml key was read by a step. When
everything passes, writes docs/definitions.md (code/dev/describe_outputs.py).

    .venv/bin/python tests/test_all.py
"""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "code")]
from utils import Definitions  # noqa: E402

failed = []
for test in sorted((ROOT / "tests").glob("test_[0-9][0-9]_*.py")):
    print(f"\n=== {test.name}", flush=True)
    if subprocess.run([sys.executable, str(test)]).returncode:
        failed.append(test.name)

used = set()
for f in (ROOT / "dev_data/output/final_no_phi/logs").glob("*.defs_used.json"):
    used |= set(json.loads(f.read_text()))
unread = Definitions().all_keys() - used
print(f"\n{'PASS' if not unread else 'FAIL'}  every definitions.yaml key is read by a step"
      f"{'' if not unread else f'  -> {sorted(unread)}'}")
if unread:
    failed.append("definitions keys")

if not failed:
    print()
    if subprocess.run([sys.executable, str(ROOT / "code" / "dev" / "describe_outputs.py")]).returncode:
        failed.append("describe_outputs.py")

print(f"\n{'All tests passed' if not failed else 'FAILED: ' + ', '.join(failed)}")
sys.exit(1 if failed else 0)
