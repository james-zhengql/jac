import from agents { inventory_agent }
import from scenarios { run_live }

with entry {
    run_live("single_agent", {"inventory": inventory_agent});
}
