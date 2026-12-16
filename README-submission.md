# Compiler-Assisted Dependency-Aware Tool Caching for LLM Agents

This Jac fork analyzes tools registered with byLLM and passes their metadata
to the runtime. byLLM can then reuse eligible results and invalidate entries
when their resources change. The repository includes an inventory workload
and a retail evaluation based on τ-bench.

## Project changes

| Files | Purpose |
| --- | --- |
| `jac/jaclang/compiler/passes/{tool_usage_pass.jac,impl/tool_usage_pass.impl.jac}` | Find tools registered with byLLM, resolve their definitions, infer local or external execution when possible, and validate declared location and effect annotations. |
| `jac/jaclang/compiler/driver/{pipeline.jac,pipeline_types.jac,impl/pipeline.impl.jac}`, `jac/jaclang/compiler/frontend/{unitree.jac,unitree.impl/nodes.impl.jac}`, `jac/jaclang/archwire.jac` | Schedule the compiler pass and define and store its metadata. |
| `jac/jaclang/compiler/passes/{mtir_gen_pass.jac,impl/mtir_gen_pass.impl.jac}`, `jac/jaclang/runtime/{semantic.jac,impl/semantic.impl.jac}`, `jac/jaclang/byllm/{types.jac,impl/mtir.impl.jac,types.impl/tool.impl.jac}` | Carry compiler metadata through MTIR and the semantic runtime onto byLLM tools. |
| `jac/jaclang/byllm/{lib.jac,impl/lib.impl.jac,tool_cache.jac,tool_versions.jac,impl/tool_cache.impl.jac,impl/tool_versions.impl.jac,impl/parallel.impl.jac,types.impl/toolcall.impl.jac}` | Provide annotation and cache APIs, bind runtime dependencies, validate resource versions, and apply caching and invalidation during dispatch. |
| `jac/jaclang/compiler/tests/test_tool_{usage,effect}.jac`, `jac/jaclang/byllm/tests/test_tool_cache.jac`, `.github/workflows/compiler-effect-test.yml` | Exercise metadata and cache behavior and run the focused checks in CI. |
| [`inventory_agents/`](inventory_agents/README.md) | Single- and multi-agent Jac workloads. Includes annotated tools, a Python inventory backend, scenario fixtures, offline replay and timing runners, and results. |
| [`retail-cache-eval/`](retail-cache-eval/README.md) | τ-bench adapter, recorded retail traces, replay and analysis scripts, timing data, and the paper's retail evaluation in LaTeX. |
| [`tool-location-inference.html`](tool-location-inference.html) | Editable browser slide explaining the compiler's location inference. |

The project diff is relative to `fa44b8c6920f19251665b656d9b2375530e3a7f9`,
the fork's `main` before integration. To list every changed path, run
`git diff --name-status fa44b8c6920f19251665b656d9b2375530e3a7f9 HEAD`.

## How it works

The compiler recognizes certain network calls and follows statically resolved
Jac helpers. It leaves opaque implementations or unresolved calls at
`unknown`. Authors can declare location with `@tool_location` and specify
`pure`, `read_only`, or `write` behavior and resource dependencies with
`@tool_effect`. Location and effects are tracked independently.

The cache is opt-in. It scopes entries by access partition and call identity,
checks read dependencies against resource versions, and invalidates affected
entries after writes. A remote read needs a trustworthy version lookup to be
reused. The retail adapter supplies metadata for Python tools and limits
cross-task reuse to catalog data with matching contents.

## Reproduce

Build a development Jac executable using the
[launcher build guide](jac/launcher/README.md#build). Run the focused compiler
and runtime tests with that executable from the `jac/` source directory.

```sh
./zig-out/bin/jac test jaclang/compiler/tests/test_tool_usage.jac
./zig-out/bin/jac test jaclang/compiler/tests/test_tool_effect.jac
./zig-out/bin/jac test jaclang/byllm/tests/test_tool_cache.jac
```

Follow the workload READMEs for inventory and retail. The checked-in τ-bench
timing trials can also be summarized without Jac or an API key by running
`python3 retail-cache-eval/timing/render_results.py` from the repository root.
The local debug logs, interpreter caches, and upstream τ-bench checkout are
kept out of this submission.
