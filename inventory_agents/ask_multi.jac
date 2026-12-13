import from agents { inquiry_agent, order_agent }
import from scenarios { run_live }

with entry {
    run_live("multi_agent", {"inquiry": inquiry_agent, "order": order_agent});
}
