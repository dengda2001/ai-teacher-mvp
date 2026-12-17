# fix followup return to stage

## Goal

修复学生追问（`question` 事件）后教学图停在通用 `student_turn` 闸门的问题：`followup_agent` 回答完成后应按 `last_node` 回到原交互阶段并重新 interrupt 当前题目，而不是让用户看到泛化的 continue/question 提示。

## Bug / 现状

- `runtime/teaching/nodes.py::followup_agent()` 结束固定 `Command(goto="student_turn", update={"messages": [message], "pending_question": None})`。
- `student_turn()` 在 `pending_question` 已清空时总会 `interrupt({"type": "student_turn", "last_node": last_node, "options": ["continue", "question"]})`。
- 因此从 `review` / `worked_example` / `practice` 提问后，回答完落在通用 `student_turn` 闸门，而不是重新显示原题（same item / q_id / review_index / hint_level）。
- 只有 `explain_kp` 和 `grade` 的 `question` 本来就以 `student_turn` 为自然落点。

## 文档证据（实现与文档不一致）

- `docs/teaching-graph.md` §0.2：`review` 的追问 → `student_turn`，`last_node="review"`；回答完回 `review`，继续当前 `review_index`，不推进、不进入 `review_grade`。
- `docs/teaching-graph.md` §5.13：`worked_example` 的追问回答完回 `worked_example`。
- `docs/teaching-graph.md` §5.14 `last_node` 静态表：review/worked_example/practice 的 question 落点分别是 review/worked_example/practice；explain_kp/grade 是 student_turn。
- `docs/graph-handoff.md` `student_turn/followup_agent`：模型超时/超步 → 模板回答；然后按 `last_node` 回原阶段。

## Requirements

1. `followup_agent` 结束按 `last_node` 路由：
   - `last_node` ∈ `{review, worked_example, practice}` → `Command(goto=<same node>, update={"messages": [message], "pending_question": None})`，原节点重新 interrupt 同一题。
   - 其他值（`explain_kp`、`grade`、`None`、未知）→ `goto="student_turn"` 保持现状。
   - 空问题早退路径使用同一路由规则。
2. 重入安全：
   - `practice` 复用 `current_item_version_id`，保留 `hint_level` / `hint_text` / `answer_attempt`，不重复调用 LLM 生成 hint。
   - `worked_example` 复用当前例题，不提交、不跳过、不换题。
   - `review` 复用 `review_items[review_index]`，不推进 index、不进入 `review_grade`、不写答案。
   - `explain_kp` / `grade` 仍回到 `student_turn` 并 interrupt 原有 payload（`student_turn` payload 本身不变）。
3. 追问不写 `answer` / `kp_progress` / mastery，不改变 verdict（`last_verdict`）。
4. 时间盒守卫（`graph.py` 的 `time_up_summary`）和 review 5 分钟截止时间在重入时仍生效。
5. 补齐 5 个入口的图级回归测试，并同步相关文档。

## Constraints

- 不修改 `frontend/src` 或 `agent/web.py`。
- 不修改 DB schema / seed 数据。
- 不提交 git commit / push。
- 保留工作树中已有的 hint fix 改动。

## Acceptance Criteria

- [ ] 图级测试覆盖 review / explain_kp / worked_example / practice / grade 五个 `question` 入口：
  - review/worked_example/practice 追问回答后下一次 interrupt 仍是原 prompt 类型（`review_question` / `example_question` / `practice_question`），`q_id` 及保留字段一致（practice 保留 `hint_level` / `hint`）。
  - explain_kp/grade 追问回答后下一次 interrupt 仍为 `student_turn`，`last_node` / `options` 一致。
- [ ] 追问过程不写 `answer` / `kp_progress` / mastery，不改变 `last_verdict`；同一题不被重选或推进。
- [ ] practice 在 hint 后追问再回到 practice，hint_level/hint 保留且 `Teacher.hint` 调用次数不增加。
- [ ] 重入时时间盒到点会直接进入 summary；review 截止时间到点会跳过剩余复习题（`review_timeout=True`）。
- [ ] 文档（`docs/teaching-graph.md`、`docs/graph-handoff.md`、`docs/contracts.md`）与实现一致。
- [ ] `.venv/bin/python -m unittest discover -s tests -q` 全量通过。
