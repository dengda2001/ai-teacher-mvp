# Design · fix followup return to stage

## 落点规则

`followup_agent` 回答完学生追问后，不再固定回 `student_turn`，而是按 `last_node` 路由：

| `last_node` | 回答后落点 | 行为 |
|---|---|---|
| `review` | `review` | 重新 interrupt 同一道复习题（同一 `review_index` / `q_id`），不进入 `review_grade` |
| `worked_example` | `worked_example` | 重新 interrupt 同一例题，不提交、不跳过、不换题 |
| `practice` | `practice` | 重新 interrupt 同一练习题，保留 `hint_level` / `hint_text` / `answer_attempt` |
| `explain_kp` / `grade` / `None` / 未知 | `student_turn` | 保持原闸门行为，继续/提问/重试 |

实现：

- 新增 `FOLLOWUP_REENTER_NODES = frozenset({"review", "worked_example", "practice"})`。
- 新增 `_followup_return_node(last_node)` 返回目标节点。
- `followup_agent` 正常回答路径和空问题早退路径都使用同一路由。

## 重入安全

- 各交互节点此前已修复 interrupt 前持久化 `current_item_version_id`（self-loop 写 checkpoint 后再 interrupt），因此回到原节点会复用当前题。
- `practice` 复用 `current_item_version_id`，`hint_level` / `hint_text` / `answer_attempt` 仍在 state 中，不会重复调用 `Teacher.hint`。
- `review` 依赖已持久化的 `review_items` / `review_index`，回到 `review` 不推进 index、不写 answer。
- `worked_example` 复用当前例题；不提交/跳过。
- 追问过程不写 `answer` / `kp_progress` / mastery，不改变 `last_verdict`。
- 时间盒守卫在 graph wrapper 的 `review` / `worked_example` / `practice` 入口仍生效；review 5 分钟 deadline 也在 `review` 内检查。

## 测试

- `tests/test_followup.py`：更新追问落点断言，覆盖所有 `last_node` 映射和空问题早退。
- `tests/test_followup_graph.py`：图级覆盖 review / explain_kp / worked_example / practice / grade 五个 question 入口：
  - review/worked_example/practice 回答后重新 interrupt 原 prompt 类型与 `q_id`
  - practice hint_level/hint 保留且 `Teacher.hint` 不重复调用
  - 不写 answer/kp_progress，verdict 不变
  - 时间到点走 summary，review 超时走 `review_timeout=True`
- 文档同步 `docs/teaching-graph.md`、`docs/teaching-graph.html`、`docs/graph-handoff.md`、`docs/contracts.md`。
