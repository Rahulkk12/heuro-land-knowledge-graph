"""
run_all.py
==========
Runs the ENTIRE pipeline in order, the same order the README documents:

  1. inspect_files.py        inventory + validation of raw data (Stage 1)
  2. acquire_data.py         re-fetch POWER / GIBS, keep existing OSM (Stage 2)
  3. normalize_data.py       raw -> canonical processed files        (Stage 3)
  4. validate_data.py        10 validation gates; aborts on failure  (Stage 4)
  5. load_database.py        create + load the PostGIS database      (Stage 4)
  6. build_graph.py          knowledge graph instances               (Stage 5)
  7. answer_questions.py     generate the six question outputs       (Stage 6)
  8. pytest tests/           full regression suite                   (Stage 7)

Notes:
  * scripts/acquire_appeears.py is intentionally NOT run here (needs NASA
    credentials in the environment); its stored bundle is used instead.
  * Step 2 is a REFRESH, not an input: if the network is unreachable the
    failure is recorded in data/processed/acquisition_report.json and the
    pipeline CONTINUES offline from the committed raw data (provided the
    step-1 inventory of that raw data passed). Every other step still
    aborts the run on a non-zero exit code.
  * Every step prints its own output; the run stops at the first failure
    with a non-zero exit code.

Run:  python run_all.py
"""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent

STEPS: list[tuple[str, str]] = [
    ("1/8 inventory of raw data", "scripts/inspect_files.py"),
    ("2/8 acquisition (POWER re-fetch, GIBS imagery)", "scripts/acquire_data.py"),
    ("3/8 normalization", "scripts/normalize_data.py"),
    ("4/8 validation gates", "scripts/validate_data.py"),
    ("5/8 database load (PostGIS)", "scripts/load_database.py"),
    ("6/8 knowledge graph build", "scripts/build_graph.py"),
    ("7/8 six question outputs", "scripts/answer_questions.py"),
    ("8/8 test suite", None),  # special-cased below
]

# A failed network refresh must not kill a pipeline whose inputs (the
# committed raw files) are intact and already validated by step 1.
REFRESH_STEPS = {"2/8 acquisition (POWER re-fetch, GIBS imagery)"}


def banner(text: str) -> None:
    print("\n" + "=" * 78)
    print(f"  {text}")
    print("=" * 78, flush=True)


def main() -> int:
    started = time.time()
    inventory_ok = False
    for label, script in STEPS:
        banner(label)
        if script is None:
            cmd = [sys.executable, "-m", "pytest", "tests/", "-q"]
        else:
            cmd = [sys.executable, str(ROOT / script)]
        result = subprocess.run(cmd, cwd=ROOT)
        if result.returncode != 0:
            if label in REFRESH_STEPS and inventory_ok:
                print(
                    f"\nWARNING: {label} failed (exit {result.returncode}).\n"
                    "  This step only REFRESHES remote data; the step-1\n"
                    "  inventory shows the committed raw inputs are intact,\n"
                    "  so the pipeline continues OFFLINE from them.\n"
                    "  The failure is recorded in\n"
                    "  data/processed/acquisition_report.json.",
                    file=sys.stderr, flush=True,
                )
                continue
            print(f"\nFAILED at: {label} (exit {result.returncode})",
                  file=sys.stderr)
            return result.returncode
        if label.startswith("1/"):
            inventory_ok = True

    banner(f"PIPELINE COMPLETE in {time.time() - started:.1f} s")
    print("Key outputs:")
    print("  data/processed/validation_report.json")
    print("  graph/knowledge_graph.{json,graphml,png}")
    for i, name in enumerate(
        ["owner", "area", "location", "infrastructure",
         "observations", "graph"], start=1):
        print(f"  outputs/question_{i}_{name}.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
