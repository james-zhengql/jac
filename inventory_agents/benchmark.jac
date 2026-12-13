import from agents { stock_lookup, description_lookup, sell_stock, restock_stock }
import from benchmark_runner { run_benchmark }
import from jaclang.byllm.lib { dispatch_batch }
import from jaclang.byllm.types { Tool, ToolCall }

with entry {
    run_benchmark(
        {
            "stock_lookup": stock_lookup,
            "description_lookup": description_lookup,
            "sell_stock": sell_stock,
            "restock_stock": restock_stock
        },
        Tool,
        ToolCall,
        dispatch_batch
    );
}
