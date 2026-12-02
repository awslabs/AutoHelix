#!/usr/bin/env python3
"""Stock text-to-SQL agent: the model with four tools, in a plain loop, until it submits.

    agent.py PROMPT_FILE      # cwd: the work folder (database.sqlite, context/)
"""

import json
import sqlite3
import sys
import time
from pathlib import Path

import bird_llm

SYSTEM = ("You translate a question about a SQLite database into one SQL query. "
          "Use the tools to read the context files, explore the database and test your query. "
          "When you are confident, call submit with the final query.")
TOOLS = [
    {"name": "list_files", "description": "List the files under context/.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "read_file", "description": "Read a file under context/, e.g. context/schema.sql.",
     "input_schema": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}},
    {"name": "run_sql", "description": "Run a read-only SQL query on the database. Returns the "
     "column names and up to 50 rows, tab-separated.",
     "input_schema": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}},
    {"name": "submit", "description": "Submit the final SQL query (saved as answer.sql). Ends the task.",
     "input_schema": {"type": "object", "properties": {"sql": {"type": "string"}}, "required": ["sql"]}},
]
MAX_TURNS = 30
MAX_ROWS = 50
MAX_CHARS = 8000
QUERY_SECONDS = 30
CONTEXT = Path.cwd().resolve() / "context"


def list_files() -> str:
    return "\n".join(str(p.relative_to(CONTEXT.parent)) for p in sorted(CONTEXT.rglob("*")) if p.is_file())


def read_file(path: str) -> str:
    p = (CONTEXT.parent / path).resolve()
    if not p.is_relative_to(CONTEXT) or not p.is_file():
        raise ValueError(f"not a file under context/: {path}")
    return p.read_text(errors="replace")


def run_sql(query: str) -> str:
    con = sqlite3.connect("file:database.sqlite?mode=ro", uri=True)
    deadline = time.monotonic() + QUERY_SECONDS
    con.set_progress_handler(lambda: time.monotonic() > deadline, 10000)
    try:
        cur = con.execute(query)
        rows = cur.fetchmany(MAX_ROWS + 1)
        header = [d[0] for d in cur.description or []]
    except sqlite3.OperationalError as e:
        raise RuntimeError(f"query stopped after {QUERY_SECONDS} s" if str(e) == "interrupted" else str(e))
    finally:
        con.close()
    lines = ["\t".join(header)] + ["\t".join(map(str, r)) for r in rows[:MAX_ROWS]]
    if len(rows) > MAX_ROWS:
        lines.append(f"(more than {MAX_ROWS} rows; first {MAX_ROWS} shown)")
    return "\n".join(lines)


def submit(sql: str) -> str:
    Path("answer.sql").write_text(sql.strip() + "\n")
    return "Submitted."


FUNCTIONS = {"list_files": list_files, "read_file": read_file, "run_sql": run_sql, "submit": submit}


def emit(**event) -> None:
    print(json.dumps(event, default=str), flush=True)


def main() -> None:
    messages = [{"role": "user", "content": Path(sys.argv[1]).read_text()}]
    turns, submitted = 0, False
    try:
        while turns < MAX_TURNS and not submitted:
            response = bird_llm.create(max_tokens=16000, system=SYSTEM, tools=TOOLS, messages=messages,
                                       cache_control={"type": "ephemeral"})
            turns += 1
            messages.append({"role": "assistant", "content": response.content})
            results = []
            for block in response.content:
                if block.type == "text":
                    emit(type="text", text=block.text)
                elif block.type == "tool_use":
                    emit(type="tool_use", name=block.name, input=block.input)
                    try:
                        output, error = str(FUNCTIONS[block.name](**block.input))[:MAX_CHARS] or "(empty)", False
                    except Exception as e:
                        output, error = f"{type(e).__name__}: {e}"[:MAX_CHARS], True
                    emit(type="tool_result", name=block.name, is_error=error, output=output[:2000])
                    results.append({"type": "tool_result", "tool_use_id": block.id,
                                    "content": output, "is_error": error})
                    submitted = submitted or (block.name == "submit" and not error)
            if not results:  # the model stopped without calling a tool: no answer
                break
            messages.append({"role": "user", "content": results})
    except bird_llm.CallLimit as e:
        emit(type="error", error=str(e))
    finally:
        emit(type="result", num_turns=turns, submitted=submitted)


if __name__ == "__main__":
    main()
