import from agents {
    stock_lookup,
    description_lookup,
    sell_stock,
    restock_stock,
    inventory_cache,
    inventory_agent,
    inquiry_agent,
    order_agent
}
import from benchmark_runner { run_benchmark }
import from jaclang { JacRuntime }
import from jaclang.byllm.lib { dispatch_batch }
import from jaclang.byllm.types { ToolCall }

def replay_inventory {
    # Build tools from the same compiler metadata as the live agents.
    lookups = [stock_lookup, description_lookup];
    all_tools = [*lookups, sell_stock, restock_stock];
    runtimes = {
        "inventory": JacRuntime.get_mtir(inventory_agent, {}, {"tools": all_tools}),
        "inquiry": JacRuntime.get_mtir(inquiry_agent, {}, {"tools": lookups}),
        "order": JacRuntime.get_mtir(order_agent, {}, {"tools": all_tools})
    };
    run_benchmark(runtimes, ToolCall, dispatch_batch, inventory_cache);
}

with entry {
    replay_inventory();
}
