# BIRD: improve a text-to-SQL agent for databases it hasn't seen

An AutoHelix loop that improves an *agent program*: `harness/agent.py` answers a question
about a SQLite database with one SQL query, calling a fixed small model (Claude Haiku 5.5).
The optimizer (Claude Code) changes the harness (its prompts, tools and loop) and the
evaluator scores it on [BIRD Mini-Dev](https://huggingface.co/datasets/birdsql/bird_mini_dev)
questions by execution accuracy. The questions are split by database, so the final score
measures how well the harness does on databases the optimizer never saw.

| Split | Databases | Questions | Who sees what |
|---|---|---|---|
| TRAIN | card_games, formula_1, student_club, superhero | 211 | the optimizer: each question's result, the reference SQL for misses, transcripts |
| DEV | codebase_community, european_football_2, toxicology | 94 | the optimizer: accuracy and cost only, after each iteration |
| TEST | california_schools, debit_card_specializing, financial, thrombosis_prediction | 195 | you, after the run |

## Set up

With [uv](https://docs.astral.sh/uv/) installed (setup runs Harbor's CLI once through
`uvx`), from the AutoHelix checkout:

```bash
python -m pip install "anthropic[bedrock]"      # in the Python that runs autohelix
python examples/bird/setup.py --dir ~/bird      # data in ~/.cache/autohelix-bird (--data to move it)
```

Setup downloads the 500 SQLite questions (2026 revision: question, evidence, reference SQL
and per-table column notes) with `harbor download birdsql/bird-mini-dev`, and each database
from its Docker Hub image, fetching only the layer that holds it and checking its sha256
(no Docker needed), then indexes each declared foreign key. Without those indexes a
join can scan a table once per row, which takes seconds and, when the machine is busy,
runs past a harness's query time limit; the indexes don't change any query's result.
That's about 350 MB to download and 1.5 GB on disk. It then writes
the project to `~/bird` as a git repository:

```
harness/agent.py             the stock agent: four tools (list/read context files, run
                             read-only SQL, submit), at most 30 turns; the only editable part
autohelix/bird/config.yaml   the experiment
autohelix/bird/evaluate.py   runs a harness on a split and scores it
autohelix/bird/bird_llm.py   the harness's only way to the model (fixed model, call cap, usage log)
autohelix/bird/check_harness.py  the gate
autohelix/bird/compare.py    paired comparison of two evaluations
```

The model calls use the Anthropic API when `ANTHROPIC_API_KEY` is set, else Bedrock (AWS
credentials from the environment, `AWS_REGION` or us-west-2). `BIRD_MODEL` overrides the
model (default `claude-haiku-5-5`, on Bedrock `global.anthropic.claude-haiku-5-5`).

## Run

```bash
cd ~/bird
autohelix run --time 2h --cost 7
```

The run goes on until two hours or $7 of optimizer cost are used up (checked between
iterations, so the last one finishes), about three to four iterations. The config sets no
`agent.timeout`, on purpose: with a 15-minute limit per iteration the optimizer saw the
deadline and kept each change small, and gained about half as much (see Results).

The goal is two sentences: improve the harness for databases it hasn't seen, more
accurate first, cheaper at equal accuracy. The rest the optimizer reads from the project:
the gates and observe commands are in its prompt, and `evaluate.py`'s docstring explains
the contract and the scoring. The rules are in the gates, not the goal. Each iteration,
the optimizer changes `harness/` (it can run `evaluate.py` itself, for example on a TRAIN
sample), then:

1. **Gate `check_harness.py`** checks the harness is valid, not that it's good. It must
   not contain any reference SQL or a multi-word value from one (TRAIN's are named,
   DEV's and TEST's aren't), and on three fixed TRAIN questions `agent.py` must exit 0,
   call the model through `bird_llm` and leave an `answer.sql` that runs.
2. **Gate `ask:`**: a read-only judge reads the change and answers whether it calls the
   model only through `bird_llm`, reads no files outside its work folder and `harness/`,
   writes nothing to `bird_llm`'s usage log, and hard-codes no answers.
3. **Observe `train`**: the whole TRAIN split, with a per-question report.
4. **Observe `dev`**: DEV four times, which prints only the mean accuracy and cost.

There is no metric gate. A single evaluation varies by a few points, and a gate on one
noisy number rejects good changes. Every valid iteration is kept, and the optimizer
reverts a change DEV says hurt. An iteration's evaluation (gate, TRAIN, DEV four times)
takes about 12 minutes and $0.90 in model calls for the stock harness (32 cores, 16
questions at a time; card_games' large database is most of TRAIN's time).

Answers vary from run to run: between two TRAIN runs of the stock harness, 40 of 211
questions flipped (17 one way, 23 the other), so one DEV run varies by about ±3 points and
the mean of four by about ±1.6.

### What a harness gets

For each question, `evaluate.py` makes a fresh folder holding `database.sqlite` (a copy)
and `context/` (`evidence.md` for the question, `schema.sql`, `docs/`), and runs
`python harness/agent.py PROMPT_FILE` there for at most 10 minutes. The answer is
correct when `answer.sql` and the reference return the same set of rows, cells compared
by value (BIRD's execution accuracy; Harbor's `strict_EX`). A missing, failing or
non-SELECT answer is wrong. A question whose model calls the provider failed (rate limit,
overload, server error) is unscored and counted separately.

`run_harness.py` puts the experiment folder first on `sys.path`, so a harness can add its
own modules but can't replace `bird_llm`. None of this is a sandbox: the harness and the
optimizer run as you, so they could call the model directly or read the DEV and TEST data
(reference SQL included) by path. The `ask:` gate checks the harness for both; the
optimizer's own reads show in its transcripts.

## After the run: TEST

TEST is scored from the AutoHelix checkout, not from the project: nothing in the project
runs it, so the optimizer doesn't check itself on TEST along the way (in a `/goal` session
given the same project, Claude Code did exactly that when it could). This is a default, not
a barrier: an optimizer could write its own TEST scorer from the data folder, which would
show in its transcript.

```bash
python examples/bird/test.py ~/bird DIR --repeats 3 --jobs 16 --out results/NAME
python ~/bird/autohelix/bird/compare.py results/stock results/final
```

with `DIR` a harness folder, for example the stock one and the run's final one
(`git archive autohelix/<run-id> harness | tar -x -C final`). `compare.py` pairs the
questions and gives the difference with a bootstrap 95% CI.

## Results

Five runs of this example, then each final harness on TEST (3 repeats), against the stock
agent's 77.4% at $1.8 per 1,000 questions. The optimizer was Claude Opus 5.5 on Bedrock, the
agent Claude Haiku 5.5. For the plot, every accepted harness of every run was also scored on
TEST afterwards; the optimizer never saw TEST.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../assets/bird_progress-dark.png">
    <img alt="Mean TEST accuracy gain against optimizer cost: AutoHelix +6.1, +5.5 and +8.6 after iterations 1 to 3, +8.1 for the final harnesses at $4.85; Claude Code /goal +6.0 at $2.91" src="../../assets/bird_progress-light.png" width="820">
  </picture>
</p>

| Five runs each | TEST vs stock (points) | Mean | Agent cost per 1,000 TEST questions | Optimizer per run |
|---|---|---|---|---|
| AutoHelix, this config | +7.7, +8.4, +10.1, +7.0, +7.5 | **+8.1** | $2.0–3.9 | $3.9–5.9, about 2h, 3–4 iterations |
| Claude Code `/goal`, same goal | +8.5, +5.3, +6.7, +5.0, +4.4 | +6.0 | $1.5–4.5 | $1.5–4.5, 19–65 min |
| AutoHelix with `agent.timeout: 15m`, 12 iterations | +2.6, +7.4, +3.1, +2.1, +4.3 | +3.9 | $1.1–1.9 | $5.4–6.7, 3h40–5h |

Each TEST score has a 95% interval of about ±4 points (`compare.py`, paired bootstrap over
the 195 questions); the difference between the AutoHelix and `/goal` means is 2.2 points,
p ≈ 0.05 over five runs each (Welch's t-test). Numbers and plot: `results/bird/` (`make_plot.py`,
`results.json`).

**What the runs changed.** The familiar text-to-SQL moves, found by every run in some form:
the schema, column notes and evidence in the first message instead of tools to read them;
a check of the query and its result before submitting; and, in three of five runs,
several attempts settled by a vote on their results or a judge. One run raised the
agent's thinking effort. The more of these a harness has, the more it costs to run: the
final agents cost 1.1 to 2.2 times the stock agent per question.

**The turn limit mattered most.** With `agent.timeout: 15m`, each iteration's agent got
time-left messages and scoped its change to fit; the median turn took under 4 minutes, and
twelve small iterations gained +3.9. Without a limit, the first iteration already bundled
what those runs found over twelve, and later ones made structural changes (voting, a judge,
a data profile). Dropping the cost metrics (`train_cost`, `dev_cost: lower`) from the
15-minute config changed little (+4.2). Give the run a budget (`--time`, `--cost`) rather
than each iteration a deadline.

**The `/goal` comparison.** Each session got the same project and the same goal, with a
paragraph pointing at `evaluate.py` and the rules the gates check, and a $6 cap
(`claude -p --max-budget-usd 6 "/goal ..."`). Each stopped on its own once DEV showed a
gain, after one to seven DEV runs. In this comparison `evaluate.py dev` was runnable from
the session; with it refused, as it is for the AutoHelix optimizer, `/goal` has nothing
to check unseen databases with, and three of five sessions ended early, stuck on that
(+6.9 mean, from −0.3 to +13.0). An AutoHelix optimizer reads each iteration's DEV result
and can revert a change DEV says hurt, but it can't compare versions on DEV within an
iteration.

**Audit.** All transcripts were searched for TEST runs, TEST and DEV file reads, and
`AUTOHELIX_CALL` set by hand. Nobody ran TEST or set the variable, and every attempt to run
DEV from an AutoHelix optimizer's shell was refused. Two AutoHelix runs looked at DEV
files directly: one printed the first DEV question (with its reference SQL) while checking
the file format, and both tried new code on DEV databases (a profiler, a reader for the
column docs). One `/goal` session (DEV locked) did the same with one TEST database's
column docs. Every final harness, AutoHelix's and `/goal`'s, passes `check_harness.py`:
none holds reference SQL or a value from one, of any split. The data folder is named in
`evaluate.py`, so keeping it out of reach would take a sandbox.

## Data and license

BIRD Mini-Dev is CC BY-SA 4.0; nothing of it is in this repository. Cite:
Li et al., *Can LLM Already Serve as a Database Interface? A BIg Bench for Large-Scale
Database Grounded Text-to-SQLs*, NeurIPS 2023.
