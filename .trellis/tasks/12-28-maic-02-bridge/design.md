# 设计：教学桥接

## 权威边界

Python LangGraph 保存教学状态与决策；OpenMAIC 保存/报告课堂执行状态。桥接层不让播放进度替代教学进度，也不把未经版本校验的 scene/action 送入课堂。

## 标识与版本

前端现有契约 [`frontend/src/api/contract.ts`](../../../frontend/src/api/contract.ts) 要求每个动作携带 `action_id` 与 `expected_version`；OpenMAIC 桥接必须复用这两个语义，并补充 tenant/user、lesson、KP、segment、lesson-version、scene-version、sequence 和 correlation-id。服务端按版本和权限校验，客户端只执行当前有效版本。

`start`、`submit`、`question`、`hint`、`continue`、`retry`、`skip`、`rephrase`、`check_step` 等动作不是客户端自由开关：是否可发出由后端快照的 `actions` 列表限制。特别是主动 `skip/continue/submit` 必须接受后端 action gate，不能由 OpenMAIC 本地放行。

## 事件与恢复

命令通过受鉴权的双向通道发出；SSE `/turn` 只传递已排序的教学流，课堂事件回传执行结果/断点/错误。重复 `action_id` 必须回放而不是重新执行；`expected_version` 落后时拒绝或按既有幂等规则回放；低于已确认 sequence 或版本不匹配的事件失效。首次启动和重连不得重复记账、判题或写学习证据。重连先向 `/state` 对账，再从最后确认的断点恢复；浏览位置、讲解断点、教学进度分别恢复。

## 课堂对话与教学 turn 分流

- 原版 `lib/playback/engine.ts` 的 discussion 可确认/跳过；`lib/chat/pi/tools/cue-user.ts` 的 `cue_user` 是对话交棒信号。这些原生课堂行为由 OpenMAIC 呈现和执行。
- 讲解中任意追问、可选启发若由 OpenMAIC 直接回答，桥只记录旁路事件，不投 `/turn question`、不触发 `followup_agent`、不改变教学进度；不得形成双答。
- 题前求助必须走 LangGraph 现有 `hint` 或 `question → student_turn → followup_agent` 受控路径，OpenMAIC 只呈现返回内容；禁止官方聊天直连绕过教学 gate、泄题或自行改变状态。
- 真实教学 gate/student_turn 仍由后端决定。必答理解检查必须带 `gate_id` 并有后端许可；不可把可跳过的 discussion 当作必答锁。正式 `submit` 仍按 `practice/review` 等后端 prompt/actions 规则执行。
- 结束后回到同题或原讲解断点；过期事件不得自动前进。

### 分流例子

- 普通讲解追问“为什么弧长变了”：OpenMAIC 在当前课堂上下文中回答，桥只记旁路事件，讲解结束回到原句/原断点；客户端不投 `/turn question`，不触发 `followup_agent`，不改教学进度。
- 正式题前求助“告诉我答案”：客户端不能自行选择路径；只能按后端当前 `actions` 走受控 `hint` 或 `question → student_turn → followup_agent`，OpenMAIC 只呈现后端返回的提示，随后停在同题等待，不自动 submit、换题或前进。

## 故障策略

桥接不可用时保留原版课堂入口；不得假装已判题、已补救或已更新进度。错误要带 correlation-id，且不重复写证据。
