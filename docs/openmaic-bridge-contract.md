# OpenMAIC 教学桥接契约（Bridge Contract v1）

> 规划日期：2026-12-28。本文定义 Python 教学服务（BFF，Backend for Frontend）与 OpenMAIC 原生课堂之间的权威状态、版本绑定、双向命令/事件、鉴权、幂等与恢复契约，是 MAIC-02 的交付物。源码基准固定为 OpenMAIC [de331b9](https://github.com/THU-MAIC/OpenMAIC/tree/de331b9dcccf62d51475637292b091ef61f2c6c3)（Runtime contract `0.35.0`、runtime `1.7.0`，证据见 [MAIC-01 基线](../.trellis/tasks/archive/2026-12/12-28-maic-01-runtime/research/baseline.md) 与 [Runtime 边界规范](../.trellis/spec/backend/openmaic-runtime-boundary.md)）。
>
> 相关文档：[融合决策](openmaic-integration.md)、[上游能力清单](openmaic-capabilities.md)、[现有前端接口契约](frontend-api.md)、[数据契约](contracts.md)、[语音契约](openmaic-voice-contract.md)、[02 设计](../.trellis/tasks/12-28-maic-02-bridge/design.md)。

## 0. 状态与约定

- **已实现/已验证**：现有 Python `/api/lessons`、`/api/lessons/{lesson_id}/turn`、`GET /api/lessons/{lesson_id}/state` 的语义，以及 MAIC-01 回报的 Runtime 本地基线事实。可直接作为硬约束。
- **契约拟议**：桥接层的命令/事件信封、`bridge_*` 错误码、`gate_id` 与正式提交关联字段。由后续 MAIC-04/06 实现落地；在这些字段被后端校验前，任何桥接实现不得把“已下发字段”当成教学许可。
- **未验证**：未在 MAIC-01 实测的 SDK/API（如多租户认证、实时新实验生成、语音 provider）不进入契约硬依赖，标为 `未验证`。
- **ID 约定**：除 `plan_version_id`（现有快照中的整数）和序号/版本号为整数外，其余 ID 对外均为不透明字符串，前端和桥接不得解析其结构。

## 1. 权威边界

| 领域 | 唯一权威 | 持久位置 | 桥接层职责 |
| --- | --- | --- | --- |
| 教学路径、必答门槛、正式判题、提示策略、补救路由、掌握证据、课次进度 | Python LangGraph / BFF | 主 SQLite：`lesson_session`、`turn_idempotency`、`turn_log`、`answer`、`event`、`kp_progress` 等；checkpoint 按 `student_id:chapter_id:lesson_session_id` | 只转发和校验；不写入、不推断 verdict/mastery/gate/route |
| 课堂呈现：场景/动作播放、互动实验、课堂内聊天、语音位置、白板、回放 | OpenMAIC Runtime | Runtime 课程库（`CourseSnapshot`/`CourseScene`）与课堂本地状态；课程进度 API 保存 `LearningPosition` | 只映射为已校验的命令/事件；不把播放进度当教学进度 |
| 桥接状态：课堂断点、浏览位置、对话/互动/白板引用、事件去重游标 | 桥接适配层（独立存储） | 按 `lesson_id` 分开持久化，带版本与 `correlation_id` | 校验身份/版本/幂等/顺序；失败保留原版入口与证据 |

不变量：

- 只有 Python 的 `/api/lessons`、`/turn`（SSE，Server-Sent Events，服务器推送事件）、`/state` 是教学权威接口；OpenMAIC 页面渲染、播放完成、互动实验操作和课堂聊天回答都不是判题或掌握证据。
- 桥接层不得让播放进度替代教学进度，也不得把未经版本校验的 `scene`/`action` 送入课堂。
- 术语“必答”指后端教学 gate（门槛）；OpenMAIC 原生 playback 的 `discussion` 确认/跳过、`cue_user` 对话交棒不是必答锁。

## 2. 标识与版本模型

| 字段 | 含义 | 来源 | 验证时机 |
| --- | --- | --- | --- |
| `tenant_id` / `student_id` | 租户与学生身份 | 认证会话（BFF cookie 或服务端凭据）解析 | 每条命令/事件先校验归属 |
| `lesson_id` | 课次（`lesson_session` 对外 ID，形如 `les_1`） | `POST /api/lessons` 返回 | 归属校验；跨课事件拒绝 |
| `lesson_session_version` | 现有 `Snapshot.version`，课次级乐观锁版本 | `/state`、`turn_completed.snapshot.version` | 命令 `expected_version` 必须等于当前版本 |
| `plan_version_id` | 课次固定的共享计划版本（T43.3 `snapshot.lesson.plan.version_id`） | 开课时固定，课内不变 | 跨版本绑定失效；`legacy_limited` 不可桥接 |
| `kp_id` | 知识点 ID（如 `kp_1`） | `Snapshot.progress.kps[].id` / timeline / prompt | 与当前 `current_kp_id` 或回看/补救允许范围一致 |
| `segment_id` | 讲解段 ID（如 `seg:0`） | `StreamHeader.segment.id` / `explain` timeline | 必须属于当前 `plan_version_id` 与 `kp_id` |
| `course_id` | OpenMAIC 课程 ID | Runtime `CourseSnapshot.id` / 导入恢复得到 | 与课次绑定一致；不匹配即失效 |
| `course_version` | OpenMAIC 课程快照序号 `CourseSnapshot.seq` | `GET /api/v1/courses/{id}/snapshot` | 绑定记录与运行时一致，变化即过期 |
| `scene_id` / `scene_version` | OpenMAIC 场景 ID 与场景版本 `CourseScene.seq` | `getCourseScenes` 返回的 `scenes[]` | 场景不存在或 `seq` 变化即失效 |
| `action_index` | 场景内动作序号（从 0 开始） | Runtime `LearningPosition.actionIndex` 与场景 `content.actions` | 必须落在当前场景动作范围内；用于断点/回放定位 |

**绑定链**：`lesson_id → plan_version_id → (kp_id, segment_id) → (course_id, course_version, scene_id, scene_version) → action_index`。前两级由 Python 教学权威与共享标准课版本决定；后两级由 MAIC-03 生成/审核发布并写入版本化 `SegmentPlan`。桥接不得使用固定 Demo ID 或按业务 ID 在播放器里写特例。

绑定示例（进入教学状态前必须能解析出同样的结构）：

```json
{
  "binding": {
    "tenant_id": "1",
    "student_id": "2",
    "lesson_id": "les_1",
    "lesson_session_version": 2,
    "plan_version_id": 3,
    "kp_id": "kp_1",
    "segment_id": "seg:0",
    "course_id": "course_math_demo",
    "course_version": 4,
    "scene_id": "scene_kp1_s1",
    "scene_version": 1,
    "action_index": 0
  }
}
```

版本规则：

- **BR-V1（必填绑定）**：每条桥接命令/事件必须带完整绑定或可解析的引用；缺任一版本/身份字段返回 `bridge_binding_missing`，不得执行。
- **BR-V2（计划固定）**：课次 `lesson.plan.mode == "versioned"` 且 `capability == "structured"` 才能桥接；`legacy_limited`/缺失计划时停在原版入口，不得猜测绑定。
- **BR-V3（版本失配失效）**：`plan_version_id`、`course_version`、`scene_version` 任一与当前绑定不一致，或 `scene_id`/`segment_id` 不在绑定表中 → `bridge_version_mismatch`；事件不写入、命令不执行、不改变教学状态。
- **BR-V4（服务端解析）**：命令的目标场景/动作由服务端按当前教学状态和固定计划解析，客户端或课堂不能自行指定任意 `scene_id`/`action_index` 来跳过讲解或必答。
- **BR-V5（修订不漂移）**：发布新课程/计划修订时，旧课次继续固定原 `plan_version_id`/`course_version`；新开课次使用新版本。旧版本事件不得污染新版本课次；跨版本事件按 BR-V3 失效。
- **BR-V6（同阶段浏览）**：普通页切换只允许目标页属于当前 stage/KP 且不是必答 gate；切换只写浏览位置，不改变 `lesson_session_version` 与教学进度。

## 3. 消息信封

桥接层使用两个方向的消息：**命令**（BFF → 课堂，或 课堂适配器 → BFF 的受控动作请求）与**事件**（课堂 → BFF，或 BFF → 课堂的状态同步）。所有消息使用统一信封：

```json
{
  "schema_version": "openmaic-bridge/1",
  "message_kind": "command",
  "message_id": "cmd_01",
  "type": "classroom.play_segment",
  "source": "bff",
  "target": "openmaic_classroom",
  "actor": {"tenant_id": "1", "student_id": "2", "role": "bridge_service"},
  "correlation_id": "corr_01",
  "occurred_at_ms": 1797550000000,
  "binding": { "...": "见第 2 节" },
  "expected_lesson_session_version": 2,
  "payload": {}
}
```

字段说明：

| 字段 | 命令 | 事件 | 说明 |
| --- | --- | --- | --- |
| `schema_version` | 必填 | 必填 | 固定 `openmaic-bridge/1`；未知版本返回 `bridge_unsupported_version` |
| `message_kind` | `"command"` | `"event"` | 防串用 |
| `message_id` | 必填，作为幂等键 `command_id` | 必填，作为去重键 `event_id` | 由发送方为一次逻辑操作生成一次；重试复用同值 |
| `type` | 必填 | 必填 | 见第 4 节白名单；未知类型拒绝/忽略并记录 |
| `source` / `target` | 必填 | 必填 | 只允许 `bff`、`openmaic_classroom`、`openmaic_runtime`（以及后续审核服务，若启用）；方向不合法拒绝 |
| `actor` | 必填 | 必填 | 解析后的 `tenant_id/student_id/role`；服务端从认证态填充，客户端提交值必须与认证态一致 |
| `correlation_id` | 必填 | 必填 | 串联一次学生操作/教学 turn/课堂动作，用于日志、回执与排障；不参与幂等键 |
| `occurred_at_ms` | 必填 | 必填 | 发送方时钟毫秒；不作为排序依据，排序以序号为准 |
| `binding` | 必填 | 必填 | 第 2 节绑定结构；事件还带 `classroom_seq` |
| `expected_lesson_session_version` | 必填（影响教学状态的命令） | 可选（回执参考） | 乐观锁校验；不等于当前 `Snapshot.version` → `version_conflict` 或 `bridge_version_mismatch` |
| `classroom_seq` | — | 必填 | 桥接课堂事件序号，按 `lesson_id` 单调递增，从 1 开始；用于去重/乱序校验 |
| `payload` | 必填（可空对象） | 必填 | 按 `type` 定义 |
| `receipt` | 回执消息内 | — | 命令回执字段见下 |

**命令回执**（每个被接受/拒绝/重复的命令都必须有且仅有一个回执）：

```json
{
  "schema_version": "openmaic-bridge/1",
  "message_kind": "receipt",
  "command_id": "cmd_01",
  "correlation_id": "corr_01",
  "status": "accepted",
  "code": "ok",
  "duplicate": false,
  "applied_lesson_session_version": 2,
  "classroom_seq": 11,
  "resource": {"type": "course_progress", "id": "course_math_demo"},
  "received_at_ms": 1797550000012
}
```

回执规则：

- `status` ∈ `accepted | rejected | duplicate`；`duplicate: true` 表示同一 `command_id` 的重复请求已回放原始回执，**没有再次应用**。
- 相同 `command_id` 但 `type`、`target` 或 `payload` 不同 → `status:"rejected"`, `code:"bridge_command_conflict"`（HTTP 409 等价），拒绝且不覆盖原回执。
- 每个命令的 `source`、`target`、`actor`、版本、权限、幂等键与回执一一对应；回执必须带相同 `correlation_id`。
- 被拒绝的命令不占用幂等键（与 OpenMAIC Runtime“refused command does not use its key up”一致）。

## 4. 双向命令与事件

### 4.1 命令（BFF/桥接 → OpenMAIC 课堂）

| `type` | 触发来源 | 关键 `payload` | 权限/前置条件 | 效果与权威 |
| --- | --- | --- | --- | --- |
| `classroom.sync_snapshot` | 后端快照变化（`/state` 或 `turn_completed`） | `snapshot_version`、`prompt`（含 `prompt_id/kind/stage/actions[]/hint/input`）、`deadlines`、`progress_summary`、`in_progress_turn_id` | 绑定有效 + 认证学生本人 | 课堂据此展示交互区和按钮 gate（可用动作白名单）；不改变教学状态 |
| `classroom.play_segment` | 到达/恢复一个已授权 segment | `segment_index/total`、`scene_id/action_index`、`expected_prompt_id?` | `prompt`/教学路径允许该 segment；绑定版本一致 | 原生播放从指定动作开始；播放结束只回传事件，不自动推进教学 |
| `classroom.restore_breakpoint` | 刷新/断线/重开课堂 | `scene_id/scene_version/action_index`、`paused_reason`、`segment_id` | 断点属于当前课次且版本仍有效 | 恢复课堂讲解断点；不得绕过必答 gate；不写教学进度 |
| `classroom.set_required_gate` | 后端下发必答 gate | `gate_id`、`required_kind`（如 `understanding_check`/`required_practice`）、`allowed_actions[]`、`locked: true/false` | **契约拟议字段**：`gate_id` 必须来自后端许可；无 `gate_id`/未获许可时 `locked` 保持 true | 课堂锁定绕过路径；仅后端允许的 `continue`/正式提交推进 gate；`discussion`/`skip`/结束 QA 不放行 |
| `classroom.revoke_binding` | 版本变化/课次结束/修复 | `reason`、`previous_plan_version_id/course_version/scene_version` | 仅服务端 | 课堂丢弃旧绑定与待应用命令/事件；停在原版入口或等待新快照 |
| `classroom.present_native_error` | 桥接/Runtime 降级 | `error_code`、`correlation_id`、`fallback` | 仅服务端 | 通知课堂显示回退提示（保留原生入口/字幕/键盘），不改教学状态 |

> 音频/语音控制（TTS/ASR）命令与字段以 [语音契约](openmaic-voice-contract.md) 为准；语音命令也必须带相同绑定与 `requestId` 去重字段，不能反向修改教学状态。白板绘制/打开关闭、激光/聚光灯等播放器动作由 OpenMAIC 本地执行，桥接只需接收执行事件用于审计和断点恢复；课堂内聊天（`StartClassroomChat`）由 OpenMAIC 原生会话承载，桥接不重新实现聊天。

### 4.2 事件（OpenMAIC 课堂/播放器 → BFF）

事件均需带第 3 节信封 + `classroom_seq`。`Effect` 指明是否可能改变教学状态；标“仅课堂/审计”的事件不得写入学习证据、不得推进教学进度。

| `type` | 来源 | 关键 `payload` | Effect | 约束 |
| --- | --- | --- | --- | --- |
| `playback.position_changed` | 播放器/浏览 | `scene_id`、`action_index`、`reason`（`play`/`pause`/`seek`/`scene_switch`） | 仅课堂浏览位置 | 写课堂进度/浏览位置，不改教学进度和 `Snapshot.version` |
| `playback.breakpoint_saved` | 播放器暂停/打断 | `segment_id`、`scene_id/action_index`、`paused_reason`（`user_pause`/`question`/`disconnect`） | 仅课堂断点 | 与浏览位置、教学进度分开存储；恢复以动作级边界为准 |
| `playback.action_executed` | 播放器 | `action_type`（如 `speech`/`spotlight`/`laser`/白板动作）、`action_index`、`target_ids[]`、`duration_ms?` | 仅课堂/审计 | 用于动作目标与时序验收；不能作为学习证据 |
| `interaction.widget_changed` | 互动场景 widget | `widget_action` ∈ `widget_highlight | widget_setState | widget_annotation | widget_reveal`、`target_ids[]`、`variables{}`、`state_hash?` | 仅课堂/审计 | 仅允许四类动作；隐藏目标必须先 `widget_reveal` 再 `highlight/annotation`；变量变化不自动写掌握证据 |
| `question.bypass_asked` | 讲解中课堂聊天 | `classroom_chat_turn_id`、`scene_id`、`selection`、`question`、`answer_ref` | 仅课堂旁路记录 | **`forward_to_turn: false` 固定为 true 语义**：不调用 `/turn question`、不触发 `followup_agent`、不改教学进度；禁止形成双答 |
| `question.help_requested` | 题前求助意图 | `prompt_id`、`question_id`、`text`、`stage` | 受控转教学 | 课堂不得自行用开放聊天回答题前求助；桥接必须按后端当前 `actions` 走 `hint` 或 `question → student_turn → followup_agent`，结果由后端返回后再呈现 |
| `whiteboard.updated` | 白板 | `board_id`、`revision`、`content_ref` | 仅课堂 | 白板内容与对话上下文归课堂；不影响判题/进度 |
| `voice.position` / `voice.audio_ended` | 语音播放 | `request_id`、`segment_id`、`turn_id`、`audio_cursor_ms?` | 仅课堂播放位置 | 按语音契约 `requestId` 去重；音频结束只触发一次继续；失败回退字幕/计时/键盘 |
| `replay.requested` | 回看操作 | `target_kp_id?`、`scene_id/action_index`、`from_stage` | 仅浏览位置 | 回看只改变浏览位置，不写首次掌握证据、不跳过必答 gate；过期目标版本拒绝 |
| `page.switch_requested` | 同阶段普通页切换 | `target_scene_id/scene_version`、`from_scene_id` | 仅浏览位置 | 目标属于当前 stage 且非必答 gate；跨 stage/跨 KP 必须走后端教学路径 |
| `gate.submitted` | 必答理解检查作答 | `gate_id`、`questionVersionId`、`attemptId`、`lesson_session_id`、`kpId`、`response` | 受控提交 | 契约拟议：必须带后端下发 `gate_id` 且后端许可；前端/课堂不得本地解锁；由后端判题/放行 |
| `formal.answer_submitted` | 正式题提交（practice/review） | 见 4.3 提交字段 | 受控提交 | 必须转换为现有 `StudentAction.submit` 调用 `/turn`，走 `action_id + expected_version`；OpenMAIC 原生 quiz 判分不作为正式证据 |
| `classroom.error` | 课堂/Runtime | `error_code`、`message`、`retryable`、错误发生位置 | 无教学效果 | 带 `correlation_id`；桥接记录并回退，不假装已判题/已补救/已更新进度 |

> 原版 playback 的 discussion 确认/跳过、`cue_user` 对话交棒：由 OpenMAIC 执行并可作为课堂事件记录，但不是必答 gate，不能触发后端 `continue`/判题/推进。必答节点只有后端允许的 `continue` 或正式 `submit` 生效后才能推进。

### 4.3 正式提交字段映射（桥接 → 现有 `/turn`）

课堂侧正式提交（`formal.answer_submitted` / `gate.submitted` 中属于正式题的部分）必须被转换为现有 `POST /api/lessons/{lesson_id}/turn` 的 `StudentAction`：

```json
{
  "action": {
    "type": "submit",
    "action_id": "b1c2e3d4-5f6a-4b7c-8d9e-0f1a2b3c4d5e",
    "expected_version": 4,
    "input": {"kind": "numeric", "values": {"R": "5.0", "P": "36", "W": "8640"}},
    "think_s": 12.5
  },
  "correlation": {
    "lesson_session_id": "les_1",
    "questionVersionId": "iv_9",
    "kpId": "kp_1",
    "attemptId": "attempt_7f3c2a",
    "practice_kind": "practice"
  }
}
```

- 业务关联字段：`questionVersionId` 取当前 `QuestionPrompt.question_id`（现有 `iv_*` 不透明 ID）、`kpId` 取 `prompt.kp_id`、`lesson_session_id` 取 `lesson_id`、`practice_kind` 取 `prompt.stage`（`practice`/`review`）、`attemptId` 为桥接为本次作答生成的关联 ID（不作为幂等键，不替换现有机制）。
- 幂等与乐观锁继续由 `action_id + expected_version` 承担；不得另造由 `attemptId` 取代它的幂等。重复提交同一 `action_id` 只回放，不重复判题/写证据/扣费。
- 现有 BFF 请求体只接收 `action`；`correlation` 等附加字段须由下游实现时显式纳入契约/校验或放在桥接审计记录中，**在此之前不得假设现有 API 已接受/持久化它们**。
- 题前求助只能按后端 `actions` 走 `hint` 或 `question`（经 `student_turn → followup_agent` 受控可见性）；`rephrase`/`check_step` 继续复用现有适配层映射，不改图规则。

## 5. 鉴权与身份隔离

- **浏览器 ↔ BFF**：同源 BFF 会话 cookie（`HttpOnly`、`SameSite=Lax`，生产加 `Secure`）；`POST` 校验 `Origin`/`Referer` 白名单，不匹配 `403 forbidden`。未登录/失效 `401 unauthorized`；lesson 不存在或不属于当前学生当前实现返回 `404 lesson_not_found`（不泄露存在性）；显式无权资源 `403 forbidden`。
- **BFF/桥接 ↔ OpenMAIC Runtime**：只在服务端调用；学生 cookie 不转发给 Runtime，密钥/凭据不出服务端。Runtime 侧按租户/教师 owner 隔离课程库；MAIC-01 的 `OWNER_SINGLE_USER=true` / `teacher01` 只是本地单教师基线，**不是**多租户/生产认证验收。
- **每条命令/事件**都携带 `actor.tenant_id/student_id` 与 `binding.tenant_id/student_id/lesson_id`；接收方以认证态解析出的身份为准，任一字段不一致 → `bridge_identity_mismatch`（HTTP 403，或对 lesson 归属按现有 API 返回 `lesson_not_found`），拒绝且不写任何状态/证据；记录 `correlation_id`。
- 课程 owner/课程 header 与 `student_id` 的绑定由桥接持有；不同学生不得复用同一 OpenMAIC 课堂会话、同一聊天的 `controllerToken` 或同一列表缓存；跨学生/跨课事件、回执与断点一律失效。
- 角色权限：`student` 只能经 BFF 发起现有 `StudentAction`；`bridge_service` 只能同步服务端已生成的快照/绑定/命令；课堂不能自行 `accepted` 任何教学状态变更。教师审核/发布接口沿用现有 teacher 鉴权，不属于本桥接学生通道。

## 6. 幂等、顺序与失效

### 6.1 幂等

| 对象 | 幂等键 | 重复行为 | 不得发生 |
| --- | --- | --- | --- |
| 学生动作 `/turn` | `action_id`（客户端每逻辑动作生成一次；网络重试必须复用） | 后端**先**按 `action_id` 查找：completed 或 failed 且版本已推进 → 200 SSE 回放，仅一条 `turn_completed{replayed:true, snapshot}`（原 `turn_id`、新 `seq`、`version` 不变）；running → 409 `turn_in_progress`（可重试）；failed 且版本未推进 → 同 `action_id` 重执行（确定性 `submission_id` 与 `INSERT OR IGNORE` 防重复） | 重复判题、重复写 answer/evidence、重复扣费、重复推进 version |
| 开课 `POST /api/lessons` | 同学生同章 active 复用 | 返回原 `lesson_id`、`created:false`，不扣费 | 重复建课/扣课时 |
| 桥接命令 | `message_id`（命令时称 `command_id`） | 返回原回执且 `duplicate:true`；同 key 不同内容 → `bridge_command_conflict` | 二次执行命令副作用 |
| 课堂事件 | `(lesson_id, message_id)` + `classroom_seq` | 已见 `message_id` 或 `classroom_seq <= 已应用最大序号` → 去重丢弃/回执 `duplicate` | 重复写断点、重复弹 gate、重复转发 `/turn` |
| OpenMAIC Runtime 命令 | `Idempotency-Key` header | 返回原 `CommandReceipt{idempotencyKey, duplicate:true, resource, seq, state}`；同 key 不同资源/动作/请求体 → 409 `IDEMPOTENCY_KEY_REUSED`；被拒命令不消耗 key | 同一次课堂动作应用两次 |
| 语音播放/录音 | 语音契约 `requestId`/`turnId`/`segmentId` | `audio-ended` 按 `requestId` 只生效一次；迟到响应按 token 丢弃 | 旧音频覆盖新段、重复续播 |

### 6.2 顺序、乱序、过期与跨课

- `classroom_seq` 在每个 `lesson_id` 内由桥接/课堂事件通道单调递增、从 1 开始；**乱序判定只信该序号**，不信 `occurred_at_ms` 或客户端时钟。
- 收到 `classroom_seq <= last_applied_classroom_seq` → `bridge_stale_sequence`：去重忽略（或回放既有回执），不产生新效果。
- 收到 `classroom_seq > last_applied_classroom_seq + 1` → `bridge_out_of_order`：不应用，先向 Runtime/服务端对账（快照或流重放 `afterSeq`/`Last-Event-ID`），补齐后再应用；无法补齐则进入 `resync` 流程并以快照重建。
- Runtime 流帧 `caught_up` 表示 backlog（积压事件）结束；`resync`（`reason:"compacted"`）表示游标过旧，必须读取快照后继续。
- 过期/失效：课次 `status` 非 `active`（`ended`/`expired`）、或超过 `deadlines` 的到点结算、或绑定版本失配（BR-V3）、或 `gate_id` 未经后端许可仍提交 → 拒绝/不应用；过期事件不得自动推进教学或解锁 gate。
- 跨 `lesson_id` / 跨 `student_id` / 跨 `tenant_id` / 跨课程版本的事件一律 `bridge_identity_mismatch` 或 `bridge_version_mismatch`，不写入当前课次任何表/存储；保留审计日志。

## 7. 状态分离与恢复

### 7.1 状态分离

| 状态 | 存储位置 | 权威 | 是否影响 `Snapshot.version` | 恢复依据 |
| --- | --- | --- | --- | --- |
| 教学进度（`prompt`、`timeline`、`progress`、`answer`、`version`、`in_progress_turn_id`） | Python BFF SQLite + LangGraph checkpoint | 后端 | 是（成功非重放 turn +1） | `GET /state` 完整快照 |
| 浏览位置（当前场景/动作/目录位置） | OpenMAIC `CourseProgress`（`LearningPosition{sceneId, actionIndex}`）+ 桥接记录 | 课堂 | 否 | 恢复时独立读取，不用于教学恢复 |
| 讲解断点（segment/action/paused_reason） | 桥接课堂断点存储，按 `{tenant,student,lesson,plan_version_id,course_version,scene_version}` 区分 | 课堂 | 否 | 仅恢复播放位置；教学仍以 `Snapshot` 为准 |
| 对话/白板/互动变量/语音位置 | OpenMAIC 课堂/聊天/白板存储 + 旁路事件日志 | 课堂 | 否 | 独立恢复；不得伪造教学进度 |

### 7.2 恢复流程（首次启动、刷新、断线、崩溃、重连）

1. **先对账**：任何恢复先 `GET /api/lessons/{lesson_id}/state`（带认证 cookie）。比对本地 `version`、`prompt`、`timeline`、`in_progress_turn_id`；本地未确认的乐观状态丢弃，用返回快照整体替换。
2. **turn 进行中**：若 `in_progress_turn_id != null`，轮询 `/state`（约 1s）直到变 `null` 或超时；期间不允许发新动作，不生成新 `action_id`。
3. **动作结果未知/断流**：仍用原 `action_id`、原 `expected_version` 重发 `/turn`：completed → 回放流（`replayed:true`、version 不变）；failed 且版本未推进 → 服务端按同一 `action_id` 重执行（幂等写入防重复）；failed 且版本已推进/已结算崩溃窗口 → 回放当前快照。不得重复记账、重复判题或重复写证据。
4. **首轮 start**：开课返回 `status=="active" && prompt==null && in_progress_turn_id==null` 时发送 `start`；刷新/重连后若仍处于该状态且之前已发过 start，必须复用原 `action_id`（不要生成新值）。
5. **课堂恢复**：教学快照对齐后，校验绑定版本仍有效；有效则先 `classroom.restore_breakpoint` / 读取独立浏览位置恢复课堂断点，再按 `prompt.actions` 应用 gate；版本失效则 `revoke_binding` 并回退原版入口/重新解析，不给旧事件前进机会。
6. **最终一致**：任何 `turn_completed` 到达后以 `snapshot` 覆盖本地（含 `timeline` 整体替换、`prompt` 深相等）；普通成功 turn 不发送 `replayed:false`，回放流仅包含 `turn_completed{replayed:true}`。
7. **故障回退**：桥接不可用/版本不匹配/鉴权失败时保留原版课堂入口与现有 LangGraph 课堂；显示可追溯错误（带 `correlation_id`），不假装已判题、已补救或已更新进度；停止融合发布直到复验。

## 8. 错误模型与拒绝矩阵

现有 BFF 错误信封：`{"error": {"code", "message", "retryable", "retry_after_ms?", "details?"}, "snapshot"?}`；`/turn` 流内错误用 SSE `error` 事件后仍跟 `turn_completed`。桥接沿用该模型，并新增以下拟议错误码（实现前仅作为契约约定）：

| code | HTTP/通道 | retryable | 触发 | 必须效果 |
| --- | --- | --- | --- | --- |
| `unauthorized` | 401 | false | 未登录/会话失效 | 不读写任何状态 |
| `forbidden` | 403 | false | Origin/Referer 校验失败或显式无权 | 同上 |
| `lesson_not_found` | 404 | false | lesson 不存在或不属于当前学生 | 同上 |
| `version_conflict` | 409 + `snapshot` | false | 新 `action_id` 的 `expected_version != snapshot.version` | 客户端以 `snapshot` 替换本地，丢弃待发动作 |
| `turn_in_progress` | 409 | true | 同 lesson 有 running turn | 按 `retry_after_ms` 等待后用同 `action_id` 重试/轮询 state |
| `action_not_allowed` | 400 | false | 动作不在当前 `prompt.actions` 或 `start` 条件不满足 | 不改状态；重新对账 |
| `invalid_input` | 400 | false | 输入非法（kind/字段/空值等） | 不改状态，不扣作答机会 |
| `turn_failed` | 流内 | 视情况 | 图/LLM 失败且未降级 | version/prompt/timeline 不变；同 `action_id` 重试 |
| `bridge_unsupported_version` | 400/流内 | false | `schema_version` 未知 | 拒绝消息并记录 |
| `bridge_binding_missing` | 400/流内 | false | 缺身份/版本/绑定字段 | 拒绝，不执行 |
| `bridge_identity_mismatch` | 403（lesson 归属可映射 404） | false | 跨 tenant/student/lesson 或 actor 与绑定不一致 | 拒绝并审计，不写任何表 |
| `bridge_version_mismatch` | 409/流内 | false | plan/course/scene 版本失配、已过期或场景/动作不在绑定 | 令绑定失效/丢弃事件，不推进 |
| `bridge_stale_sequence` | 回执/忽略 | false | `classroom_seq <= last_applied` 或已见 `message_id` | 去重，不重复副作用 |
| `bridge_out_of_order` | 回执/缓冲 | true（先对账） | `classroom_seq` 出现缺口 | 不应用；对账/重放后补齐 |
| `bridge_command_conflict` | 409 | false | 同 `command_id` 不同 type/target/payload | 返回冲突，保留原回执 |
| `bridge_gate_required` | 400/流内 | false | 无 `gate_id`/后端许可尝试解锁/提交必答，或绕过原版聊天改走 `/turn question` | 拒绝，gate 保持锁定 |
| `bridge_runtime_unavailable` | 503/流内 | true | OpenMAIC Runtime/流不可用 | 保留原版入口；记录 correlation；有限退避重试 |

拒绝优先级（与现有 `/turn` 校验顺序兼容）：认证 → 身份/归属 → `action_id` 幂等查找 → single-flight → `expected_version` 乐观锁 → 动作合法性（`prompt.actions`/`start` 条件）→ 输入校验 → 限流 → 执行。桥接层在动作转发前执行同一顺序的版本/身份/顺序校验；**不得把非法动作/过期事件降级为普通课堂事件吞掉**。

## 9. 与 MAIC-01 Runtime 能力对齐

| 能力 | 状态 | 契约中的处理 |
| --- | --- | --- |
| 本地单教师 Runtime 启动/健康检查/课程导入/场景读取/导出恢复 | 已验证（MAIC-01，端口 3091，contract 0.35.0/runtime 1.7.0，`teacher01`） | 作为本地基线；课程与场景版本字段以 Runtime 快照/场景返回为准 |
| `CourseSnapshot.seq` / `CourseScene.seq` / `CourseScenes.remaining` 分页 | Runtime 契约/源码可见（`getCourseScenes` 的 `remaining` 需继续取全） | 绑定必须取完整场景并记录 `seq`/版本；取不全不得发布绑定 |
| `LearningPosition {sceneId, actionIndex}` 课程进度 API（`PUT/GET progress`） | Runtime 契约/源码可见；MAIC-01 未做进度 API 实测（`未验证`） | 仅用于浏览位置分离存储；不可替代教学进度；实测前不进入硬验收承诺 |
| `Idempotency-Key` + `CommandReceipt` 与事件 `seq`/`caught_up`/`resync` 流 | Runtime 契约/源码可见；本地基线未逐项压测（部分 `未验证`） | 桥接命令/事件重试按其语义设计；流断线用最后 `seq` 续读，`resync` 读快照 |
| 原版播放/输入打断暂停取消恢复/白板/角度互动/回起始场景/提问 UI | 页面事实已回报（基线截图证据） | 课堂执行面保留原版；只记录旁路事件，不作为教学证据 |
| `copyCourse` | **已回报 HTTP 501 `NOT_IMPLEMENTED`** | 永不作为接入前提；课程供给走版本化导入/已批准课程快照，不重试依赖 |
| speech / transcriptions | **已回报 `400 MISSING_PROVIDER`（无 provider）** | 默认无语音可用；回退字幕+原生计时/键盘；有 key 验收属于 MAIC-05 |
| 多租户/生产认证/owner 隔离 | `未验证`（基线仅单 owner `teacher01`） | 不宣称生产多租户；桥接身份隔离由部署配置与后续任务验收 |
| 实时生成新交互实验、官方聊天直连作为教学回答 | 未承诺/未验证 | 不进入依赖；题前求助/必答必须走 LangGraph 受控路径 |

## 10. 可执行验证与证据

- **契约 fixture（机器可读样例）**：`docs/openmaic-bridge-contract/fixtures/`，覆盖命令、事件、回执、拒绝案例与字段规则；`tests/test_openmaic_bridge_contract.py` 逐条校验。
- **现有 API 真实链验证**（同一测试文件，使用临时 SQLite + FastAPI TestClient，不访问网络/不读写 `data/`）：
  - 完整链：`POST /api/lessons` → `start` → `continue` → `skip` → `hint`/`submit`；断言 `action_id`/`expected_version`、`prompt.actions` gate、SSE `seq` 单调、`turn_completed.snapshot` 与 `GET /state` 一致、版本推进。
  - 重复/恢复：同一 `action_id` 重放（旧 `expected_version`）只返回 `turn_completed{replayed:true}`，`version` 不变，`answer`/grader 调用不增加；同一 `action_id` 失败重试不重复写证据（由现有套件覆盖并在本套件引用/复验关键断言）。
  - 过期/非法： stale `expected_version` → 409 `version_conflict` + `snapshot`；不合法动作（如 ContinuePrompt 发 `submit`）→ 400 `action_not_allowed`。
  - 跨身份：第二学生访问第一学生 lesson → 404 `lesson_not_found`；未登录 → 401；Origin 非法 → 403。
- **执行命令**：

  ```bash
  .venv/bin/python -m unittest -v tests.test_openmaic_bridge_contract
  .venv/bin/python -m unittest discover -s tests
  ```

- 证据与说明：`research/flow-example.md`（一次完整流）、`research/error-recovery.md`（错误/恢复样例）、`research/verification.md`（执行记录）；页面级桌面/移动/触摸验收仍由后续任务（MAIC-04/09）以实跑证据补齐，本任务不以夹具代替产品验收。
