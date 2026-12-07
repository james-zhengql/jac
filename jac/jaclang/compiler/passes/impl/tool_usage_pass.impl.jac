impl ToolUsagePass._tool_list_argument(expr: Expr) -> Expr | None {
    current = expr;
    while isinstance(current, AtomTrailer) {
        right = current.right;
        if isinstance(right, FuncCall) and right.params {
            current = right;
            break;
        }
        current = current.target;
    }
    if isinstance(current, FuncCall) {
        for param in current.params or [] {
            if isinstance(param, KWPair) and isinstance(param.key, Name)
                and param.key.value == 'tools' {
                return param.value;
            }
        }
    }
    return None;
}

impl ToolUsagePass.enter_module with Module entry {
    here.tool_usages = [];
}

impl ToolUsagePass.exit_ability with Ability exit {
    body = here.body;
    if not isinstance(body, Expr) {
        return;
    }
    tools = self._tool_list_argument(body);
    if isinstance(tools, (ListVal, TupleVal)) {
        start = len(self.module.tool_usages);
        for tool in tools.values {
            self.record_tool(here, tool);
        }
        if isinstance(tools, ListVal) {
            self._publish_usage(here, tools, start);
        }
    } elif tools is not None {
        self.module.tool_usages.append(
            ToolUsage(caller=here, expression=tools, dynamic_list=True)
        );
    }
}

impl ToolUsagePass._publish_usage(caller: Ability, tools: ListVal, start: int) -> None {
    program = self.ctx.program;
    if program is None {
        return;
    }
    info = program.mtir_map.get(mtir_scope_key(caller));
    if not isinstance(info, FunctionInfo) {
        return;
    }
    info.tool_usage = [];
    # A starred expression can change the runtime positions of later entries.
    for tool in tools.values {
        if isinstance(tool, UnaryExpr) and tool.op.name == Tok.STAR_MUL {
            return;
        }
    }
    for usage in self.module.tool_usages[start:] {
        target = usage.target;
        info.tool_usage.append(
            ToolUsageInfo(
                name=target.py_resolve_name(),
                semstr=usage.description,
                location=usage.location.value,
                location_source=usage.location_source.value,
                effect=usage.effect,
                reads=list(usage.reads),
                writes=list(usage.writes)
            ) if target is not None else None
        );
    }
}

impl ToolUsagePass.record_tool(caller: Ability, tool: Expr) -> None {
    ref = tool.right if isinstance(tool, AtomTrailer) and tool.is_attr else tool;
    target: (Ability | None) = None;
    description: (str | None) = None;
    if isinstance(ref, AstSymbolNode) {
        sym = ref.sym;
        if sym is not None {
            description = sym.semstr;
            decl = sym.decl.name_of;
            if isinstance(decl, Ability) {
                target = decl;
                description = description or decl.semstr;
                doc = decl.doc;
                if not description and doc is not None {
                    value = doc.lit_value;
                    if isinstance(value, str) {
                        description = value;
                    }
                }
            }
        }
    }
    usage = ToolUsage(caller=caller, expression=tool, target=target, description=description);
    if target is not None {
        usage.location = self._declared_location(target);
        if usage.location is not ToolLocation.UNKNOWN {
            usage.location_source = ToolLocationSource.AUTHOR_DECLARED;
        } else {
            usage.location = self._infer_location(target, set());
            if usage.location is not ToolLocation.UNKNOWN {
                usage.location_source = ToolLocationSource.INFERRED;
            }
        }
    }
    if target is not None {
        for decor in target.decorators or [] {
            if not isinstance(decor, FuncCall)
                or self._imported_callable(decor.target) != "jaclang.byllm.lib.tool_effect" {
                continue;
            }
            args = decor.params or [];
            if not args or not isinstance(args[0], (String, MultiString))
                or not self._is_simple_expr(args[0]) {
                break;
            }
            kind = args[0].lit_value;
            effect_reads: list[str] = [];
            effect_writes: list[str] = [];
            seen_fields: set[str] = set();
            valid = True;
            for arg in args[1:] {
                if not isinstance(arg, KWPair) or not isinstance(arg.key, Name)
                    or not isinstance(arg.value, (ListVal, TupleVal)) {
                    valid = False;
                    break;
                }
                field = arg.key.value;
                if field not in ("reads", "writes") or field in seen_fields {
                    valid = False;
                    break;
                }
                seen_fields.add(field);
                resources: list[str] = [];
                for item in arg.value.values {
                    if not isinstance(item, (String, MultiString))
                        or not self._is_simple_expr(item) {
                        valid = False;
                        break;
                    }
                    value = item.lit_value;
                    if not isinstance(value, str) or not value {
                        valid = False;
                        break;
                    }
                    resources.append(value);
                }
                if not valid {
                    break;
                }
                if field == "reads" {
                    effect_reads = resources;
                } else {
                    effect_writes = resources;
                }
            }
            if valid {
                if kind == "pure" and not effect_reads and not effect_writes {
                    usage.effect = "pure";
                } elif kind == "read_only" and effect_reads and not effect_writes {
                    usage.effect = "read_only";
                    usage.reads = effect_reads;
                } elif kind == "write" and effect_writes {
                    usage.effect = "write";
                    usage.reads = effect_reads;
                    usage.writes = effect_writes;
                }
            }
            break;
        }
    }
    self.module.tool_usages.append(usage);
}

impl ToolUsagePass._imported_callable(expr: Expr) -> str {
    if isinstance(expr, AtomTrailer) and expr.is_attr and isinstance(expr.right, Name) {
        module_name = imported_module_name(expr.target);
        if module_name {
            return module_name + "." + expr.right.value;
        }
    }
    sym = expr.sym_tab.lookup(expr.value) if isinstance(expr, Name) else None;
    if sym is None {
        sym = resolve_expr_symbol(expr);
    }
    if sym is not None {
        for origin in import_chain_of(sym) {
            item = origin.decl.parent;
            if isinstance(item, ModuleItem) and isinstance(item.parent, Import) {
                source = item.parent.from_loc;
                if source is not None and isinstance(item.name, Name) {
                    return source.dot_path_str + "." + item.name.value;
                }
            }
        }
    }
    return "";
}

impl ToolUsagePass._declared_location(target: Ability) -> ToolLocation {
    for decor in target.decorators or [] {
        if not isinstance(decor, FuncCall)
            or self._imported_callable(decor.target) != "jaclang.byllm.lib.tool_location" {
            continue;
        }
        args = decor.params or [];
        if len(args) != 1 {
            continue;
        }
        arg = args[0];
        if isinstance(arg, (String, MultiString)) and self._is_simple_expr(arg) {
            value = arg.lit_value;
            if value == "local" {
                return ToolLocation.LOCAL;
            }
            if value == "external_api" {
                return ToolLocation.EXTERNAL_API;
            }
        }
    }
    return ToolLocation.UNKNOWN;
}

impl ToolUsagePass._call_location(call: FuncCall, seen: set[int]) -> ToolLocation {
    api = self._imported_callable(call.target);
    if api in (
        "urllib.request.urlopen",
        "requests.request", "requests.get", "requests.post", "requests.put",
        "requests.patch", "requests.delete", "requests.head", "requests.options",
        "httpx.request", "httpx.get", "httpx.post", "httpx.put",
        "httpx.patch", "httpx.delete", "httpx.head", "httpx.options"
    ) {
        return ToolLocation.EXTERNAL_API;
    }
    # A member reference can dispatch to an override at runtime.
    if isinstance(call.target, Name) {
        callee = resolved_callee(call);
        if callee is not None {
            declared = self._declared_location(callee);
            if declared is not ToolLocation.UNKNOWN {
                return declared;
            }
            return self._infer_location(callee, seen);
        }
    }
    return ToolLocation.UNKNOWN;
}

# Operations outside this subset can dispatch implicitly (for example, properties
# and overloaded operators). Keep their location unknown without a declaration.
impl ToolUsagePass._is_simple_expr(expr: Expr) -> bool {
    if isinstance(expr, (Literal, Name)) {
        return True;
    }
    if isinstance(expr, MultiString) {
        return all(isinstance(part, String) for part in expr.strings);
    }
    if isinstance(expr, FuncCall) and isinstance(expr.target, Name) {
        for arg in expr.params or [] {
            value = arg.value if isinstance(arg, KWPair) else arg;
            if not self._is_simple_expr(value) {
                return False;
            }
        }
        return True;
    }
    if isinstance(expr, BinaryExpr) and isinstance(expr.op, Token)
        and expr.op.name in (Tok.PLUS, Tok.MINUS, Tok.STAR_MUL, Tok.DIV) {
        left_type = expr.left.type;
        right_type = expr.right.type;
        return (
            isinstance(left_type, ClassType)
            and left_type.is_builtin(["int", "float"])
            and isinstance(right_type, ClassType)
            and right_type.is_builtin(["int", "float"])
            and self._is_simple_expr(expr.left)
            and self._is_simple_expr(expr.right)
        );
    }
    return False;
}

impl ToolUsagePass._has_opaque_decorator(target: Ability | ImplDef) -> bool {
    for decor in target.decorators or [] {
        if not isinstance(decor, FuncCall)
            or self._imported_callable(decor.target) != "jaclang.byllm.lib.tool_effect" {
            return True;
        }
    }
    return False;
}

impl ToolUsagePass._infer_location(target: Ability, seen: set[int]) -> ToolLocation {
    if id(target) in seen {
        return ToolLocation.UNKNOWN;
    }
    body = target.body;
    container = body if isinstance(body, ImplDef) else target;
    if isinstance(body, ImplDef) {
        body = body.body;
    }
    owner = target.find_parent_of_type(Module);
    if owner is None or owner.is_raised_from_py or owner.stub_only
        or self._has_opaque_decorator(target)
        or (isinstance(container, ImplDef) and self._has_opaque_decorator(container))
        or body is None or isinstance(body, UniNode) {
        return ToolLocation.UNKNOWN;
    }

    seen.add(id(target));
    all_local = True;
    try {
        calls: list[FuncCall] = [];
        for stmt in body {
            if stmt.ct_pruned {
                continue;
            }
            if not isinstance(stmt, ReturnStmt)
                or (stmt.expr is not None and not self._is_simple_expr(stmt.expr)) {
                all_local = False;
            }
            calls.extend(stmt.get_all_sub_nodes(FuncCall));
        }
        for call in calls {
            if (
                call.find_parent_of_type(Ability) is not container
                and call.find_parent_of_type(ImplDef) is not container
            ) {
                continue;
            }
            location = self._call_location(call, seen);
            if location is ToolLocation.EXTERNAL_API {
                return location;
            }
            if location is ToolLocation.UNKNOWN {
                all_local = False;
            }
        }
        return ToolLocation.LOCAL if all_local else ToolLocation.UNKNOWN;
    } finally {
        seen.remove(id(target));
    }
}
