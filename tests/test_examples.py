"""The bundled examples' configs: each example is one experiment,
autohelix/<example>/config.yaml, which a bare `autohelix run` finds, in the example and
in the project `examples/setup_example.py` makes of it."""

import importlib.util
import shutil
import subprocess
from pathlib import Path

import pytest

from autohelix.config import experiment_config, find_config, load_config, project_configs

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
# Scaffolded by their own setup.py from templates/config.yaml.tmpl, no config in the folder.
SCAFFOLDED = {"algotune", "kernelbench"}
# Laid out by its own setup.py from template/, which holds the experiment.
TEMPLATED = {"autoresearch", "bird"}
# Its setup.py writes the config, one per problem (examples/lean/setup.py's CONFIG).
GENERATED = {"lean"}
BUNDLED = sorted(d.name for d in EXAMPLES.iterdir() if d.is_dir() and d.name not in SCAFFOLDED | TEMPLATED | GENERATED
                 and not d.name.startswith((".", "__")))


def _setup_example():
    spec = importlib.util.spec_from_file_location("setup_example", EXAMPLES / "setup_example.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("example", BUNDLED)
def test_every_bundled_example_is_one_experiment_named_after_it(example):
    folder = EXAMPLES / example
    assert project_configs(folder) == [experiment_config(example)]
    assert find_config(folder) == folder / experiment_config(example)
    assert load_config(folder).validate() == []


@pytest.mark.parametrize("example", sorted(SCAFFOLDED))
def test_scaffolded_examples_ship_a_config_template_not_a_config(example):
    folder = EXAMPLES / example
    assert project_configs(folder) == []
    assert (folder / "templates" / "config.yaml.tmpl").is_file()


@pytest.mark.parametrize("example", sorted(TEMPLATED))
def test_templated_examples_hold_one_experiment_in_their_template(example):
    folder = EXAMPLES / example
    assert project_configs(folder) == []
    assert project_configs(folder / "template") == [experiment_config(example)]
    assert load_config(folder / "template").validate() == []


def test_setup_example_lists_and_sets_up_the_bundled_examples(tmp_path):
    setup = _setup_example()
    assert setup.list_bundled() == [name for name in BUNDLED if name not in setup.REFERENCE_EXAMPLES]
    project = tmp_path / "sorting"
    assert setup.setup_bundled("sorting", project)
    assert find_config(project) == project / "autohelix" / "sorting" / "config.yaml"
    committed = subprocess.run(["git", "ls-files"], cwd=project, capture_output=True, text=True,
                               check=True).stdout.split()
    assert "autohelix/sorting/config.yaml" in committed


def test_algotune_setup_writes_its_config_as_the_only_experiment(tmp_path):
    """examples/algotune/setup.py scaffolds a task from an AlgoTune checkout: the task module
    without AlgoTune's base class, solver.py, and templates/config.yaml.tmpl rendered as
    autohelix/algotune/config.yaml, committed as the project's one commit."""
    spec = importlib.util.spec_from_file_location("algotune_setup", EXAMPLES / "algotune" / "setup.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    root = tmp_path / "AlgoTune"
    task = root / "AlgoTuneTasks" / "toy"
    task.mkdir(parents=True)
    (task / "toy.py").write_text(
        "from AlgoTuneTasks.base import Task, register_task\n\n\n@register_task(\"toy\")\n"
        "class Toy(Task):\n    def __init__(self, **kwargs):\n        super().__init__(**kwargs)\n\n"
        "    def generate_problem(self, n, random_seed=1):\n        return {\"n\": n}\n\n"
        "    def solve(self, problem):\n        return problem[\"n\"]\n\n"
        "    def is_solution(self, problem, solution):\n        return solution == problem[\"n\"]\n")
    (task / "description.txt").write_text("Return n.\n")
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
    subprocess.run([*git, "init", "-q"], cwd=root, check=True)
    subprocess.run([*git, "add", "-A"], cwd=root, check=True)
    subprocess.run([*git, "commit", "-q", "-m", "toy"], cwd=root, check=True)

    project = tmp_path / "toy"
    module.setup("toy", project, root)
    assert project_configs(project) == [experiment_config("algotune")]
    assert load_config(project).validate() == []
    assert "AlgoTuneTasks" not in (project / "toy.py").read_text()
    committed = subprocess.run(["git", "ls-files"], cwd=project, capture_output=True, text=True,
                               check=True).stdout.split()
    assert {"autohelix/algotune/config.yaml", "solver.py", "toy.py"} <= set(committed)


def test_lean_setup_writes_a_valid_config_as_the_only_experiment(tmp_path, monkeypatch):
    """examples/lean/setup.py lays out a lean-eval problem (here the dimension formula of its
    tests' lean-eval-shaped fixture) as a project: the agent's files, the experiment folder with the trusted copies and check.py,
    and a config that validates, committed as the project's one commit. Lean itself isn't
    needed for that: `lake` is faked and the Mathlib folder is empty."""
    spec = importlib.util.spec_from_file_location("lean_setup", EXAMPLES / "lean" / "setup.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module.shutil, "which", lambda name: f"/usr/bin/{name}")
    for key, value in {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                       "GIT_COMMITTER_EMAIL": "t@t", "GIT_CONFIG_GLOBAL": "/dev/null"}.items():
        monkeypatch.setenv(key, value)
    packages = tmp_path / "packages"
    (packages / "mathlib").mkdir(parents=True)
    project = tmp_path / "dim"
    fixture = EXAMPLES / "lean" / "tests" / "fixture"
    monkeypatch.setattr("sys.argv", ["setup.py", str(fixture), "dimension_formula", "--dir", str(project),
                                     "--packages", str(packages)])
    assert module.main() == 0
    assert project_configs(project) == [experiment_config("dimension-formula")]
    config = load_config(project)
    assert config.validate() == []
    committed = subprocess.run(["git", "ls-files"], cwd=project, capture_output=True, text=True,
                               check=True).stdout.split()
    experiment = "autohelix/dimension-formula/"
    assert {experiment + name for name in ["config.yaml", "check.py", "Challenge.lean", "Solution.lean",
                                           "config.json"]} <= set(committed)
    assert {"Submission.lean", "Challenge.lean", ".lake/packages"} <= set(committed)
    assert (project / ".lake" / "packages").resolve() == packages.resolve()


def test_lean_setup_refuses_a_lean_eval_checkout_on_another_toolchain(tmp_path, monkeypatch, capsys):
    """The template is pinned to Lean v4.36.0: a lean-eval checkout on another toolchain is
    refused before anything is written, naming the commit the README's results used."""
    spec = importlib.util.spec_from_file_location("lean_setup", EXAMPLES / "lean" / "setup.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    checkout = tmp_path / "lean-eval"
    shutil.copytree(EXAMPLES / "lean" / "tests" / "fixture", checkout)
    (checkout / "lean-toolchain").write_text("leanprover/lean4:v4.99.0\n")
    project = tmp_path / "dim"
    monkeypatch.setattr("sys.argv", ["setup.py", str(checkout), "dimension_formula", "--dir", str(project)])
    with pytest.raises(SystemExit) as raised:
        module.main()
    assert "v4.99.0" in str(raised.value) and "7c03706" in str(raised.value)
    assert not project.exists()
