import from agents {
    stock_lookup,
    description_lookup,
    sell_stock,
    restock_stock,
    inventory_agent,
    inquiry_agent,
    order_agent
}
import from jaclang { JacRuntime }

def inventory_runtimes -> dict[str, any] {
    # Build tools from the same compiler metadata as the live agents.
    lookups = [stock_lookup, description_lookup];
    all_tools = [*lookups, sell_stock, restock_stock];
    return {
        "inventory": JacRuntime.get_mtir(inventory_agent, {}, {"tools": all_tools}),
        "inquiry": JacRuntime.get_mtir(inquiry_agent, {}, {"tools": lookups}),
        "order": JacRuntime.get_mtir(order_agent, {}, {"tools": all_tools})
    };
}
