"""Run each retail fixture once, checkpointing each simulation separately."""
from pathlib import Path
from threading import Lock
from time import monotonic, sleep

from litellm import APIConnectionError, InternalServerError, RateLimitError, Timeout
from tau2.utils import llm_utils

from tau2.data_model.simulation import TextRunConfig
from tau2.domains.retail.environment import get_tasks
from tau2.runner import run_tasks

_completion = llm_utils.completion
_pacing_lock = Lock()
_next_request = 0.0


def paced_completion(*args, **kwargs):
    global _next_request
    kwargs["timeout"] = 25
    kwargs["num_retries"] = 0
    for attempt in range(5):
        if "gpt-5.4" in kwargs.get("model", ""):
            with _pacing_lock:
                sleep(max(0.0, _next_request - monotonic()))
                _next_request = monotonic() + 0.55
        try:
            return _completion(*args, **kwargs)
        except (APIConnectionError, InternalServerError, RateLimitError, Timeout) as error:
            message = str(error).lower()
            if attempt == 4 or "no credits" in message or "insufficient_quota" in message:
                raise
            sleep(2 ** attempt)


llm_utils.completion = paced_completion
output = Path(__file__).resolve().parent
tasks = get_tasks(task_split_name="base")
assert len(tasks) == 114, f"Expected 114 tasks, got {len(tasks)}"
config = TextRunConfig(
    domain="retail", agent="llm_agent",
    llm_agent="openai/gpt-5.4", llm_user="openai/gpt-4o-mini",
    seed=42, num_trials=1, max_concurrency=16, auto_resume=True,
    max_retries=1, retry_delay=6.0, log_level="WARNING",
)
run_tasks(config, tasks, save_path=output / "results.json",
          results_format="dir", console_display=False)
