#!/usr/bin/env python3
"""The /goal arm's text: the config's goal without what only AutoHelix does.

    python3 goal-text.py autohelix/NAME/config.yaml

AutoHelix's goal describes sessions, handoff notes and the checks AutoHelix runs after each
session; a Claude Code `/goal` session is one session in the project itself, so that part is
replaced by how to run the same checks there. The problem, the rules and "treat it as
reachable" stay word for word.
"""

import sys
from pathlib import Path

import yaml

config = Path(sys.argv[1])
goal = yaml.safe_load(config.read_text())["goal"]
start = goal.index("Work in sessions")
check = f"python3 {config.parent.as_posix()}/check.py"
print(goal[:start].rstrip() + "\n\n" + (
    f"Check your work with `{check} gate` (it builds, the statements are unchanged; `sorry`\n"
    f"allowed) and `{check} observe` (complete proofs, axioms; it reports `proved`,\n"
    "`sorry_decls`, `errors` and `lines`), each in a fresh project built from the original\n"
    "statements, taking about a minute. You're done when `observe` reports `proved` 1.\n"
    "Don't look for these proofs online.\n"))
