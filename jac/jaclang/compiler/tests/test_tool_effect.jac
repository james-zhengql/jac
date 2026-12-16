"""Compiler effects are conservative facts about registered byLLM tools.

These tests do not call an LLM or execute a caching runtime.
"""
import os;
import from tempfile { TemporaryDirectory }

test "effect declarations attach resource metadata to registered tools" {
    with TemporaryDirectory() as temp_dir {
        program = JacProgram();
        path = os.path.join(temp_dir, "effects.jac");
        module = program.parse_str(
            """import from jaclang.byllm.lib { tool_effect as cache_effect }
import from urllib.request { urlopen as fetch }
@cache_effect("pure")
def add(a: int, b: int) -> int { return a + b; }
@cache_effect("read_only", reads=["inventory:{item}"])
def get_inventory(item: str) -> any { return fetch(item); }
@cache_effect("write", reads=["inventory:{item}"], writes=["inventory:{item}"])
def set_inventory(item: str, value: int) -> int { return value; }
def unknown_tool() -> str { return "unknown"; }
glob model: any = None;
def ask() -> str by model(tools=[add, get_inventory, set_inventory, unknown_tool]);
""",
            path
        );
        assert require(
            program, module, CompilationProduct.IR, request=ProductRequest(gen_mtir=True)
        );
        assert require(program, module, CompilationProduct.ANALYSIS);
        usages = module.tool_usages;
        assert len(usages) == 4;
        assert usages[0].location.value == "local";
        assert usages[0].location_source.value == "inferred";
        assert usages[1].location.value == "external_api";
        assert usages[1].location_source.value == "inferred";
        assert [(usage.effect, usage.reads, usage.writes) for usage in usages] == [
            ("pure", [], []),
            ("read_only", ["inventory:{item}"], []),
            ("write", ["inventory:{item}"], ["inventory:{item}"]),
            ("unknown", [], [])
        ];

        entries = info_graph_from_json(info_graph_to_json(program.mtir_map));
        caller_info = next(info for info in entries.values() if info.name == "ask");
        assert isinstance(caller_info, FunctionInfo);
        def ask() -> str { return ""; }
        def add(a: int, b: int) -> int { return a + b; }
        def get_inventory(item: str) -> int { return 1; }
        def set_inventory(item: str, value: int) -> int { return value; }
        def replaced() -> str { return "replacement"; }
        runtime = MTIR(
            ask, {}, {"tools": [add, get_inventory, set_inventory, replaced]}, caller_info
        ).runtime;
        read_tool = runtime.get_tool("get_inventory");
        assert isinstance(read_tool, Tool);
        read_usage = read_tool.usage;
        assert read_usage is not None;
        assert read_usage.effect == "read_only";
        assert read_usage.location == "external_api";
        assert read_usage.location_source == "inferred";
        assert read_usage.reads == ["inventory:{item}"];
        write_tool = runtime.get_tool("set_inventory");
        assert isinstance(write_tool, Tool);
        write_usage = write_tool.usage;
        assert write_usage is not None and write_usage.writes == ["inventory:{item}"];
        replacement = runtime.get_tool("replaced");
        assert isinstance(replacement, Tool) and replacement.usage is None;
    }
}

test "invalid or dynamic effect declarations fail closed" {
    with TemporaryDirectory() as temp_dir {
        program = JacProgram();
        path = os.path.join(temp_dir, "invalid_effects.jac");
        module = program.parse_str(
            """import from jaclang.byllm.lib { tool_effect }
@tool_effect("read_only")
def no_dependency() -> int { return 1; }
@tool_effect("pure", writes=["inventory"])
def contradictory() -> int { return 2; }
def no_annotation() -> int { return 3; }
glob model: any = None;
def ask() -> str by model(tools=[no_dependency, contradictory, no_annotation]);
""",
            path
        );
        assert require(program, module, CompilationProduct.IR);
        assert require(program, module, CompilationProduct.ANALYSIS);
        assert [u.effect for u in module.tool_usages] == [
            "unknown", "unknown", "unknown"
        ];
    }
}
