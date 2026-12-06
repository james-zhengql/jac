impl tool_effect(kind: str, reads: list[str] | None = None,
                 writes: list[str] | None = None) -> any {
    if kind not in ("pure", "read_only", "write", "unknown") {
        raise ValueError("tool_effect expects pure, read_only, write, or unknown");
    }
    if kind == "read_only" and not reads {
        raise ValueError("read_only tools require explicit reads dependencies");
    }
    if kind == "write" and not writes {
        raise ValueError("write tools require explicit writes dependencies");
    }
    if kind == "pure" and (reads or writes) {
        raise ValueError("pure tools must not declare mutable resource dependencies");
    }
    def decorate(tool: any) -> any {
        return tool;
    }
    return decorate;
}

impl tool_location(location: str) -> any {
    if location not in ("local", "external_api") {
        raise ValueError("tool_location expects local or external_api");
    }
    def decorate(tool: any) -> any {
        return tool;
    }
    return decorate;
}
