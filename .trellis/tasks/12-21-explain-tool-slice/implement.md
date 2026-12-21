# Implement log · M1a 有界 tool 切片

- [x] `tools/readonly.py` / `tools/__init__.py`：lookup_formula + TOOL_SCHEMAS + execute_tool pipeline + ToolContext/ToolResult + openai_tool_definitions。
- [x] `llm/types.py`：ToolCall + LLMRequest tools/tool_choice + LLMResponse.tool_calls。
- [x] `llm/openai_compat.py`：supports_tools、tools payload、tool_calls 解析。
- [x] `llm/gateway.py`：emit_trace、complete trace 附 tool_calls 名。
- [x] `prompts/explain/tools.md` + `runtime/teaching/prompts.py`：工具策略 prompt（条件加载）。
- [x] `llm/explain_agent.py`：grounding 归一化匹配 + 确定性 fallback。
- [x] `llm/teacher.py`：explain_stream 有界 tool loop（max_steps=2、tool 1 次、fallback、summary）。
- [x] `llm/factory.py` / `llm/__init__.py`：透传 explain_tools/tool_context，导出 ToolCall。
- [x] `app/eval.py`：ScriptedProvider supports_tools、explain_tool_slice / live_explain_tool_slice、tool_slice metrics、CLI 摘要。
- [x] `evals/cases/tool_slice.yaml`：6 离线 + 1 live。
- [x] `tests/test_tool_slice.py`（19 tests）+ 更新 `tests/test_eval_runner.py`。
- [x] 文档：`docs/contracts.md` §11、`docs/teaching-graph.md`、`docs/eval.md`、`docs/llm-setup.md`、`prompts/README.md`。
- [x] 验证：targeted 101 OK；full 342 OK；offline eval 33/33；live tool case PASS。
