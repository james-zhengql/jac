"""Replay fixed inventory requests through byLLM's tool dispatcher."""

import json
from pathlib import Path
from statistics import median
from time import perf_counter_ns

from backend import inventory_snapshot, measure_backend, reset_inventory
from scenarios import load_scenarios

REPLAYS = 30
READ_TOOLS = {"stock_lookup", "description_lookup"}
WRITE_TOOLS = {"sell_stock", "restock_stock"}
ACTOR_TOOLS = {
    "inventory": READ_TOOLS | WRITE_TOOLS,
    "inquiry": READ_TOOLS,
    "order": READ_TOOLS | WRITE_TOOLS,
}


def _replay(steps, tools, tool_call, dispatch):
    reset_inventory()
    calls = []
    for step in steps:
        actor = step["actor"]
        name = step["tool"]
        if name not in ACTOR_TOOLS[actor]:
            raise ValueError(f"{actor} cannot invoke {name}")
        tool = tools[name]
        # The fixed JSON fixture supplies typed arguments for these tool calls.
        args = step["arguments"]
        calls.append(tool_call(call_id=step["case"], tool=tool, args=args))

    answers = []
    backend_calls_by_step = []
    dispatch_ns = 0
    with measure_backend() as backend_ns:
        started = perf_counter_ns()
        for call in calls:
            executions_before = len(backend_ns)
            start_call = perf_counter_ns()
            ((_, reply, _),) = dispatch([call])
            dispatch_ns += perf_counter_ns() - start_call
            answers.append(reply.content)
            backend_calls_by_step.append(len(backend_ns) - executions_before)
        workflow_ns = perf_counter_ns() - started

    return {
        "answers": answers,
        "inventory": inventory_snapshot(),
        "backend_tool_executions": len(backend_ns),
        "backend_calls_by_step": backend_calls_by_step,
        "workflow_ns": workflow_ns,
        "tool_dispatch_total_ns": dispatch_ns,
        "backend_total_ns": sum(backend_ns),
        "tool_dispatch_minus_backend_ns": dispatch_ns - sum(backend_ns),
    }


def _summarize(steps, expected_inventory, samples):
    expected_answers = [step["expected"] for step in steps]
    first = samples[0]
    matches = all(sample["answers"] == expected_answers for sample in samples)
    inventory_matches = all(sample["inventory"] == expected_inventory for sample in samples)
    expected_calls = [1] * len(steps)
    all_calls_executed = all(sample["backend_calls_by_step"] == expected_calls for sample in samples)
    metrics = {
        "backend_tool_executions": first["backend_tool_executions"],
        "backend_calls_by_step": first["backend_calls_by_step"],
        "read_steps": sum(step["tool"] in READ_TOOLS for step in steps),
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
    return metrics, matches and inventory_matches and all_calls_executed


def run_benchmark(functions, tool_type, tool_call, dispatch):
    tools = {name: tool_type(func) for name, func in functions.items()}
    reset_inventory()
    report = {
        "evaluation": "uncached_tool_replay",
        "replays_per_scenario": REPLAYS,
        "seed_stock": inventory_snapshot(),
        "scenarios": {},
    }
    passed = True
    for scenario, trace in load_scenarios().items():
        steps = trace["steps"]
        expected_inventory = trace["expected_final_inventory"]
        _replay(steps, tools, tool_call, dispatch)  # Warmup, excluded from timing.
        samples = [_replay(steps, tools, tool_call, dispatch) for _ in range(REPLAYS)]
        metrics, ok = _summarize(steps, expected_inventory, samples)
        passed &= ok
        report["scenarios"][scenario] = {
            "trace": steps,
            "expected_final_inventory": expected_inventory,
            "strategies": {
                "no_cache": {"status": "measured", **metrics},
                "clear_on_write": {"status": "not_measured"},
                "dependency_aware": {"status": "not_measured"},
            },
        }
        latency_us = metrics["median_latency_ns_per_trace"]["workflow_ns"] / 1_000
        print(
            f"{scenario}: {metrics['backend_tool_executions']} backend calls, "
            f"{latency_us:.1f} µs median per trace, {'PASS' if ok else 'FAIL'}"
        )

    output = Path(__file__).with_name("benchmark-results.json")
    output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Uncached reference only. Results: {output.name}")
    if not passed:
        raise RuntimeError("Inventory trace results did not match the fixture")
