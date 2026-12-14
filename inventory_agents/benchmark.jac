import from agents { inventory_cache }
import from benchmark_runner { run_benchmark }
import from benchmark_tools { inventory_runtimes }
import from jaclang.byllm.lib { dispatch_batch }
import from jaclang.byllm.types { ToolCall }

def replay_inventory {
    run_benchmark(inventory_runtimes(), ToolCall, dispatch_batch, inventory_cache);
}

with entry {
    replay_inventory();
}
