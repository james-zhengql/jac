import from agents { inquiry_agent, order_agent, inventory_cache }
import from scenarios { run_live }

with entry {
    cache = inventory_cache();
    with cache.scope("inventory-demo") {
        run_live("multi_agent", {"inquiry": inquiry_agent, "order": order_agent});
    }
    print(cache.metrics());
}
