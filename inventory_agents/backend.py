"""Seeded, process-local inventory shared by all of the example agents."""

from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
from threading import RLock
from time import perf_counter_ns

_PRODUCTS = {
    "A100": "USB-C charging cable",
    "B200": "Wireless keyboard",
}
_SEED_STOCK = {
    "north": {"A100": 12, "B200": 0},
    "south": {"A100": 3, "B200": 9},
}
_lock = RLock()
_stock = {warehouse: counts.copy() for warehouse, counts in _SEED_STOCK.items()}
_backend_timings = ContextVar("inventory_backend_timings", default=None)
_backend_delay_ns = ContextVar("inventory_backend_delay_ns", default=0)


@contextmanager
def measure_backend(*, delay_us=0):
    """Collect backend durations and optionally simulate per-execution latency."""
    durations = []
    token = _backend_timings.set(durations)
    delay_token = _backend_delay_ns.set(delay_us * 1_000)
    try:
        yield durations
    finally:
        _backend_delay_ns.reset(delay_token)
        _backend_timings.reset(token)


def _measured(func):
    @wraps(func)
    def call(*args, **kwargs):
        durations = _backend_timings.get()
        if durations is None:
            return func(*args, **kwargs)
        started = perf_counter_ns()
        try:
            delay_ns = _backend_delay_ns.get()
            if delay_ns:
                deadline = started + delay_ns
                # A spin avoids OS sleep rounding at sub-millisecond delays.
                while perf_counter_ns() < deadline:
                    pass
            return func(*args, **kwargs)
        finally:
            durations.append(perf_counter_ns() - started)

    return call


def reset_inventory() -> None:
    with _lock:
        _stock.clear()
        _stock.update({warehouse: counts.copy() for warehouse, counts in _SEED_STOCK.items()})


def inventory_snapshot() -> dict[str, dict[str, int]]:
    with _lock:
        return {warehouse: counts.copy() for warehouse, counts in _stock.items()}


def resource_arguments(arguments: dict) -> dict:
    """Use the backend's row identity when expanding compiler dependencies."""
    return {
        **arguments,
        "warehouse": arguments["warehouse"].strip().lower(),
        "sku": arguments["sku"].strip().upper(),
    }


def _lookup(sku: str, warehouse: str) -> tuple[dict[str, int], str]:
    keys = resource_arguments({"sku": sku, "warehouse": warehouse})
    counts = _stock.get(keys["warehouse"])
    if counts is None:
        raise ValueError("Unknown warehouse")
    sku = keys["sku"]
    if sku not in counts:
        raise ValueError("Unknown SKU")
    return counts, sku


@_measured
def read_stock(sku: str, warehouse: str = "north") -> str:
    with _lock:
        try:
            counts, sku = _lookup(sku, warehouse)
        except ValueError as error:
            return str(error)
        return str(counts[sku])


@_measured
def read_description(sku: str, warehouse: str = "north") -> str:
    with _lock:
        try:
            _, sku = _lookup(sku, warehouse)
        except ValueError as error:
            return str(error)
        return _PRODUCTS[sku]


def _change_stock(sku: str, warehouse: str, quantity: int, *, sale: bool) -> str:
    if type(quantity) is not int or quantity <= 0:
        return "Quantity must be a positive integer"
    with _lock:
        try:
            counts, sku = _lookup(sku, warehouse)
        except ValueError as error:
            return str(error)
        if sale and quantity > counts[sku]:
            return "Insufficient stock"
        counts[sku] += -quantity if sale else quantity
        return str(counts[sku])


@_measured
def record_sale(sku: str, warehouse: str, quantity: int) -> str:
    return _change_stock(sku, warehouse, quantity, sale=True)


@_measured
def restock(sku: str, warehouse: str, quantity: int) -> str:
    return _change_stock(sku, warehouse, quantity, sale=False)
