"""Replay each fixture through the same compiled byLLM tools under three policies."""

import json
from contextlib import nullcontext
from pathlib import Path
from statistics import median
from time import perf_counter_ns

from backend import inventory_snapshot, measure_backend, reset_inventory
from scenarios import load_scenarios

REPLAYS = 30
STRATEGIES = ("no_cache", "clear_on_write", "dependency_aware")
READ_TOOLS = {"stock_lookup", "description_lookup"}
WRITE_TOOLS = {"sell_stock", "restock_stock"}
ACTOR_TOOLS = {
    "inventory": READ_TOOLS | WRITE_TOOLS,
    "inquiry": READ_TOOLS,
    "order": READ_TOOLS | WRITE_TOOLS,
}
# Independent expectations for the named fixture cases. A replay must actually
# skip these backend calls, not merely return the expected text.
REPEATS = {
    "identical_stock_read",
    "identical_description_read",
    "repeat_different_warehouse",
    "same_read_other_agent",
    "same_south_read_other_agent",
    "same_description_other_agent",
}


def build_calls(steps, runtimes, tool_call):
    calls = []
    for step in steps:
        actor, name = step["actor"], step["tool"]
        if name not in ACTOR_TOOLS[actor]:
            raise ValueError(f"{actor} cannot invoke {name}")
        tool = runtimes[actor].get_tool(name)
        effect = "read_only" if name in READ_TOOLS else "write"
        if tool is None or tool.usage is None or tool.usage.effect != effect:
            raise RuntimeError(f"Missing or incorrect compiler effect for {actor}.{name}")
        calls.append(tool_call(call_id=step["case"], tool=tool, args=step["arguments"]))
    return calls


def replay(calls, dispatch, cache_factory, strategy, *, delay_us=0):
    reset_inventory()
    cache = None if strategy == "no_cache" else cache_factory(strategy)
    scope = nullcontext() if cache is None else cache.scope("inventory-demo")
    answers = []
    backend_calls_by_step = []
    dispatch_ns = 0
    with scope, measure_backend(delay_us=delay_us) as backend_ns:
        started = perf_counter_ns()
        for call in calls:
            executions_before = len(backend_ns)
            start_call = perf_counter_ns()
            ((_, reply, _),) = dispatch([call])
            dispatch_ns += perf_counter_ns() - start_call
            if reply.tool_call_id != call.call_id or reply.name != call.tool.get_name():
                raise RuntimeError(f"Wrong tool reply envelope for {call.call_id}")
            answers.append(reply.content)
            backend_calls_by_step.append(len(backend_ns) - executions_before)
        workflow_ns = perf_counter_ns() - started

    return {
        "answers": answers,
        "inventory": inventory_snapshot(),
        "backend_tool_executions": len(backend_ns),
        "backend_calls_by_step": backend_calls_by_step,
        "cache": cache.metrics() if cache is not None else {},
        "workflow_ns": workflow_ns,
        "tool_dispatch_total_ns": dispatch_ns,
        "backend_total_ns": sum(backend_ns),
        "tool_dispatch_minus_backend_ns": dispatch_ns - sum(backend_ns),
    }


def summarize(steps, expected_inventory, samples, strategy):
    expected_answers = [step["expected"] for step in steps]
    first = samples[0]
    matches = all(sample["answers"] == expected_answers for sample in samples)
    inventory_matches = all(sample["inventory"] == expected_inventory for sample in samples)
    expected_hits = set() if strategy == "no_cache" else REPEATS.copy()
    if strategy == "dependency_aware":
        expected_hits.add("read_after_unrelated_write")
    expected_calls = [int(step["case"] not in expected_hits) for step in steps]
    expected_hit_count = expected_calls.count(0)
    calls_match = all(
        sample["backend_calls_by_step"] == expected_calls
        and sample["cache"].get("hits", 0) == expected_hit_count
        for sample in samples
    )
    reads = sum(step["tool"] in READ_TOOLS for step in steps)
    hits = first["cache"].get("hits", 0)
    metrics = {
        "status": "measured",
        "backend_tool_executions": first["backend_tool_executions"],
        "backend_calls_by_step": first["backend_calls_by_step"],
        "backend_calls_match_expected": calls_match,
        "read_steps": reads,
        "cache_hits": hits,
        "hit_rate_per_read": hits / reads if reads else 0,
        "backend_calls_saved": len(steps) - first["backend_tool_executions"],
        "cache_metrics": first["cache"],
        "read_result_mismatches": max(
            sum(
                step["tool"] in READ_TOOLS and answer != step["expected"]
                for step, answer in zip(steps, sample["answers"], strict=True)
            )
            for sample in samples
        ),
        "answers_match_fixture": matches,
        "final_inventory_matches_fixture": inventory_matches,
        "answers": first["answers"],
        "final_inventory": first["inventory"],
        "median_latency_ns_per_trace": {
            key: median(sample[key] for sample in samples)
            for key in (
                "workflow_ns",
                "tool_dispatch_total_ns",
                "backend_total_ns",
                "tool_dispatch_minus_backend_ns",
            )
        },
    }
    return metrics, matches and inventory_matches and calls_match


def run_benchmark(runtimes, tool_call, dispatch, cache_factory):
    reset_inventory()
    report = {
        "evaluation": "compiled_tool_cache_replay",
        "replays_per_scenario": REPLAYS,
        "seed_stock": inventory_snapshot(),
        "scenarios": {},
    }
    passed = True
    for scenario, trace in load_scenarios().items():
        steps = trace["steps"]
        expected_inventory = trace["expected_final_inventory"]
        calls = build_calls(steps, runtimes, tool_call)
        strategies = {}
        for strategy in STRATEGIES:
            replay(calls, dispatch, cache_factory, strategy)  # Warmup, excluded from results.
            samples = [
                replay(calls, dispatch, cache_factory, strategy) for _ in range(REPLAYS)
            ]
            metrics, ok = summarize(steps, expected_inventory, samples, strategy)
            passed &= ok
            strategies[strategy] = metrics
            latency_us = metrics["median_latency_ns_per_trace"]["workflow_ns"] / 1_000
            print(
                f"{scenario} / {strategy}: {metrics['backend_tool_executions']} backend "
                f"calls, {metrics['cache_hits']} hits, {latency_us:.1f} µs median per "
                f"trace, {'PASS' if ok else 'FAIL'}"
            )
        report["scenarios"][scenario] = {
            "trace": steps,
            "expected_final_inventory": expected_inventory,
            "strategies": strategies,
        }

    if not passed:
        raise RuntimeError("Inventory replies, final state, or backend calls failed validation")
    output = Path(__file__).with_name("benchmark-results.json")
    output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Results: {output.name}")
