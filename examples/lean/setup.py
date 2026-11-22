#!/usr/bin/env python3
"""Set up a Lean proof problem as a standalone AutoHelix project.

    python examples/lean/setup.py dimension-formula --dir /tmp/lean-dim
    python examples/lean/setup.py --lean-eval ~/lean-eval abel_ruffini --dir /tmp/lean-ar
    cd /tmp/lean-dim && autohelix run -n 3

The first form uses a problem bundled in `problems/`; the second a problem of a
[lean-eval](https://github.com/leanprover/lean-eval) checkout (its `generated/<id>/`
workspace; Mathlib-only problems whose holes are theorems). Both use lean-eval's layout:
the agent writes `Submission.lean` and `Submission/`; `Challenge.lean`, `ChallengeDeps.lean`
and `Solution.lean` are fixed, and their trusted copies live in the experiment folder
`autohelix/<name>/` with `check.py`, which runs `lake comparator` on them.

Needs Lean v4.36.0 (`lake` on PATH, e.g. from elan) and bubblewrap (`bwrap`, for
`lake comparator`'s sandbox). `--packages` is a Mathlib v4.36.0 `.lake/packages` folder
with its build cache; without it, one is prepared under `--cache` (about 7.5 GB: `lake
exe cache get`). The project links to it as `.lake/packages` (a committed link), so every
copy AutoHelix makes shares it. Make it read-only to the user the agent runs as
(`chown -R root`), or candidate code could change the Mathlib the check trusts.
"""

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TEMPLATE = HERE / "template"
PROBLEMS = HERE / "problems"
TOOLCHAIN = (TEMPLATE / "lean-toolchain").read_text().strip()
PROJECT_FILES = ["lakefile.toml", "lake-manifest.json", "lean-toolchain"]
FIXED = ["ChallengeDeps.lean", "Challenge.lean", "Solution.lean"]

CONFIG = """\
goal: |
  {title_line}

  {problem} `Submission.lean` holds `sorry` versions of the theorems to prove
  ({theorems}); README.md describes the problem. Replace every `sorry` with a
  complete proof. Put lemmas in Submission.lean or in new files under Submission/
  (imported from Submission.lean); nothing else is kept. Mathlib v4.36.0 is in
  .lake/packages/mathlib.

  Keep the theorems' names and statements exactly as they are (Solution.lean, fixed,
  restates each one and uses yours). Use no axioms beyond propext, Quot.sound and
  Classical.choice: no `sorry`, `axiom`, `native_decide`, `implemented_by` or
  `extern`. A proof only counts when `lake comparator` accepts it, in a fresh project
  built from the original statements.

  Treat a complete proof as reachable from Mathlib's current state, even when it needs
  substantial machinery Mathlib lacks: building that machinery, as proved lemmas, is the
  work, and a long proof is expected. Don't stop because the proof looks long or hard.
  Work in sessions of up to {timeout_words} (the hard limit; the time left is shown to you).
  Keep working until the proof is complete, or until about 15 minutes before the limit,
  then hand off: the project builds (`lake build`; leave unfinished lemmas as `sorry`
  rather than broken), and your notes say what is proved, the plan, and what to try
  next. The next session continues from there. A session that doesn't build, or that
  hits the limit, is rejected and only kept as rejected.patch. After you finish, AutoHelix
  checks your work twice in a fresh project, each taking about a minute: the gate (it
  builds, the statements are unchanged; `sorry` allowed) and the full check (complete
  proofs, axioms), which reports `proved`, `sorry_decls`, `errors` and `lines`. Run them
  yourself with `python3 .autohelix-iteration/experiment/check.py gate` (or
  `observe`). Don't look for these proofs online.

gates:
  - command: python3 "$AUTOHELIX_EXPERIMENT/check.py" gate
    timeout: 30m

observe:
  - name: proof
    command: python3 "$AUTOHELIX_EXPERIMENT/check.py" observe
    timeout: 30m
    metrics:
      proved: higher
      sorry_decls: lower
      errors: lower
      builds: higher
      lines: higher

stop:
  - python3 "$AUTOHELIX_EXPERIMENT/check.py" stop

scope:
  editable: [Submission.lean, Submission/]

agent:
  cli: claude-code
  model: opus
  timeout: {timeout}
  extra_args: ["--disallowedTools=WebFetch,WebSearch"]
"""


def run(cmd: list[str], cwd: Path) -> None:
    subprocess.run(cmd, cwd=cwd, check=True)


def prepare_packages(cache: Path) -> Path:
    """A Mathlib project with the build cache; returns its .lake/packages."""
    cache.mkdir(parents=True, exist_ok=True)
    for name in PROJECT_FILES:
        shutil.copyfile(TEMPLATE / name, cache / name)
    for name in ["ChallengeDeps", "Challenge", "Solution", "Submission"]:
        (cache / f"{name}.lean").write_text("import Mathlib\n" if name == "Solution" else "")
    print(f"Fetching Mathlib's build cache into {cache} ...")
    run(["lake", "exe", "cache", "get"], cache)
    run(["lake", "build"], cache)
    return cache / ".lake" / "packages"


def duration_words(text: str) -> str:
    """2h -> 2 hours, 90m -> 90 minutes, 1h30m -> 1h30m (as written)."""
    match = re.fullmatch(r"(\d+)([hm])", text)
    if not match:
        return text
    n, unit = int(match[1]), {"h": "hour", "m": "minute"}[match[2]]
    return f"{n} {unit}{'s' if n != 1 else ''}"


def slug(text: str) -> str:
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]", "-", text.lower())).strip("-")[:32].strip("-")


def problem_source(args: argparse.Namespace) -> tuple[Path, str, str]:
    """The problem's folder, its experiment name, and how the goal names it."""
    if args.lean_eval:
        source = args.lean_eval / "generated" / args.problem
        if not source.is_dir():
            sys.exit(f"no lean-eval problem {args.problem!r} in {args.lean_eval / 'generated'}")
        holes = json.loads((source / "holes.json").read_text())["holes"]
        if any(hole["kind"] != "theorem" for hole in holes):
            sys.exit(f"{args.problem} has definition holes, which need a human check of the definitions")
        for name in ["Challenge.lean", "ChallengeDeps.lean"]:
            if not (source / name).exists():  # older workspaces have no ChallengeDeps
                continue
            imports = re.findall(r"^(?:public )?import (\S+)", (source / name).read_text(), re.M)
            other = [i for i in imports if i.split(".")[0] not in ("Mathlib", "ChallengeDeps")]
            if other:
                sys.exit(f"{args.problem} imports {', '.join(other)}: only Mathlib problems are supported")
        return source, slug(args.problem), f"lean-eval problem `{args.problem}`:"
    source = PROBLEMS / args.problem
    if not source.is_dir():
        sys.exit(f"no bundled problem {args.problem!r}: {', '.join(p.name for p in sorted(PROBLEMS.iterdir()))}")
    return source, args.problem, "The problem:"


def title(source: Path) -> str:
    lines = [line.strip() for line in (source / "README.md").read_text().splitlines()]
    text = next((line for line in lines[1:] if line and not line.startswith("#")), source.name)
    line = f"Prove in Lean: {text}"
    return line if len(line) <= 80 else line[:79] + "…"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("problem", help="a bundled problem (problems/) or, with --lean-eval, a lean-eval id")
    parser.add_argument("--lean-eval", type=Path, help="a lean-eval checkout")
    parser.add_argument("--dir", type=Path, required=True, help="the new project")
    parser.add_argument("--packages", type=Path, help="an existing Mathlib .lake/packages folder")
    parser.add_argument("--timeout", default="2h", help="agent.timeout, a duration such as 2h or 90m (default 2h)")
    parser.add_argument("--cache", type=Path, default=Path.home() / ".cache" / "autohelix-lean" / "v4.36.0",
                        help="where to prepare one when --packages is not given")
    args = parser.parse_args()

    source, name, problem = problem_source(args)
    if shutil.which("lake") is None:
        print(f"lake is not on PATH: install elan, or put {TOOLCHAIN}'s bin first", file=sys.stderr)
        return 1
    if shutil.which("bwrap") is None:
        print("warning: bwrap is not on PATH: lake comparator (the check) needs bubblewrap", file=sys.stderr)
    if args.dir.exists() and any(args.dir.iterdir()):
        print(f"{args.dir} exists and isn't empty", file=sys.stderr)
        return 1

    packages = args.packages or prepare_packages(args.cache)
    packages = packages.resolve()  # a real path: the check's sandbox doesn't follow outside links
    if not (packages / "mathlib").is_dir():
        print(f"no mathlib in {packages}", file=sys.stderr)
        return 1

    project = args.dir
    experiment = project / "autohelix" / name
    experiment.mkdir(parents=True)
    for name_ in PROJECT_FILES + [".gitignore"]:
        shutil.copyfile(TEMPLATE / name_, project / name_)
    for name_ in FIXED + ["README.md", "Submission.lean"]:
        if name_ == "ChallengeDeps.lean" and not (source / name_).exists():
            (project / name_).write_text("")  # an unused module, so the layout is fixed
            continue
        shutil.copyfile(source / name_, project / name_)
    if (source / "Submission").is_dir():
        shutil.copytree(source / "Submission", project / "Submission")
    for name_ in PROJECT_FILES + ["check.py"]:
        shutil.copyfile(TEMPLATE / name_, experiment / name_)
    for name_ in FIXED + ["config.json"]:
        shutil.copyfile(project / name_ if name_ in FIXED else source / name_, experiment / name_)
    theorems = ", ".join(f"`{t}`" for t in json.loads((source / "config.json").read_text())["theorem_names"])
    (experiment / "config.yaml").write_text(
        CONFIG.format(title_line=title(source), problem=problem, theorems=theorems,
                      timeout=args.timeout, timeout_words=duration_words(args.timeout)))
    (project / ".lake").mkdir()
    (project / ".lake" / "packages").symlink_to(packages)

    run(["git", "init", "-q"], project)
    run(["git", "add", "-A"], project)
    run(["git", "commit", "-q", "-m", f"Lean problem: {args.problem}"], project)
    print(f"Project ready in {project}:\n  cd {project}\n  autohelix run -n 3")
    return 0


if __name__ == "__main__":
    sys.exit(main())
