import inspect;
import marshal;
import math;
import threading;
import from collections { OrderedDict }
import from contextlib { contextmanager }
import from contextvars { ContextVar }
import from string { Formatter }

glob _active_cache: ContextVar[any] = ContextVar(
         "byllm_tool_cache", `default=None
     );

obj _Result {
    has hit: bool = False,
        value: any = None;
}

obj _Entry {
    has func: any,
        versions: tuple[any, ...],
        payload: bytes;
}

obj ToolCache {
    has strategy: str = "dependency_aware",
        max_entries: int = 512,
        max_entry_bytes: int = 1048576,
        normalize: any = None,
        version_of: any = None,
        tracker: any = None,
        _lock: any postinit,
        _entries: OrderedDict[any, _Entry] postinit,
        _versions: dict[str, int] = {},
        _epoch: int = 0,
        _writers: int = 0,
        _stats: dict[str, int] = {};

    def postinit -> None;
    @contextmanager
    def scope(partition: str) -> Iterator[None];

    def metrics -> dict[str, int];
    def clear -> None;
    def _count(name: str) -> None;
    def _advance(resources: tuple[str, ...]) -> None;
    @contextmanager
    def writing(resources: tuple[str, ...]) -> Iterator[None];

    def _local(resources: tuple[str, ...]) -> tuple[any, ...] | None;
    def _snapshot(resources: tuple[str, ...]) -> tuple[any, ...] | None;
    def _plan(
        tool: any, args: tuple[any, ...], kwargs: dict[str, any], partition: str
    ) -> tuple[any, ...];

    @contextmanager
    def _call(
        tool: any, args: tuple[any, ...], kwargs: dict[str, any], partition: str
    ) -> Iterator[any];
}

def _freeze(value: any) -> any;
def _expand(templates: list[str], values: dict[str, any]) -> tuple[str, ...];

@contextmanager
def cached_call(
    tool: any, args: tuple[any, ...], kwargs: dict[str, any]
) -> Iterator[any];
