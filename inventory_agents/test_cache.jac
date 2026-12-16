"""Drive the actual by-llm agents with scripted provider responses, offline."""

import from unittest { mock }
import agents;
import from jaclang.byllm.lib { MockLLM, MockRawResponse, MockToolCall }
import from backend { measure_backend, reset_inventory, inventory_snapshot }


def _turn(name: str, args: dict[str, any], call_id: str) -> MockRawResponse {
    return MockRawResponse(
        tool_calls=[MockToolCall(tool=name, args=args, call_id=call_id)]
    );
}


test "agents share a lookup and a differently spelled sale invalidates it" {
    reset_inventory();
    cache = agents.inventory_cache();
    lookup = {"sku": "A100", "warehouse": "north"};
    sale = {"sku": " a100 ", "warehouse": " NORTH ", "quantity": 2};
    responses = [];
    for (name, args, key) in [
        ("stock_lookup", lookup, "first"),
        ("stock_lookup", lookup, "repeat"),
        ("sell_stock", sale, "sale"),
        ("stock_lookup", lookup, "updated")
    ] {
        responses.append(_turn(name, args, key));
        responses.append(_turn("finish_tool", {"final_output": "done"}, "end_" + key));
    }
    model = MockLLM(model_name="mockllm", outputs=responses);
    with mock.patch.object(agents, "llm", model), cache.scope("inventory-demo"), measure_backend() as executions {
        agents.inquiry_agent("Stock for north A100?");
        agents.order_agent("Stock for north A100?");
        agents.order_agent("Sell two north A100.");
        agents.inquiry_agent("Stock for north A100 now?");
    }
    # Inspect the tool replies sent to the model, independent of its final text.
    replies = [
        (msg["tool_call_id"], msg["content"]) for messages in model.sent("messages")
        for msg in messages
        if msg["role"] == "tool"
    ];
    assert replies
        == [("first", "12"), ("repeat", "12"), ("sale", "10"), ("updated", "10")] , str(
        replies
    );
    assert len(executions) == 3 , str(cache.metrics());
    assert cache.metrics()["hits"] == 1;
    assert inventory_snapshot()["north"]["A100"] == 10;
}
