"""Shared scenario input for the live agent examples and the offline replay."""

import json
from pathlib import Path

from backend import reset_inventory


def load_scenarios():
    return json.loads(Path(__file__).with_name("scenarios.json").read_text(encoding="utf-8"))


def run_live(scenario_name, agents):
    steps = load_scenarios()[scenario_name]["steps"]
    reset_inventory()
    for step in steps:
        actor = step["actor"]
        prompt = step["prompt"]
        print(f"{actor}: {prompt}")
        print(agents[actor](prompt))
