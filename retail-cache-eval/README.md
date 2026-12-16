# Retail tool trace study

One GPT-5.4 reference-agent run per τ-bench retail base task, with a GPT-4o-mini
simulated customer and seed 42. The agent uses τ-bench's original tool executor
and grader. No caching is enabled during the run.

- `results.json` holds run metadata and the index of checkpointed simulations.
- `simulations/` holds the full conversations, tool calls, results, and grades.
- `cache-opportunities.json` summarizes exact repeat reads and the writes or other
  calls between them. Run `python3 retail-cache-eval/analyze_retail.py` from the
  repository root to refresh it, including while the batch is running.
- `run_retail.py` uses τ-bench checkpoints so a rerun with the same configuration
  can continue an incomplete batch. Run it with τ-bench's installed Python
  environment and an exported API key.

A repeat counts as an observed reuse candidate when both calls returned the
same result and no intervening write could affect the resource under the
strategy being considered. Task state and cache scope reset between tasks.
The traces measure repeated calls and observed stale-read risks, rather than
cache latency or production hit rates.

The report also lists catalog-only keys that returned identical content in
multiple tasks. These are separate from in-task hit candidates. Sharing catalog
reads across tasks would require a matching catalog version and access scope.
Customer and order records are deliberately excluded from cross-task reuse.

## Timed replay

The `timing/` folder records three serial runs of the 114-task Jac cache
replay. `dispatch_ns` is the sum of wall-clock time around individual tool
dispatches. It includes the cache bridge and catalog hashing when enabled,
and excludes task initialization, cache resets, model calls, and grading.
Generate the summary and paper LaTeX with
`python3 retail-cache-eval/timing/render_results.py` from the repository root.


## Reproduce the retail evaluation

Use the Sierra Research τ-bench text benchmark at commit
`d922290` (`git clone https://github.com/sierra-research/tau2-bench.git`).
Check it out beside this repository as `tau2-bench-jac`, or set
`TAU_BENCH_ROOT` to its absolute path for the trace analyzer. In the
τ-bench checkout, create and activate a Python 3.12 virtual environment and
run `python -m pip install -e .`. Follow upstream's data setup if your
checkout lacks the fixtures. The analyzer reads tool and task definitions
from that checkout. The live runner and replay use the installed package.

See the [Jac retail adapter](jac_retail/README.md) for health checks, live
runs, and offline replay. The included transcripts support offline replay
without an API key. The recorded timing applies to the original replay
configuration and machine.
