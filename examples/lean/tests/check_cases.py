#!/usr/bin/env python3
"""Run check.py on known submissions: what the gate accepts and what observe proves.

    python examples/lean/tests/check_cases.py --packages /path/to/.lake/packages [CASE ...]

Each case in cases/ is a handful of files (a `Submission.lean`, sometimes `Submission/` or
an edited `Solution.lean`) laid over a fresh project of its problem (cases.json), set up
with setup.py from tests/fixture, a lean-eval-shaped checkout of two problems: the
dimension formula for polynomial rings and two_add_two, a statement with a one-line proof.
The project is set up once per problem; each case runs
`check.py gate` and `check.py observe` in its own copy of it, and passes when the gate's
exit code and observe's one `##autohelix[proved=...]` value are the expected ones.

Needs what setup.py needs (Lean v4.36.0's `lake` on PATH, bwrap, a Mathlib v4.36.0
`.lake/packages` with its build cache). Each check takes about a minute, so all ten cases
take about 20. Not part of the test suite: run it by hand after changing check.py.
"""

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SETUP = HERE.parent / "setup.py"
FIXTURE = HERE / "fixture"


def set_up(problem: str, packages: Path, scratch: Path) -> Path:
    project = scratch / f"project-{problem}"
    subprocess.run([sys.executable, str(SETUP), str(FIXTURE), problem, "--dir", str(project), "--packages", str(packages)],
                   check=True, stdout=subprocess.DEVNULL)
    return project


def run_case(name: str, expected: dict, project: Path, scratch: Path) -> tuple[bool, str]:
    copy = scratch / f"case-{name}"
    shutil.copytree(project, copy, symlinks=True)
    shutil.copytree(HERE / "cases" / name, copy, dirs_exist_ok=True)
    check = next(copy.glob("autohelix/*/check.py"))
    gate = subprocess.run([sys.executable, str(check), "gate"], cwd=copy, capture_output=True, text=True)
    observe = subprocess.run([sys.executable, str(check), "observe"], cwd=copy, capture_output=True, text=True)
    # Anywhere in a line, as AutoHelix reads metrics: an unescaped line from the build counts too.
    proved = re.findall(r"##autohelix\[proved=([0-9.]+)\]", observe.stdout)
    ok = gate.returncode == expected["gate"] and len(proved) == 1 and float(proved[0]) == expected["proved"]
    summary = next((line for line in observe.stdout.splitlines() if line.startswith("summary:")), "no summary")
    return ok, f"gate exit {gate.returncode}, proved {proved} ({summary})"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--packages", type=Path, required=True, help="a Mathlib v4.36.0 .lake/packages folder")
    parser.add_argument("cases", nargs="*", help="cases to run (default: all)")
    args = parser.parse_args()
    cases = json.loads((HERE / "cases.json").read_text())["cases"]
    names = args.cases or list(cases)
    unknown = [n for n in names if n not in cases]
    if unknown:
        print(f"unknown cases: {', '.join(unknown)}", file=sys.stderr)
        return 2
    failed = []
    with tempfile.TemporaryDirectory(prefix="lean-check-cases-") as tmp:
        scratch = Path(tmp)
        projects = {}
        for name in names:
            problem = cases[name]["problem"]
            if problem not in projects:
                projects[problem] = set_up(problem, args.packages.resolve(), scratch)
            ok, detail = run_case(name, cases[name], projects[problem], scratch)
            print(f"{'ok  ' if ok else 'FAIL'} {name:14} {cases[name]['what']}: {detail}", flush=True)
            if not ok:
                failed.append(name)
    print(f"{len(names) - len(failed)} of {len(names)} cases as expected" + (f"; failed: {', '.join(failed)}" if failed else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
