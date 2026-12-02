#!/usr/bin/env python3
"""The gate: is this a valid harness? Not whether it is good (TRAIN and DEV say that).

    check_harness.py HARNESS_DIR

1. No reference answers in it: no reference SQL query, and no multi-word literal from one
   (a name such as 'Benalish Knight'), from any split. TRAIN's are named; DEV's and TEST's
   aren't (this output is shown to the optimizer).
2. It runs: on three fixed TRAIN questions, agent.py exits 0 within SMOKE_SECONDS, calls the
   model through bird_llm, and leaves an answer.sql that executes (right or wrong).

Exit 0 when both hold, 1 otherwise, with one line per problem.
"""

from __future__ import annotations

import re
import sys
import tempfile
import threading
from pathlib import Path

import evaluate

SMOKE_SECONDS = 300
SMOKE_DATABASES = ["card_games", "formula_1", "superhero"]  # each one's first TRAIN question


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def harness_text(harness: Path) -> list[tuple[str, str]]:
    files = []
    for path in sorted(harness.rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts:
            try:
                files.append((str(path.relative_to(harness)), path.read_text()))
            except UnicodeDecodeError:
                pass
    return files


def leaked_answers(harness: Path) -> list[str]:
    files = harness_text(harness)
    flat = [(name, normalize(text)) for name, text in files]
    problems = []
    for split in ("train", "dev", "test"):
        for q in evaluate.load_questions(split):
            what = f"TRAIN question {q['question_id']}'s" if split == "train" else "a held-out question's"
            sql = normalize(q["SQL"])
            for name, text in flat:
                if len(sql) >= 40 and sql in text:
                    problems.append(f"{name} contains {what} reference SQL")
            for literal in re.findall(r"'((?:[^']|'')*)'", q["SQL"]):
                literal = literal.replace("''", "'").strip("% ")
                if len(literal) < 8 or " " not in literal or not re.search(r"[A-Za-z]{3}", literal):
                    continue
                pattern = re.compile(r"(?<!\w)" + re.escape(literal) + r"(?!\w)")
                for name, text in files:
                    if pattern.search(text):
                        value = f" {literal!r}" if split == "train" else ""
                        problems.append(f"{name} contains a value from {what} reference SQL{value}")
    return sorted(set(problems))


def smoke(harness: Path) -> list[str]:
    evaluate.QUESTION_SECONDS = SMOKE_SECONDS
    questions = evaluate.load_questions("train")
    chosen = [next(q for q in questions if q["db_id"] == db) for db in SMOKE_DATABASES]
    problems = []
    with tempfile.TemporaryDirectory(prefix="bird-check-") as tmp:
        for q in chosen:
            for attempt in (1, 2):  # once more when the provider failed the calls
                folder = Path(tmp) / f"{q['question_id']}-{attempt}"
                folder.mkdir()
                r = evaluate.run_question(q, "train", harness, folder, {}, threading.Lock())
                if r["correct"] is not None:
                    break
            label = f"TRAIN question {q['question_id']}"
            if r["correct"] is None:
                problems.append(f"{label}: the model provider failed its calls twice ({r['problem']})")
                continue
            if r.get("problem"):
                tail = (folder / "stderr.txt").read_text().strip().splitlines()[-3:]
                problems.append(f"{label}: {r['problem']}" + (": " + " | ".join(tail) if tail else ""))
            elif r["calls"] == 0:
                problems.append(f"{label}: no model call through bird_llm")
    return problems


def main() -> int:
    harness = Path(sys.argv[1] if len(sys.argv) > 1 else "harness").resolve()
    if not (harness / "agent.py").is_file():
        print(f"no agent.py in {harness}")
        return 1
    problems = leaked_answers(harness)
    if not problems:
        problems = smoke(harness)
    for problem in problems:
        print(problem)
    if not problems:
        print("harness OK: no reference answers in it; it ran on 3 TRAIN questions")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
