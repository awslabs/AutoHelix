#!/usr/bin/env python3
"""Set up the BIRD text-to-SQL example: download the data, then write a standalone project.

    python examples/bird/setup.py                    # project in ./bird, data in ~/.cache/autohelix-bird
    python examples/bird/setup.py --dir ~/bird-run --data /big/disk/bird

The data is BIRD Mini-Dev (2026 revision, CC BY-SA 4.0), SQLite only: 500 questions over 11
databases. Nothing of it is bundled here; setup fetches it once:
- the tasks (question, evidence, reference SQL, context docs) with Harbor's CLI
  (`uvx --from harbor harbor download birdsql/bird-mini-dev`, no login needed);
- each database from its Docker Hub image, downloading only the layer that holds it (no
  Docker needed), checked against the sha256 the task pins; then an index on each
  declared foreign key (`index_foreign_keys`).

The data folder is split by database, so TEST measures databases the optimizer never saw:
    <data>/train/  card_games, formula_1, student_club, superhero      211 questions
    <data>/dev/    codebase_community, european_football_2, toxicology   94 questions
    <data>/test/   california_schools, debit_card_specializing,
                   financial, thrombosis_prediction                     195 questions
each with questions.jsonl and <db>/database.sqlite + <db>/context/ (schema.sql, docs/).
About 350 MB to download, 1.5 GB on disk. The project (harness/, autohelix/bird/) is written
to --dir and committed in a fresh git repo; it records the data folder in
autohelix/bird/data-path.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
TEMPLATE = HERE / "template"
DATASET = "birdsql/bird-mini-dev"
# A seeded shuffle of the databases, fixed once (see README): TRAIN, then DEV and TEST from the rest.
SPLITS = {
    "train": ["card_games", "formula_1", "student_club", "superhero"],
    "dev": ["codebase_community", "european_football_2", "toxicology"],
    "test": ["california_schools", "debit_card_specializing", "financial", "thrombosis_prediction"],
}
FIELDS = ("question_id", "db_id", "question", "evidence", "SQL", "difficulty")


def default_data() -> Path:
    return Path.home() / ".cache" / "autohelix-bird"


# --- databases: one layer of a Docker Hub image ------------------------------------------

ACCEPT = ", ".join([
    "application/vnd.oci.image.index.v1+json", "application/vnd.docker.distribution.manifest.list.v2+json",
    "application/vnd.oci.image.manifest.v1+json", "application/vnd.docker.distribution.manifest.v2+json"])
SEED = "opt/dii/seed.sqlite"


def _get(url: str, token: str, accept: str = ACCEPT) -> bytes:
    request = urllib.request.Request(url, headers={"Accept": accept})
    # Not passed on to a redirect: blobs redirect to a CDN, which refuses the registry's token.
    request.add_unredirected_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(request, timeout=300) as response:
        return response.read()


def fetch_database(image: str, sha256: str, dest: Path) -> None:
    """Write the image's seed.sqlite to dest: the one layer whose build step copies it."""
    repo, digest = image.split("@")
    with urllib.request.urlopen("https://auth.docker.io/token?service=registry.docker.io"
                                f"&scope=repository:{repo}:pull", timeout=60) as response:
        token = json.load(response)["token"]
    base = f"https://registry-1.docker.io/v2/{repo}"
    manifest = json.loads(_get(f"{base}/manifests/{digest}", token))
    if "manifests" in manifest:  # an index: the seed is the same file on every platform
        entry = next(m for m in manifest["manifests"] if m.get("platform", {}).get("architecture") == "amd64")
        manifest = json.loads(_get(f"{base}/manifests/{entry['digest']}", token))
    config = json.loads(_get(f"{base}/blobs/{manifest['config']['digest']}", token, "*/*"))
    steps = [h for h in config["history"] if not h.get("empty_layer")]
    layer = next(l for l, h in zip(manifest["layers"], steps) if "seed.sqlite" in h.get("created_by", ""))
    with tarfile.open(fileobj=io.BytesIO(_get(f"{base}/blobs/{layer['digest']}", token, "*/*"))) as tar:
        data = tar.extractfile(SEED).read()
    if hashlib.sha256(data).hexdigest() != sha256:
        raise SystemExit(f"{dest}: sha256 differs from the one {DATASET} pins")
    dest.write_bytes(data)


def index_foreign_keys(database: Path) -> None:
    """Index each declared foreign key's column. BIRD ships the databases without them, so a
    join on one scans the table once per row: seconds alone, past a harness's query limit
    when the machine is busy. Indexes don't change what a query returns."""
    con = sqlite3.connect(database)
    try:
        tables = [name for (name,) in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
        for table in tables:
            for column in {fk[3] for fk in con.execute(f'PRAGMA foreign_key_list("{table}")')}:
                con.execute(f'CREATE INDEX IF NOT EXISTS "fk_{table}_{column}" ON "{table}" ("{column}")')
        con.commit()
    finally:
        con.close()


# --- tasks ----------------------------------------------------------------------------------

def download_tasks(into: Path) -> Path:
    if shutil.which("uvx") is None:
        raise SystemExit("setup needs uv (uvx) to run Harbor's download: https://docs.astral.sh/uv/")
    print(f"Downloading {DATASET} with Harbor's CLI (about 2 minutes) ...", flush=True)
    subprocess.run(["uvx", "-q", "--from", "harbor", "harbor", "download", DATASET, "-o", str(into)],
                   check=True, stdout=subprocess.DEVNULL)
    return into / DATASET.split("/")[1]


def read_tasks(tasks: Path) -> tuple[dict[str, list[dict]], dict[str, tuple[str, str, Path]]]:
    """Questions per database, and per database its (image, sha256, context folder)."""
    questions: dict[str, list[dict]] = {}
    databases: dict[str, tuple[str, str, Path]] = {}
    for folder in sorted(tasks.glob("minidev1024-sqlite-*")):
        record = json.loads((folder / "tests" / "private_record.json").read_text())
        assets = json.loads((folder / "tests" / "task.json").read_text())["db_assets"]
        db = record["db_id"]
        questions.setdefault(db, []).append({k: record[k] for k in FIELDS})
        databases.setdefault(db, (assets["image"], assets["seed_sha256"], folder / "environment" / "context"))
    count = sum(len(q) for q in questions.values())
    if count != 500 or sorted(databases) != sorted(db for dbs in SPLITS.values() for db in dbs):
        raise SystemExit(f"unexpected download: {count} SQLite tasks over {sorted(databases)}")
    return questions, databases


def write_data(data: Path) -> None:
    with tempfile.TemporaryDirectory(prefix="bird-setup-") as tmp:
        questions, databases = read_tasks(download_tasks(Path(tmp)))
        staging = data.with_name(data.name + ".partial")
        shutil.rmtree(staging, ignore_errors=True)
        for split, dbs in SPLITS.items():
            rows = []
            for db in dbs:
                image, sha256, context = databases[db]
                target = staging / split / db
                # evidence.md is per question: the evaluator writes it into each work folder.
                shutil.copytree(context, target / "context", ignore=shutil.ignore_patterns("evidence.md"))
                print(f"  {split}/{db}: fetching the database ...", flush=True)
                fetch_database(image, sha256, target / "database.sqlite")
                index_foreign_keys(target / "database.sqlite")
                (target / "database.sqlite").chmod(0o444)
                rows += sorted(questions[db], key=lambda q: q["question_id"])
            with open(staging / split / "questions.jsonl", "w") as out:
                out.writelines(json.dumps(row) + "\n" for row in rows)
            print(f"{split}: {len(rows)} questions over {', '.join(dbs)}")
        (staging / "SOURCE.md").write_text(
            f"BIRD Mini-Dev (2026 revision), SQLite: https://huggingface.co/datasets/birdsql/bird_mini_dev\n"
            f"Harbor tasks {DATASET}; databases from the images those tasks pin.\n"
            f"License: CC BY-SA 4.0. Cite: Li et al., Can LLM Already Serve as a Database Interface? "
            f"A BIg Bench for Large-Scale Database Grounded Text-to-SQLs, NeurIPS 2023.\n")
        staging.rename(data)


# --- project --------------------------------------------------------------------------------

def write_project(directory: Path, data: Path) -> None:
    if directory.exists() and any(directory.iterdir()):
        raise SystemExit(f"{directory} exists and isn't empty")
    shutil.copytree(TEMPLATE, directory, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__"))
    if data != default_data():
        (directory / "autohelix" / "bird" / "data-path").write_text(f"{data}\n")
    subprocess.run(["git", "init", "-q"], cwd=directory, check=True)
    subprocess.run(["git", "add", "-A"], cwd=directory, check=True)
    subprocess.run(["git", "-c", "user.name=AutoHelix", "-c", "user.email=autohelix@localhost",
                    "-c", "commit.gpgsign=false", "commit", "-q", "-m", "BIRD example"], cwd=directory, check=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dir", type=Path, default=Path("bird"), help="project folder to create (default ./bird)")
    parser.add_argument("--data", type=Path, default=default_data(),
                        help="data folder (default ~/.cache/autohelix-bird); downloaded once, reused after")
    args = parser.parse_args()
    data, directory = args.data.expanduser().resolve(), args.dir.expanduser().resolve()
    if directory.exists() and any(directory.iterdir()):
        raise SystemExit(f"{directory} exists and isn't empty")
    if (data / "SOURCE.md").is_file():
        print(f"Data: {data} (already there)")
    elif data.exists() and any(data.iterdir()):
        raise SystemExit(f"{data} exists, isn't empty and holds no SOURCE.md: not this example's data")
    else:
        data.parent.mkdir(parents=True, exist_ok=True)
        write_data(data)
    write_project(directory, data)
    print(f"\nReady: {directory}\n\n  cd {directory}\n  autohelix run --time 2h --cost 7\n\n"
          "The harness's model calls need ANTHROPIC_API_KEY, or AWS credentials for Bedrock "
          "(see the README).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
