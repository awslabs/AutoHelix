# Lean: prove a theorem, checked by `lake comparator`

The agent writes a Lean 4 proof of a fixed theorem, using Mathlib v4.36.0. Every accepted
session is a checkpoint that builds with the theorem's statement intact (`sorry` allowed);
the run stops once the strict check accepts a complete proof. A problem is either the
bundled one, the dimension formula for polynomial rings (`problems/dimension-formula/`), or
any Mathlib-only [lean-eval](https://github.com/leanprover/lean-eval) problem whose holes
are theorems, read from a lean-eval checkout (nothing of lean-eval is vendored here).

Both use lean-eval's layout: the agent writes `Submission.lean` and `Submission/`;
`Challenge.lean` (the statements), `ChallengeDeps.lean` and `Solution.lean` (restates each
theorem and uses the submission's) are fixed. Their trusted copies live in the experiment
folder, `autohelix/<name>/`, with `check.py`.

## What is enforced

`check.py` copies only the candidate's `Submission.lean` and `Submission/**/*.lean` into a
fresh project next to the trusted files, and runs `lake comparator` (in Lean's core since
v4.35.0): it builds Challenge and Solution in a bubblewrap sandbox, compares the
statements, checks the axioms and replays the proofs in the kernel. Its exit code is the
verdict; the build's output is shown to the agent but never parsed for metrics.

| Restriction | How |
|---|---|
| The statements are unchanged | comparator compares the trusted `Challenge.lean` with the trusted `Solution.lean` built against the submission; a `notation` or local definition that changes what a statement means fails |
| No extra axioms | `propext`, `Quot.sound`, `Classical.choice` only (the gate also allows `sorryAx`): a new `axiom` or `native_decide` fails |
| Only the submission counts | other files the agent edits (`Solution.lean`, the lakefile, the experiment folder) are ignored: the trusted copies are used |
| Metrics can't be printed | `proved` comes from comparator's exit code; `##autohelix[...]` lines in the build output are escaped |
| Mathlib is the real one | the project links `.lake/packages` to a shared Mathlib: make it read-only to the user the agent runs as (`chown -R root`), or candidate code could change what the check trusts |

Not covered: the agent's own session isn't sandboxed. The config disables Claude Code's
web tools (`--disallowedTools=WebFetch,WebSearch`), but its shell has the network; for a
benchmark, audit the agent logs for fetches, or run the agent in a container.

## The loop

| | |
|---|---|
| Gate | `check.py gate`: builds, statements unchanged, no extra axioms; `sorry` allowed |
| Observe | `check.py observe`, the strict check: `proved` (0/1), `sorry_decls`, `errors`, `builds`, `lines` |
| Stop | `check.py stop`: `proved = 1` |
| Agent | Claude Code, `opus`, web tools off, `agent.timeout: 2h` (`setup.py --timeout`) |

The goal asks the agent to treat a proof as reachable even when it needs machinery Mathlib
lacks, to keep working until it's complete or until about 15 minutes before the session
limit, and then to hand off: the project builds (unfinished lemmas as `sorry`) and its
notes say what is proved and what to try next, so the next session continues from there.
Bound a run by dollars: `autohelix run --cost 50`.

## Set up

Needs Lean v4.36.0 (`lake` on PATH, e.g. from [elan](https://github.com/leanprover/elan))
and [bubblewrap](https://github.com/containers/bubblewrap) (`bwrap`, for comparator's
sandbox; Linux). From the AutoHelix checkout:

```bash
python examples/lean/setup.py dimension-formula --dir /tmp/lean-dim
python examples/lean/setup.py --lean-eval PATH_TO_LEAN_EVAL abel_ruffini --dir /tmp/lean-ar
cd /tmp/lean-dim && autohelix run --cost 50
```

`--packages DIR` uses an existing Mathlib v4.36.0 `.lake/packages` with its build cache;
without it, setup prepares one under `~/.cache/autohelix-lean/v4.36.0` (about 7.5 GB,
`lake exe cache get`). The project links to it, so every copy AutoHelix makes shares it.

## Testing the check

`tests/check_cases.py` runs the gate and the strict check on ten known submissions
(`tests/cases/`, expectations in `tests/cases.json`): the unsolved stub, a partial proof,
an edited `Solution.lean`, spoofed metric lines, a build error, a new axiom,
`native_decide`, a weakened statement, notation that redefines a term of the statement,
and a complete two-file proof of a small test statement (`tests/fixture/`). About 20
minutes; run it after changing `check.py`:

```bash
python examples/lean/tests/check_cases.py --packages /path/to/.lake/packages
```
