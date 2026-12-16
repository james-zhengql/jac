# Jac agent for τ-bench retail

The Jac worker uses byLLM to choose one tool call or customer reply each turn.
The Python adapter feeds that decision back to τ-bench, which executes the
original retail tools and scores the task. Tool results re-enter the next Jac
turn through the conversation history. The seeded database, policy, user
simulator, and grader are all supplied by τ-bench.

## Setup and run

Set up the upstream τ-bench checkout as described in the [evaluation README](../README.md). Run the following from the Jac repository root with the τ-bench virtual environment active and the Jac development binary on PATH:

```sh
(cd retail-cache-eval/jac_retail && jac install)
python retail-cache-eval/jac_retail/run.py --health
```

With `OPENAI_API_KEY` exported, compare both agents on the same tasks:

```sh
python retail-cache-eval/jac_retail/run.py --agent jac --task 25 3 --output jac-results.json
python retail-cache-eval/jac_retail/run.py --agent reference --task 25 3 --output reference-results.json
```

Task 25 has a read-only reference trajectory. Task 3 involves changing a pending order. The JSON
contains the conversation, tool calls and results, and benchmark rewards. The adapter does not populate τ-bench's per-message agent cost fields. The
simulated customer and agent default to the same OpenAI model. Both model IDs
can be set with `--model` and `--user-model`.

The Jac adapter asks for an explicit `yes` before submitting a retail write.
The confirmation applies to the exact tool and arguments and is consumed after
one attempt. This safeguard applies to the Jac agent only.

## Runtime cache

The adapter's `jac.toml` points to this submission's Jac source. Use a Jac development build with cache support and populated typeshed stubs.

```sh
python retail-cache-eval/jac_retail/run.py --agent jac --task 25 \
  --cache dependency_aware --shared-catalog --output jac-cached.json
```

Cache strategies are `off`, `clear_on_write`, and `dependency_aware` (the Jac
agent default). Use `--all` to run the full retail base set live. Jac calls byLLM's runtime cache before each agent tool
execution. A miss calls the original τ-bench tool, and a hit returns the saved
result with the current tool-call ID. Customer and order caches always reset
between tasks. Setup and grading calls use the original backend directly.

`--shared-catalog` enables reuse of the three catalog lookup tools across
tasks in a single benchmark run. The shared cache is partitioned by a hash of
the initialized catalog contents. A changed catalog uses a fresh partition.
Unknown effects clear the shared cache, and `clear_on_write` additionally
clears it on recognized writes. With dependency-aware caching, a write to an
order leaves the catalog reusable. This scope is specific to the local retail
fixture and does not share customer data or persist across processes.

The retail tools come from Python, so the adapter supplies effect and resource
metadata explicitly. Order reads depend on the requested order ID. Writes that
might change stored payments also invalidate user details. Catalog reads depend
on a separate resource. Unknown effects act as a global invalidation barrier,
and error results are never stored.

Replay earlier traces through the same cache integration without an API key:

```sh
python retail-cache-eval/jac_retail/replay.py retail-cache-eval/simulations \
  --output retail-cache-eval/jac-cache-cross-task-replay.json
```

Replay compares each strategy, including cross-task catalog reuse, with a
fresh uncached run of the same tool sequence. It checks tool responses and
final database state. Catalog hashing and the bridge add work of their own,
so backend call counts do not measure elapsed-time savings.
