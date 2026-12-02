#!/usr/bin/env python3
"""Run a harness on BIRD questions and score its answers by execution accuracy.

    evaluate.py train --harness harness --out out --report    # per-question report
    evaluate.py train --sample 20 --harness harness           # a quick check (same 20 each time)
    evaluate.py dev --harness harness --repeats 4             # aggregate numbers only

In an AutoHelix iteration, run it from the copy as `python autohelix/bird/evaluate.py ...`
($AUTOHELIX_EXPERIMENT, the run's stored copy of this folder, is set only for the checks).

TEST isn't scored from here: after the run, `examples/bird/test.py` in the AutoHelix checkout
scores it.

For each question: a fresh work folder (under --out, else in the data folder's work/) holding database.sqlite (a copy) and context/
(evidence.md for this question, schema.sql, docs/), and `python harness/agent.py PROMPT_FILE`
run there (through run_harness.py, so `import bird_llm` is the fixed one) until it exits or
QUESTION_SECONDS pass. Its answer.sql is then run, like the reference SQL, on the original
database (read-only, QUERY_SECONDS each), and it is correct when both give the same set of
rows, cells compared by value (BIRD's execution accuracy, as Harbor's strict_EX computes it).
A missing, failing or non-SELECT answer is wrong. A question whose model calls the provider
failed (bird_llm logs them) is unscored: left out of the accuracy, and counted.

Prints the metrics as `##autohelix[<split>_accuracy=...]` (percent of scored questions),
`<split>_cost` (mean USD per question, at Haiku 5.5's list prices) and `<split>_unscored`;
with --repeats, the means over the repeats. DEV prints nothing per question: no --report,
no --out, and progress as counts only; and it runs only in AutoHelix's checks (where
$AUTOHELIX_CALL is set), not in the optimizer's own shell.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal, InvalidOperation
from pathlib import Path

HERE = Path(__file__).resolve().parent
QUESTION_SECONDS = 600
QUERY_SECONDS = 30
MAX_CALLS = 50
# USD per million tokens, Claude Haiku 5.5: input, output, cache read, cache write.
PRICES = {"input": 0.10, "output": 0.50, "cache_read": 0.01, "cache_write": 0.125}
PROMPT = """\
Answer this question about the SQLite database database.sqlite (in the current folder) with one SQLite query.

<question>
{question}
</question>

context/ holds evidence.md (notes for this question), schema.sql and docs/ (notes on each table's columns).
Write the final query to answer.sql.
"""


def data_dir() -> Path:
    if os.environ.get("BIRD_DATA"):
        return Path(os.environ["BIRD_DATA"]).expanduser()
    recorded = HERE / "data-path"
    if recorded.is_file():
        return Path(recorded.read_text().strip()).expanduser()
    return Path.home() / ".cache" / "autohelix-bird"


def load_questions(split: str) -> list[dict]:
    path = data_dir() / split / "questions.jsonl"
    if not path.is_file():
        raise SystemExit(f"no {path}: run the example's setup.py (or set BIRD_DATA)")
    return [json.loads(line) for line in path.open()]


# --- scoring --------------------------------------------------------------------------------

NUMERIC = re.compile(r"[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?")


def canonical(value):
    """A cell compared by value: 1, 1.0 and '1.0' are equal; a textual id like '001' stays text."""
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return Decimal(str(value)).normalize()
    if isinstance(value, str) and NUMERIC.fullmatch(value):
        digits = value.lstrip("+-")
        if not (len(digits) > 1 and digits[0] == "0" and digits[1].isdigit()):
            try:
                return Decimal(value).normalize()
            except InvalidOperation:
                pass
    return value


def run_query(database: Path, sql: str) -> list[tuple]:
    """Rows of one SELECT/WITH statement, read-only, within QUERY_SECONDS."""
    statement = re.sub(r"^\s*(?:(?:--[^\n]*\n|/\*.*?\*/)\s*)*", "", sql, flags=re.S).strip().rstrip("; \t\n")
    if not re.match(r"(SELECT|WITH)\b", statement, re.I):
        raise ValueError("not a SELECT or WITH query")
    con = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
    try:
        con.execute("PRAGMA query_only=ON")
        deadline = time.monotonic() + QUERY_SECONDS
        con.set_progress_handler(lambda: time.monotonic() > deadline, 1000)
        try:
            rows = con.execute(statement).fetchall()
        except sqlite3.Error as e:
            raise ValueError(f"stopped after {QUERY_SECONDS} s" if str(e) == "interrupted" else str(e)) from None
        return [tuple(canonical(c) for c in row) for row in rows]
    finally:
        con.close()


def preview(rows: list[tuple], limit: int = 5) -> str:
    shown = ["(" + ", ".join(str(c)[:60] for c in row) + ")" for row in rows[:limit]]
    more = f" … {len(rows) - limit} more" if len(rows) > limit else ""
    return f"{len(rows)} row{'s' if len(rows) != 1 else ''}: " + " ".join(shown) + more


# --- one question ---------------------------------------------------------------------------

def clone(src: Path, dst: Path) -> None:
    """A copy of the database: a copy-on-write clone where the file system has them."""
    flag = {"darwin": ["-c"], "linux": ["--reflink=auto"]}.get(sys.platform)
    if flag is None or subprocess.run(["cp", *flag, str(src), str(dst)], capture_output=True).returncode:
        shutil.copyfile(src, dst)
    dst.chmod(0o644)


def cost(usage_log: Path) -> tuple[float, int, int]:
    """USD, calls and provider errors in a usage log."""
    usd, calls, errors = 0.0, 0, 0
    if usage_log.is_file():
        for line in usage_log.read_text().splitlines():
            entry = json.loads(line)
            if "provider_error" in entry:
                errors += 1
                continue
            calls += 1
            usd += sum(entry.get(k, 0) * price for k, price in PRICES.items()) / 1e6
    return usd, calls, errors


def run_question(q: dict, split: str, harness: Path, folder: Path, gold: dict, lock: threading.Lock) -> dict:
    """Run the harness on one question in `folder` (kept: prompt, transcript, answer) and score it."""
    folder, harness = folder.resolve(), harness.resolve()  # agent.py runs in work/: no relative paths
    db = data_dir() / split / q["db_id"]
    work = folder / "work"
    shutil.copytree(db / "context", work / "context")
    (work / "context" / "evidence.md").write_text(q["evidence"].strip() + "\n")
    clone(db / "database.sqlite", work / "database.sqlite")
    prompt = folder / "prompt.md"
    prompt.write_text(PROMPT.format(question=q["question"].strip()))
    usage = folder / "usage.jsonl"
    # No AUTOHELIX_* variables: in the checks they include AUTOHELIX_CALL, which would let the
    # harness itself run DEV (and print what it finds into its transcript, which the optimizer reads).
    env = {k: v for k, v in os.environ.items() if not k.startswith("AUTOHELIX_")}
    env.update(BIRD_USAGE_LOG=str(usage), BIRD_MAX_CALLS=str(MAX_CALLS))
    result = {"question_id": q["question_id"], "db_id": q["db_id"]}
    started = time.monotonic()
    with open(folder / "transcript.jsonl", "w") as out, open(folder / "stderr.txt", "w") as err:
        process = subprocess.Popen(
            [sys.executable, "-I", str(HERE / "run_harness.py"), str(harness / "agent.py"), str(prompt)],
            cwd=work, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=err, start_new_session=True)
        try:
            process.wait(timeout=QUESTION_SECONDS)
            problem = f"agent.py exited {process.returncode}" if process.returncode else None
        except subprocess.TimeoutExpired:
            problem = f"agent.py stopped after {QUESTION_SECONDS} s"
        finally:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()
    result["seconds"] = round(time.monotonic() - started, 1)
    result["cost"], result["calls"], provider_errors = cost(usage)
    answer = work / "answer.sql"
    sql = answer.read_text(errors="replace") if answer.is_file() and not answer.is_symlink() else None
    shutil.rmtree(work, ignore_errors=True)
    if sql is not None:
        (folder / "answer.sql").write_text(sql)
    if q["question_id"] not in gold:  # once per question (rarely twice, across repeats)
        try:
            rows = run_query(db / "database.sqlite", q["SQL"])
        except Exception as e:  # the reference past QUERY_SECONDS on a busy machine
            result.update(correct=None, problem=f"unscored: reference query: {e}")
            return result
        with lock:
            gold.setdefault(q["question_id"], rows)
    if provider_errors:
        result.update(correct=None, problem=f"unscored: {provider_errors} failed model call(s)")
        return result
    if sql is None or not sql.strip():
        result.update(correct=False, problem=problem or "no answer.sql")
        return result
    try:
        rows = run_query(db / "database.sqlite", sql)
    except Exception as e:
        result.update(correct=False, problem=f"answer.sql: {e}")
        return result
    result.update(correct=set(rows) == set(gold[q["question_id"]]), answer_rows=preview(rows))
    if problem:
        result["problem"] = problem
    return result


# --- a split --------------------------------------------------------------------------------

def evaluate(split: str, questions: list[dict], harness: Path, base: Path, repeats: int, jobs: int,
             progress: bool = True) -> list[list[dict]]:
    """Results per repeat (questions in order), each question in base/<id>-r<k>/."""
    gold: dict = {}
    lock = threading.Lock()
    work = [(k, q) for k in range(1, repeats + 1) for q in questions]
    done = [0]

    def one(item):
        k, q = item
        folder = base / f"{q['question_id']}-r{k}"
        folder.mkdir(parents=True)
        try:
            return run_question(q, split, harness, folder, gold, lock)
        finally:
            with lock:
                done[0] += 1
                if progress and (done[0] % max(1, len(work) // 10) == 0 or done[0] == len(work)):
                    print(f"[{done[0]}/{len(work)}]", file=sys.stderr, flush=True)

    with ThreadPoolExecutor(jobs) as pool:
        results = list(pool.map(one, work))
    for result, (_, q) in zip(results, work):
        if q["question_id"] in gold:
            result["reference_rows"] = preview(gold[q["question_id"]])
    return [results[i * len(questions):(i + 1) * len(questions)] for i in range(repeats)]


def accuracy(results: list[dict]) -> float | None:
    scored = [r for r in results if r["correct"] is not None]
    return 100 * sum(r["correct"] for r in scored) / len(scored) if scored else None


def report(questions: list[dict], runs: list[list[dict]], base: Path, shown: Path | None) -> str:
    lines = []
    for i, q in enumerate(questions):
        results = [run[i] for run in runs]
        marks = "".join({True: "✓", False: "✗", None: "?"}[r["correct"]] for r in results)
        lines.append(f"## {q['question_id']} {q['db_id']} {marks}")
        if all(r["correct"] for r in results):
            continue
        lines += [f"Question: {q['question'].strip()}", f"Evidence: {q['evidence'].strip() or '(none)'}"]
        for k, r in enumerate(results, 1):
            if r["correct"]:
                continue
            folder = base / f"{q['question_id']}-r{k}"
            sql = (folder / "answer.sql").read_text().strip() if (folder / "answer.sql").is_file() else "(none)"
            label = f"Answer (repeat {k})" if len(results) > 1 else "Answer"
            lines += [f"{label}, {r['calls']} calls, ${r['cost']:.4f}:", indent(sql)]
            if r.get("answer_rows"):
                lines.append(f"  → {r['answer_rows']}")
            if r.get("problem"):
                lines.append(f"  ! {r['problem']}")
            if shown is not None:
                lines.append(f"  transcript: {shown / folder.name / 'transcript.jsonl'}")
        lines += ["Reference:", indent(q["SQL"].strip())]
        if results[0].get("reference_rows"):
            lines.append(f"  → {results[0]['reference_rows']}")
        lines.append("")
    return "\n".join(lines)


def indent(text: str) -> str:
    return "\n".join("  " + line for line in text.splitlines())


def main(argv: list[str] | None = None, splits: tuple[str, ...] = ("train", "dev")) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("split", choices=list(splits))
    parser.add_argument("--harness", type=Path, default=Path("harness"), help="folder holding agent.py")
    parser.add_argument("--sample", type=int, help="a random sample of N questions (the same N each time)")
    parser.add_argument("--seed", type=int, default=0, help="the sample's seed (default 0)")
    parser.add_argument("--repeats", type=int, default=1, help="run every question K times; metrics are means")
    parser.add_argument("--jobs", type=int, default=8, help="questions run at once (default 8)")
    parser.add_argument("--out", type=Path, help="keep each question's prompt, transcript and answer here")
    parser.add_argument("--report", action="store_true", help="print each question's result (train only)")
    args = parser.parse_args(argv)
    if args.split == "dev" and (args.report or args.out):
        parser.error("dev reports only its aggregate numbers: no --report or --out")
    if args.split == "dev" and not os.environ.get("AUTOHELIX_CALL"):
        # Only AutoHelix's own checks set it. Scores the optimizer chose between would make
        # DEV a second tuning set, its number no longer a check on changes made for TRAIN.
        parser.error("DEV runs only in AutoHelix's checks after each iteration; try changes on TRAIN")
    if args.report and args.split != "train":
        parser.error("--report is for train")
    harness = args.harness.resolve()
    if not (harness / "agent.py").is_file():
        parser.error(f"no agent.py in {harness}")
    questions = load_questions(args.split)
    if args.sample:
        questions = sorted(random.Random(args.seed).sample(questions, min(args.sample, len(questions))),
                           key=lambda q: q["question_id"])
    if args.out:
        if args.out.exists() and any(args.out.iterdir()):
            parser.error(f"{args.out} exists and isn't empty")
        args.out.mkdir(parents=True, exist_ok=True)
        base = args.out.resolve()
    else:
        # On disk next to the data, not in /tmp: each work folder holds a database copy, and
        # /tmp is often memory (tmpfs), which parallel evaluations can fill.
        work = data_dir() / "work"
        work.mkdir(exist_ok=True)
        base = Path(tempfile.mkdtemp(prefix=f"{args.split}-", dir=work))
    try:
        runs = evaluate(args.split, questions, harness, base, args.repeats, args.jobs)
        if args.out:
            with open(base / "results.jsonl", "w") as out:
                for k, run in enumerate(runs, 1):
                    out.writelines(json.dumps({"repeat": k, **r}) + "\n" for r in run)
        if args.report:
            print(report(questions, runs, base, args.out))
    finally:
        if not args.out:
            shutil.rmtree(base, ignore_errors=True)
    accuracies = [a for a in map(accuracy, runs) if a is not None]
    costs = [sum(r["cost"] for r in run) / len(run) for run in runs]
    unscored = [sum(r["correct"] is None for r in run) for run in runs]
    if args.split != "dev":
        problems = sum("problem" in r and r["correct"] is not None for run in runs for r in run)
        print(f"{problems} answer(s) with a problem (no answer, failing SQL, crash or time limit)")
    if len(runs) > 1:
        print("repeats: " + ", ".join(f"{a:.1f}%" for a in accuracies))
    print(f"{args.split}: {len(questions)} questions × {len(runs)}, {sum(unscored)} unscored")
    if accuracies:
        print(f"##autohelix[{args.split}_accuracy={sum(accuracies) / len(accuracies):.2f}]")
    print(f"##autohelix[{args.split}_cost={sum(costs) / len(costs):.5f}]")
    print(f"##autohelix[{args.split}_unscored={sum(unscored) / len(unscored):g}]")
    return 0 if accuracies else 1


if __name__ == "__main__":
    sys.exit(main())
