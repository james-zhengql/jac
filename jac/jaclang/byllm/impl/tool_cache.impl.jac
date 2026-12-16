impl ToolCache.postinit -> None {
    if self.strategy not in ("dependency_aware", "clear_on_write") {
        raise ValueError("Expected dependency_aware or clear_on_write");
    }
    if self.max_entries < 1 or self.max_entry_bytes < 1 {
        raise ValueError("Cache limits must be positive");
    }
    self._lock = threading.RLock();
    self._entries = OrderedDict();
}

impl ToolCache.scope(partition: str) -> Iterator[None] {
    if type(partition) is not str or not partition.strip() {
        raise ValueError("A trusted cache partition is required");
    }
    token = _active_cache.set((self, partition));
    try {
        yield ;
    } finally {
        _active_cache.reset(token);
    }
}

impl ToolCache.metrics -> dict[str, int] {
    with self._lock {
        return {** self._stats, "entries": len(self._entries)};
    }
}

impl ToolCache._count(name: str) -> None {
    with self._lock {
        self._stats[name] = self._stats.get(name, 0) + 1;
    }
}

impl ToolCache.clear -> None {
    with self._lock {
        self._epoch += 1;
        self._versions.clear();
        self._entries.clear();
    }
}

impl ToolCache._advance(resources: tuple[str, ...]) -> None {
    if self.strategy == "clear_on_write" or "*" in resources {
        self.clear();
        return;
    }
    for resource in resources {
        self._versions[resource] = self._versions.get(resource, 0) + 1;
    }

    if len(self._versions) > self.max_entries * 2 {
        self.clear();
    }
}

impl ToolCache.writing(resources: tuple[str, ...]) -> Iterator[None] {
    changed = tuple(resources) or ("*", );
    if any(type(r) is not str or not r.strip() for r in changed) {
        raise ValueError("Write dependencies must be named resources");
    }
    remote = self.tracker.begin_write(changed) if self.tracker is not None else None;
    with self._lock {
        self._writers += 1;
        self._advance(changed);
    }
    try {
        yield ;
    } finally {
        with self._lock {
            self._advance(changed);
            self._writers -= 1;
        }
        if self.tracker is not None {
            self.tracker.finish_write(remote);
        }
    }
}

impl ToolCache._local(resources: tuple[str, ...]) -> tuple[any, ...] | None {
    if self._writers {
        return None;
    }
    return (self._epoch, tuple(self._versions.get(r, 0) for r in resources));
}

impl ToolCache._snapshot(resources: tuple[str, ...]) -> tuple[any, ...] | None {
    with self._lock {
        local = self._local(resources);
        if local is None {
            return None;
        }
    }
    try {
        shared: any = None;
        if self.tracker is not None {
            watch = ("*", ) if self.strategy == "clear_on_write" else resources;
            shared = self.tracker.snapshot(watch);
            if shared is None or getattr(shared, "busy", False) {
                return None;
            }
        }
        tokens: list[any] = [];
        if self.version_of is not None {
            for resource in resources {
                token = self.version_of(resource);
                if token is None or token == "" {
                    return None;
                }
                tokens.append(_freeze(token));
            }
        }
        return (local, shared, tuple(tokens));
    } except Exception {
        return None;
    }
}

impl _freeze(value: any) -> any {
    kind = type(value);
    if value is None or kind in (bool, int, str, bytes) {
        return (kind, value);
    }
    if kind is float and math.isfinite(value) {
        return (kind, value.hex());
    }
    if kind in (list, tuple) {
        return (kind, tuple(_freeze(v) for v in value));
    }
    if kind is dict {
        return (kind, tuple((_freeze(k), _freeze(v)) for (k, v) in value.items()));
    }
    raise ValueError("Unsupported cache value");
}

impl _expand(templates: list[str], values: dict[str, any]) -> tuple[str, ...] {
    resources: set[str] = set();
    for template in templates {
        if type(template) is not str or not template.strip() {
            raise ValueError("Missing dependency name");
        }
        pieces: list[str] = [];
        for (literal, field, spec, conversion) in Formatter().parse(template) {
            pieces.append(literal);
            if field is not None {
                if not field.isidentifier()
                    or spec
                    or conversion
                    or field not in values {
                    raise ValueError("Unresolved tool dependency");
                }
                value = values[field];
                if type(value) not in (str, int, bool) {
                    raise ValueError("Expected a scalar resource identifier");
                }
                pieces.append(str(value));
            }
        }
        resource = "".join(pieces);
        if not resource.strip() {
            raise ValueError("Empty resource");
        }
        resources.add(resource);
    }
    return tuple(sorted(resources));
}

impl ToolCache._plan(
    tool: any, args: tuple[any, ...], kwargs: dict[str, any], partition: str
) -> tuple[any, ...] {
    usage = tool?.usage;
    if usage is None or usage.name != tool.get_name() {
        return (None, (), ("*", ));
    }
    effect = usage.effect;
    if effect not in ("pure", "read_only", "write") {
        return (None, (), ("*", ));
    }
    try {
        bound = inspect.signature(tool.func).bind(*args, **kwargs);
        bound.apply_defaults();
        values = bound.arguments;
        ids = self.normalize(dict(values)) if self.normalize is not None else values;
        if effect == "write" or usage.writes {
            return (None, (), _expand(usage.writes, ids) or ("*", ));
        }
        if (effect == "pure" and usage.reads)
            or (effect == "read_only" and not usage.reads) {
            return (None, (), ());
        }
        reads = _expand(usage.reads, ids);
        if "*" in reads or usage.location not in ("local", "external_api") {
            return (None, (), ());
        }
        external = usage.location == "external_api"
            or any(r.startswith(("file:", "api:", "db:", "sqlite:")) for r in reads);
        if external and (not reads or self.version_of is None) {
            return (None, (), ());
        }
        key = (partition, id(tool.func), _freeze(values), reads);
        return (key, reads, ());
    } except Exception {
        return (None, (), ("*", ) if effect == "write" or usage.writes else ());
    }
}

impl ToolCache._call(
    tool: any, args: tuple[any, ...], kwargs: dict[str, any], partition: str
) -> Iterator[any] {
    (key, reads, writes) = self._plan(tool, args, kwargs, partition);
    if writes {
        self._count("writes" if writes != ("*", ) else "unknown");
        with self.writing(writes) {
            yield None;
        }
        return;
    }
    before = self._snapshot(reads) if key is not None else None;
    if before is None {
        self._count("bypasses");
        yield None;
        return;
    }
    call = _Result();
    with self._lock {
        saved = self._entries.get(key) if self._local(reads) == before[0] else None;
        if saved is not None {
            if saved.func is tool.func and saved.versions == before {
                self._entries.move_to_end(key);
                self._count("hits");
                call.hit = True;
                call.value = marshal.loads(saved.payload);
            } else {
                self._entries.pop(key);
                self._count("stale");
            }
        }
    }
    if call.hit {
        yield call;
        return;
    }
    self._count("misses");

    yield call;
    try {
        _freeze(call.value);
        payload = marshal.dumps(call.value);
        if len(payload) > self.max_entry_bytes {
            self._count("oversize");
            return;
        }
    } except (ValueError, TypeError, RecursionError, OverflowError) {
        self._count("unsupported");
        return;
    }
    after = self._snapshot(reads);
    with self._lock {
        if after != before or self._local(reads) != before[0] {
            self._count("discarded");
            return;
        }
        self._entries[key] = _Entry(tool.func, before, payload);
        self._entries.move_to_end(key);
        if len(self._entries) > self.max_entries {
            self._entries.popitem(last=False);
            self._count("evictions");
        }
        self._count("stores");
    }
}

impl cached_call(
    tool: any, args: tuple[any, ...], kwargs: dict[str, any]
) -> Iterator[any] {
    active = _active_cache.get();
    if active is None {
        yield None;
        return;
    }
    (cache, partition) = active;
    with cache._call(tool, args, kwargs, partition) as call {
        yield call;
    }
}
