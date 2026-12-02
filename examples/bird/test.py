#!/usr/bin/env python3
"""Score a harness on TEST, from outside the project: nothing in the project runs TEST.

    python examples/bird/test.py ~/bird HARNESS_DIR --repeats 3 --out results/NAME
    python ~/bird/autohelix/bird/compare.py results/stock results/final

Uses the project's own evaluator (PROJECT/autohelix/bird/evaluate.py) and data folder, with
the same flags as `evaluate.py train` (--repeats, --jobs, --out, --sample, --seed). TEST is
the 195 Mini-Dev questions on 4 databases no run used. Keeping its scorer out of the project
is a default, not a barrier: an optimizer could still write one, which the transcripts show.
"""

import importlib.util
import sys
from pathlib import Path


def main() -> int:
    if len(sys.argv) < 3 or sys.argv[1] in ("-h", "--help"):
        print(__doc__)
        return 2
    project, harness, *flags = sys.argv[1:]
    script = Path(project).expanduser().resolve() / "autohelix" / "bird" / "evaluate.py"
    if not script.is_file():
        sys.exit(f"no {script}: give the project folder setup.py wrote")
    spec = importlib.util.spec_from_file_location("bird_evaluate", script)
    evaluate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(evaluate)
    return evaluate.main(["test", "--harness", harness, *flags], splits=("test",))


if __name__ == "__main__":
    sys.exit(main())
