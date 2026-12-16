import json;
import sys;

import from cache_worker { RetailCache }
import from jaclang.byllm.tool_cache { ToolCache, cached_call }
import from jaclang.runtime.semantic { ToolUsageInfo }

obj Decision {
    has action: str,
        tool_name: str,
        arguments_json: str,
        reply: str;
}

"""Act as the retail support agent under the supplied policy. Read the prior conversation and tool results. Choose exactly one next action. For a tool call, set action to "tool", use a name from the tool schemas, and encode its arguments as a JSON object string. Leave reply empty. For a customer reply, set action to "reply", provide the reply, and use an empty tool name and "{}" for arguments. Never claim a change succeeded until a tool result confirms it.

Read before writing. Ask for missing identifiers and use the IDs returned by tools.
When the customer only knows where an order was sent, inspect their orders to
identify the matching order before giving tracking details or proposing a change.

For a return, the refund must go to the original payment method or an existing
gift card, as required by the retail policy. Use the order details and customer
payment details to check eligibility. If the requested refund method is
ineligible, explain the allowed options and ask the customer to choose. Before
a write, state the exact change, including the refund method when applicable,
and obtain explicit confirmation for those details. A failed write or a
different refund method requires a fresh confirmation. If the customer asks to
escalate and no acceptable option remains, use the transfer tool without
changing the order."""
def decide(policy: str, tool_schemas: str, history: str) -> Decision by llm();

with entry {
    cache: any = None;
    caches: dict[str, any] = {};
    while line := sys.stdin.readline() {
        try {
            request: any = json.loads(line);
            response: dict[str, object] = {"ok": True};
            if request.get("health") {
                response["ready"] = True;
            } elif request.get("cache_reset") {
                strategy = request["cache_reset"];
                shared = bool(request.get("shared_catalog", False));
                key = f"{strategy}:{shared}";
                if key not in caches {
                    caches[key] = RetailCache(strategy, ToolCache, cached_call, ToolUsageInfo, shared);
                }
                cache = caches[key];
                cache.reset_task();
            } elif request.get("cache_execute") {
                response.update(cache.execute(request));
            } elif request.get("cache_metrics") {
                response["metrics"] = cache.metrics();
            } else {
                decision = decide(request["policy"], request["tools"], request["history"]);
                response["decision"] = {
                    "action": decision.action,
                    "tool_name": decision.tool_name,
                    "arguments_json": decision.arguments_json,
                    "reply": decision.reply
                };
            }
            print("JAC_TAU_RESPONSE " + json.dumps(response), flush=True);
        } except Exception as error {
            print("JAC_TAU_RESPONSE " + json.dumps({"ok": False, "error": type(error).__name__}), flush=True);
        }
    }
}
