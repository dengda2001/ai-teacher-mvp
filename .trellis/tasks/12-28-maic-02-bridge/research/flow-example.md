# 一次完整桥接流示例（start → continue → skip → hint → submit）

> 数据来自 `tests/test_openmaic_bridge_contract.py::test_full_flow_gate_version_replay_and_state_reconciliation` 的真实 API 运行（临时 SQLite + FakeTeacher/FakeGrader，无网络）。示例值与现有前端契约 fixture `docs/frontend-contract/fixtures/01-open-lesson-explain.jsonl`、`02-example-skip-to-practice.jsonl`、`03-practice-submit-feedback.jsonl` 同构。

## 1. 权威 API 真实链（摘要）

| 步骤 | 请求（`action_id` + `expected_version`） | 结果快照 |
| --- | --- | --- |
| 开课 | `POST /api/lessons {chapter_id:"ch23"}`（重复 POST 返回 `created:false` 同一课次，不重复扣费） | `version=1`、`prompt=null`、`timeline=[]`、`in_progress_turn_id=null` |
| 重连对账 | `GET /api/lessons/{id}/state` | 与开课快照一致（`version=1`） |
| `start` | `{type:"start", action_id:"a1", expected_version:1}` | `version=2`，`ContinuePrompt`，`actions=[continue, rephrase, skip, question]`；SSE 事件序列：`turn_started → stream_started → stream_delta… → stream_ended → prompt → turn_completed` |
| 过期版本（新 id） | `{type:"continue", action_id:"a_bad", expected_version:1}` | `409 version_conflict` + `snapshot(version=2)` |
| 动作 gate | `ContinuePrompt` 发 `submit` → `400 action_not_allowed` | 状态不变 |
| `start` 幂等重放 | 复用 `a1`（仍带旧 `expected_version:1`） | HTTP 200 SSE 仅一条 `turn_completed{replayed:true, turn_id=原 turn_id, seq 递增, snapshot.version=2}` |
| `continue` ×2 | `a2/version=2`、`a3/version=3` | `version=3`：下一段讲解 `ContinuePrompt`；`version=4`：`QuestionPrompt(stage="example")`，`actions=[submit, skip, check_step, question]` |
| `skip` | `a4/version=4` | `version=5`，`QuestionPrompt(stage="practice")`，`actions=[submit, hint, check_step, question]` |
| `hint` | `a5/version=5` | `version=6`，同题 `hint={level:1,text:"这是第 1 级提示。"}`；`timeline` 长度不变；判分器调用 0 次 |
| `submit` | `a6/version=6`，`input={kind:"numeric", values:{R:"5.0",P:"36",W:"8640"}}`，`think_s:12.5` | `version=7`，`FeedbackPrompt(stage="practice", verdict="correct")`，`actions=[continue, retry, question]`；`timeline[-1].kind="practice"`；判分器调用 1 次、`answer` 新增 1 行 |
| 断线重放 `submit` | 复用 `a6`（旧 `expected_version:6`） | 仅 `turn_completed{replayed:true, version=7}`；判分器调用仍为 1 次、`answer` 行数不变、`lesson_session.version=7` |
| 权威重建 | `GET /api/lessons/{id}/state` | `version=7`，`prompt/timeline/progress` 与终帧 `snapshot` 完全一致，`in_progress_turn_id=null` |

## 2. 桥接消息如何伴随同一条链

桥接层在这些现有 API 调用之间传递版本化消息；教学权威仍在 Python。以下消息与 `docs/openmaic-bridge-contract/fixtures/` 中样例同 schema：

1. **同步快照**：后端成功 `start` 后，下发 `classroom.sync_snapshot`（`fixtures/command-sync-snapshot.json`）：`prompt.actions=[continue,rephrase,skip,question]`、`snapshot_version=2`、`deadlines`。课堂只渲染这些动作，不自行放开 `submit`。
2. **播放当前段**：后端解析 `plan_version_id/kp_id/segment_id → scene_id/action_index` 后下发 `classroom.play_segment`（`fixtures/command-play-segment.json`）。绑定版本包含 `course_version` 与 `scene_version`；任一失配则 `bridge_version_mismatch`。
3. **课堂事件回传**：暂停/追问产生 `playback.breakpoint_saved`（`fixtures/event-playback-breakpoint.json`，`classroom_seq=12`）；互动实验滑块产生 `interaction.widget_changed`（`fixtures/event-widget-interaction.json`）；讲解中自由追问由 OpenMAIC 原生聊天回答并上报 `question.bypass_asked{forward_to_turn:false}`（`fixtures/event-bypass-question.json`）——**不投递 `/turn question`、不触发 `followup_agent`、不改变 `version=2`**。
4. **题前求助**：练习页问“告诉我答案”只产生 `question.help_requested`（`fixtures/event-help-requested.json`），桥接按后端 `prompt.actions` 转成受控 `hint` 或 `question`；课堂聊天不得直接回答泄题。
5. **正式提交**：课堂产生 `formal.answer_submitted`（`fixtures/event-formal-submit.json`），桥接组装为 `action-formal-submit.json` 的 `{action:{type:"submit", action_id, expected_version, input, think_s}}` 调用 `/turn`；`correlation` 记录 `questionVersionId/attemptId/kpId/lesson_session_id/practice_kind`，幂等仍靠 `action_id + expected_version`。
6. **回执**：同一逻辑命令重试时返回 `fixtures/receipt-duplicate.json`（`status:"duplicate"`, `duplicate:true`），不二次执行副作用。
7. **恢复**：刷新后先 `GET /state` 对齐 `version=7/prompt/timeline`，再按绑定有效性用 `classroom.restore_breakpoint`（`fixtures/command-restore-breakpoint.json`）恢复课堂断点；版本失配时改发 `classroom.revoke_binding`。

## 3. 验证

- 上述步骤在 `tests/test_openmaic_bridge_contract.py` 中自动断言（版本、动作列表、gate、SSE seq、状态重建、判分/answer 不重复）。
- 现有前端契约 fixture 与该链一致：`docs/frontend-contract/fixtures/01-open-lesson-explain.jsonl`、`02-example-skip-to-practice.jsonl`、`03-practice-submit-feedback.jsonl`。
