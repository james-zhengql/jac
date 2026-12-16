"""Shared scenario input for the live agent examples and the offline replay."""

import json
from contextlib import nullcontext
from pathlib import Path

from backend import reset_inventory


def load_scenarios():
    return json.loads(Path(__file__).with_name("scenarios.json").read_text(encoding="utf-8"))


def _print_cache_activity(calls):
    labels = {
        "hits": "HIT",
        "misses": "MISS",
        "writes": "WRITE",
        "bypasses": "BYPASS",
        "unknown": "UNKNOWN (conservative invalidation)",
    }
    parts = []
    for tool, events in calls:
        outcome = next((labels[event] for event in events if event in labels), "no cache decision")
        if "stale" in events:
            outcome = f"{outcome} (stale entry rejected)"
        parts.append(f"{tool}: {outcome}")
    print("Cache: " + (" | ".join(parts) or "no tool cache activity"))


def run_live(scenario_name, agents, *, cache=None):
    steps = load_scenarios()[scenario_name]["steps"]
    reset_inventory()
    for step in steps:
        actor = step["actor"]
        prompt = step["prompt"]
        print(f"{actor}: {prompt}")
        with (nullcontext() if cache is None else cache.record_prompt()) as calls:
            reply = agents[actor](prompt)
        print(reply)
        if calls is not None:
            _print_cache_activity(calls)
