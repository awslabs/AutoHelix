"""examples/bird: the evaluator's scoring, a question's run, the validity gate and setup's
project, on a tiny made-up data folder (no download, no model)."""

import importlib
import json
import os
import sqlite3
import subprocess
import sys
import threading
from pathlib import Path

import pytest

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "bird"
EXPERIMENT = EXAMPLE / "template" / "autohelix" / "bird"


@pytest.fixture
def bird(tmp_path, monkeypatch):
    """The experiment's modules, reading a data folder with one database per split."""
    data = tmp_path / "data"
    for split, db in (("train", "shop"), ("dev", "zoo"), ("test", "farm")):
        folder = data / split / db
        (folder / "context" / "docs").mkdir(parents=True)
        (folder / "context" / "schema.sql").write_text("CREATE TABLE item (id INTEGER, name TEXT, price REAL);\n")
        con = sqlite3.connect(folder / "database.sqlite")
        con.execute("CREATE TABLE item (id INTEGER, name TEXT, price REAL)")
        con.executemany("INSERT INTO item VALUES (?, ?, ?)", [(1, "Red Apple", 1.5), (2, "Pear", 2.0)])
        con.commit()
        con.close()
        rows = [{"question_id": i, "db_id": db, "question": f"Question {i}?", "evidence": "",
                 "SQL": "SELECT name FROM item WHERE name = 'Red Apple'" if i % 2 else
                 "SELECT COUNT(*) FROM item WHERE price > 1.0", "difficulty": "simple"} for i in range(3)]
        (data / split / "questions.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    monkeypatch.setenv("BIRD_DATA", str(data))
    monkeypatch.syspath_prepend(str(EXPERIMENT))
    for name in ("evaluate", "check_harness"):
        sys.modules.pop(name, None)
    evaluate = importlib.import_module("evaluate")
    check = importlib.import_module("check_harness")
    return evaluate, check, tmp_path


def harness(tmp_path, body: str) -> Path:
    folder = tmp_path / "harness"
    folder.mkdir(exist_ok=True)
    (folder / "agent.py").write_text(body)
    return folder


def run(evaluate, tmp_path, harness_dir, qid=0, split="train"):
    q = evaluate.load_questions(split)[qid]
    folder = tmp_path / f"q{qid}"
    folder.mkdir()
    return evaluate.run_question(q, split, harness_dir, folder, {}, threading.Lock()), folder


def test_cells_compare_by_value_and_ids_stay_text(bird):
    evaluate, _, _ = bird
    assert evaluate.canonical(1) == evaluate.canonical(1.0) == evaluate.canonical("1.0")
    assert evaluate.canonical("001") != evaluate.canonical(1)


def test_run_query_takes_one_select_and_nothing_else(bird):
    evaluate, _, _ = bird
    db = evaluate.data_dir() / "train" / "shop" / "database.sqlite"
    assert evaluate.run_query(db, "-- note\nSELECT COUNT(*) FROM item;\n") == [(evaluate.canonical(2),)]
    for sql in ("DELETE FROM item", "SELECT 1; DELETE FROM item", "SELECT nope FROM item"):
        with pytest.raises(ValueError):
            evaluate.run_query(db, sql)


def test_a_question_is_correct_when_the_rows_match_as_sets(bird):
    evaluate, _, tmp = bird
    h = harness(tmp, "open('answer.sql', 'w').write('SELECT COUNT(id) FROM item WHERE price >= 1.5')\n")
    result, folder = run(evaluate, tmp, h)
    assert result["correct"] is True and "problem" not in result
    assert (folder / "answer.sql").is_file() and not (folder / "work").exists()


def test_a_missing_or_failing_answer_is_wrong_and_says_why(bird):
    evaluate, _, tmp = bird
    result, _ = run(evaluate, tmp, harness(tmp, "import sys; sys.exit(3)\n"))
    assert result["correct"] is False and result["problem"] == "agent.py exited 3"
    result, _ = run(evaluate, tmp, harness(tmp, "open('answer.sql', 'w').write('SELECT nope')\n"), qid=1)
    assert result["correct"] is False and result["problem"].startswith("answer.sql:")


def test_a_provider_failure_leaves_the_question_unscored(bird):
    evaluate, _, tmp = bird
    h = harness(tmp, "import os, json\n"
                     "open(os.environ['BIRD_USAGE_LOG'], 'a').write(json.dumps({'provider_error': '529'}) + '\\n')\n"
                     "open('answer.sql', 'w').write('SELECT 1')\n")
    result, _ = run(evaluate, tmp, h)
    assert result["correct"] is None and result["problem"].startswith("unscored")


def test_the_harness_imports_its_own_modules_but_not_its_own_bird_llm(bird):
    evaluate, _, tmp = bird
    h = harness(tmp, "import helper, bird_llm\nopen('answer.sql', 'w').write(helper.SQL)\n")
    (h / "helper.py").write_text("SQL = \"SELECT name FROM item WHERE name = 'Red Apple'\"\n")
    (h / "bird_llm.py").write_text("raise SystemExit('the harness shadowed bird_llm')\n")
    pytest.importorskip("anthropic")
    result, folder = run(evaluate, tmp, h, qid=1)
    assert result["correct"] is True, (folder / "stderr.txt").read_text()


def test_dev_prints_no_question_and_takes_no_report(bird, capsys):
    evaluate, _, tmp = bird
    h = harness(tmp, "open('answer.sql', 'w').write('SELECT 1')\n")
    script = [sys.executable, str(EXPERIMENT / "evaluate.py"), "dev", "--harness", str(h)]
    refused = subprocess.run([*script, "--report"], capture_output=True, text=True)
    assert refused.returncode == 2 and "aggregate" in refused.stderr
    env = {k: v for k, v in os.environ.items() if k != "AUTOHELIX_CALL"}
    outside = subprocess.run(script, capture_output=True, text=True, cwd=tmp, env=env)
    assert outside.returncode == 2 and "only in AutoHelix's checks" in outside.stderr
    done = subprocess.run(script, capture_output=True, text=True, cwd=tmp, env={**env, "AUTOHELIX_CALL": "observe/dev"})
    assert done.returncode == 0, done.stderr
    assert "##autohelix[dev_accuracy=0.00]" in done.stdout
    assert "Question" not in done.stdout + done.stderr and "Red Apple" not in done.stdout + done.stderr


def test_the_gate_names_train_answers_and_hides_held_out_ones(bird):
    _, check, tmp = bird
    h = harness(tmp, "# SELECT COUNT(*) FROM item WHERE price > 1.0\n")
    (h / "notes.md").write_text("Look for Red Apple first.\n")
    problems = check.leaked_answers(h)
    assert "agent.py contains TRAIN question 0's reference SQL" in problems
    assert "notes.md contains a value from TRAIN question 1's reference SQL 'Red Apple'" in problems
    assert "agent.py contains a held-out question's reference SQL" in problems
    assert not any("Red Apple" in p for p in problems if "held-out" in p)
    (h / "agent.py").write_text("print('general advice')\n")
    (h / "notes.md").write_text("Apples are red.\n")
    assert check.leaked_answers(h) == []


def test_the_gate_runs_the_harness_on_train(bird):
    _, check, tmp = bird
    check.SMOKE_DATABASES = ["shop"]
    h = harness(tmp, "open('answer.sql', 'w').write('SELECT 1')\n")
    assert check.smoke(h) == ["TRAIN question 0: no model call through bird_llm"]
    h = harness(tmp, "raise SystemExit('broken')\n")
    assert check.smoke(h)[0].startswith("TRAIN question 0: agent.py exited 1: broken")


def test_setup_writes_a_committed_project_that_records_its_data_folder(tmp_path):
    spec = importlib.util.spec_from_file_location("bird_setup", EXAMPLE / "setup.py")
    setup = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(setup)
    project = tmp_path / "bird"
    setup.write_project(project, tmp_path / "data")
    assert (project / "autohelix" / "bird" / "data-path").read_text().strip() == str(tmp_path / "data")
    committed = subprocess.run(["git", "ls-files"], cwd=project, capture_output=True, text=True,
                               check=True).stdout.split()
    assert {"harness/agent.py", "autohelix/bird/config.yaml", "autohelix/bird/evaluate.py",
            "autohelix/bird/bird_llm.py", "autohelix/bird/data-path"} <= set(committed)
    databases = [db for dbs in setup.SPLITS.values() for db in dbs]
    assert len(databases) == len(set(databases)) == 11  # each database in one split


def test_setup_indexes_foreign_keys_without_changing_results(tmp_path):
    spec = importlib.util.spec_from_file_location("bird_setup", EXAMPLE / "setup.py")
    setup = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(setup)
    db = tmp_path / "x.sqlite"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE card (uuid TEXT PRIMARY KEY, name TEXT)")
    con.execute('CREATE TABLE "foreign data" (id INTEGER, uuid TEXT REFERENCES card (uuid), lang TEXT)')
    con.executemany("INSERT INTO card VALUES (?, ?)", [("a", "One"), ("b", "Two")])
    con.executemany('INSERT INTO "foreign data" VALUES (?, ?, ?)', [(1, "a", "de"), (2, "a", "fr")])
    con.commit()
    query = 'SELECT name, (SELECT COUNT(*) FROM "foreign data" f WHERE f.uuid = card.uuid) FROM card'
    before = con.execute(query).fetchall()
    con.close()
    setup.index_foreign_keys(db)
    setup.index_foreign_keys(db)  # again: nothing new
    con = sqlite3.connect(db)
    indexes = [n for (n,) in con.execute("SELECT name FROM sqlite_master WHERE type = 'index' AND name LIKE 'fk_%'")]
    assert indexes == ["fk_foreign data_uuid"]
    assert con.execute(query).fetchall() == before


def test_test_runs_only_from_the_checkout(bird, tmp_path):
    """The project's evaluator takes train and dev only; examples/bird/test.py scores TEST."""
    evaluate, _, tmp = bird
    h = harness(tmp, "open('answer.sql', 'w').write(\"SELECT name FROM item WHERE name = 'Red Apple'\")\n")
    inside = subprocess.run([sys.executable, str(EXPERIMENT / "evaluate.py"), "test", "--harness", str(h)],
                            capture_output=True, text=True)
    assert inside.returncode == 2 and "invalid choice: 'test'" in inside.stderr
    outside = subprocess.run([sys.executable, str(EXAMPLE / "test.py"), str(EXAMPLE / "template"), str(h),
                              "--out", str(tmp_path / "out")], capture_output=True, text=True)
    assert outside.returncode == 0, outside.stderr
    assert "##autohelix[test_accuracy=33.33]" in outside.stdout  # one of the three questions
    assert (tmp_path / "out" / "results.jsonl").is_file()
