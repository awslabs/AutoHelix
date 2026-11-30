#!/usr/bin/env python3
"""Check the candidate's proof with `lake comparator`, in a project built from trusted files.

    check.py gate      exit 0 if the submission builds and the challenge's theorems keep
                       their exact statements, with no axioms beyond the permitted ones
                       (`sorry` allowed)
    check.py observe   the strict check (no `sorry`): prints the verdict, the build's
                       errors and sorries, and ##autohelix metrics; exit 0 whenever it ran
    check.py stop      exit 0 once the observed `proved` metric is 1 (reads $AUTOHELIX_METRICS)

The current directory is the candidate (lean-eval's workspace layout). Only its
`Submission.lean` and `Submission/**/*.lean` (regular files) are used: they are copied
into a fresh folder next to this folder's trusted `ChallengeDeps.lean`, `Challenge.lean`,
`Solution.lean`, `config.json`, lakefile, manifest and toolchain, whose `.lake/packages`
links to the candidate's `.lake/packages` target (the shared Mathlib; keep it read-only to
the agent). `lake comparator` then builds and exports Challenge and Solution in a bwrap
sandbox, compares the statements, checks the axioms and replays the proofs in the kernel.
Its exit code is the verdict; the build output is the candidate's and is only shown,
never trusted.

Exit codes: 0 / 1 as above, 2 when the check couldn't run (no `lake`, no Mathlib, no
bwrap, a timeout).
"""

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
TRUSTED = ["lakefile.toml", "lake-manifest.json", "lean-toolchain",
           "ChallengeDeps.lean", "Challenge.lean", "Solution.lean"]
TIMEOUT = int(os.environ.get("LEAN_CHECK_TIMEOUT", 25 * 60))
SHOWN_LINES = 150


class CheckError(Exception):
    """The check couldn't run (exit 2)."""


def config() -> dict:
    return json.loads((HERE / "config.json").read_text())


def submission_files(candidate: Path) -> list[Path]:
    main = candidate / "Submission.lean"
    if main.is_symlink() or not main.is_file():
        raise CheckError("Submission.lean is missing or not a regular file")
    files = [main]
    folder = candidate / "Submission"
    if folder.is_dir() and not folder.is_symlink():
        for root, _, names in os.walk(folder):  # doesn't follow links to folders
            for name in names:
                path = Path(root) / name
                if not name.endswith(".lean"):
                    continue
                if path.is_symlink() or not path.is_file():
                    print(safe(f"note: skipped {path.relative_to(candidate)} (not a regular file)"))
                    continue
                files.append(path)
    return sorted(files)


def packages_dir(candidate: Path) -> Path:
    link = candidate / ".lake" / "packages"
    if not link.exists():
        raise CheckError(".lake/packages is missing: run examples/lean/setup.py")
    target = link.resolve()
    if not (target / "mathlib").is_dir():
        raise CheckError(f"no mathlib in {target}")
    if os.access(target / "mathlib", os.W_OK):
        print(f"warning: {target} is writable by this user, so candidate code could change"
              " the Mathlib the check trusts")
    return target


def prepare(candidate: Path, gate: bool) -> Path:
    files, packages = submission_files(candidate), packages_dir(candidate)  # before anything is written
    scratch = os.environ.get("AUTOHELIX_SCRATCH") or None
    work = Path(tempfile.mkdtemp(prefix="lean-check-", dir=scratch)).resolve()
    for name in TRUSTED:
        shutil.copyfile(HERE / name, work / name)
    for path in files:
        dest = work / path.relative_to(candidate)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, dest)
    (work / ".lake").mkdir()
    (work / ".lake" / "packages").symlink_to(packages)
    settings = config()
    if gate:
        settings["permitted_axioms"] = settings["permitted_axioms"] + ["sorryAx"]
    (work / "comparator.json").write_text(json.dumps(settings))
    return work


def comparator(work: Path) -> tuple[int, str]:
    lake = shutil.which("lake")
    if lake is None:
        raise CheckError("lake is not on PATH")
    if shutil.which("bwrap") is None:
        raise CheckError("bwrap is not on PATH (lake comparator's sandbox needs bubblewrap)")
    proc = subprocess.Popen([lake, "comparator"], cwd=work, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            errors="replace", start_new_session=True)
    try:
        out, _ = proc.communicate(timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate()
        raise CheckError(f"lake comparator timed out after {TIMEOUT}s") from None
    finally:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    return proc.returncode, out


def safe(line: str) -> str:
    # Build output is the candidate's: it must not be able to print metric lines.
    return line.replace("##autohelix", "#\u200b#autohelix")


def solution_log(out: str) -> list[str]:
    """The Solution build's lines and the comparator's own messages, without progress lines."""
    lines, started = [], False
    for line in out.splitlines():
        if line.startswith("Building Solution"):
            started = True
        if not started or line.startswith("✔") or "designed for use with the module system" in line:
            continue
        lines.append(safe(line))
    return lines


def diagnostics(candidate: Path, log: list[str]) -> dict[str, int]:
    located = r"(?:Submission|Solution)[^:]*\.lean:\d+:\d+:"
    sorries = {line for line in log if re.search(located + r" declaration uses .sorry.", line)}
    errors = [line for line in log if re.match(r"error: " + located, line)]
    failed = any(line.strip() == "error: build failed" for line in log) or bool(errors)
    lines = 0
    for path in submission_files(candidate):
        lines += sum(1 for text in path.read_text(errors="replace").splitlines() if text.strip())
    return {"builds": 0 if failed else 1, "errors": len(errors),
            "sorry_decls": len(sorries), "lines": lines}


def show(log: list[str]) -> None:
    if len(log) > SHOWN_LINES:
        head, tail = log[: SHOWN_LINES // 3], log[-(SHOWN_LINES - SHOWN_LINES // 3):]
        log = head + [f"... ({len(log) - len(head) - len(tail)} lines left out) ..."] + tail
    for line in log:
        print("  " + line)


def check(mode: str) -> int:
    candidate = Path.cwd()
    gate = mode == "gate"
    names = ", ".join(f"`{name}`" for name in config()["theorem_names"])
    work = prepare(candidate, gate)
    try:
        code, out = comparator(work)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    if code not in (0, 1):
        print("\n".join(safe(line) for line in out.splitlines()[-40:]))
        raise CheckError(f"lake comparator could not start (exit {code})")
    log = solution_log(out)
    if gate:
        print(f"gate {'passed' if code == 0 else 'FAILED'}: the submission must build, with "
              f"{names} keeping the challenge's exact statements and no axioms beyond the "
              "permitted ones (sorry allowed)")
    else:
        print(f"{names} {'PROVED' if code == 0 else 'not proved'}: complete proof, "
              "permitted axioms only")
    print("lake comparator output (Solution's build and the verdict):")
    show(log)
    if gate:
        return 0 if code == 0 else 1
    metrics = {"proved": 1 if code == 0 else 0, **diagnostics(candidate, log)}
    print("summary: " + ", ".join(f"{k} {v}" for k, v in metrics.items()))
    for name, value in metrics.items():
        print(f"##autohelix[{name}={value}]")
    return 0


def stop() -> int:
    metrics = json.loads(Path(os.environ["AUTOHELIX_METRICS"]).read_text())
    if metrics.get("proved") == 1:
        print("proved (lake comparator accepts it)")
        return 0
    print("not proved yet")
    return 1


def main() -> int:
    mode = sys.argv[1] if len(sys.argv) == 2 else ""
    try:
        if mode in ("gate", "observe"):
            return check(mode)
        if mode == "stop":
            return stop()
        print(__doc__.strip(), file=sys.stderr)
        return 2
    except CheckError as e:
        print(f"check failed to run: {e}", file=sys.stderr)
        return 2
    except Exception as e:  # anything unexpected is "couldn't run", never "keep going"
        print(f"check failed to run: {type(e).__name__}: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
