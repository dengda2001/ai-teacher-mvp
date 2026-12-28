# MAIC-06 设计

## 权威边界与原生互动

所有学生可见的呈现、作答、提示和随时插话交互经 OpenMAIC 原生课堂承载；LangGraph 是唯一判定、证据和路由权威。普通讲解中的随时插话、可选启发或澄清由 OpenMAIC 原生回答呈现，不投正式 `question`，也不与后端再答一遍；它不能旁路成无限制直连聊天。

`runtime/teaching/nodes.py` 的现有边界保持不变：

- `student_turn` 是共享闸门，只接受 `continue/question/retry`（`skip` 仅允许 `explain_kp`）；pending question 已存在时转给 `followup_agent`，不会重复 interrupt。
- 必答状态下题前求助只能走后端受控 `hint`，或走 `question → student_turn → followup_agent`；OpenMAIC 只呈现返回内容。`followup_agent` 按 `last_node` 控制可见性，题前不讲答案/完整解法，判题反馈后才可讲错因。
- `practice` 选择 approved practice，`hint` 只递增提示级别并重新呈现同题，`question` 回 `student_turn`；真正提交才去 `grade`。`review` 只收复习答案并由 `review_grade` 判定，例题由 worked-example 节点处理；非 `student_turn` 的自由对话不产生判题。
- `cue_user`、`skip`、结束 QA、页面完成等呈现动作不解除必答；只有后端允许的 `continue`/正式提交和相应路由推进 gate。回同题保留草稿、`hint_level`、`hint_text` 与当前题版本。

## 正式题、提示与提交

OpenMAIC 负责画布、输入控件、反馈呈现、暂停/恢复和提示按钮；LangGraph 接收标准化提交并唯一决定 verdict、提示级别、掌握证据、必答 gate 与下一路由。正式题携带统一业务关联字段：`questionVersionId/kpId/lessonSessionId/attemptId`；`attemptId` 只做业务关联，不替代现有幂等机制。

现有 BFF 继续以 `action_id + expected_version` 做请求幂等和版本冲突控制；不得另造一套由 `attemptId` 取代它的幂等。统一事件字段映射应保留 `action_id`、`expected_version`、`lesson_session_id`、`attemptId`、`questionVersionId`、`kpId` 和 `practice_kind`。

正式审核题与临时题/例题隔离：临时题和例题不计掌握，正式题提交走 `practice → grade`，复习题走 `review → review_grade`，不在 `student_turn` 判题。四级提示固定为重述、回忆、思路辅助线、完整解法；提示后必须换题独立验证，提示、重做、回看不能冒充首次独立证据。反馈后可以回 `student_turn` 追问错因，但追问不产生新答案或新掌握证据。

## 状态、恢复与失败

`attemptId` 关联原答、题目版本、提示级别、判定状态和待复核原因；同一提交的幂等性仍由 `action_id + expected_version` 保证。重复提交、刷新、断线恢复原 attempt 和草稿，不重复证据或扣费。

判题超时/模型异常 → `pending_review`，保留答案和必答门槛，不扣错、不放行；渲染失败保留文本和重试入口，不能绕过必答。随时插话、可选启发和页面动作均不得改变 verdict/mastery/route。

## 与语音契约的关系

语音仅是 OpenMAIC 的呈现/输入通道，不改变本设计的判题权威。TTS 可选字段以 [OpenMAIC Runtime SDK 的 `SynthesizeSpeechBody`](https://github.com/THU-MAIC/OpenMAIC/blob/de331b9dcccf62d51475637292b091ef61f2c6c3/runtime/contract/generated/sdk.ts#L2215-L2240) 为准：`text`（必填）、`voice`、`speed`、`providerOptions`、`preview`、`resumable`、`metadata`；TTS 失败回退字幕/计时。
