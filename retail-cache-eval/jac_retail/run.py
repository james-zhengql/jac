"""Run selected τ-bench retail tasks with the Jac or reference agent."""

import argparse
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
import json
from hashlib import sha256
import os
from pathlib import Path
import subprocess
from uuid import uuid4
from unittest.mock import patch

from tau2.agent.base_agent import HalfDuplexAgent
from tau2.data_model.message import AssistantMessage, Message, MultiToolMessage, ToolCall, ToolMessage, UserMessage
from tau2.data_model.simulation import TextRunConfig
from tau2.registry import registry
from tau2.orchestrator.orchestrator import Orchestrator
from tau2.runner import get_tasks, run_single_task

from cache_worker import CATALOG

ROOT = Path(__file__).resolve().parent
PREFIX = "JAC_TAU_RESPONSE "


WRITE_TOOLS = {
    "cancel_pending_order", "exchange_delivered_order_items",
    "modify_pending_order_address", "modify_pending_order_items",
    "modify_pending_order_payment", "modify_user_address",
    "return_delivered_order_items",
}


@dataclass
class RetailState:
    messages: list[Message]
    pending_write: tuple[str, dict] | None = None


def require_write_confirmation(state, message, name, arguments):
    """Authorize a single write only after explicit confirmation of its exact arguments."""
    request = (name, arguments)
    content = message.content if isinstance(message, UserMessage) else None
    if state.pending_write == request and isinstance(content, str):
        if content.strip().lower().rstrip(".!") == "yes":
            state.pending_write = None
            return None
    state.pending_write = request
    details = ", ".join(f"{key.replace('_', ' ')}: {value}"
                        for key, value in arguments.items())
    return AssistantMessage.text(
        f"Please confirm {name.replace('_', ' ')} ({details}). "
        "Reply yes to approve these exact details."
    )


@contextmanager
def jac_process(binary, model):
    process = subprocess.Popen(
        [binary, "run", "agent.jac"], cwd=ROOT,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
        env={**os.environ, "BYLLM_DEFAULT_MODEL": model},
    )
    try:
        yield process
    finally:
        process.stdin.close()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        process.stdout.close()


def request_jac(process, payload, execute=None):
    process.stdin.write(json.dumps(payload) + "\n")
    process.stdin.flush()
    for line in process.stdout:
        if line.strip() == "JAC_TAU_EXECUTE":
            if execute is None:
                raise RuntimeError("Unexpected tool execution request from Jac")
            process.stdin.write(json.dumps(execute()) + "\n")
            process.stdin.flush()
        elif line.startswith(PREFIX):
            response = json.loads(line[len(PREFIX):])
            if not response.get("ok"):
                raise RuntimeError(f"Jac agent failed: {response['error']}")
            return response
    raise RuntimeError("Jac exited without returning a response")


def cached_response(process, execute_tool, call, events, catalog_version=None):
    if call.requestor != "assistant":
        return execute_tool(call)
    original = None

    def execute():
        nonlocal original
        if original is not None:
            raise RuntimeError("Jac requested the same backend execution twice")
        original = execute_tool(call)
        return {"content": original.content, "error": original.error}

    response = request_jac(process, {
        "cache_execute": True, "name": call.name, "arguments": call.arguments,
        "catalog_version": catalog_version,
    }, execute)
    hit = response["cache_hit"]
    if hit != (original is None):
        raise RuntimeError("Inconsistent tool execution and cache status")
    events.append({
        "id": call.id, "tool": call.name, "arguments": call.arguments,
        "cache_hit": hit, "backend_executed": original is not None,
        "cache_scope": "catalog" if catalog_version else "task",
    })
    if original is not None:
        return original
    return ToolMessage(
        id=call.id, role="tool", requestor=call.requestor,
        content=response["result"]["content"], error=response["result"]["error"],
    )


def catalog_version(environment):
    # Hash the actual catalog after the task's initialization or any writes.
    products = environment.tools.db.products
    # Product/variant order is observable in serialized tool output.
    snapshot = [(key, product.model_dump(mode="json")) for key, product in products.items()]
    return sha256(json.dumps(snapshot, separators=(",", ":")).encode()).hexdigest()


@contextmanager
def cache_orchestrator(process, events, shared_catalog=False):
    """Wrap agent tool calls while leaving setup and grading uncached."""
    execute = Orchestrator._execute_tool_calls

    def cached_execute(orchestrator, calls):
        environment = orchestrator.environment
        original = environment.get_response
        def dispatch(call):
            version = (
                catalog_version(environment)
                if shared_catalog and call.name in CATALOG else None
            )
            return cached_response(process, original, call, events, version)

        with patch.object(environment, "get_response", dispatch):
            return execute(orchestrator, calls)

    with patch.object(Orchestrator, "_execute_tool_calls", cached_execute):
        yield


class JacRetailAgent(HalfDuplexAgent):
    def __init__(self, tools, domain_policy, process):
        super().__init__(tools=tools, domain_policy=domain_policy)
        self.process = process
        self.schemas = [tool.openai_schema for tool in tools]
        self.tool_names = {schema["function"]["name"] for schema in self.schemas}

    def get_init_state(self, message_history=None):
        return RetailState(list(message_history or []))

    def generate_next_message(self, message, state):
        if isinstance(message, MultiToolMessage):
            state.messages.extend(message.tool_messages)
        else:
            state.messages.append(message)
        response = request_jac(self.process, {
            "policy": self.domain_policy,
            "tools": json.dumps(self.schemas),
            "history": json.dumps([entry.model_dump(mode="json", exclude_none=True) for entry in state.messages]),
        })["decision"]
        if response["action"] == "tool":
            name = response["tool_name"]
            args = json.loads(response["arguments_json"])
            if name not in self.tool_names or not isinstance(args, dict):
                raise ValueError("Jac returned an unavailable tool or non-object arguments")
            answer = require_write_confirmation(state, message, name, args) if name in WRITE_TOOLS else None
            if answer is None:
                state.pending_write = None
                answer = AssistantMessage.text("", tool_calls=[ToolCall(
                    id=f"call_{uuid4().hex}", name=name, arguments=args,
                )])
        elif response["action"] == "reply" and response["reply"].strip():
            state.pending_write = None
            answer = AssistantMessage.text(response["reply"])
        else:
            raise ValueError("Jac returned an invalid assistant action")
        state.messages.append(answer)
        return answer, state


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--agent", choices=["jac", "reference"], default="jac")
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--task", nargs="+")
    selection.add_argument("--all", action="store_true", help="run every retail base task")
    parser.add_argument("--model", default="openai/gpt-4o-mini")
    parser.add_argument("--user-model", default="openai/gpt-4o-mini")
    parser.add_argument("--jac-bin", default="jac")
    parser.add_argument("--output", type=Path, default=Path("retail-results.json"))
    parser.add_argument("--cache", choices=["off", "clear_on_write", "dependency_aware"])
    parser.add_argument("--shared-catalog", action="store_true",
                        help="reuse version-matched catalog reads across tasks")
    parser.add_argument("--health", action="store_true", help="check the Jac bridge without an API call")
    args = parser.parse_args()
    args.cache = args.cache or ("dependency_aware" if args.agent == "jac" else "off")
    if args.agent != "jac" and (args.health or args.cache != "off"):
        parser.error("--health and --cache require the Jac agent")
    if args.shared_catalog and (args.agent != "jac" or args.cache == "off"):
        parser.error("--shared-catalog requires the Jac agent with caching enabled")
    binary = str(Path(args.jac_bin).resolve()) if "/" in args.jac_bin else args.jac_bin
    context = jac_process(binary, args.model) if args.agent == "jac" else nullcontext()
    with context as process:
        if process is not None:
            if not request_jac(process, {"health": True}).get("ready"):
                raise RuntimeError("Jac bridge failed its health check")
            if args.health:
                print("Jac retail bridge ready")
                return
            registry.register_agent_factory(
                lambda tools, domain_policy, **_: JacRetailAgent(tools, domain_policy, process),
                "jac_retail",
            )
        results = []
        tasks = get_tasks(
            "retail", task_split_name="base",
            task_ids=None if args.all else args.task or ["0"],
        )
        if not tasks:
            parser.error("No matching retail tasks")
        config = TextRunConfig(
            domain="retail", agent="jac_retail" if process is not None else "llm_agent",
            llm_agent=args.model, llm_user=args.user_model,
        )
        for task in tasks:
            events = []
            caching = args.cache != "off"
            if caching:
                request_jac(process, {"cache_reset": args.cache, "shared_catalog": args.shared_catalog})
            with cache_orchestrator(process, events, args.shared_catalog) if caching else nullcontext():
                result = run_single_task(config, task, seed=42)
            record = result.model_dump(mode="json")
            if caching:
                record["tool_cache"] = {
                    "strategy": args.cache,
                    "shared_catalog": args.shared_catalog,
                    "metrics": request_jac(process, {"cache_metrics": True})["metrics"],
                    "calls": events,
                }
            results.append(record)
            args.output.write_text(json.dumps(results, indent=2) + "\n")
            print(f"Task {result.task_id}: reward={result.reward_info.reward}")


if __name__ == "__main__":
    main()
