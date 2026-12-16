"""Run byLLM's cache around an RPC to τ-bench's original tool executor."""
import json
import sys
from types import SimpleNamespace


ORDER_WRITES = {
    "cancel_pending_order", "exchange_delivered_order_items",
    "modify_pending_order_address", "modify_pending_order_items",
    "modify_pending_order_payment", "return_delivered_order_items",
}
ORDER_ONLY = {"modify_pending_order_address", "return_delivered_order_items"}
CATALOG = {"get_product_details", "get_item_details", "list_all_product_types"}
READS = {
    "find_user_id_by_email": ["identity:email"],
    "find_user_id_by_name_zip": ["identity:zip"],
    "get_user_details": ["users"],
    "get_order_details": ["order:{order_id}"],
    "get_product_details": ["catalog"],
    "get_item_details": ["catalog"],
    "list_all_product_types": ["catalog"],
}


class FailedToolResult(Exception):
    """Exit the cache miss without storing an error result."""


class RetailCache:
    def __init__(self, strategy, cache_type, cached_call, usage_type, shared_catalog=False):
        self.strategy = strategy
        self.cache_type = cache_type
        self.catalog = cache_type(strategy=strategy) if shared_catalog else None
        self.reset_task()
        self.cached_call = cached_call
        self.usage_type = usage_type
        self.tools = {}

    def reset_task(self):
        self.cache = self.cache_type(strategy=self.strategy)
        self.catalog_start = self.catalog.metrics() if self.catalog is not None else {}
        self.catalog_invalidations = 0

    def metrics(self):
        metrics = self.cache.metrics()
        if self.catalog is not None:
            shared = self.catalog.metrics()
            for name, count in shared.items():
                if name != "entries":
                    metrics[name] = metrics.get(name, 0) + count - self.catalog_start.get(name, 0)
            metrics["catalog_entries"] = shared["entries"]
            metrics["catalog_hits"] = shared.get("hits", 0) - self.catalog_start.get("hits", 0)
            metrics["catalog_invalidations"] = self.catalog_invalidations
        return metrics

    def tool(self, name, args):
        usable_order = isinstance(args.get("order_id"), str) and bool(args["order_id"])
        if name in ORDER_WRITES and usable_order:
            writes = ["order:{order_id}"]
            if name not in ORDER_ONLY:
                writes.append("users")
            effect, reads = "write", []
        elif name == "modify_user_address":
            effect, reads, writes = "write", [], ["users", "identity:zip"]
        elif name == "transfer_to_human_agents":
            effect, reads, writes = "write", [], ["handoff"]
        elif name == "calculate":
            effect, reads, writes = "pure", [], []
        elif name in READS and (name != "get_order_details" or usable_order):
            effect, reads, writes = "read_only", READS[name], []
        else:
            effect, reads, writes = "unknown", [], []
        key = (name, effect)
        if key not in self.tools:
            # The callable supplies a stable identity and signature. τ-bench
            # executes the requested tool when the cache needs its result.
            def identity(arguments_key, order_id=""):
                raise RuntimeError("Tool execution belongs to the benchmark")
            usage = self.usage_type(
                name=name, semstr=None, effect=effect, reads=reads, writes=writes,
                location="local", location_source="author_declared",
            )
            self.tools[key] = SimpleNamespace(
                func=identity, usage=usage, get_name=lambda: name
            )
        return self.tools[key]

    def execute(self, request):
        args = request["arguments"]
        tool = self.tool(request["name"], args)
        arguments_key = json.dumps(args, sort_keys=True, separators=(",", ":"))
        cache, partition = self.cache, "retail-task"
        version = request.get("catalog_version")
        if self.catalog is not None:
            if request["name"] in CATALOG and isinstance(version, str) and version:
                cache, partition = self.catalog, "retail-catalog:" + version
            elif tool.usage.effect == "unknown" or (
                self.strategy == "clear_on_write" and tool.usage.effect == "write"
            ):
                self.catalog.clear()
                self.catalog_invalidations += 1
        with cache.scope(partition):
            try:
                with self.cached_call(tool, (arguments_key, args.get("order_id", "")), {}) as entry:
                    if entry is not None and entry.hit:
                        return {"result": entry.value, "cache_hit": True}
                    print("JAC_TAU_EXECUTE", flush=True)
                    result = json.loads(sys.stdin.readline())
                    if entry is not None:
                        if result["error"]:
                            raise FailedToolResult(result)
                        entry.value = result
            except FailedToolResult as error:
                result = error.args[0]
        return {"result": result, "cache_hit": False}
