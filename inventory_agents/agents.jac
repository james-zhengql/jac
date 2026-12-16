import from backend {
    read_stock,
    read_description,
    record_sale,
    restock,
    resource_arguments
}
import from cache_activity { TracedToolCache }
import from jaclang.byllm.lib { ToolCache, tool_effect, tool_location }

def inventory_cache(strategy: str = "dependency_aware", trace: bool = False) -> ToolCache {
    if trace {
        return TracedToolCache(strategy=strategy, normalize=resource_arguments);
    }
    return ToolCache(strategy=strategy, normalize=resource_arguments);
}

"""Look up available stock for a SKU in the north or south warehouse."""
@tool_location("local")
@tool_effect("read_only", reads=["stock:{warehouse}:{sku}"])
def stock_lookup(sku: str, warehouse: str) -> str {
    return read_stock(sku, warehouse);
}

"""Look up a product description by SKU in the north or south warehouse."""
@tool_location("local")
@tool_effect("read_only", reads=["catalog:{sku}"])
def description_lookup(sku: str, warehouse: str) -> str {
    return read_description(sku, warehouse);
}

"""Record an explicitly requested sale of a positive quantity. Return the remaining stock or an error."""
@tool_location("local")
@tool_effect(
    "write", reads=["stock:{warehouse}:{sku}"], writes=["stock:{warehouse}:{sku}"]
)
def sell_stock(sku: str, warehouse: str, quantity: int) -> str {
    return record_sale(sku, warehouse, quantity);
}

"""Record an explicitly requested restock of a positive quantity. Return the new stock or an error."""
@tool_location("local")
@tool_effect(
    "write", reads=["stock:{warehouse}:{sku}"], writes=["stock:{warehouse}:{sku}"]
)
def restock_stock(sku: str, warehouse: str, quantity: int) -> str {
    return restock(sku, warehouse, quantity);
}

"""Answer inventory questions using the lookup tools. Only update stock on explicit sale or restock requests. Ask for any missing SKU, warehouse, or required quantity."""
def inventory_agent(question: str) -> str by llm(
    tools=[stock_lookup, description_lookup, sell_stock, restock_stock]
);

"""Answer read-only inventory questions using the lookup tools. Ask for the SKU and warehouse if needed. Direct requests to change stock to the order agent."""
def inquiry_agent(question: str) -> str by llm(
    tools=[stock_lookup, description_lookup]
);

"""Handle explicit sale and restock requests and answer inventory questions. Use the predefined tools and ask for any missing SKU, warehouse, or required quantity."""
def order_agent(question: str) -> str by llm(
    tools=[stock_lookup, description_lookup, sell_stock, restock_stock]
);
