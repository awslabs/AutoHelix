"""The one way a harness calls the model (fixed: in the experiment folder, not in harness/).

    import bird_llm
    response = bird_llm.create(max_tokens=..., system=..., tools=..., messages=...)

Takes the Messages API's keyword arguments and returns its response. The evaluator fixes
what a harness can't change:
- the model: $BIRD_MODEL (a `model` argument is ignored);
- the provider: the Anthropic API when ANTHROPIC_API_KEY is set, else Bedrock (AWS
  credentials from the environment, region $AWS_REGION or us-west-2);
- a cap of $BIRD_MAX_CALLS calls per question (then `CallLimit`);
- the accounting: each call's usage goes to $BIRD_USAGE_LOG, from which the evaluator
  computes the cost. A call the provider fails (rate limit, overload, server or connection
  error, after the SDK's retries) is logged too, and the evaluator leaves that question
  unscored rather than counting it wrong.

The cap counts this process's attempts and the log's calls, so it also holds across threads,
subprocesses and reloads of this module.
"""

from __future__ import annotations

import json
import os
import threading

import anthropic

MAX_CALLS = int(os.environ.get("BIRD_MAX_CALLS", "50"))
USAGE_LOG = os.environ["BIRD_USAGE_LOG"]
if os.environ.get("ANTHROPIC_API_KEY"):
    _client = anthropic.Anthropic(max_retries=6)
    MODEL = os.environ.get("BIRD_MODEL") or "claude-haiku-5-5"
else:
    _client = anthropic.AnthropicBedrock(aws_region=os.environ.get("AWS_REGION", "us-west-2"), max_retries=6)
    MODEL = os.environ.get("BIRD_MODEL") or "global.anthropic.claude-haiku-5-5"
_lock = threading.Lock()
_attempts = 0


class CallLimit(RuntimeError):
    """The question's call budget is spent."""


def _log(entry: dict) -> None:
    with _lock, open(USAGE_LOG, "a") as log:
        log.write(json.dumps(entry) + "\n")


def logged_calls() -> int:
    """Calls with a response for this question so far."""
    try:
        with open(USAGE_LOG) as log:
            return sum('"input"' in line for line in log)
    except FileNotFoundError:
        return 0


def create(**kwargs):
    global _attempts
    with _lock:
        if max(_attempts, logged_calls()) >= MAX_CALLS:
            raise CallLimit(f"{MAX_CALLS} model calls per question")
        _attempts += 1
    kwargs["model"] = MODEL
    try:
        response = _client.messages.create(**kwargs)
    except (anthropic.APIConnectionError, anthropic.RateLimitError, anthropic.InternalServerError) as e:
        _log({"provider_error": f"{type(e).__name__}: {e}"[:500]})
        raise
    except anthropic.APIStatusError as e:
        if e.status_code in (429, 529) or e.status_code >= 500:
            _log({"provider_error": f"{e.status_code}: {e}"[:500]})
        raise
    u = response.usage
    _log({"input": u.input_tokens, "output": u.output_tokens,
          "cache_read": u.cache_read_input_tokens or 0, "cache_write": u.cache_creation_input_tokens or 0})
    return response
