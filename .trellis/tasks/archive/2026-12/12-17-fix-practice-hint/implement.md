# Implement · practice hint

- [x] 1. 新增 `runtime/teaching/hints.py`：解析 solution_steps、确定性分级 fallback、numeric/short_text 泄漏校验。
- [x] 2. 新增 `prompts/hint/base.md`；`runtime/teaching/prompts.py` 增加 `load_hint_prompts()`；更新 `prompts/README.md`。
- [x] 3. `runtime/teaching/contracts.py` 的 `Teacher` 增加 `hint` 协议；`llm/teacher.py` 实现 `LLMTeacher.hint()`（env `LLM_HINT_MAX_TOKENS`）。
- [x] 4. `runtime/teaching/state.py` 增加 `hint_text`；`nodes.py` 的 `practice()` 增加 `teacher` 可选参数，HINT 分支生成/校验提示并写入 state，payload 返回 `hint` 与 `hint_level`；重置位置清空 `hint_text`；`graph.py` 注入 `teacher`。
- [x] 4.1 修复图内 resume 路径：LangGraph 将 `{"type":"hint"}` 作为 `interrupt()` 返回值而非 `event` 入参，原 HINT 分支只在直接传参时生效；现两条路径都走 `hint_command()`。
- [x] 5. 更新 `tests/test_practice.py` 的 hint 断言，新增 `tests/test_hint.py`（分级、不泄漏、teacher 失败 fallback、真实 22 题 fallback、图级 interrupt/无提交/无 mastery/LLM 不重复调用）与 LLM/prompt 测试。
- [x] 6. 更新文档：`docs/teaching-graph.md`（§3 state + §5.5 payload/§5 flow + fields.kind 说明 + review/worked_example 范围）、`docs/graph-handoff.md`、`docs/contracts.md`、`docs/architecture.md`、`docs/m1a-task-plan.md`。
- [x] 7. 运行 `.venv/bin/python -m unittest discover -s tests -q` 全量通过（204 tests），检查 git diff。
