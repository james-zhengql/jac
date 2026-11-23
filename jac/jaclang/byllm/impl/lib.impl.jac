impl tool_location(location: str) -> any {
    if location not in ("local", "external_api") {
        raise ValueError("tool_location expects local or external_api");
    }
    def decorate(tool: any) -> any {
        return tool;
    }
    return decorate;
}
