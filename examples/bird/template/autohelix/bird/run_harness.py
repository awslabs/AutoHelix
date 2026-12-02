"""Run a harness's agent.py with this folder first on sys.path: `import bird_llm` is always
the fixed one here, whatever modules harness/ adds. The evaluator starts it with `python -I`.

    python -I run_harness.py HARNESS/agent.py PROMPT_FILE
"""

import runpy
import sys
from pathlib import Path

here = Path(__file__).resolve().parent
agent = Path(sys.argv[1]).resolve()
sys.path[:0] = [str(here), str(agent.parent)]
sys.argv = [str(agent), *sys.argv[2:]]
runpy.run_path(str(agent), run_name="__main__")
