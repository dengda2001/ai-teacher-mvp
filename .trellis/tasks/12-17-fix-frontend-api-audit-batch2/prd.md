# 前端接口契约与原型批2定稿（P1–P9）

## Goal

把已最终确定的批2产品决策（P1–P9）落入 `docs/frontend-api.md`、`docs/frontend-contract/types.ts`、`docs/frontend-contract/fixtures/*.jsonl`、`docs/prototypes/student-interaction.html` 与截图，使契约/类型/fixture/原型最终且内部自洽，并清除所有 `TODO(批2)`。

## 决策覆盖

- **P1 复习反馈门**：提交复习后停在 `student_turn(last_node="review_feedback")` 并输出 `FeedbackPrompt`；types 增加必填 `stage:"practice"|"review"`、可选 `progress`（1-based，review）；review 无 `mastery`，`actions` 只含 `continue`（primary）+`question`（ghost），无 retry/hint；支持反馈后追问并返回同一 gate；continue → 下一道 review 题或最后一道 → `review_end` → 同 turn explain 流；timeline `ReviewEntry` 含 verdict/detail/feedback/attempt；原型新增 review 反馈态与 `14-review-feedback.png`；新增 fixture `10-review-submit-feedback.jsonl`；更新所有 FeedbackPrompt 加 `stage`。
- **P2 needs_judge/error 后允许 retry**：图不变，`student_turn` 在 attempt<MAX_ATTEMPTS 时无论 verdict 都可给 retry；前端原样渲染 `actions`；清除“只显示继续/不显示重试”等旧说法，更新 §7.3 与原型文案（如相关）。
- **P3a/b/c + P9 幂等/回放/失败/持久化**：固定校验顺序（auth 401 → lesson 404 → action_id 幂等查找优先 → single-flight/运行中 409 `turn_in_progress` retryable → expected_version 409 → action_not_allowed 400 → invalid_input 400）；已完成 action_id 回放仅发 `turn_completed{replayed:true,snapshot}`、原 turn_id、新 session seq、版本不变、明确豁免首事件 `turn_started`；幂等记录状态 running|completed|failed 持久化；失败重试按 checkpoint/版本是否推进判断 replay 或同 action_id 重执行，DB 写幂等；不发送 `replayed:false`；持久化表位于主 SQLite DB 的适配层表（见 `docs/contracts.md`），移除“内存可先”表述，注明 API 进程内 per-lesson 锁与多 worker 限制；D14/§2.3/§3/§6.6/§8/§11 同步。
- **P4a 过期结算 + review continue 边界**：active 课次超过 `ends_at`（含 >60s grace）不自动过期/丢弃；`GET state` 仍返回 `status:"active"` 与已过期 lesson deadline；任意动作/晚到 resume 触发图时间盒守卫 → `SummaryPrompt`、`ended_reason:"timeout"`、写 `lesson_timeout` 事件 + `lesson_summary` memory；前端不自动发送；`POST /api/lessons` 遇过期 active 返回原课次 `created:false`；`status:"expired"` 仅用于显式过期；review 截止前 `continue` 安全重停原题，到点后先走 deadline → `review_end`；lesson 与 review 截止相等时 lesson 超时优先 → summary；§6.1/§6.5/§6.6/types 注释同步。
- **P4b 显式 start + 纯 JSON 开课**：`POST /api/lessons` 纯 JSON 请求 `{chapter_id?}`、响应 `{lesson_id, created, snapshot}`（`OpenLessonResponse`），错误用 JSON 信封；`ActionType`/`StudentAction` 增加 `start`（仅 active + prompt==null + in_progress_turn_id==null 合法）；移除 `lesson_opened` / `LessonOpenedEvent` / `OpenLessonStreamEvent`；前端 boot/open 流程（调用开课→必要时自动 POST start，失败重试复用 action_id；in_progress 轮询；多标签页 loser 409 turn_in_progress 后轮询）；fixtures 删除 lesson_opened，seq 从 1 开始，首轮 `turn_started action_type:"start"`；§2.2/§2.5/§5/§9/§12 与序列图同步。
- **P5 retry 表单/提示策略**：表单身份以 `question_id`（+ form epoch）；`prompt_id` 仅实例标识；新题清空输入+提示；hint/followup 保留输入与提示；retry 保留输入、清空提示（对应 hint_level=0/hint_text=None）。更新文档/types 注释与原型 `handleAction("retry")`，Playwright 验证。
- **P6 输入校验**：numeric 必须恰好包含全部 `input.fields[].key`（缺键/多余键 → 400 invalid_input）；字段值可为空串 `""`（视为未作答，判分器判错；允许部分作答）；short_text 纯空白 → 400 invalid_input；非数字字符串客户端/服务端不拒绝（grader 解析或判错）；前端仅当所有答案字段为空时禁用提交；§3.1/§8、types 注释、原型 submit 禁用逻辑与 Playwright 验证；保留 attempt 缺失时适配层读 state 的说明。
- **P7 认证**：同源 BFF HttpOnly + SameSite=Lax session cookie；M1a dev-only `POST /api/auth/dev-login` 设置 demo-student session cookie；POST 端点校验 Origin/Referer（CSRF 防护，无独立 CSRF token）；401/403 错误码与前端处理；`GET /api/me` 返回 `{student_id, display_name}`（`MeResponse`）；localStorage key `ait:lesson:{student_id}`；logout 清本地存储；EventSource 可携同源 cookie；§2.1/§6.6/§8/§9 同步。
- **P8 M1a 无试听**：M1a `POST /api/lessons` 恒用 `single_40min`（扣 1 课时，`credit_txn.reason=lesson_use/2`，每 lesson_session 唯一）；trial_40min 延后到 M1b（记录对 PRD M1a“学生可试听”的偏差）；开课顺序：auth → chapter 检查（completed→409 chapter_complete；NEEDS_REVIEW 或无可用可教学 KP→409 chapter_not_available）→ active 复用（不扣费，含过期 active）→ 余额检查（402 insufficient_credit）→ 事务建 session+扣 1 课时+lesson_started/credit_used 事件 → 返回 v1 快照(prompt:null)；§2.2/D15/§8/§7.2/§11 同步，保留 `chapter_not_available` 错误表项。
- **§0 决策摘要**：更新 D1–D18 相关项并新增 D19+ 汇总批2最终决策，清除 `TODO(批2)` 与旧矛盾表述。

## Constraints

- 只修改 `docs/frontend-api.md`、`docs/frontend-contract/types.ts`、`docs/frontend-contract/fixtures/*.jsonl`、`docs/prototypes/student-interaction.html`、`docs/prototypes/screens/*.png`（以及本任务目录/临时脚本）。
- 不触碰后端/runtime/db/tests，也不修改 `docs/teaching-graph.md`、`docs/graph-handoff.md`、`docs/contracts.md`。
- 不 git commit / push。

## Acceptance Criteria

- [x] 无任何 `TODO(批2)` 标记；`lesson_opened`、trial 试听旧逻辑、内存幂等旧建议、`needs_judge/error` 禁止 retry、“retry 清空草稿”等旧表述全部清除/更新。
- [x] 更新后的 fixture 校验脚本通过（JSON、envelope、seq 从 1 连续、timeline 累计、prompt 事件深相等、合法 actions、FeedbackPrompt 均带 stage、TurnEvent 无 lesson_opened、replay 规则）。
- [x] `tsc --noEmit --strict --target ES2020 --module ES2022 docs/frontend-contract/types.ts` 通过。
- [x] Playwright 覆盖全部场景与交互：无 pageerror/console error/undefined；retry 保留输入/清提示；空表单禁用 submit；review 提交→反馈→追问→continue 流程；ask/followup 正常。
- [x] 重新生成全部 clean 截图（1440x900，mobile 390x844）并新增 `14-review-feedback.png`，§12 索引与实际文件一致。


## 实施记录（批2）

- 契约文档 `docs/frontend-api.md`：更新为 v2 定稿，§0 新增 D19–D27 并替换 §0.1 为 P1–P9 最终决策摘要（含 P8 对 PRD M1a 试听的偏差记录）；重写 §2.1–§2.3（纯 JSON 开课、`OpenLessonResponse`、`start` 动作、校验顺序/幂等回放/失败重执行、`turn_idempotency`/`turn_log` 引用）、§3（动作与输入校验/表单策略）、§4（`FeedbackPrompt.stage`/review feedback/过期语义）、§5（移除 `lesson_opened`）、§6（boot/start 流程、复习反馈门、过期结算、review continue 边界、刷新断线多标签与 401/403）、§7（review_feedback 映射、持久化表、P8 开课顺序）、§8（错误码含 `chapter_not_available`、needs_judge/error retry、401/403）、§9/§11/§12（升级路径、对齐清单、fixtures/截图索引）。清除全部 `TODO(批2)` 与旧表述。
- 类型 `docs/frontend-contract/types.ts`：`ActionType`/`StudentAction` 增加 `start`；`FeedbackPrompt` 增加必填 `stage`、可选 `detail`/`progress`；`ReviewEntry`/`GradedQuestionEntryBase` 带 `attempt`；移除 `LessonOpenedEvent`/`OpenLessonStreamEvent`；新增 `OpenLessonResponse`/`MeResponse`；更新过期、失败/回放、输入校验等注释；`tsc --strict` 通过。
- Fixtures：01–09 移除 `lesson_opened`、seq 从 1 起、各 FeedbackPrompt 补 `stage:"practice"`；03 尾部追加 `turn_completed{replayed:true}` 回放示例；新增 `10-review-submit-feedback.jsonl`（两道复习题：提交→review 反馈门→反馈后追问→下一题→提交→反馈门→最后 continue 同 turn explain 流）。更新 /tmp 校验脚本并全部通过（10 个文件）。
- 原型 `docs/prototypes/student-interaction.html`：新增 `review_feedback` 场景与复习提交→反馈门→追问→下一题/进入讲解流程；反馈面板支持 review stage（无 mastery/progress/复习倒计时）、detail、needs_judge/error retry 文案；retry 保留已输入值、清空提示；所有题目 prompt 全空时禁用提交并实时更新；时间线 review/practice 展示 attempt/detail；清除 TODO。
- 截图：重新生成 13 张 clean 截图（1440×900，mobile 390×844），新增 `14-review-feedback.png`，§12 索引一致。
- Playwright：148/148 交互断言通过（全部 13 场景 clean/non-clean 无 pageerror/console error/undefined、布局 dock 可见；空表单禁用提交、retry 保留输入清提示、复习反馈完整流程、追问/提示/过期/移动端/自动滚动）。fixture 校验 `OK: 10 fixture files validated`；`tsc` `TSC_OK`。
