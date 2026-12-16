"""Collect the tool registrations visible at by-LLM call sites."""

walker ToolUsagePass(TreePass) {
    static has contract: PassContract = PassContract(
        requires=(AnalysisFact.TYPE_OF, ),
        provides=(AnalysisFact.TOOL_USAGE, )
    );

    can enter_module with Module entry;
    can exit_ability with Ability exit;
    def _tool_list_argument(expr: Expr) -> Expr | None;
    def _imported_callable(expr: Expr) -> str;
    def _declared_location(target: Ability) -> ToolLocation;
    def _is_simple_expr(expr: Expr) -> bool;
    def _has_opaque_decorator(target: Ability | ImplDef) -> bool;
    def _infer_location(target: Ability, seen: set[int]) -> ToolLocation;
    def _call_location(call: FuncCall, seen: set[int]) -> ToolLocation;
    def _publish_usage(caller: Ability, tools: ListVal, start: int) -> None;
    def record_tool(caller: Ability, tool: Expr) -> None;
}
