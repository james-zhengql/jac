import from agents { inventory_cache }
import from benchmark_tools { inventory_runtimes }
import from cache_experiments_runner { run_experiments }
import from jaclang.byllm.lib { dispatch_batch }
import from jaclang.byllm.types { ToolCall }

with entry {
    run_experiments(inventory_runtimes(), ToolCall, dispatch_batch, inventory_cache);
}
