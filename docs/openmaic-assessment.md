# OpenMAIC 正式判题与提示（MAIC-06）

> 实现日期：2026-12-28。依赖 [MAIC-04 课堂网关](openmaic-classroom.md) 与 [桥接契约](openmaic-bridge-contract.md)。实现：`app/openmaic_assessment.py`；测试：`tests/test_openmaic_assessment.py`；fixture：`tests/fixtures/openmaic_assessment/{hint-levels,question-isolation,pending-review}.json`。现有判题/提示权威 `runtime/teaching/nodes.py`、`runtime/teaching/hints.py` 与 `/turn`、`/state` 不变。

## 1. 权威边界

- OpenMAIC 负责画布、输入控件、提示/反馈按钮、暂停恢复与呈现；**LangGraph/BFF 是唯一 verdict/mastery/route/证据来源**。
- `app/openmaic_assessment.py` 是纯审计/策略/映射层：只读取后端提交前后真实 `Snapshot` 生成审计记录与呈现视图，本地不计算 verdict/mastery，不直接写 `answer`/`kp_progress`。
- 随时插话/旁路追问仍由 MAIC-04 记录为旁路事件（不投 `/turn question`）；题前求助只走后端 `hint` 或 `question→student_turn→followup_agent` 受控路径，OpenMAIC 不双答。

## 2. 题目类别隔离与掌握策略

`classify_question_source(snapshot, source_kind=None)`：默认按 prompt stage 分类，可显式传 `temporary` 等；`mastery_policy(source)`：

| source_kind | 来源 | counts_mastery / evidence_allowed | 说明 |
| --- | --- | --- | --- |
| `formal_practice` | practice 题 submit → `grade` | true | 仅后端 `/turn` 写 verdict/mastery/route/evidence |
| `formal_review` | review 题 submit → `review_grade` | false（`review_only`） | 永不计 mastery 或独立证据；复习判定仍由后端提供 |
| `example` | 例题 submit 自检 | false | worked-example 自检不计 mastery，`example_to_practice` |
| `temporary` | 临时题/自由题例 | false | 不写正式证据，不参与掌握 |

`build_submission_audit` 记录字段：`action_id/expected_version`（幂等/乐观锁）、`attemptId`（仅业务关联）、`questionVersionId`（= prompt.question_id）、`kpId`、`lesson_session_id`、`practice_kind`、`source_kind`、`hint_level/hint_label`、`help_level`（后端 `support` 或 `practice_support`：`independent/hint/question/repeat/unknown`）、`verdict`、`mastery`（仅后端提供，复习/例题为 null）、`mastery_eligible`、`independent_evidence`、`requires_new_question_verification`、`pending_review`、`route`、`version_before/after`、timeline 条目类型。

独立证据/换题策略（`evidence_policy`）：

- `independent_evidence=true` 仅当 `source_kind=="formal_practice"`、`verdict in correct/incorrect/partial`、`hint_level==0`、`help_level=="independent"`、`attempt_current==1`、`asked=false`、`previously_answered=false` 且非 pending。
- 使用提示（hint_level>0 / help_level 为 hint/question/repeat）、重做（attempt>1）、之前答过 → `independent_evidence=false` 且 `requires_new_question_verification=true`（提示/重做/回看不能冒充首次独立证据）。
- 以上独立证据结论由真实审计字段推导，不能用外部布尔值覆盖或冒充；`formal_review` 永远不产生 mastery 或独立证据。
- `attemptId` 不出现在发给 `/turn` 的 `StudentAction` 中；相同 `action_id` 不同 `attemptId` 映射出完全相同的 action，幂等只由 `action_id + expected_version` 决定。

## 3. 固定四级提示

`HINT_LEVELS = {1:"重述",2:"回忆",3:"思路辅助线",4:"完整解法"}`（fixture `hint-levels.json`）。

- `next_hint_request(snapshot, action_id, expected_version)` 仅允许 prompt `kind=="question" && stage=="practice"` 且 `prompt.actions` 含 `hint`；返回下一级 `{type:"hint", action_id, expected_version}` 与 `level/label/help_level`。
- 当前 `prompt.hint.level >= 4` → `AssessmentError(code="hint_limit_reached")`，不调用后端。
- 后端 `hint` 只递增提示级别、同题重新呈现（`question_id` 不变、新 `prompt_id`、`hint_level` 递增、无 timeline 新增、不判分）；提示后回到同题保留提示级别与表单身份（前端以 `question_id` 保留草稿）。
- 反馈后追问（question → followup_agent）只新增 `followup` timeline，prompt 仍同 `question_id/verdict/mastery`，不产生新判题证据。

## 4. 必答 gate 与呈现事件

- `presentation_event_effect(event_type)` 对 `cue_user`、`skip`、`discussion_confirm`、`end_qa`、`page_complete`、`bypass_question`、`feedback_followup` 全部返回 `unlocks_gate=false, teaching_changed=false, creates_evidence=false`；不得用可跳过 discussion/页面完成解除必答。
- 必答 gate 覆盖 `practice`/`review` 中的 question，以及所有非最终反馈状态（`needs_judge`、`pending_review`、`error`、`not_graded` 或缺少最终 verdict）；仅保留后端允许的 `retry`/`question` 路径。只有 LangGraph 产生的 `correct`、`incorrect`、`partial` 是最终判定；服务错误不是有效 `incorrect`。
- 必答 gate 仍由 MAIC-04 `derive_gate(snapshot)` 从后端 prompt 派生；只有后端允许的正式 `submit`/`continue` 在最终判定后改变快照，或允许的 `retry`/`question` 进入后端路径；`gate.submitted` 仅路由后端，不改变 LangGraph/BFF 路由。
- 题前求助与旁路追问分流沿用 MAIC-04 `ClassroomController`；OpenMAIC 只呈现后端返回内容，不泄题、不双答。

## 5. 提交幂等、pending_review 与恢复

- 重复提交同一 `action_id`（甚至带旧 `expected_version`）只回放 `turn_completed{replayed:true}`，不重复调用 grader、不新增 `answer`、不重复扣费/写证据；`attemptId` 只作业务关联（见上）。
- 判分超时/模型异常/`needs_judge`/`error` → `build_submission_audit` 标记 `pending_review=true, mastery_eligible=false, independent_evidence=false, route="pending_review"`；`pending_review_record(...)` 生成 `status="pending_review"`，保留 `preserved_answer`、`gate_locked=true`、`unlocks_gate=false`、`counts_as_wrong=false`、`mastery_eligible=false`、`retry_allowed`/`feedback_actions`（fixture `pending-review.json`）。
- 复核/重判（现有 `POST /api/lessons/{id}/regrade`）仅允许 `pending_review` 且 `resolved=false` 的记录；由后端返回新 verdict/mastery；`resolve_pending_review(record, verdict, detail?, mastery?)` 只接受后端结果，缺 verdict 或非最终 `correct`/`incorrect`/`partial` 抛 `ValueError`，不本地猜测；原 `answer` 仍为 1 行，不重复写证据。
- 刷新/断线恢复沿用 `/state` 权威快照与 MAIC-04 `reconcile`；重复/乱序/过期事件被 02/04 网关拒绝，不重复判题。

## 6. 验证与未验证

- 已验证（真实 FastAPI 临时 SQLite + Fake 组件）：四级提示逐级调用/第 5 级拦截、同题 `question_id` 保留、提示后提交的审计/帮助程度/换题要求、反馈后追问不新增证据、重复提交回放不重判、例题隔离不记 mastery、独立作答证据、`needs_judge` pending_review 保留答案与 gate + `/regrade` 恢复、`attemptId` 仅关联不取代幂等（`tests.test_openmaic_assessment` 5 项；全量 unittest 575 项通过）。
- 未执行：真实 OpenMAIC 页面上的输入/提示/反馈渲染、桌面/移动/触摸与 Luna 页面检查；实际 LLM 判分与教师复核页面不在本次确定性测试范围。未标为通过。

## 7. MAIC-06 返修验收证据

- 定向 `test_openmaic*.py`：30 项通过；全量测试：575 项通过（含临时 SQLite/FastAPI 流程）。
- 已覆盖非最终反馈保持 gate 锁定、`formal_review` 不计 mastery/独立证据、`needs_judge` 仅能由未 resolved 的 pending review 复核，以及提示/重试不能伪造独立证据。
- 服务错误与 LangGraph 的有效 `incorrect` 明确区分；本返修未改变 LangGraph/BFF 路由。未执行真实外部判题服务或页面验收。
