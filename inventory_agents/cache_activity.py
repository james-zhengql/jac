"""Record cache events per tool call for the live inventory demos."""

from contextlib import contextmanager
from contextvars import ContextVar

from jaclang.byllm.tool_cache import ToolCache

_prompt_calls = ContextVar("inventory_prompt_cache_calls", default=None)
_tool_events = ContextVar("inventory_tool_cache_events", default=None)


class TracedToolCache(ToolCache):
    """Observe the normal cache path without changing its decisions."""

    @contextmanager
    def record_prompt(self):
        calls = []
        token = _prompt_calls.set(calls)
        try:
            yield calls
        finally:
            _prompt_calls.reset(token)

    @contextmanager
    def _call(self, tool, args, kwargs, partition):
        calls = _prompt_calls.get()
        events = []
        if calls is not None:
            calls.append((tool.get_name(), events))
        token = _tool_events.set(events if calls is not None else None)
        try:
            with super()._call(tool, args, kwargs, partition) as outcome:
                yield outcome
        finally:
            _tool_events.reset(token)

    def _count(self, name):
        super()._count(name)
        events = _tool_events.get()
        if events is not None:
            events.append(name)
