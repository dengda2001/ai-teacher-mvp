# Design · M1a 有界 tool 切片

## 1. 工具层（tools/readonly.py）

- `lookup_formula(topic, *, repos/db_path/conn/fallback_equations, max_results=5)`：
  - 只读查询 `SELECT equation JOIN knowledge_point`；db_path 用 `file:...?mode=ro`。
  - 归一化 topic/公式文本；token + 少量同义词匹配 body/plain/alt_text/KP title/anchor/code；formula-sheet（is_teachable=0）同分 +0.5；按分数/equation_id 排序，clamp max_results 1..20。
  - 结果字段：`equation_id/code/topic/text/plain/latex/format/formulas/symbols/kp/source_refs`；顶层 `topic/count/truncated/source/grounded`。
  - 不使用 item_version/answer/answer_spec/学生表。
- `execute_tool(name, args, ctx, *, allowlist, timeout_s=1.0, registry=None, trace_sink=None, ...)`：
  - Trace：`tool_call`（tool/args_hash/args_keys/kp_id）。
  - Allowlist：不在 allowlist/registry/TOOL_SCHEMAS → `tool_denied`。
  - Schema：`TOOL_SCHEMAS[name]` 校验 dict/required/type/minLength/maxLength/additionalProperties=false → `tool_error stage=schema error_code=invalid_args`。
  - Timeout：ThreadPoolExecutor future.result(timeout) → `tool_error stage=timeout error_code=timeout`。
  - Tool：catch 异常 → `tool_error stage=tool error_code=tool_error`；成功 → `tool_result`（result_count/kp_ids/elapsed_ms）。
  - 返回 `ToolResult`，不抛异常。

## 2. Provider / Gateway

- `llm/types.py`：新增 `ToolCall(id,name,arguments)`；`LLMRequest.tools/tool_choice`；`LLMResponse.tool_calls`（默认空列表）。
- `OpenAICompatibleProvider`：`supports_tools=True`；`_payload` 在 request.tools 时加 tools/tool_choice；`complete` 解析 `message.tool_calls`，有 tool_calls 时允许 content 为空。
- `LLMGateway`：`emit_trace()` 供工具事件写入 sink；`llm_call` complete 有 tool_calls 时附 `tool_calls:[names]`。

## 3. Prompt

- `prompts/explain/tools.md`：何时/不调用 lookup_formula、topic 示例、最多一次、仅用材料/工具公式、失败继续、不提及工具、中英术语规则。
- `runtime/teaching/prompts.py`：`load_explain_tools_prompt()`；`load_explain_prompts(..., explain_tools=False)` / `compose_explain_prompt(..., explain_tools=False)`，顺序 system→teacher→strategy→tools→recap。

## 4. LLMTeacher bounded loop（llm/teacher.py）

- 启用：`explain_tools` ctor 参数优先，否则 `LLM_EXPLAIN_TOOLS`（默认开）；且 provider `supports_tools=True`。否则原单次 stream。
- steps 上限 2，工具调用上限 1：
  1. complete（`purpose=explain_tool_plan`，tools=[lookup_formula]，tool_choice=auto）。
     - 无 tool_calls：正文即结果（steps=1）；空正文则无工具 stream（steps=2）。
     - 有 tool_calls：取第一个；JSON 解析失败/非 dict 交给 executor 判 invalid_args；执行 execute_tool。
     - 追加 assistant(tool_calls) + role=tool(content=结果/错误 JSON) 消息；不带 tools 调 stream（purpose=explain，steps=2）；chunks 先 buffer 以便 grounding 校验后再转发 on_chunk。
  2. planning 异常：降级为无工具 stream（仍 ≤2 步）；最终异常向外抛给节点确定性 fallback。
- DB 解析：tool_context / state.db_path / state.tool_repos / LLM_TOOL_DB_PATH / AIT_DB_PATH / data/ch23.sqlite；fallback material equations。
- 工具失败：denied/ invalid_args /timeout/tool_error 写 summary error_codes/fallback，错误交回模型继续，不崩。

## 5. Grounding / fallback（llm/explain_agent.py）

- `collect_allowed_formulas(material, tool_data)`：材料 equations、含 `=` 的 blocks、工具结果 formulas/text。
- `check_grounding(text, allowed, require_formula=False)`：归一化（NFKC、小写、上下标→^n、去空白/下标/乘号、去括号单位标注）；匹配整行 + 链式等式两两组合（双向）；掩码后残留 `=` 公式判 ungrounded。
- ungrounded/空文本 → `deterministic_fallback_explanation(kp, allowed)`，只用允许公式；summary `ungrounded_detected`/`fallback=ungrounded`/`grounded`（最终 fallback 校验通过 = true）。
- `explain_tool_summary` 记录 steps/tool_names/denied/errors/error_codes/grounded/formula_used/ungrounded_detected/fallback/fallback_used 等，不含 prompt/args 原文/PII/答案。

## 6. Eval

- `app/eval.py`：`ScriptedProvider.supports_tools`；scenario `explain_tool_slice`（behavior=formula_needed/no_tool/unknown_tool/invalid_args/timeout/ungrounded）与 live `live_explain_tool_slice`；`_run_case` 复制 tool 字段；`summarize_results` 增加 `tool_slice`；CLI 摘要行。
- `evals/cases/tool_slice.yaml`：6 离线 + 1 live。
