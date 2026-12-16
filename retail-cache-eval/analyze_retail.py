"""Analyze repeated successful retail reads in checkpointed τ-bench traces."""
import ast
from collections import Counter
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BENCH = Path(os.environ.get("TAU_BENCH_ROOT", ROOT.parents[1] / "tau2-bench-jac"))
TOOLS = BENCH / "src/tau2/domains/retail/tools.py"
TASKS = BENCH / "data/tau2/domains/retail/tasks.json"
CATALOG = {"get_product_details", "get_item_details", "list_all_product_types"}
ORDER_ONLY = {"modify_pending_order_address", "return_delivered_order_items"}


def tool_kinds():
    kinds = {}
    for node in ast.walk(ast.parse(TOOLS.read_text())):
        if isinstance(node, ast.FunctionDef):
            for decorator in node.decorator_list:
                if (
                    isinstance(decorator, ast.Call)
                    and isinstance(decorator.func, ast.Name)
                    and decorator.func.id == "is_tool"
                    and isinstance(decorator.args[0], ast.Attribute)
                ):
                    kinds[node.name] = decorator.args[0].attr
    return kinds


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def result_key(content):
    if isinstance(content, str):
        try:
            return canonical(json.loads(content))
        except json.JSONDecodeError:
            pass
    return canonical(content)


def proven_disjoint(read, args, change, kinds):
    name, written = change["name"], change["arguments"]
    if name == "calculate":
        return True
    if kinds.get(name) != "WRITE":
        return False
    if read in CATALOG or read == "find_user_id_by_email":
        return True
    if read == "find_user_id_by_name_zip":
        return name != "modify_user_address"
    if read == "get_order_details":
        order = args.get("order_id")
        if name == "modify_user_address":
            # Changes to the user profile are separate from stored order addresses.
            return True
        affected = written.get("order_id")
        return bool(order and affected and order != affected)
    if read == "get_user_details":
        return name in ORDER_ONLY or (
            name == "modify_user_address"
            and bool(written.get("user_id") and args.get("user_id"))
            and written["user_id"] != args["user_id"]
        )
    return False


def call_events(run):
    issued = {}
    for msg in run.get("messages", []):
        for call in msg.get("tool_calls") or ():
            issued[call["id"]] = call
        if msg.get("role") == "tool" and msg.get("execution_status") in (None, "executed"):
            call = issued.pop(msg.get("id"), None)
            if call:
                yield call, msg


def main():
    kinds = tool_kinds()
    counts = Counter()
    breakdown = {}
    examples = []
    scores = {}
    catalog_reads = {}
    terminations = Counter()
    for path in sorted((ROOT / "simulations").glob("*.json")):
        try:
            run = json.loads(path.read_text())
        except json.JSONDecodeError:
            # An active checkpoint may still be writing this trace.
            continue
        task = run["task_id"]
        termination = run.get("termination_reason")
        terminations[termination or "unspecified"] += 1
        if termination == "infrastructure_error":
            continue
        reward = (run.get("reward_info") or {}).get("reward")
        scores[task] = reward
        previous = {}
        changes = []
        for call, result in call_events(run):
            name, args = call["name"], call["arguments"]
            kind = kinds.get(name)
            counts["executed_calls"] += 1
            if kind != "READ":
                if name != "calculate":
                    changes.append(call)
                if kind == "WRITE":
                    counts["write_calls"] += 1
                    if result.get("error"):
                        counts["failed_write_calls"] += 1
                continue
            counts["read_calls"] += 1
            breakdown.setdefault(name, Counter())["reads"] += 1
            if result.get("error"):
                counts["failed_reads"] += 1
                continue
            counts["successful_reads"] += 1
            key = (name, canonical(args))
            content = result_key(result.get("content"))
            if name in CATALOG:
                row = catalog_reads.setdefault(key, {"tasks": set(), "results": set()})
                row["tasks"].add(task)
                row["results"].add(content)
            old = previous.get(key)
            if old:
                old_content, then = old
                intervening = changes[then:]
                if not intervening:
                    category = "same_result_without_write" if old_content == content else "changed_without_write"
                elif all(proven_disjoint(name, args, change, kinds) for change in intervening):
                    category = "same_result_after_disjoint_write" if old_content == content else "changed_after_disjoint_write"
                else:
                    category = "same_result_after_possible_conflict" if old_content == content else "changed_after_possible_conflict"
                counts["repeated_successful_reads"] += 1
                counts[category] += 1
                breakdown.setdefault(name, Counter())[category] += 1
                prior_value = json.loads(old_content)
                current_value = json.loads(content)
                changed_fields = (
                    sorted(k for k in set(prior_value) | set(current_value)
                           if prior_value.get(k) != current_value.get(k))
                    if isinstance(prior_value, dict) and isinstance(current_value, dict)
                    else []
                )
                examples.append({
                    "task": task, "tool": name, "arguments": args, "category": category,
                    "changed_fields": changed_fields,
                    "intervening_calls": [
                        {"name": change["name"], "arguments": change["arguments"]}
                        for change in intervening
                    ],
                })
            previous[key] = (content, len(changes))
    graded = [score for score in scores.values() if isinstance(score, (float, int))]
    expected = {str(task["id"]) for task in json.loads(TASKS.read_text())}
    no_write = counts["same_result_without_write"]
    disjoint = counts["same_result_after_disjoint_write"]
    shared_catalog = [
        {"tool": name, "arguments": json.loads(raw_args), "task_count": len(row["tasks"])}
        for (name, raw_args), row in catalog_reads.items()
        if len(row["tasks"]) > 1 and len(row["results"]) == 1
    ]
    shared_catalog.sort(key=lambda row: -row["task_count"])
    summary = {
        "expected_tasks": len(expected),
        "missing_task_ids": sorted(expected - set(scores), key=int),
        "completed_tasks": len(scores),
        "graded_tasks": len(graded),
        "full_score_tasks": sum(score == 1.0 for score in graded),
        "mean_score": sum(graded) / len(graded) if graded else None,
        "scores_by_task": dict(sorted(scores.items(), key=lambda row: int(row[0]))),
        "terminations": dict(terminations),
        "counts": dict(counts),
        "cross_task_catalog_candidates": {
            "stable_keys": len(shared_catalog),
            "additional_task_appearances": sum(row["task_count"] - 1 for row in shared_catalog),
            "keys": shared_catalog,
        },
        "observed_hit_candidates": {
            "clear_on_write": no_write,
            "dependency_aware": no_write + disjoint,
            "additional_after_disjoint_writes": disjoint,
            "tasks_with_a_candidate": len({
                case["task"] for case in examples
                if case["category"] in {
                    "same_result_without_write", "same_result_after_disjoint_write"
                }
            }),
        },
        "per_read_tool": breakdown,
        "repeat_cases_by_task": examples,
        "notes": [
            "Exact tool name and canonical arguments within one task only.",
            "Failed reads are excluded from reuse. Intervening write attempts count conservatively.",
            "Disjoint cases use a conservative mapping inspected against the retail tool implementations.",
            "These are observed opportunities on fixed traces, not results of running a cache.",
        ],
    }
    (ROOT / "cache-opportunities.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps({key: value for key, value in summary.items() if key not in {"repeat_cases_by_task", "scores_by_task"}}, indent=2))


if __name__ == "__main__":
    main()
