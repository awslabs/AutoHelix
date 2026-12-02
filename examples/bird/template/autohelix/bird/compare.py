#!/usr/bin/env python3
"""Compare harnesses on the same questions: paired by question, with a bootstrap 95% CI.

    compare.py BASE_OUT OTHER_OUT [MORE_OUT ...]

Each argument is an evaluate.py --out folder (or its results.jsonl). A question's score is
its mean over the repeats, unscored runs left out; questions unscored everywhere in a pair
are left out of that pair. Prints each harness's accuracy and cost per question, then each
other harness minus BASE.
"""

from __future__ import annotations

import json
import random
import sys
from pathlib import Path


def load(path: str) -> tuple[dict[int, float], float]:
    file = Path(path) / "results.jsonl" if Path(path).is_dir() else Path(path)
    scores: dict[int, list[bool]] = {}
    costs = []
    for line in file.open():
        r = json.loads(line)
        costs.append(r["cost"])
        if r["correct"] is not None:
            scores.setdefault(r["question_id"], []).append(r["correct"])
    return {q: sum(s) / len(s) for q, s in scores.items()}, sum(costs) / len(costs)


def main() -> int:
    if len(sys.argv) < 3:
        print(__doc__)
        return 2
    runs = [(name, *load(name)) for name in sys.argv[1:]]
    for name, scores, cost in runs:
        print(f"{name}: {100 * sum(scores.values()) / len(scores):.1f}% of {len(scores)}, ${cost:.4f}/question")
    base_name, base, _ = runs[0]
    rng = random.Random(0)
    for name, scores, _ in runs[1:]:
        common = sorted(set(base) & set(scores))
        diffs = [scores[q] - base[q] for q in common]
        means = sorted(sum(rng.choices(diffs, k=len(diffs))) / len(diffs) for _ in range(10000))
        mean = sum(diffs) / len(diffs)
        print(f"{name} − {base_name}: {100 * mean:+.1f} [{100 * means[250]:+.1f}, {100 * means[9749]:+.1f}] "
              f"on {len(common)} questions")
    return 0


if __name__ == "__main__":
    sys.exit(main())
