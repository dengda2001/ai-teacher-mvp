# 修复 practice hint 提示无输出

## Goal

让 practice 的 `hint` 事件返回真实、分级、不泄漏答案的学生可见提示内容，并补齐 LLM prompt、离线 fallback、回归测试和契约文档。

## Bug / 现状

- `runtime/teaching/nodes.py::practice()` 收到 `EventType.HINT` 时只把 `hint_level + 1` 后重新 interrupt。
- interrupt payload 的 `hint` 取 `item.get("hint")`，但 `db/schema.sql` 的 `item_version` 没有 hint 列，ch23 的 22 道题也没有 hint 文本，所以学生永远拿到 `hint: null`。
- 现有 `tests/test_practice.py::test_hint_does_not_submit` 只断言 `hint_level=1` 且未提交，没有断言提示内容，因此一直通过。

## Requirements

1. `practice` 的 `hint` 事件必须生成并返回非空、学生可见的提示文本；interrupt payload 保留 `hint_level` 并带 `hint` 文本。
2. 提示必须随 `hint_level` 递增（1/2/3+ 至少三档），内容有实际帮助，不新增 DB 表列，不编造 ch23 不存在的 hint 数据。
3. 提示有素材依据：优先使用题目 stem / `answer_spec` 的公开字段（label/unit）/ `solution_steps` / 当前 KP 材料；不修改 seed 数据。
4. 不泄漏答案：
   - 作答前不返回参考答案、完整解法或可照抄答案句。
   - numeric 多字段题的 `answer_spec` 答案值（`value`）和容差（`tolerance`）不得出现在提示文本或 interrupt payload 中。
   - 对 LLM 输出做后置校验；校验失败/异常/空输出时使用确定性 fallback。
5. LLM 路径走现有 `Teacher` 协议 + `LLMGateway`，prompt 统一放在 `prompts/hint/base.md`，不在节点内内联长 prompt；Teacher 未实现 `hint`、抛错或返回空时确定性 fallback 可用（离线可跑）。
6. 同一轮 hint 的生成结果写入 checkpoint state（`hint_text`），避免 interrupt 重跑/resume 时重复调用 LLM。
7. hint 不提交答案、不写 `answer` / `kp_progress` / mastery；保留现有 `hint_used` 事件日志。
8. 同步更新描述 hint 契约的文档（`docs/teaching-graph.md §5.5`、`docs/graph-handoff.md`、`docs/contracts.md`、`docs/architecture.md` 相关 state/payload 说明、`prompts/README.md`），并注明 §5.5 的 `fields.kind` 与真实 seed 数据只有 `{key,label,unit}` 的差异。

## Constraints

- 不修改 `frontend/src`。
- 不修改 DB schema / seed 数据。
- `review` / `worked_example` 仍不接受 `hint` 事件（本次范围只修 `practice`；在文档/任务中注明）。
- 不破坏现有事件契约与已有测试；不提交 git commit/push。

## Acceptance Criteria

- [ ] `hint` 事件后重新 interrupt 的 payload 含非空 `hint` 和正确 `hint_level`，且逐级变化。
- [ ] numeric 题 hint 文本与 payload 不包含任何 `answer_spec` 的 `value` / `tolerance`（含格式化变体）。
- [ ] Teacher/LLM 抛错、返回空、或返回含答案文本时自动 fallback，仍有非空不泄漏提示。
- [ ] hint 不写 `answer` / 不更新 `kp_progress`。
- [ ] 新/改回归测试在修复前失败、修复后通过；`.venv/bin/python -m unittest discover -s tests` 全部通过。
- [ ] 文档与实现一致；明确记录未覆盖项与 `fields.kind` 差异。

## Notes

- 发现：`docs/teaching-graph.md §5.5` 示例 fields 含 `"kind": "numeric"`，但 `_fields_from_spec` 只是白名单透传，seed `answer_spec` 实际只有 `key/label/unit`。本次不改 seed，只在文档中标注。
- 不在本次范围：`review` / `worked_example` 的 hint 支持；若后续需要，可复用同一 `Teacher.hint` / fallback helper。
