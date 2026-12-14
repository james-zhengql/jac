# Inventory agents and evaluation scenarios

The single inventory assistant can look up stock and descriptions, record sales, and restock. In the multi-agent example, the inquiry agent has the two lookup tools and the order agent has those same tools plus the two write tools. Both use the shared functions in [agents.jac](agents.jac) and the same process-local inventory. A sale or restock requires a positive quantity, and a sale that exceeds available stock leaves inventory unchanged.

[scenarios.json](scenarios.json) is the shared input for the natural-language examples and the offline replay. Each step names its case, actor, Jac tool, exact arguments, natural-language prompt, and expected tool reply. Each scenario also specifies the expected final inventory. The live examples send the prompts to their assigned agents in order. byLLM selects the tools, so live tool selection and wording can vary. The offline runner executes the specified calls in order and serves as the reproducible reference.

| Scenario | Workflow |
| --- | --- |
| Single agent | Repeat stock and description reads for north A100. Restock north B200 and confirm north A100 stays at 12. Sell two north A100 units and confirm the value becomes 10. Read south A100 twice and confirm it stays at 3. |
| Multi-agent | The inquiry agent reads north A100 twice, then the order agent reads it in the same warehouse. The order agent restocks north B200 and the inquiry agent still sees 12 for A100. The order agent sells five north A100 units and the inquiry agent then sees 7. Both agents also read south A100, which stays at 3, and look up the south B200 description. |

## Run

Build Jac from the checkout with Zig 0.16.0, following the [launcher build guide](../jac/launcher/README.md#build). From the repository root:

```sh
(cd jac && zig build fetch-llvm && zig build -Ddev)
cd inventory_agents
JAC_BIN=../jac/zig-out/bin/jac
"$JAC_BIN" run demo.jac
"$JAC_BIN" run benchmark.jac
```

The smoke test checks the inventory functions directly. The benchmark runs offline with the base Jac build. It loads each agent's compiler metadata with `JacRuntime.get_mtir`, checks the allowed tools for that actor, and replays the fixture using byLLM's `ToolCall` and `dispatch_batch`. It fails if the compiler effects are missing or if any expected reply, tool-call ID, backend execution count, or final stock changes.

To test the actual `by llm` loop without an API key, install the [byLLM test dependencies](../jac/jaclang/byllm/tests/TESTING.md#running-it) and run the scripted test. It checks the tool messages the model receives, including a sale with extra whitespace and mixed case.

```sh
"$JAC_BIN" test test_cache.jac
```

For live runs, configure the model dependencies and add `OPENAI_API_KEY` to the Git-ignored `.env` file. Both entry points print cache counters. Live prompts can lead to different tool calls and incur model charges.

```sh
"$JAC_BIN" install
(set -a; . ./.env; "$JAC_BIN" run ask.jac)
(set -a; . ./.env; "$JAC_BIN" run ask_multi.jac)
```

## What the cache checks

The agents use one [ToolCache](../jac/jaclang/byllm/README.md#compiler-assisted-tool-caching) per inventory run. Inquiry and order share the same read access in the demo. The order agent alone has write access in the two-agent workflow. The example's fixed partition identifies a shared demo dataset. An application with users must select a trusted partition for each set of equivalent read permissions.

The compiler gives each tool its effect and dependency templates. The runtime binds the arguments and expands `stock:{warehouse}:{sku}` using the backend's SKU and warehouse normalization. A sale of `" a100 "` in `" NORTH "` changes the same resource as `A100` in `north`. An update to north B200 leaves north A100 valid. A sale of north A100 invalidates north A100 in every partition. South A100 and the immutable product descriptions remain valid.

## Offline results

The runner warms up once and measures 30 replays for each combination below. Each replay starts with the same seed inventory and an empty cache. The table counts actual backend executions per replay. All strategies process every requested tool call.

| Scenario | No cache | Clear all on write | Check dependencies | Hits per read with dependency checks |
| --- | ---: | ---: | ---: | ---: |
| Single agent | 10 | 7 | 6 | 4 of 8 |
| Inquiry and order | 11 | 7 | 6 | 5 of 9 |

[benchmark-results.json](benchmark-results.json) records each trace, actual replies, per-step backend counts, hit rates, final state and median timings. The selective strategy saves one extra lookup in each trace by keeping A100 after the B200 update. Both cached strategies run every write. The backend here is a locked in-memory dictionary. Cache validation costs more time than these lookups save. The experiment measures avoided backend work and correctness. It cannot establish savings in model tokens, API charges or end-to-end latency on a remote service.

## Cache timing experiments

From `inventory_agents`, run the timing experiments with the checkout's dev binary:

```sh
../jac/zig-out/bin/jac run cache_experiments.jac
```

This runs offline and writes `cache-experiment-results.json`. `cache_experiments_runner.py` uses the same compiled tools, dispatcher, and fixture validation as the baseline benchmark. The report includes the raw timing samples, median, first and third quartiles, and interquartile range (IQR = Q3 − Q1).

- The **delay sweep** measures 100 replays per scenario, policy, and delay after a warmup. It rotates the order of the three policies, resets inventory and cache state every replay, and waits 0, 50, 100, 250, or 1,000 µs inside each backend execution. The wait uses a busy loop to avoid rounding short sleeps. It models elapsed service time without simulating network or database I/O. The first tested delay with a lower median is reported for each policy and scenario. The paired savings are the uncached replay time minus the cached replay time for the same repetition.
- The **individual call timings** measure 1,000 samples each for the uncached north A100 read, a primed hit, and an empty-cache miss under each cache policy. Read timings include dispatch. Cache setup and priming are outside the timer. The separate invalidation timing measures only the cache's write scope with a primed entry and verifies that the next read misses. It excludes the backend write and the dispatcher.
