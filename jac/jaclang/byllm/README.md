<div align="center">
    <img src="https://byllm.jaseci.org/logo.png" height="150">

  [About byLLM] | [Quick Start & Tutorials] | [Full Reference] | [Research Paper]
</div>

[About byLLM]: https://www.byllm.ai
[Quick Start & Tutorials]: https://docs.jaseci.org/tutorials/ai/quickstart/
[Full Reference]: https://docs.jaseci.org/reference/plugins/byllm/
[Research Paper]: https://dl.acm.org/doi/10.1145/3763092

# byLLM : Prompt Less, Smile More!

[![PyPI version](https://img.shields.io/pypi/v/byllm.svg)](https://pypi.org/project/byllm/) [![PyPI downloads](https://img.shields.io/pypi/dm/byllm.svg)](https://pypi.org/project/byllm/) [![tests](https://github.com/jaseci-labs/jaseci/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/jaseci-labs/jaseci/actions/workflows/ci.yml) [![Discord](https://img.shields.io/badge/Discord-Join%20Server-blue?logo=discord)](https://discord.gg/6j3QNdtcN6)

byLLM is an innovative AI integration framework built for the Jaseci ecosystem, implementing the cutting-edge Meaning Typed Programming (MTP) paradigm. MTP revolutionizes AI integration by embedding prompt engineering directly into code semantics, making AI interactions more natural and maintainable. While primarily designed to complement the Jac programming language, byLLM also provides a powerful Python library interface.

Installation is simple via the Jac plugin installer:

```bash
jac install byllm
```

## Basic Example

Consider building an application that translates english to other languages using an LLM. This can be simply built as follows:

```python
def translate_to(language: str, phrase: str) -> str by llm();

with entry {
    output = translate_to(language="Welsh", phrase="Hello world");
    print(output);
}
```

`llm` is a **built-in** name -- no imports needed. By default it uses the model configured in your `jac.toml` (defaults to `gpt-4o-mini`). This simple piece of code replaces traditional prompt engineering without introducing additional complexity.

## Compiler-assisted tool caching

Caching is opt-in. Reuse a `ToolCache` across calls on the same environment and set a trusted read-access partition around the agent. The [inventory example](../../../inventory_agents/README.md) includes the agent declarations, benchmark and live entry points.

```jac
import from jaclang.byllm.lib { ToolCache, tool_effect, tool_location }

@tool_location("local")
@tool_effect("pure")
def double(n: int) -> int {
    return 2 * n;
}

def answer(question: str) -> str by llm(tools=[double]);

with entry {
    cache = ToolCache();
    with cache.scope("public-arithmetic") {
        print(answer("Use double to calculate twice 21."));
    }
    print(cache.metrics());
}
```

The compiler supplies `Tool.usage` for tools in literal lists. The runtime checks each call before invoking the tool. A hit reuses the result and builds a fresh reply with the current tool-call ID. Direct calls to ordinary functions outside byLLM bypass this hook.

- Use `@tool_effect("pure")` only for deterministic tools that depend exclusively on arguments. Declare every dependency of a deterministic lookup using `@tool_effect("read_only", reads=["stock:{warehouse}:{sku}"])`. Simple placeholders bind to argument names, including defaults. `normalize=` can canonicalize resource identifiers to match backend rules.
- Declare mutations with `@tool_effect("write", writes=["stock:{warehouse}:{sku}"])`. Writes always execute under normal operation. A write invalidates all matching entries across partitions, including after partial failures. Missing effects or unresolved writes invalidate everything. `strategy="clear_on_write"` clears all resources on every write.
- A cache key includes the actual callable, typed arguments, resolved dependencies and partition. Keep separate partitions for different data access. Derive them from the authenticated request including permission changes. The model must never select its own partition. Authorization stays with the application.
- The default limits are 512 entries and 1 MiB per serialized result. Only supported built-in values are stored. Cache hits return independent values. Errors and unvalidated reads are skipped. `metrics()` reports entries and event counts such as hits, misses, stores, stale results, bypasses and evictions. Unobserved counters are omitted.
- Track **every** mutation of shared state. Run all agents in a scope on the same cache or coordinate them as described below. A direct backend update can use `with cache.writing(("stock:north:A100",)) { ... }`. Commit changes before leaving the block. An overlapping read can observe an earlier value, but an outdated result cannot refill the cache. Detached background writes need their own tracking.

### Changes outside a single cache

For agents in different processes on one machine, construct each cache with `tracker=SQLiteToolVersions("/absolute/path/versions.db")` from `jaclang.byllm.lib`. Use one dedicated local database and the same resource names. Only versions and active writer markers are shared. A tracker outage bypasses reads and blocks mutations that cannot be registered. An abandoned writer leaves reuse disabled. After confirming the writer has stopped, its token in `tool_writers` can be retired with `tracker.finish_write(token)`.

Other local symbolic resources use cooperative counters by default. Reads with unknown location bypass caching. External APIs and dependencies prefixed with `api:`, `db:`, `sqlite:` or `file:` require a `version_of(resource)` callback. It must supply a reliable revision for each resource, such as an ETag or a committed row revision. Missing tokens or errors bypass caching. For authorized absolute file paths use `ToolCache(version_of=file_version)` from the same module. It checks file metadata and a content hash. Restrict paths to allowed files before validation. There is no automatic interception of arbitrary SQL, graph writes or network traffic.

## Power of Types with LLMs

Consider a program that detects the personality type of a historical figure from their name. This can be built in a way that LLM picks from an enum and the output strictly adheres to this type.

```python
enum Personality {
    INTROVERT, EXTROVERT, AMBIVERT
}

def get_personality(name: str) -> Personality by llm();

with entry {
    name = "Albert Einstein";
    result = get_personality(name);
    print(f"{result} personality detected for {name}");
}
```

> Similarly, custom types can be used as output types which force the LLM to adhere to the specified type and produce a valid result.

## Control! Control! Control!

Even if we are elimination prompt engineering entierly, we allow specific ways to enrich code semantics through **docstrings** and **semstrings**.

```python
"""Represents the personal record of a person"""
obj Person {
    has name: str;
    has dob: str;
    has ssn: str;
}

sem Person.name = "Full name of the person";
sem Person.dob = "Date of Birth";
sem Person.ssn = "Last four digits of the Social Security Number of a person";

"""Calculate eligibility for various services based on person's data."""
def check_eligibility(person: Person, service_type: str) -> bool by llm();

```

Docstrings naturally enhance the semantics of their associated code constructs, while the `sem` keyword provides an elegant way to enrich the meaning of class attributes and function arguments. Our research shows these concise semantic strings are more effective than traditional multi-line prompts.

## Configuration

### Project-wide Configuration (jac.toml)

Configure byLLM behavior globally using `jac.toml`:

```toml
[byllm]
system_prompt = "You are a helpful assistant..."

[byllm.model]
default_model = "gpt-4o-mini"

[byllm.call_params]
temperature = 0.7
```

This enables centralized control over:

- System prompts across all LLM calls
- Default model selection
- Common parameters like temperature

### Custom Model Endpoints

Connect to custom or self-hosted models:

```jac
import from jaclang.byllm.lib { Model }

glob llm = Model(
    model_name="custom-model",
    config={
        "api_base": "https://your-endpoint.com/v1/chat/completions",
        "api_key": "your_key",
        "http_client": True
    }
);
```

## How well does byLLM work?

byLLM is built using the underline priciple of Meaning Typed Programming and we shown our evaluation data compared with two such AI integration frameworks for python, such as DSPy and LMQL. We show significant performance gain against LMQL while allowing on par or better performance to DSPy, while reducing devloper complexity upto 10x.

**Full Documentation**: [Jac byLLM Documentation](https://www.jac-lang.org/learn/jac-byllm/with_llm/)

**Complete Examples**: [Jac Examples Gallery](https://docs.jaseci.org/tutorials/examples/)

**Research**: The research journey of MTP is available on [ACM Digital Library](https://dl.acm.org/doi/10.1145/3763092) and published at OOPSLA 2025.

## Quick Links

- [Getting Started Guide](https://www.jac-lang.org/learn/jac-byllm/quickstart/)
- [Jac Language Documentation](https://www.jac-lang.org/)
- [GitHub Repository](https://github.com/jaseci-labs/jaseci)

## Contributing

We welcome contributions to byLLM! Whether you're fixing bugs, improving documentation, or adding new features, your help is appreciated.

Areas we actively seek contributions:

- Bug fixes and improvements
- Documentation enhancements
- New examples and tutorials
- Test cases and benchmarks

Please see our [Contributing Guide](https://www.jac-lang.org/internals/contrib/) for detailed instructions.

If you find a bug or have a feature request, please [open an issue](https://github.com/jaseci-labs/jaseci/issues/new/choose).

## Community

Join our vibrant community:

- [Discord Server](https://discord.gg/6j3QNdtcN6) - Chat with the team and community

## License

This project is licensed under the MIT License.

### Third-Party Dependencies

byLLM integrates with various LLM providers (OpenAI, Anthropic, Google, etc.) through LiteLLM.

## Cite our research

> Jayanaka L. Dantanarayana, Yiping Kang, Kugesan Sivasothynathan, Christopher Clarke, Baichuan Li, Savini
Kashmira, Krisztian Flautner, Lingjia Tang, and Jason Mars. 2025. MTP: A Meaning-Typed Language Ab-
straction for AI-Integrated Programming. Proc. ACM Program. Lang. 9, OOPSLA2, Article 314 (October 2025),
29 pages. [https://doi.org/10.1145/3763092](https://dl.acm.org/doi/10.1145/3763092)

## Jaseci Contributors

<a href="https://github.com/jaseci-labs/jaseci/graphs/contributors">
  <img src="https://contrib.rocks/image?repo=jaseci-labs/jaseci" />
</a>
