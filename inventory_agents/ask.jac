import from agents { inventory_agent, inventory_cache }
import from scenarios { run_live }

with entry {
    cache = inventory_cache(trace=True);
    with cache.scope("inventory-demo") {
        run_live("single_agent", {"inventory": inventory_agent}, cache=cache);
    }
    print(cache.metrics());
}
