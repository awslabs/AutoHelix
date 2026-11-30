# Lean: prove a theorem, checked by `lake comparator`

The agent writes a Lean 4 proof of a fixed theorem, using Mathlib v4.36.0. Every accepted
session is a checkpoint that builds with the theorem's statement intact (`sorry` allowed);
the run stops once the strict check accepts a complete proof. The problems come from
[lean-eval](https://github.com/leanprover/lean-eval): any Mathlib-only problem whose holes
are theorems, read from a lean-eval checkout (nothing of lean-eval is vendored here).

The project uses lean-eval's layout: the agent writes `Submission.lean` and `Submission/`;
`Challenge.lean` (the statements), `ChallengeDeps.lean` and `Solution.lean` (restates each
theorem and uses the submission's) are fixed. Their trusted copies live in the experiment
folder, `autohelix/<id>/` (the id with `-` for `_`), with `check.py`.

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
| Only the submission counts | other files are out of the editable scope, so AutoHelix discards edits to them, and `check.py` builds from its trusted copies anyway |
| Build output can't set metrics | `proved` comes from comparator's exit code; `##autohelix[...]` lines in the build output are escaped |

Not covered: the agent's own session isn't sandboxed. It runs as your user and can change
anything you can write, including what the check itself trusts: the shared Mathlib the
project links to (`check.py` warns when it's writable), the Lean toolchain, and
AutoHelix's stored copy of `check.py` under `.autohelix/`. The config disables Claude
Code's web tools (`--disallowedTools=WebFetch,WebSearch`), but its shell has the network.
For a benchmark, install the toolchain and Mathlib read-only to the agent's user (the
results below used root-owned ones), run the agent in a container or as its own user,
re-check each proof on its own, and audit the agent logs.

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

Needs Linux, Lean v4.36.0 (`lake` on PATH, e.g. from
[elan](https://github.com/leanprover/elan)), [bubblewrap](https://github.com/containers/bubblewrap)
(`bwrap`, for comparator's sandbox), and a lean-eval checkout on Lean v4.36.0 (the results
below used commit `7c03706`; setup refuses a checkout on another toolchain). From the
AutoHelix checkout:

```bash
git clone https://github.com/leanprover/lean-eval ~/lean-eval
git -C ~/lean-eval checkout 7c03706
python examples/lean/setup.py ~/lean-eval annals_unit_conjecture --dir /tmp/lean-unit
cd /tmp/lean-unit && autohelix run --cost 50
```

The problem ids are the folders of lean-eval's `generated/`.

`--packages DIR` uses an existing Mathlib v4.36.0 `.lake/packages` with its build cache;
without it, setup prepares one under `~/.cache/autohelix-lean/v4.36.0` (about 7.5 GB,
`lake exe cache get`). The project links to it, so every copy AutoHelix makes shares it.

## Results

With this setup (2-hour sessions, Claude Code with Opus 5.5, AutoHelix 0.1.1), runs on 20
lean-eval problems proved 16. Five took a single session and $3–15
(`annals_unit_conjecture` is a quick first run); the hardest took 6–14 sessions and
$150–210 (`chen_theorem`, `annals_ulam`, proofs of about 30,000 lines). Each proof was
re-checked with lean-eval's comparator in paranoid mode (six kernels). Four problems were
left with one lemma unproved after $150–300 each.

## Testing the check

`tests/check_cases.py` runs the gate and the strict check on ten known submissions
(`tests/cases/`, expectations in `tests/cases.json`) for two test problems in
`tests/fixture/`, a lean-eval-shaped checkout (the dimension formula for polynomial rings,
and `two_add_two`): the unsolved stub, a partial proof, an edited `Solution.lean`, spoofed
metric lines, a build error, a new axiom, `native_decide`, a weakened statement, notation
that redefines a term of the statement, and a complete two-file proof. About 20
minutes; run it after changing `check.py`:

```bash
python examples/lean/tests/check_cases.py --packages /path/to/.lake/packages
```
