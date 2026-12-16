"""Replay saved retail tool calls with the real retail backend and Jac cache."""
import argparse
from collections import Counter
from contextlib import nullcontext
import json
from pathlib import Path
import sys
from time import perf_counter_ns

from loguru import logger

from tau2.data_model.message import ToolCall
from tau2.data_model.simulation import TextRunConfig
from tau2.domains.retail.environment import get_tasks
from tau2.runner.build import build_text_orchestrator

from run import cache_orchestrator, jac_process, request_jac


def recorded_calls(run):
    calls = {}
    for message in run["messages"]:
        for call in message.get("tool_calls") or []:
            calls[call["id"]] = ToolCall.model_validate(call)
        if message.get("role") == "tool" and message.get("execution_status") == "executed":
            yield calls.pop(message["id"]), (message["content"], message["error"])


def replay(process, config, task, run, strategy):
    orchestrator = build_text_orchestrator(config, task, seed=run["seed"])
    orchestrator.initialize()
    env = orchestrator.environment
    events = []
    results = []
    mismatches = 0
    dispatch_ns = 0
    shared = strategy == "cross_task_catalog"
    if strategy != "off":
        request_jac(process, {
            "cache_reset": "dependency_aware" if shared else strategy,
            "shared_catalog": shared,
        })
    with cache_orchestrator(process, events, shared) if strategy != "off" else nullcontext():
        for call, expected in recorded_calls(run):
            started = perf_counter_ns()
            reply = orchestrator._execute_tool_calls([call])[0]
            dispatch_ns += perf_counter_ns() - started
            result = (reply.content, reply.error)
            mismatches += result != expected
            results.append(result)
    metrics = (
        {"hits": 0} if strategy == "off"
        else request_jac(process, {"cache_metrics": True})["metrics"]
    )
    return {
        "dispatch_ns": dispatch_ns,
        "backend_calls": len(results) - metrics.get("hits", 0),
        "trace_mismatches": mismatches,
        "metrics": metrics,
    }, results, env.tools.db


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("traces", type=Path, help="directory containing simulation JSON files")
    parser.add_argument("--task", nargs="+")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--jac-bin", default="jac")
    args = parser.parse_args()
    logger.remove()
    logger.add(sys.stderr, level="WARNING")
    binary = str(Path(args.jac_bin).resolve()) if "/" in args.jac_bin else args.jac_bin
    tasks = {task.id: task for task in get_tasks()}
    config = TextRunConfig(domain="retail")
    selected = set(args.task or [])
    report = {"tasks": {}, "totals": {}}
    strategies = ("off", "clear_on_write", "dependency_aware", "cross_task_catalog")
    totals = {strategy: Counter() for strategy in strategies}
    with jac_process(binary, config.llm_agent) as process:
        request_jac(process, {"health": True})
        for path in sorted(args.traces.glob("*.json")):
            run = json.loads(path.read_text())
            task_id = run["task_id"]
            if selected and task_id not in selected:
                continue
            baseline, expected, database = replay(process, config, tasks[task_id], run, "off")
            outcomes = {"off": baseline}
            for strategy in strategies[1:]:
                outcome, results, final_database = replay(process, config, tasks[task_id], run, strategy)
                outcome["matches_uncached"] = results == expected
                outcome["database_matches_uncached"] = final_database == database
                outcomes[strategy] = outcome
            report["tasks"][task_id] = outcomes
            for strategy, outcome in outcomes.items():
                total = totals[strategy]
                total["dispatch_ns"] += outcome["dispatch_ns"]
                total["backend_calls"] += outcome["backend_calls"]
                total["hits"] += outcome["metrics"].get("hits", 0)
                if strategy == "cross_task_catalog":
                    total["catalog_hits"] += outcome["metrics"].get("catalog_hits", 0)
                total["trace_mismatches"] += outcome["trace_mismatches"]
                total["tasks_different_from_uncached"] += not (
                    outcome.get("matches_uncached", True)
                    and outcome.get("database_matches_uncached", True)
                )
    if not report["tasks"] or selected - report["tasks"].keys():
        parser.error("No traces found for one or more selected tasks")
    report["totals"] = totals
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(totals, indent=2))
    if any(total["tasks_different_from_uncached"] for total in totals.values()):
        raise RuntimeError("Cache replay differed from uncached execution")


if __name__ == "__main__":
    main()
