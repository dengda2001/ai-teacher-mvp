# 桥接字段契约盘点（MAIC-02）

> 主契约见 [docs/openmaic-bridge-contract.md](../../../../docs/openmaic-bridge-contract.md)；本文件记录现有权威字段的出处与桥接映射依据，避免另造教学真相。机器可读样例见 `docs/openmaic-bridge-contract/fixtures/`。

## 1. 现有 Python 权威接口（已实现）

| 端点 | 请求 | 响应 | 关键字段/约束 | 出处 |
| --- | --- | --- | --- | --- |
| `POST /api/lessons` | `{chapter_id?, resume_only?, remedial?}` JSON | `{lesson_id, created, snapshot}` JSON | 同学生同章 active 复用不扣费；新开课原子创建 `lesson_session`、置 `version=1`、扣 1 课时、seed `kp_progress` | `api/app.py:235`、`api/service.py:1409`、`docs/frontend-api.md` §2.2 |
| `POST /api/lessons/{lesson_id}/turn` | `{action: StudentAction}` | `text/event-stream`，`TurnEvent` 序列 | 校验顺序：认证 → 归属 → `action_id` 幂等 → single-flight → `expected_version` → `prompt.actions` 合法性 → 输入校验 | `api/app.py:249`、`api/service.py:1692`、`docs/frontend-api.md` §2.3 |
| `GET /api/lessons/{lesson_id}/state` | — | 完整 `Snapshot` JSON | 刷新/断线/换设备权威重建来源；`in_progress_turn_id`、`version`、`prompt`、`timeline`、`progress` | `api/app.py:268`、`api/service.py:1515` |
| SSE 事件 | — | `turn_started` / `stream_started` / `stream_delta` / `stream_ended` / `prompt` / `error` / `turn_completed` | 每条带 `turn_id`、`seq`（会话内单调）、`at_ms`；回放流仅 `turn_completed{replayed:true}` | `api/service.py`、`docs/frontend-api.md` §2.5/§5 |

### `StudentAction`（桥接转发目标）

- 公共字段：`action_id`（逻辑动作幂等键）、`expected_version`（快照乐观锁）。
- 类型：`start`、`submit`、`question`、`hint`、`continue`、`retry`、`skip`、`rephrase`、`check_step`；每类可用性受当前 `snapshot.prompt.actions[]` 限制。
- `submit` 输入：`input: {kind, values|text|parts|selected}`，可选 `think_s`。
- 权威定义：`frontend/src/api/contract.ts`（`ActionType`、`StudentAction`、`Snapshot`、`PromptAction`）。

### Snapshot / Prompt / Timeline 关键字段

- `lesson_id`、`status`（`active|ended|expired`）、`version`、`server_time_ms`、`in_progress_turn_id`。
- `lesson.plan`（T43.3）：`mode: "versioned"|"legacy_limited"`、`capability: "structured"|"limited"`、`version_id`（整数）、`plan_key`、`rules_version`、`language`、`source_sha256`、`structure_sha256`、`asset_version`；`legacy_limited` 时只有 `reason`。
- `prompt`：`kind`（`question|continue|feedback|summary`）、`prompt_id`、`stage`（`explain|example|practice|review`）、`actions[] {id, label, variant}`、`question_id`（不透明 `iv_*`）、`hint/hints`、`input`、`attempt {current,max}`。
- `timeline[]`：`id`、`kind`（`explain|followup|example|practice|review|summary`）、`at_ms`；`explain` 带 `kp_id`、`segment_id`、`segment_index/segment_total`（1-based）。
- 动作 gate：`prompt.actions` 白名单 + `start` 特例（仅 `active && prompt==null && in_progress_turn_id==null`）+ 到点/review 边界由 `_validate_action_legal` 处理（`api/service.py:1529`）。
- 幂等存储：`turn_idempotency(lesson_session_id, action_id)` 唯一；`status 0=running,1=completed,2=failed`；`turn_log` append-only；`docs/contracts.md` §13。

## 2. OpenMAIC Runtime 契约字段（MAIC-01 对齐）

| 对象/API | 字段 | 用途 | 证据状态 |
| --- | --- | --- | --- |
| `GET /api/v1/capabilities` | `contractVersion=0.35.0`、`runtimeVersion=1.7.0`、`principal{ownerId:"teacher01", kind:"user"}` | 基线健康/身份 | 已实测（MAIC-01） |
| `CourseSnapshot` | `id`、`seq`、`scenes[{id, order, seq, title, type}]`、`owned`、`sceneCount` | `course_version` / 场景版本绑定 | 已实测导入/读取（`sdk.mjs`） |
| `CourseScene` / `getCourseScenes` | `{id, seq, content}`；响应含 `remaining[]` 分页 | `scene_version` + `content.actions[]` 的 0-based 定位 | 已实测数学包 3 场景 `[15,8,8]` 动作；分页边界按契约源码可见，未压测 |
| `LearningPosition` / `PUT/GET /v1/courses/{id}/progress` | `{sceneId, actionIndex, updatedAt}` | 仅浏览位置分离存储 | Runtime 契约/源码可见；MAIC-01 未实测该 API（`未验证`） |
| `CommandReceipt` / `Idempotency-Key` | `{idempotencyKey, duplicate, resource{type,id}, seq, state}`；同 key 异内容 `409 IDEMPOTENCY_KEY_REUSED` | 桥接命令幂等/回执 | Runtime 契约/README；本地基线未逐项压测（部分 `未验证`） |
| 资源流 `afterSeq`/`Last-Event-ID` | 事件 `seq`、`caught_up{from,seq}`、`resync{reason:"compacted",from,oldestSeq,snapshot?}` | 断线重放/压缩后读快照 | Runtime 契约/README；按契约设计，未压测 |
| Classroom chat | `StartClassroomChatBody{kind:"question"|"discussion", controllerToken, selection}`、`ClassroomChatSnapshot/Event`（`seq/turnSeq/controlSeq/position`） | 讲解中旁路追问/原版 discussion，不作为教学权威 | Runtime 契约/源码可见；不属于已实测基线 |
| `copyCourse` | `501 NOT_IMPLEMENTED` | 明确不作为依赖 | 已实测 |
| speech / transcriptions | `400 MISSING_PROVIDER`（无 provider） | 无 key 回退字幕/计时/键盘 | 已实测；详见语音契约 |

## 3. 桥接新增字段与统一命名

- 信封：`schema_version="openmaic-bridge/1"`、`message_kind`（`command|event|receipt`）、`message_id`（命令幂等键/事件去重键）、`type`、`source/target`、`actor{tenant_id,student_id,role}`、`correlation_id`、`occurred_at_ms`、`binding`、`payload`；事件另有 `classroom_seq`。
- 绑定：`binding{tenant_id, student_id, lesson_id, lesson_session_version, plan_version_id, kp_id, segment_id, course_id, course_version, scene_id, scene_version, action_index}`。
- 命令回执：`command_id`、`correlation_id`、`status`（`accepted|rejected|duplicate`）、`code`、`duplicate`、`applied_lesson_session_version`、`classroom_seq`、`resource{type,id}`、`received_at_ms`。
- 正式提交业务关联字段统一为：`questionVersionId`、`attemptId`、`kpId`、`lesson_session_id`、`practice_kind`；与现有 `action_id`、`expected_version` 并存，后者仍是幂等与乐观锁权威（`docs/openmaic-bridge-contract.md` §4.3）。
- `gate_id`：协议预留/必填于必答相关命令与 `gate.submitted` 事件；当前后端尚未实现该字段的校验，落地前不得宣称必答 gate 已可通过桥接放行；现有后端以 `prompt.actions` 与正式 `submit` 路径约束。后续 MAIC-04/06 负责接入校验。

## 4. 不改动的边界

- 本轮不修改 `api/service.py`、`api/view.py`、`api/app.py` 与 `frontend/src/api/contract.ts` 的现有行为；只在契约文档、fixture 与测试层定义/验证桥接规则。
- 不实现 `copyCourse`、不创建第二套判题/掌握/幂等机制；不把 OpenMAIC 原生 quiz/discussion 结果写入 `answer`/`kp_progress`。
