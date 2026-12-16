"""Integration tests at the same ToolCall boundary used by the agent loop."""

import asyncio;
import threading;
import from pathlib { Path }
import from types { SimpleNamespace }
import from tempfile { TemporaryDirectory }
import from jaclang.byllm.lib {
    ToolCache,
    McpTool,
    SQLiteToolVersions,
    file_version,
    dispatch_batch
}
import from jaclang.byllm.types { Tool, ToolCall }
import from jaclang.runtime.semantic { ToolUsageInfo }


def _tool(
    func: any,
    effect: str,
    reads: list[str] | None = None,
    writes: list[str] | None = None,
    location: str = "local"
) -> Tool {
    return Tool(
        func,
        usage=ToolUsageInfo(
            name=func.__name__,
            semstr=None,
            effect=effect,
            reads=reads or [],
            writes=writes or [],
            location=location
        )
    );
}


def _run(tool: Tool, args: dict[str, any], call_id: str = "test") -> any {
    tc = ToolCall(call_id=call_id, tool=tool, args=args);
    return list(dispatch_batch([tc]))[0][1];
}


test "opt in per access group, bind defaults and preserve each reply ID" {
    calls: list[str] = [];
    def read(item: str = "A") -> str {
        calls.append(item);
        return item;
    }
    tool = _tool(read, "read_only", ["row:{item}"]);
    cache = ToolCache();
    _run(tool, {});
    _run(tool, {});
    with cache.scope("alice") {
        assert _run(tool, {}, "one").content == "A";
        msg = _run(tool, {"item": "A"}, "two");
        assert msg.tool_call_id == "two" and msg.name == "read" and msg.content == "A";
        with cache.scope("bob") {
            _run(tool, {});
        }
        _run(tool, {});
    }
    assert len(calls) == 4;
    assert cache.metrics()["hits"] == 2;
}


test "unrelated writes survive and all read dependencies participate" {
    state = {"a": 1, "b": 2};
    def total -> int {
        return state["a"] + state["b"];
    }
    def change(item: str) -> int {
        state[item] = state.get(item, 0) + 1;
        return state[item];
    }
    reader = _tool(total, "read_only", ["row:a", "row:b"]);
    writer = _tool(change, "write", writes=["row:{item}"]);
    cache = ToolCache();
    with cache.scope("shared") {
        assert reader() == 3;
        assert writer(item="c") == 1;
        assert reader() == 3;
        assert writer(item="b") == 3;
        assert writer(item="b") == 4;
        assert reader() == 5;
    }
    assert cache.metrics()["hits"] == 1;
    assert cache.metrics()["writes"] == 3;
}


test "missing effects, invalid placeholders and failed writes cannot leave stale reads" {
    state = [0];
    def read -> int {
        return state[0];
    }
    def write -> int {
        state[0] += 1;
        return state[0];
    }
    def partial -> str {
        state[0] += 1;
        raise ValueError("after mutation");
    }
    reader = _tool(read, "read_only", ["row:a"]);
    bad = _tool(read, "read_only", ["row:{missing}"]);
    cache = ToolCache();
    with cache.scope("demo") {
        assert reader() == 0;
        assert Tool(write)() == 1;
        assert reader() == 1;
        assert _tool(write, "write", writes=["row:{missing}"])() == 2;
        assert reader() == 2;
        assert bad() == 2;
        assert bad() == 2;
        assert "after mutation" in _tool(partial, "write", writes=["row:a"])();
        assert reader() == 3;
    }
    assert cache.metrics()["unknown"] == 2;
    assert cache.metrics()["bypasses"] == 2;
}


test "bounded cache isolates mutable values and never stores failures" {
    calls: list[str] = [];
    def read(item: str) -> list[str] {
        calls.append(item);
        if item == "fail" {
            raise ValueError("expected failure");
        }
        return [item];
    }
    tool = _tool(read, "pure");
    cache = ToolCache(max_entries=1);
    with cache.scope("demo") {
        first = tool(item="a");
        first.append("changed");
        assert tool(item="a") == ["a"];
        assert tool(item="b") == ["b"];
        assert tool(item="a") == ["a"];
        assert "expected failure" in tool(item="fail");
        assert "expected failure" in tool(item="fail");
    }
    assert calls == ["a", "b", "a", "fail", "fail"];
    assert cache.metrics()["evictions"] == 2;
}


test "external reads require a working validator" {
    state = ["v1"];
    def read -> str {
        return state[0];
    }
    def version(resource: str) -> str | None {
        return state[0] if state[0] else None;
    }
    tool = _tool(read, "read_only", ["api:data"], location="external_api");
    cache = ToolCache();
    with cache.scope("demo") {
        tool();
        tool();
    }
    assert cache.metrics()["bypasses"] == 2;
    checked = ToolCache(version_of=version);
    with checked.scope("demo") {
        assert tool() == "v1";
        assert tool() == "v1";
        state[0] = "v2";
        assert tool() == "v2";
        state[0] = "";
        assert tool() == "";
    }
    assert checked.metrics()["hits"] == 1;
    assert checked.metrics()["bypasses"] == 1;
}


test "async dispatcher shares scoped entries and keeps per-call IDs" {
    calls = [];
    async def read(item: str) -> str {
        await asyncio.sleep(0);
        calls.append(item);
        return item;
    }
    tool = _tool(read, "pure");
    cache = ToolCache();
    with cache.scope("demo") {
        assert _run(tool, {"item": "a"}, "first").content == "a";
        batch = [
            ToolCall(call_id=key, tool=tool, args={"item": "a"})
            for key in ["second", "third"]
        ];
        results = list(dispatch_batch(batch));
        assert {r[1].tool_call_id for r in results} == {"second", "third"};
        assert all(r[1].content == "a" for r in results);
    }
    assert calls == ["a"];
    assert cache.metrics()["hits"] == 2;
}


test "a slow read cannot repopulate after another agent writes" {
    started = threading.Event();
    release = threading.Event();
    state = [10];
    cache = ToolCache();
    def read -> int {
        value = state[0];
        started.set();
        assert release.wait(5);
        return value;
    }
    def write -> int {
        state[0] = 7;
        return state[0];
    }
    reader = _tool(read, "read_only", ["row"]);
    writer = _tool(write, "write", writes=["row"]);
    def worker {
        with cache.scope("inquiry") {
            reader();
        }
    }
    thread = threading.Thread(target=worker);
    thread.start();
    try {
        assert started.wait(5);
        with cache.scope("order") {
            assert writer() == 7;
        }
    } finally {
        release.set();
        thread.join(5);
    }
    assert not thread.is_alive();
    assert cache.metrics()["discarded"] == 1;
    assert cache.metrics()["entries"] == 0;
    with cache.scope("inquiry") {
        assert reader() == 7;
    }
}

test "separate agents share versions and respect active writers" {
    state = [10];
    def read -> int {
        return state[0];
    }
    def update(item: str) -> int {
        if item == "a" {
            state[0] -= 1;
        }
        return state[0];
    }
    with TemporaryDirectory() as folder {
        db = str(Path(folder) / "versions.db");
        first = ToolCache(tracker=SQLiteToolVersions(db));
        second = ToolCache(tracker=SQLiteToolVersions(db));
        reader = _tool(read, "read_only", ["row:a"]);
        writer = _tool(update, "write", writes=["row:{item}"]);
        with first.scope("inquiry") {
            assert reader() == 10;
            with second.scope("order") {
                writer(item="b");
            }
            assert reader() == 10;
            with second.scope("order") {
                writer(item="a");
            }
            assert reader() == 9;
            # A cooperative writer outside the model brackets the change too.
            with second.writing(("row:a", )) {
                state[0] = 8;
                assert reader() == 8;
                state[0] = 7;
            }
            assert reader() == 7;
            with second.scope("order") {
                Tool(update)(item="a");
            }
            assert reader() == 6;
        }
        assert first.metrics()["hits"] == 1;
        assert first.metrics()["bypasses"] == 1;
        assert first.metrics()["stale"] == 3;
    }
}


test "file edits outside the tool are visible and missing versions bypass" {
    with TemporaryDirectory() as folder {
        path = Path(folder) / "inventory.txt";
        path.write_text("12");
        def read(filename: str) -> str {
            return Path(filename).read_text();
        }
        tool = _tool(read, "read_only", ["file:{filename}"]);
        cache = ToolCache(version_of=file_version);
        with cache.scope("files") {
            assert tool(filename=str(path)) == "12";
            assert tool(filename=str(path)) == "12";
            path.write_text("10");
            assert tool(filename=str(path)) == "10";
            path.unlink();
            assert "Tool error" in tool(filename=str(path));
        }
        assert cache.metrics()["hits"] == 1;
        assert cache.metrics()["bypasses"] == 1;
    }
}


test "unsupported keys, opaque reads and oversized values bypass reuse" {
    calls: list[any] = [];
    def read(item: any) -> str {
        calls.append(item);
        return str(item);
    }
    tool = _tool(read, "pure");
    opaque = _tool(read, "read_only", ["data"], location="unknown");
    cache = ToolCache(max_entry_bytes=20);
    with cache.scope("test") {
        assert tool(item=1) == "1";
        assert tool(item=True) == "True";
        assert tool(item=1) == "1";
        opaque(item=1);
        tool(item={1, 2});
        tool(item="x" * 100);
        tool(item="x" * 100);
    }
    assert len(calls) == 6;
    assert cache.metrics()["hits"] == 1;
    assert cache.metrics()["oversize"] == 2;
    assert cache.metrics()["bypasses"] == 2;
}

test "an opaque MCP operation still runs and invalidates cached reads" {
    state = [1];
    def lookup -> int {
        return state[0];
    }
    def mutate(name: str, arguments: dict[str, any]) -> str {
        state[0] += 1;
        return "ok";
    }
    client: any = SimpleNamespace(call_tool=mutate);
    opaque = McpTool(name="update", description="", input_schema={}, _client=client);
    reader = _tool(lookup, "read_only", ["stock"]);
    cache = ToolCache();
    with cache.scope("test") {
        assert reader() == 1;
        batch = [
            ToolCall(call_id="mutate", tool=opaque, args={}),
            ToolCall(call_id="read", tool=reader, args={})
        ];
        assert [r[1].content for r in dispatch_batch(batch)] == ["ok", "2"];
        assert reader() == 2;
    }
    assert cache.metrics()["unknown"] == 1;
    assert cache.metrics()["hits"] == 1;
}


test "async cancellation after a partial write leaves the next lookup fresh" {
    state = [1];
    def lookup -> int {
        return state[0];
    }
    async def mutate -> str {
        state[0] = 2;
        await asyncio.sleep(5);
        return "ok";
    }
    reader = _tool(lookup, "read_only", ["stock"]);
    writer = _tool(mutate, "write", writes=["stock"]);
    writer.timeout_sec = 0.05;
    cache = ToolCache();
    with cache.scope("test") {
        assert reader() == 1;
        assert "timed out" in _run(writer, {}).content;
        assert reader() == 2;
        assert reader() == 2;
    }
    assert cache.metrics()["hits"] == 1;
}
