# M1a 有界 tool 切片：lookup_formula + 5 条工具选择 eval

## Goal

实现 explain 内有界 tool 切片：只读 lookup_formula（trace→allowlist→schema→timeout→tool）、max_steps=2、模型决定是否查公式、grounding/fallback；新增 ≥5 条工具选择 eval 与指标（选择正确率/groundedness/fallback 率），同步文档与测试。不改变主图节点与既有 Teacher 签名。

## Requirements

- `tools/__init__.py` + `tools/readonly.py`：
  - `lookup_formula(topic)` 只读 SQLite `equation` + `knowledge_point`（formula-sheet 优先），不读 item/answer/学生数据；支持 repos/db_path/conn/材料 fallback；返回结构化公式结果并限制条数。
  - `execute_tool(name, args, ctx, *, allowlist, timeout_s, ...)` 管道 Trace → Allowlist → Schema → Timeout → Tool；失败返回 `ToolResult` error_code（`tool_denied`/`invalid_args`/`timeout`/`tool_error`），异常不逃逸，trace 不记录原文/PII/答案。
- `llm/openai_compat.py` + `llm/gateway.py` + `llm/types.py`：支持 OpenAI `tools`/`tool_choice` 请求与 `tool_calls` 解析；不改无 tools 的旧行为；provider 声明 `supports_tools=True`。
- `prompts/explain/tools.md` + `runtime/teaching/prompts.py`：工具策略只在启用时加载；不内联 prompt。
- `llm/teacher.py` + `llm/explain_agent.py`：`explain_stream` 有界循环（最多 2 步、最多 1 次工具调用）；模型决定是否调用；工具失败/拒绝/超时/异常时继续或降级；grounding 检查材料+工具公式，编造公式 fallback；trace 事件 `tool_call`/`tool_result`/`tool_denied`/`tool_error`/`explain_tool_summary`；`LLM_EXPLAIN_TOOLS=0` 可关闭；provider 不支持时自动走原路径。
- `evals/cases/tool_slice.yaml` + `app/eval.py`：6 条离线工具选择/grounding/fallback 案例 + 1 条可选 live；summary 增加 `tool_slice` 指标（工具选择正确率、groundedness、fallback 率、steps）。
- `tests/test_tool_slice.py` + 更新 `tests/test_eval_runner.py`；同步 docs。

## Acceptance Criteria

- [x] `lookup_formula` 只读、可按主题/符号/关键词匹配、有结果上限、无答案泄漏。
- [x] `execute_tool` 覆盖 allowlist/schema/timeout/异常与 trace 事件。
- [x] OpenAI 兼容 provider 解析 tool_calls，Teacher 最终流式请求带 assistant tool_calls + role=tool 消息且不再带 tools。
- [x] know-to-call / no-call / denied / invalid_args / timeout / ungrounded fallback 6 条离线 eval 全过；旧 27 条离线 + 3 条 live 继续通过（共 33 离线 + 4 live）。
- [x] `summary.tool_slice` 输出 selection accuracy / groundedness / fallback_rate / steps。
- [x] 定向测试 101 OK；全量 342 OK；`python -m app.eval` 33/33 通过；live tool case 通过。
- [x] 文档（contracts §11、teaching-graph、eval、llm-setup）与 task 记录同步；未 commit/push。

## Notes

- 结果与残余缺口见 `task.json.notes`。
