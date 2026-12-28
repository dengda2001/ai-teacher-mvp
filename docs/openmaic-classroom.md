# OpenMAIC 原生课堂网关（MAIC-04）

> 实现日期：2026-12-28。依赖 [MAIC-02 桥接契约](openmaic-bridge-contract.md) 与 [MAIC-03 场景契约](openmaic-scene-contract.md)。实现：`app/openmaic_bridge.py`（消息校验参考实现）、`app/openmaic_classroom.py`（课堂网关 `ClassroomController`）；测试：`tests/test_openmaic_classroom.py`。上游原版课堂行为证据见 [MAIC-01 基线](../.trellis/tasks/archive/2026-12/12-28-maic-01-runtime/research/baseline.md)。

## 1. 职责与边界

- OpenMAIC 原生课堂（固定 `de331b9`）执行入口、场景/动作播放、互动实验、课内聊天呈现、语音播放位置、白板和回放；**不重写 OpenMAIC 界面**。
- Python LangGraph/BFF 独占教学路径、必答 gate、正式判题、提示策略、补救、进度与学习证据；`/api/lessons`、`/turn`、`/state` 不变。
- `ClassroomController` 是纯内存网关：把权威快照映射为桥接命令、校验并路由课堂事件、维护与教学进度分离的课堂状态；不访问网络、不起定时器、不写教学数据库、不直接判题。
- 不使用旧 `ReadingPace`/阅读定时器驱动课堂，不用播放进度写教学进度；`classroom.error`/Runtime 不可用时停在/回到原版入口并记录 `correlation_id`。

## 2. 课堂能力矩阵（原版行为 → 桥接命令/事件 → 权威/回退 → 证据）

| 课堂能力 | 原版行为/证据（MAIC-01） | 桥接命令/事件（MAIC-02/04） | 权威与回退 | 自动证据 |
| --- | --- | --- | --- | --- |
| 原生入口与播放 | 课堂页打开/播放/暂停/输入打断取消恢复/回首场景重播（`baseline.md` 页面事实与 `evidence/*.png`） | BFF→课堂 `classroom.sync_snapshot`、`classroom.play_segment`、`classroom.restore_breakpoint`、`classroom.revoke_binding` | 进入/播放由后端快照与场景计划绑定决定；版本/身份失配拒绝，回退原版入口 | `test_classroom_commands_events_gate_and_no_teaching_side_effects`（命令校验、版本绑定、回退）；`test_recovery_refresh_and_state_separation` |
| 互动实验 | 互动场景滑块角度 `60→61` 后界面更新（`interactive.png`） | 课堂→BFF `interaction.widget_changed`（仅 `widget_highlight/widget_setState/widget_annotation/widget_reveal`） | 只读审计/课堂变量，不是掌握证据；非法动作拒绝不消耗序号 | 课堂测试：合法 `widget_setState` 通过、`spotlight` 拒绝；MAIC-03 四类动作与 reveal 顺序测试 |
| 课内聊天追问（旁路） | 课堂内 `t` 输入提问/取消（`question.png`，原版回答依赖配置） | 课堂→BFF `question.bypass_asked`（`forward_to_turn:false`） | 仅记旁路对话；**不调用 `/turn question`、不触发 `followup_agent`、不改进度**；桥接失败保留原版入口 | 课堂测试断言 `route=bypass_recorded`、`call_turn=false`、`student_action=null`、后端 `version/timeline` 不变 |
| 题前求助 | 原版课堂讨论/聊天可展示回复 | 课堂→BFF `question.help_requested` | 课堂不直接回答泄题；按后端当前 `prompt.actions` 走 `hint` 或 `question→student_turn→followup_agent` 受控路径；无可用动作拒绝 | 课堂测试：讲解期路由 `backend_question`；练习 gate 路由 `backend_hint`（建议 `hint`），真实 `/turn hint` 后回同题 |
| 语音/字幕位置 | 无 provider 时 `400 MISSING_PROVIDER`（MAIC-01）；语音字段见 [语音契约](openmaic-voice-contract.md) | 课堂→BFF `voice.position`、`voice.audio_ended` | 仅呈现/播放位置；当前实例先收到有效 `voice.position`，且当前场景、未锁、无进行中回合、允许 `continue` 且 request/segment/turn 全匹配时才接受结束；失败回退字幕/计时/键盘 | 课堂测试：未开始/未知/旧段/锁内结束均不继续；同 `request_id` 重复结束第二次 `continue_trigger=false` |
| 白板 | 白板可打开/关闭并截图（`whiteboard.png`） | 课堂→BFF `whiteboard.updated` | 白板内容仅课堂存储/引用，不改判题/进度 | 课堂测试 `whiteboard.updated` 存储且后端不变；刷新恢复保留 |
| 回放/回看 | 回起始场景后再播放成功（MAIC-01） | 课堂→BFF `replay.requested`、`playback.position_changed` | 只改浏览位置；不写首次掌握证据、不跳过 gate；过期目标拒绝 | 课堂测试：`replay.requested` 改 `browse_position`，gate 仍锁定、教学版本不变 |
| 同阶段普通页切换 | 原版目录/上一页下一页场景切换（`classroom.mjs` 场景切换） | 课堂→BFF `page.switch_requested` | 仅同 stage/同计划场景且版本匹配、非必答 gate 时允许；只改浏览位置/当前浏览场景；跨 stage/未知场景拒绝 | 课堂测试：slide↔interactive 同阶段切换通过；`scene_unknown` 拒绝；gate 锁定时返回 `bridge_gate_required` |
| 必答 gate | 原版 discussion 确认/跳过不是必答锁 | BFF→课堂 `classroom.set_required_gate`（`gate_id`/`allowed_actions`/`locked`）；课堂→BFF `gate.submitted` | gate 由后端快照派生（`derive_gate`）；`gate_id` 必须与当前 prompt 匹配且 `submit` 在后端 `actions`；课堂事件不本地解锁 | 课堂测试：旧 `gate_id` 拒绝；新 `gate_id` 仅路由 `backend_gate_submit`，`gate_still_locked=true`；hint 后 `gate_id` 随 `prompt_id` 变化 |
| 正式提交/判题 | 原版 quiz 实时判分不是本项目正式证据 | 课堂→BFF `formal.answer_submitted` → `map_formal_submit` → 现有 `POST /turn` `StudentAction.submit` | 后端唯一 verdict/mastery/answer；`action_id+expected_version` 幂等；重复提交只回放不重判 | 课堂测试：真实 `/turn` 提交判题 1 次、新增 `answer` 1 行、反馈 `correct`；同 `action_id` 重放后 grader/answer 不增加 |
| 刷新/断线/恢复 | API 侧 `/state` 重建与 SIGKILL 恢复（`docs/reliability.md`、`test_api_bff.py`） | `reconcile`：`wait`/`start`/`retry_same_action`/`ready`；`classroom.restore_breakpoint` | 先 `GET /state` 对账；`in_progress` 等待不重发；pending 复用同 `action_id`；断点/浏览/对话/白板独立恢复；版本失效不恢复旧断点 | 课堂测试：状态 JSON round-trip + `GET /state` 对账、wait、pending 重用、断点恢复命令校验、无重复 `answer` |
| 故障/回退 | `copyCourse 501`、speech `400 MISSING_PROVIDER`；页面失败保留原版 | `classroom.error`、`bridge_runtime_unavailable` | 记录错误/关联 ID，回退原版入口；不假装已判题/已补救/已更新进度 | 课堂测试：`classroom.error` → `fallback=native_openmaic_entry`；`runtime_available=false` → `bridge_runtime_unavailable(retryable)` 无副作用 |

## 3. 必答 gate 规则

- `derive_gate(snapshot)`：仅 `prompt.kind=="question"` 且 `stage in ("practice","review")` 时 `locked=true`，`gate_id="gate:{prompt_id}"`，`required_kind` 为 `required_practice`/`required_review`，`allowed_actions` 取后端 `prompt.actions`。
- `classroom.sync_snapshot.payload.attemptId` 必须来自真实 prompt：优先 `prompt.attempt_id`，其次 `prompt.attemptId`，两者都缺失时使用 `attempt:{prompt_id}`。课堂不得自行生成或沿用旧 attempt。
- 课堂命令 `classroom.sync_snapshot`/`classroom.set_required_gate` 携带 gate；gate 身份由 `gate_id`（`gate:{prompt_id}`）推导，课堂不能本地解锁，只有后端快照经 `/turn` 推进（正式提交/允许的 continue）后 gate 才随新快照变化。
- `gate.submitted` 必须匹配当前 `gate_id` 且后端 `actions` 含 `submit`；`hint`/`question` 改变 `prompt_id` 时旧 `gate_id` 立即失效。
- gate 锁定时 `page.switch_requested` 拒绝（`bridge_gate_required`）；`replay.requested` 只允许回看已有动作位置，不改教学进度且 `gate_stayed_locked=true`。
- gate 锁定时拒绝旁路追问（`question.bypass_asked`）、discussion 确认/跳过和 `cue_user` 交棒均不属于解锁依据；不得借此旁路课堂 gate。

## 4. 对话分流

- **讲解中旁路追问**：课堂原生回答 → 上报 `question.bypass_asked{forward_to_turn:false}` → `ClassroomController` 只追加 `dialogue` 记录，返回 `route="bypass_recorded"`、`call_turn=false`、`student_action=null`；不投 `/turn question`、不触发 `followup_agent`、不产生 `followup` timeline 条目、不改进度。
- **题前求助**：上报 `question.help_requested` → 预检当前 `prompt.actions`：含 `hint` 则路由 `backend_hint`，否则含 `question` 则 `backend_question`；都不含则拒绝 `action_not_allowed`；课堂不直接回答。调用方按建议动作发现有 `/turn`，返回同题/同反馈门，允许时保留原断点。
- **正式提交**：`formal.answer_submitted` 必须带 `prompt_id`，并校验真实当前 prompt 的 `prompt_id`、`question_id`、`kp_id`、`attemptId`（来源同上）、`stage/practice_kind`、`lesson_session_id` 与当前课堂 binding；同时要求同课、当前 gate 锁定且后端允许 `submit`。`map_formal_submit` 生成 `{type:"submit", action_id, expected_version, input, think_s?}` 与 `correlation`；`action_id` 为逻辑提交幂等键，重试复用；关联字段不替代幂等键。

## 5. 状态分离与恢复

`ClassroomController.state` 独立保存：`browse_position`、`breakpoints{segment_id:{scene_id,scene_version,action_index,paused_reason,updated_seq}}`、`dialogue`、`whiteboard`、`voice{position,end_requests}`、`interaction`、`widget_state`、`audit`、`errors`、`gate`、`last_classroom_seq`、`seen_event_ids`、`applied_commands` 等；**不包含** `prompt`/`timeline`/`answer`/`mastery`/`verdict`/`kp_progress` 等教学真相。`export_state()` 可 JSON 序列化用于刷新恢复。

`reconcile(snapshot, pending_action?)`：

1. 先 `apply_snapshot` 对齐后端 `version/prompt/gate/in_progress_turn_id`，不重置课堂状态。
2. `status != active` → `read_only`；`in_progress_turn_id != null` → `wait`（`poll_ms=1000`）。
3. `prompt == null` → `start`（`expected_version=snapshot.version`；`pending_action` 存在时返回 `reuse_action_id`，必须复用原 `action_id`）。
4. 否则 `ready`（`restore_breakpoint` 为断点恢复命令或 `null`）；`pending_action` 存在 → `retry_same_action` 复用原 `action_id`/`expected_version`。
5. 断点所在场景版本失配时 `build_restore_breakpoint_command` 返回 `None`，不恢复旧断点，改走失效/重新绑定路径（02 契约 `bridge_version_mismatch`/`revoke_binding`）。

## 6. 失败与回退

- 任意事件校验失败（身份/版本/乱序/过期/gate/非法动作）返回 `accepted:false` 与契约错误码，不消耗 `classroom_seq`、不写课堂状态、不写学习证据。
- 播放/回放事件的 `action_index` 必须是当前场景动作数组中的真实整数索引；无效索引在事件去重和 `seen_event_ids` 写入之前拒绝，保持原事件可安全重试。
- `classroom.error` 记录错误并返回 `route="fallback", fallback="native_openmaic_entry"`；`runtime_available=false` 返回 `bridge_runtime_unavailable(retryable=true)`。
- 不完整/未验证的集成：真实 OpenMAIC 页面与桥接网关的端到端浏览器联调、桌面/移动/触摸页面验收仍需在实际集成环境执行；本任务以原版基线证据（MAIC-01）+ 网关自动测试证明命令/事件/权威边界，不把自动测试冒充页面验收。

## 7. 验证命令

```bash
.venv/bin/python -m unittest -v tests.test_openmaic_classroom tests.test_openmaic_bridge_contract
.venv/bin/python -m unittest discover -s tests
```

## 8. 本次返修验收证据

- 实例锁：`ClassroomController` 使用实例级 `RLock` 包住事件处理；`test_concurrent_replay_and_import_are_scoped_to_one_classroom` 的 8 路并发重放只接受一次、其余均为 `accept_duplicate`，课堂错误只写一条。
- 恢复绑定：导出的 `restore_key` 绑定 tenant/student/lesson/plan/course、快照版本、prompt/question/stage/attempt/kp 与场景版本；刷新恢复或跨课/跨题快照不匹配时不导入课堂状态、不恢复断点。
- 播放索引：无效索引在 `seen_event_ids`/序号消费前拒绝，状态保持不变；损坏断点不生成恢复命令。
- 页面范围：本次仅执行 Python 网关自动化测试（当前 MAIC-04/05 定向 discover 共 29 项）；未执行真实 OpenMAIC 浏览器、桌面端或移动端页面验证，不将其报告为通过。

## 9. MAIC-05 语音播放资格

- 取消或切段会使旧的 pending/committed 音频作废；迟到完成与 `audio_ended` 不得覆盖或继续新段。
- 刷新恢复必须重新收到有效 `voice.position`；快照变化、回放、切页或保存断点都会清除当前播放资格。之后的结束事件必须重新匹配当前实例的 `request_id`、`segment_id`、`turn_id`、场景与 `continue` 权限。
- 锁定 gate 或存在 `in_progress_turn_id` 时拒绝继续；未知、未开始、过期和旧段结束均为无副作用拒绝。该契约以 mock/无 key 自动化证据为准，不代表真实 provider key 或页面联调已验证。
