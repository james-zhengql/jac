"""Measure byLLM cache paths using the compiled inventory tools and fixed traces."""

import json
import platform
from contextlib import nullcontext
from pathlib import Path
from statistics import median, quantiles
from time import perf_counter_ns

from backend import measure_backend, reset_inventory
from benchmark_runner import STRATEGIES, build_calls, replay, summarize
from scenarios import load_scenarios

DELAYS_US = (0, 50, 100, 250, 1_000)
REPLAY_SAMPLES = 100
PATH_SAMPLES = 1_000
CACHE_POLICIES = STRATEGIES[1:]
PARTITION = "inventory-demo"


def timing_summary(samples_ns):
    """Summarize and retain samples so the reported spread can be reproduced."""
    q1, _, q3 = quantiles(samples_ns, n=4, method="inclusive")
    return {
        "median_us": median(samples_ns) / 1_000,
        "q1_us": q1 / 1_000,
        "q3_us": q3 / 1_000,
        "iqr_us": (q3 - q1) / 1_000,
        "samples_ns": samples_ns,
    }


def measure_delay(calls, scenario, dispatch, cache_factory, delay_us):
    for strategy in STRATEGIES:
        replay(calls, dispatch, cache_factory, strategy, delay_us=delay_us)

    samples = {strategy: [] for strategy in STRATEGIES}
    # Rotate the order so each policy runs early and late in the measurement.
    for repeat in range(REPLAY_SAMPLES):
        offset = repeat % len(STRATEGIES)
        for strategy in STRATEGIES[offset:] + STRATEGIES[:offset]:
            samples[strategy].append(
                replay(calls, dispatch, cache_factory, strategy, delay_us=delay_us)
            )

    baseline = [sample["workflow_ns"] for sample in samples["no_cache"]]
    results = {}
    for strategy, measurements in samples.items():
        metrics, passed = summarize(
            scenario["steps"], scenario["expected_final_inventory"], measurements, strategy
        )
        if not passed:
            raise RuntimeError(f"Replay validation failed for {strategy} at {delay_us} µs")

        workflow = [sample["workflow_ns"] for sample in measurements]
        results[strategy] = {
            "backend_calls": metrics["backend_tool_executions"],
            "cache_hits": metrics["cache_hits"],
            "replay": timing_summary(workflow),
            "backend": timing_summary([sample["backend_total_ns"] for sample in measurements]),
            "paired_savings_vs_uncached": timing_summary(
                [uncached - measured for uncached, measured in zip(baseline, workflow, strict=True)]
            ),
        }
    return results


def check_stock_reply(dispatch_results, lookup):
    ((_, reply, _),) = dispatch_results
    if (reply.content, reply.name, reply.tool_call_id) != ("12", "stock_lookup", lookup.call_id):
        raise RuntimeError(f"Unexpected stock lookup reply for {lookup.call_id}")


def time_read(lookup, dispatch, cache_factory, strategy, path):
    cache = None if strategy == "no_cache" else cache_factory(strategy)
    scope = nullcontext() if cache is None else cache.scope(PARTITION)
    with scope:
        if path == "hit":
            check_stock_reply(dispatch([lookup]), lookup)

        with measure_backend() as executions:
            started = perf_counter_ns()
            replies = tuple(dispatch([lookup]))
            elapsed = perf_counter_ns() - started
        check_stock_reply(replies, lookup)

    if len(executions) != (0 if path == "hit" else 1):
        raise RuntimeError(f"Unexpected backend count for {strategy} {path}")
    if cache is not None:
        counts = cache.metrics()
        if counts.get("hits", 0) != (1 if path == "hit" else 0) or counts.get("misses", 0) != 1:
            raise RuntimeError(f"Unexpected cache counters for {strategy} {path}: {counts}")
    return elapsed


def time_invalidation(lookup, dispatch, cache_factory, strategy):
    """Time only the version/clear scope, with a real entry already in the cache."""
    cache = cache_factory(strategy)
    with cache.scope(PARTITION):
        check_stock_reply(dispatch([lookup]), lookup)
        with measure_backend() as executions:
            started = perf_counter_ns()
            with cache.writing(("stock:north:A100",)):
                pass
            elapsed = perf_counter_ns() - started
        if executions:
            raise RuntimeError("The invalidation-only measurement executed the backend")

        with measure_backend() as executions:
            check_stock_reply(dispatch([lookup]), lookup)
        if len(executions) != 1 or cache.metrics().get("misses", 0) != 2:
            raise RuntimeError(f"Write invalidation failed for {strategy}")
    return elapsed


def measure_paths(lookup, dispatch, cache_factory):
    reset_inventory()
    paths = [("no_cache", "uncached_read")]
    for strategy in CACHE_POLICIES:
        paths.extend((strategy, path) for path in ("hit", "miss", "invalidation"))

    samples = {path: [] for path in paths}
    for repeat in range(PATH_SAMPLES + 1):
        offset = repeat % len(paths)
        for strategy, path in paths[offset:] + paths[:offset]:
            if path == "invalidation":
                elapsed = time_invalidation(lookup, dispatch, cache_factory, strategy)
            else:
                elapsed = time_read(lookup, dispatch, cache_factory, strategy, path)
            if repeat:  # Exclude one warmup per path.
                samples[strategy, path].append(elapsed)
    return {f"{strategy}.{path}": timing_summary(values)
            for (strategy, path), values in samples.items()}


def format_timing(summary):
    return f"{summary['median_us']:.1f} µs (IQR {summary['iqr_us']:.1f} µs)"


def run_experiments(runtimes, tool_call, dispatch, cache_factory):
    scenarios = load_scenarios()
    report = {
        "platform": platform.platform(),
        "python_version": platform.python_version(),
        "backend_delays_us": list(DELAYS_US),
        "delay_method": "Busy wait inside each measured backend execution",
        "replays_per_condition": REPLAY_SAMPLES,
        "samples_per_path": PATH_SAMPLES,
        "scenarios": {},
    }
    for name, scenario in scenarios.items():
        calls = build_calls(scenario["steps"], runtimes, tool_call)
        first_faster = dict.fromkeys(CACHE_POLICIES)
        sweep = {}
        for delay_us in DELAYS_US:
            results = measure_delay(calls, scenario, dispatch, cache_factory, delay_us)
            sweep[str(delay_us)] = results
            baseline = results["no_cache"]["replay"]["median_us"]
            for strategy in STRATEGIES:
                result = results[strategy]
                print(f"{name} | delay {delay_us:4} µs | {strategy:16} | "
                      f"{format_timing(result['replay'])} | {result['backend_calls']} backend calls",
                      flush=True)
                if strategy in first_faster and first_faster[strategy] is None:
                    if result["replay"]["median_us"] < baseline:
                        first_faster[strategy] = delay_us

        report["scenarios"][name] = {
            "first_tested_delay_faster_than_uncached_us": first_faster,
            "delay_sweep": sweep,
        }

    stock_step = scenarios["single_agent"]["steps"][0]
    (lookup,) = build_calls([stock_step], runtimes, tool_call)
    report["lookup"] = {"tool": stock_step["tool"], "arguments": stock_step["arguments"]}
    report["paths_at_zero_backend_delay"] = measure_paths(lookup, dispatch, cache_factory)
    for name, timing in report["paths_at_zero_backend_delay"].items():
        print(f"{name:31} | {format_timing(timing)}")

    output = Path(__file__).with_name("cache-experiment-results.json")
    output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Results: {output.name}")
