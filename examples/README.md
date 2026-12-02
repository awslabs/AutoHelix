# Examples

These examples show some of the ways an AutoHelix loop can be structured. They
are starting points, not an exhaustive list of supported use cases: the goal,
agent prompt, editable scope, evaluation and feedback can all be customized,
and how long to run is a command-line flag (`autohelix run -n 10 --cost 20`).

Each example highlights one possible combination of those pieces, from local
code optimization to research and GPU post-training. Adapt
or combine them to build a loop for your own project. See
[Designing Your Own Loop](../docs/concepts.md#designing-your-own-loop) for
guidance.

## Choose an Example

| Example | What is improved | What the agent can change |
|---------|------------------|---------------------------|
| [**sorting**](sorting/) | Sorting speed | Sorting implementation |
| [**AlgoTune**](algotune/) | Solver speed | Solver implementation |
| [**BIRD**](bird/) | Text-to-SQL accuracy on unseen databases | Agent program (prompts, tools, loop) |
| [**KernelBench**](kernelbench/setup.py) | GPU kernel speed | PyTorch implementation |
| [**lean**](lean/) | A Lean proof of a [lean-eval](https://github.com/leanprover/lean-eval) problem, pass or fail (checked by `lake comparator`) | Proof files (`Submission.lean`, `Submission/`) |
| [**ml-recipe**](ml-recipe/) | Training recipe | Preprocessing, model choice, and hyperparameters |
| [**posttrain**](posttrain/) | Trained model | Training code and generated model weights |
| [**autoresearch**](autoresearch/) | Validation bits per byte of a small GPT | Training script |
| [**writing**](writing/) | Clarity and quality | Written article |
| [**task-queue**](task-queue/) | Implementation tasks | Task state and deliverables |
| [**research**](research/) | Research evidence | Experiment, results, and report |
| [**workflow-optimization**](workflow-optimization/) | AI workflow | Workflow code, prompt, and skill |

The checks and evaluators remain outside the agent's editable surface. See each
example's configuration (`autohelix/<name>/config.yaml`; AlgoTune's and
KernelBench's is `templates/config.yaml.tmpl`, which their setup writes there;
Lean's is written by its `setup.py`) or README for its exact gates, observe
entries, and setup.

## Set Up an Example

Run setup from the AutoHelix checkout, but place the runnable project outside
it. The examples intentionally ship their baseline state and should not be
optimized in the source tree.

AutoHelix must already be installed. To install it from the checkout with
dependencies used by all bundled examples:

```bash
source .venv/bin/activate
python -m pip install -e ".[dev,examples]"
```

`setup_example.py` lists the available examples and copies a bundled example
into a clean standalone git repository, config included (each example has one
experiment, so a bare `autohelix run` runs it):

```bash
python examples/setup_example.py --list
python examples/setup_example.py sorting --dir /tmp/autohelix-sorting
cd /tmp/autohelix-sorting
autohelix run -n 2
```

AlgoTune, BIRD, KernelBench and Lean use their own setup commands (Lean needs Lean
v4.36.0 and bubblewrap: see [its README](lean/)):

```bash
python examples/algotune/setup.py --list --algotune PATH_TO_ALGOTUNE
python examples/algotune/setup.py eigenvalues_real \
  --dir /tmp/autohelix-algotune --algotune PATH_TO_ALGOTUNE

python examples/bird/setup.py --dir /tmp/autohelix-bird

python examples/kernelbench/setup.py --download
python examples/kernelbench/setup.py --list
python examples/kernelbench/setup.py L1_1_Square_matrix_multiplication \
  --dir /tmp/autohelix-kernelbench

python examples/lean/setup.py PATH_TO_LEAN_EVAL annals_unit_conjecture \
  --dir /tmp/autohelix-lean
```

## KernelBench Tasks (GPU kernel optimization)

**kernelbench/** scaffolds any of the 270
[KernelBench](https://huggingface.co/datasets/ScalingIntelligence/KernelBench)
tasks. Download the MIT-licensed task definitions once, then select a task:

```bash
python examples/kernelbench/setup.py --download
python examples/kernelbench/setup.py --list
python examples/kernelbench/setup.py L1_1_Square_matrix_multiplication
```

The download step requires the `datasets` package; the generated project
requires a CUDA-enabled PyTorch environment. Task code is downloaded at setup
time and is not vendored in this repository. The evaluator follows KernelBench's
fp32 correctness tolerance and cold-cache mean-runtime protocol, with additional
untimed checks for evaluator tampering and output caching.

The [post-training example](posttrain/) and [autoresearch](autoresearch/) require a
prepared GPU environment and manual setup. Follow each example's README or generated instructions for any
additional requirements.
