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

The smoke test and benchmark run offline with the base Jac build. The replay supplies typed arguments from the fixture and uses the same byLLM dispatcher as the live examples. For live runs, install model dependencies and set `OPENAI_API_KEY` in the Git-ignored `.env` file:

```sh
"$JAC_BIN" install
cp -n .env.example .env
# Set OPENAI_API_KEY in .env before running the examples.
(set -a; . ./.env; "$JAC_BIN" run ask.jac)
(set -a; . ./.env; "$JAC_BIN" run ask_multi.jac)
```

## Uncached reference and caching handoff

The uncached runner uses byLLM's existing `ToolCall` and `dispatch_batch`. It resets stock before every replay, warms up once, and measures 30 replays per scenario. It checks every reply and final inventory against the fixture and verifies that each step executes the backend once. [benchmark-results.json](benchmark-results.json) records those checks, call counts, and median workflow, dispatch, and backend timings. The single-agent and multi-agent fixtures have 10 and 11 tool calls respectively. Those timings describe the uncached reference. Cache hits, invalidation, and speedups require a separate caching-runtime evaluation.

For a later runtime comparison:

- Replay each scenario in order against the same seeded state, starting each strategy with fresh inventory and an empty cache. Use the named tool and exact arguments from each step. Keep actor identity available for the runtime comparison. The baseline uses actor labels to check tool permissions.
- Context is the explicit `warehouse` argument. The same SKU has different stock in north and south. Shared reads across agents are meaningful when the tool, arguments, warehouse, and data access agree.
- A stock read depends on a warehouse and SKU pair. An order agent's write to north B200 leaves north A100 valid. Its write to north A100 must be visible in the inquiry agent's next read. Sale and restock change stock quantities. The product descriptions in this fixture are immutable.
- The scenarios use a single process and two warehouse contexts. They exercise shared inventory and warehouse isolation. User authorization and distributed cache coherence are outside this fixture.
