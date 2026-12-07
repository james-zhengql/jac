glob `by = JacRuntime.`by,
     __all__ = [
         'by',
         'ByLLMError',
         'AuthenticationError',
         'RateLimitError',
         'ModelNotFoundError',
         'LLMTimeout',
         'OutputConversionError',
         'FinishToolError',
         'ConfigurationError',
         'McpError',
         'OutputTruncatedError',
         'McpClient',
         'McpTool',
         'Document',
         'Image',
         'IterationAction',
         'IterationContext',
         'Message',
         'MessageRole',
         'MockLLM',
         'MockToolCall',
         'MockRawResponse',
         'MockError',
         'Model',
         'ModelPool',
         'Decision',
         'SystemOneModel',
         'MockSystemOne',
         'MTIR',
         'MTRuntime',
         'StreamEvent',
         'Text',
         'Tool',
         'ToolCallResultMsg',
         'Video',
         'register_agent_callback',
         'register_llm_call_hook',
         'unregister_llm_call_hook',
         'dispatch_batch',
         'mark_serialize',
         'tool_location',
         'tool_effect'
     ];

"""Declare tool location for static analysis while preserving the callable."""
def:pub tool_location(location: str) -> any;

"""Declare the cache effect and resource dependencies of a byLLM tool.

Unknown/unannotated tools are never assumed safe for caching. Resource identifiers
are symbolic names (e.g. "file:{path}") that the runtime must interpret and version.
"""
def:pub tool_effect(kind: str, reads: list[str] | None = None,
                    writes: list[str] | None = None) -> any;
