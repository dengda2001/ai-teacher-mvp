"""只读工具层（M1a 有界 tool 切片）。

所有工具都必须：
- 只读（不写 DB、不读题库答案/学生隐私）；
- 经过 `execute_tool` 统一管道：Trace → Allowlist → Schema → Timeout → Tool；
- 返回结构化 `ToolResult`，异常不逃逸。
"""
from .readonly import (
    DEFAULT_ALLOWLIST,
    DEFAULT_MAX_RESULTS,
    TOOL_REGISTRY,
    TOOL_SCHEMAS,
    ToolContext,
    ToolResult,
    execute_tool,
    lookup_formula,
    openai_tool_definitions,
)

__all__ = [
    "DEFAULT_ALLOWLIST",
    "DEFAULT_MAX_RESULTS",
    "TOOL_REGISTRY",
    "TOOL_SCHEMAS",
    "ToolContext",
    "ToolResult",
    "execute_tool",
    "lookup_formula",
    "openai_tool_definitions",
]
