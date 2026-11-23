"""Tool usage facts describe registrations without running the model."""

import os;
import from tempfile { TemporaryDirectory }

test "analysis records literal tools and dynamic tool lists" {
    with TemporaryDirectory() as temp_dir {
        program = JacProgram();
        path = os.path.join(temp_dir, "tool_usage.jac");
        module = program.parse_str(
            """def lookup() -> str { return "found"; }
sem lookup = "Look up a record.";
glob model: any = None;
glob available: any = [lookup];
def ask() -> str by model(tools=[lookup]);
def ask_dynamic() -> str by model(tools=available);
def ask_direct() -> str by model();
obj Service {
    def lookup() -> str { return "service"; }
    def ask_method() -> str by model(tools=[self.lookup]);
}
sem Service.lookup = "Look up a service record.";
""",
            path
        );

        assert require(program, module, CompilationProduct.IR);
        assert require(program, module, CompilationProduct.ANALYSIS);
        assert program.analysis.provides(module, AnalysisFact.TOOL_USAGE);
        usages = {usage.caller.py_resolve_name(): usage for usage in module.tool_usages};
        assert set(usages) == {"ask", "ask_dynamic", "ask_method"};
        literal = usages["ask"];
        target = literal.target;
        assert target is not None;
        assert target.py_resolve_name() == "lookup";
        assert literal.description == "Look up a record.";
        assert not literal.dynamic_list;
        assert literal.location.value == "local";
        assert literal.location_source.value == "inferred";
        method = usages["ask_method"];
        method_target = method.target;
        assert method_target is not None;
        assert method_target.is_method;
        assert method.description == "Look up a service record.";
        assert usages["ask_dynamic"].dynamic_list;
        assert usages["ask_dynamic"].target is None;
    }
}

test "tool location follows helpers and preserves author declarations" {
    with TemporaryDirectory() as temp_dir {
        program = JacProgram();
        path = os.path.join(temp_dir, "tool_locations.jac");
        module = program.parse_str(
            """import from urllib.request { urlopen as fetch }
import from jaclang.byllm.lib { tool_location as runs_at }
def network_helper(url: str) -> any { return fetch(url); }
def load(url: str) -> any { return network_helper(url); }
def decrement(value: int) -> int { return value - 1; }
def local_tool(value: int) -> int { return decrement(value); }
glob callback: any = None;
def opaque() -> any { return callback(); }
@runs_at("external_api")
def declared() -> any { return callback(); }
glob model: any = None;
def ask() -> str by model(tools=[load, local_tool, opaque, declared]);
""",
            path
        );
        assert require(program, module, CompilationProduct.IR);
        assert require(program, module, CompilationProduct.ANALYSIS);
        locations = [
            (usage.location.value, usage.location_source.value)
            for usage in module.tool_usages
        ];
        assert locations == [
            ("external_api", "inferred"),
            ("local", "inferred"),
            ("unknown", "unknown"),
            ("external_api", "author_declared")
        ] , repr(locations);
    }
}
