# 前端接口契约 · 学生端（M1a）

> v2 · 2026-12-17（批2 定稿：P1–P9）
> 状态：**最终定稿**（逐项决策见 §0；批2 最终决策摘要见 §0.1）。
> 配套：
> - 类型定义：`docs/frontend-contract/types.ts`
> - 事件流样例：`docs/frontend-contract/fixtures/*.jsonl`
> - 交互原型：`docs/prototypes/student-interaction.html`（截图在 `docs/prototypes/screens/`）
> - 后端图与契约：`docs/teaching-graph.md`、`docs/contracts.md`

---

## 0. 决策摘要（本次 grilling 收敛的结论）

| # | 决策点 | 结论 | 核心理由 |
|---|---|---|---|
| D1 | 传输形态 | **开课纯 JSON + turn 单请求 SSE（服务器推送事件，Server-Sent Events，方案 1）+ 升级接缝** | 开课/错误走 JSON 响应，图 turn 用 SSE 贴合「resume 一次 → 流式输出 → 停在 interrupt（中断）」的图模型；留下接缝后可升级持久 SSE（方案 2，见 §9） |
| D2 | 接口抽象层次 | **后端适配层输出规范化视图模型**，前端不碰节点名/原始 interrupt 字段 | 节点 payload 字段不一致且有缺项，前端只按 `kind` 渲染 |
| D3 | Turn 协议 | **增量事件 + 终帧快照（snapshot）** | 流中用增量更新，`turn_completed` 用完整快照对齐；服务端是唯一真相 |
| D4 | 主界面形态 | **时间线（timeline）+ 固定交互区** | 讲解/追问/历史按时间线流式呈现；当前可操作卡片固定在底部不滚走 |
| D5 | 流式期间的输入 | **可打字、禁用发送** | 图在流式节点内不能被 interrupt；不排队、不取消，无额外状态 |
| D6 | 学生提交载荷 | **结构化输入 + 适配层序列化** | 前端只维护「字段 key → 字符串」，由后端转换判分器格式 |
| D7 | 动作按钮与提问 | **服务端下发按钮列表（`actions`）+ 折叠「问老师」输入条** | 各阶段允许的动作不同（review 无 hint/retry、example 有 skip 等），避免死按钮与误输入；前端原样渲染 `actions` |
| D8 | 输入规格 | **可扩展判别联合（discriminated union），支持 numeric / short_text / multi_part，choice 可用于小问** | M2 加题型是纯新增分支；服务端只发选项不标对错（symbolic 为 M2 answer_type=1 占位） |
| D9 | 提示（hint） | **practice prompt 带 `hint: {level, text} \| null`；hint 动作非流式返回新 prompt；retry 清空提示但保留输入** | 由子代理修复：LLM 生成 + 离线确定性兜底 + 泄漏守卫；review/example 暂不支持 hint |
| D10 | 计时与到点 | **前端倒计时只提示；不自动发送；下次学生操作才结算** | 不引入服务端定时推送；图 resume 入口时间盒守卫；过期的 active 课次不自动丢弃，任意动作触发 summary（`ended_reason:"timeout"`）；review 截止前 `continue` 安全重停原题，到点后先走 deadline |
| D11 | 历史记录来源 | **快照自带服务端完整 timeline；turn log 持久化** | 刷新/换设备直接重建时间线；流式时前端本地追加，终帧快照整体替换；turn/timeline 日志与幂等记录持久化在主 SQLite DB 的适配层表（§7.2） |
| D12 | 追问后回原题 | **修图：追问回答完回原节点**（review / worked_example / practice / review_feedback）；explain_kp / grade 回 `student_turn` 闸门 | 由子代理修复图 bug + 补图级测试；前端直接收到原题 prompt（explain/feedback 回对应 Continue/FeedbackPrompt） |
| D13 | 端点与会话 | **Lesson 资源风**：`POST /api/lessons`（纯 JSON）、`POST /api/lessons/{id}/turn`（SSE）、`GET /api/lessons/{id}/state`；同源 Cookie 认证 + `GET /api/me` + dev-only `POST /api/auth/dev-login`；调试保留 `GET /api/trace` | 以 `lesson_session` 为中心；开课事务在 API 层；身份通过 HttpOnly Cookie 携带 |
| D14 | 幂等与并发 | **action_id 幂等键（持久化，优先于 expected_version 校验）+ expected_version 乐观锁 + 断连不中断 turn + 回放流** | 覆盖双击提交、弱网重试、多标签页冲突、刷新恢复；重复已完成 action_id 返回仅含 `turn_completed{replayed:true}` 的回放流；失败记录可重执行或按进度回放 |
| D15 | 开课与下课 | **幂等 `POST /api/lessons`（纯 JSON）**；M1a 恒用 `single_40min` 扣 1 课时、无试听逻辑；无课时 402、章节完成 409、章节不可开 409；过期 active 直接复用不扣费；summary 后由学生主动点「开始下一节」 | 不会自动扣课时；重复开课复用 active 课次（含过期未结算课次） |
| D16 | 错误模型 | **分层错误对象 `{code, message, retryable}`**：HTTP JSON 信封 + 流内 `error` 事件；图内降级不算错误，判分结论用 `verdict` 字符串枚举 | 前端可针对无课时/版本冲突/可重试错误/401/403 给出正确引导 |
| D17 | 讲解呈现 | **流式文本 + 段元信息（标题/目标/序号）+ 图示/公式** | 保留 PPT 式分段和教材图示；流式文本按安全 Markdown 子集渲染（标题/粗斜体/行内代码/代码块/列表/引用/表格/链接，无 `dangerouslySetInnerHTML`） |
| D18 | 交付物 | 设计文档 + TS 契约类型 + JSONL 事件样例 + HTML 交互原型与截图 | 前端可直接按契约实现与写 mock |
| D19 | 复习反馈门（P1） | **复习提交后停在 `student_turn(last_node="review_feedback")` 输出 `FeedbackPrompt(stage:"review")`** | 展示 verdict/detail/feedback + 继续/问老师；反馈后可追问并返回同一门；continue 进入下一复习题或最后一道 → `review_end` → 同 turn 讲解流；review 无 mastery/retry/hint |
| D20 | 判分失败可重试（P2） | **图不变，`student_turn` 在 attempt<MAX_ATTEMPTS 时无论 verdict 都可给 retry；前端原样渲染 `actions`** | needs_judge/error 若 `actions` 含 retry 则显示；重试重新判分，不计 evidence（两者本就不是 evidence） |
| D21 | 幂等顺序与回放（P3/P9） | **action_id 幂等查找先于 expected_version；回放流仅一条 `turn_completed{replayed:true,snapshot}`；幂等记录与 turn log 持久化在主 SQLite 适配层表** | 旧 expected_version 的已应用动作重试得回放而非 409；失败重试按 checkpoint/版本是否推进决定回放或同 action_id 重执行；API 进程 per-lesson 锁 |
| D22 | 过期结算与复习边界（P4a） | **过期 active 课次不自动过期；GET state 仍返回 active（deadline 已过）；任意动作/晚到 resume 触发 summary(timeout)；review 截止前 continue 安全重停原题，到点先走 deadline** | 前端不自动发送；POST lessons 遇过期 active 返回原课次；lesson 与 review 截止相等时 lesson 超时优先 |
| D23 | 显式 start + JSON 开课（P4b） | **POST /api/lessons 纯 JSON 返回 `{lesson_id, created, snapshot}`；移除 `lesson_opened` SSE 事件；新增 `start` 动作驱动首轮** | 前端开课后若 active + prompt null + in_progress null 自动 POST `/turn` 发 `start`；多标签页 loser 409 后轮询 state |
| D24 | retry 表单策略（P5） | **表单身份以 `question_id`（+ form epoch）；retry 保留已输入值、清空提示；hint/followup 保留输入与提示；新题清空两者** | 对应图 hint_level=0/hint_text=None；学生只需修改错项 |
| D25 | 输入校验（P6） | numeric 必须包含所有数值键 `fields[].key`，可附带 `written[].key`，每个数值字段都必须是非空白字符串，整段可解析为数值或算式，可带兼容单位。short_text 不可纯空白。 | 任一必填字段为空时禁用提交，输入非法不扣作答机会 |
| D26 | 认证（P7） | **同源 BFF HttpOnly + SameSite=Lax cookie；dev-only `POST /api/auth/dev-login`；POST 校验 Origin/Referer（无独立 CSRF token）；401/403 前端处理；localStorage key `ait:lesson:{student_id}`** | EventSource 可携同源 cookie；`GET /api/me` 提供 student_id；logout 清存储 |
| D27 | M1a 无试听（P8） | **M1a 开课恒用 `single_40min` 扣 1 课时（`credit_txn.reason=lesson_use/2`）；`trial_40min` 延后到 M1b** | **偏差记录**：PRD M1a「学生可试听」验收延后到 M1b；M1a 不实现 trial 逻辑 |

已修复的两个后端问题（均由子代理完成 Trellis 任务，未在前端契约里留补丁）：

1. `practice` 的 `hint` 是空操作 + 图上 HINT 分支不可达 —— 任务 `12-17-fix-practice-hint`（已归档），全量 204 测试通过。
2. 追问（`question`）回答完停在 `student_turn` 闸门而不是原题节点 —— 任务 `.trellis/tasks/archive/2026-12/12-17-fix-followup-return`，全量 212 测试通过。

### 0.1 批 2 最终决策摘要（P1–P9）

以下为已定稿决策，契约/类型/fixture/原型均按此实现（无待决项）：

| # | 主题 | 最终结论 |
|---|---|---|
| P1 | 复习反馈门 | 复习提交后图停在 `student_turn` 门（`last_node="review_feedback"`），适配层输出 `FeedbackPrompt(stage:"review")`（含 verdict/detail/feedback；省略 mastery；可选 1-based progress；actions 仅 `continue` primary + `question` ghost，无 retry/hint）。反馈后可在该门追问（反馈后可见性，可讨论答案；返回同一 gate）。`continue` → 还有题则同 turn 立即出下一道 `review_question`；最后一题 → 图进 `review_end` → `explain_kp` 同 turn 流式讲解 → `ContinuePrompt`。未提交时不经过反馈门，review 截止行为不变。timeline `ReviewEntry` 含 verdict/detail/feedback/attempt 信息。 |
| P2 | needs_judge/error 后 retry | 图不变：`student_turn` 在 `last_node=="grade"` 且 `attempt<MAX_ATTEMPTS` 时无论 verdict 都可给 `retry`。前端原样渲染服务端 `actions`（若含 retry 就显示）；重试会重新判分，且不计 evidence（needs_judge/error 本就不计 evidence）。 |
| P3a/b/c + P9 | 幂等/回放/失败/持久化 | 校验顺序：auth 401 → lesson 404 → **action_id 幂等查找优先**（completed 回放；running 409 `turn_in_progress` retryable；failed 按 checkpoint/版本是否推进决定回放或重执行）→ single-flight（异 action_id 409 `turn_in_progress` retryable）→ expected_version（409 `version_conflict` + snapshot）→ action 合法性（400 `action_not_allowed`）→ 输入校验（400 `invalid_input`）。已完成 action_id 回放流 HTTP 200 SSE 仅含 `turn_completed{replayed:true,snapshot}`：沿用原 turn_id、`seq` 新会话级单调、snapshot.version 不变、明确豁免“首事件 turn_started”；不发送 `replayed:false`。幂等记录状态 `running|completed|failed` 与 append-only turn/timeline 日志持久化在主 SQLite DB 的适配层持久化表（`turn_idempotency` 幂等记录 + `turn_log` turn/timeline 日志，`lesson_session.version`/`last_seq` 追踪版本与序号，见 `docs/contracts.md` §13）；失败重试相同 action_id 时若版本/checkpoint 已推进则按回放返回当前快照，否则同 action_id 重执行（DB 写通过确定性 `submission_id` + 忽略重复保持幂等：首次写入为准、不覆盖已存 verdict/score；重跑若已写入则复用已存 verdict/snapshot，不再重判/覆盖；`event` 日志按 `client_event_id` 使用 `INSERT OR IGNORE` 去重，不是字面 upsert）。`turn_failed` 视情况 `retryable:true`。API 进程内 per-lesson 锁；多 worker 需跨进程锁（M1b+）。 |
| P4a | 过期结算 + 复习 continue 边界 | active 课次超过 `ends_at`（即使 >60s grace）**不自动过期/丢弃**；`GET state` 仍返回 `status:"active"` 与已过期的 lesson deadline，前端派生过期态。任意学生动作（含 `continue` /「查看总结」）或晚到 resume 触发图时间盒守卫：返回 `SummaryPrompt`、结束课次 `ended_reason:"timeout"`、写 `lesson_timeout` 事件 + `lesson_summary` memory。前端不自动发送。`POST /api/lessons` 遇过期 active 返回原课次（`created:false`，snapshot 的 lesson deadline 已过），不创建/不扣新课时；summary 结算后下次开课才建新节。`Snapshot.status:"expired"` 仅用于显式过期，不用于自动 overdue。复习截止前 `continue`：图 `review` 节点安全重停同一道复习题（不推进）；到/过截止时先跑 deadline 检查 → `review_end`（`review_timeout` 回顾）；lesson 与 review 截止相等时 lesson 超时优先 → summary。已判分并停在 `review_feedback` 反馈门后 review deadline 到期：反馈门 `question` 仍由 `followup_agent` 回答（仅受 lesson 时间盒约束）后返回同一门；`continue` 若还有剩余题则经 `review` 入口走超时 → `review_end`（`review_timeout=true`），若已是最后一题则直接 `review_end`（`review_timeout` 保持 false，无剩余题被跳过）。 |
| P4b | 显式 start + 纯 JSON 开课 | `POST /api/lessons` 改为纯 JSON（非 SSE）：请求 `{chapter_id?}`；200 JSON `{lesson_id, created, snapshot}`（`OpenLessonResponse`）；错误为 JSON 信封。新增 `start` 动作（`ActionType`/`StudentAction`），仅当 snapshot active、`prompt==null`、`in_progress_turn_id==null` 合法（否则 400 `action_not_allowed`；同 action_id 已完成则回放）。删除 `lesson_opened` 事件 / `LessonOpenedEvent` / `OpenLessonStreamEvent`；`/turn` 流事件联合仅为 `TurnEvent`。前端开课后自动以 `start` 驱动首轮；所有 fixture 以 `turn_started(action_type:"start")` 为 seq=1 开头。 |
| P5 | retry 表单/提示 | 表单身份以 `question_id`（+ form epoch）为键；`prompt_id` 仅实例标识，绝不作表单 key。新 `question_id` 清空输入与提示；hint/followup 保留两者；`retry` **保留已输入值、清空提示显示/历史**（对应图 `hint_level=0`/`hint_text=None`）。 |
| P6 | 输入校验 | numeric 必须包含所有数值键 `fields[].key`，可附带 `written[].key`，每个数值字段都必须是非空白字符串，整段可解析为数值或算式，可带兼容单位。服务端记录原始字符串。字段值非法时返回 400 `invalid_input`，`details.field` 指明字段，不扣作答机会。缺数值键、含未知键或 short_text 纯空白也返回 400 `invalid_input`。任一必填字段 trim 后为空时禁用提交。 |
| P7 | 认证 | 同源 BFF 使用 HttpOnly + SameSite=Lax session cookie；M1a 提供 dev-only `POST /api/auth/dev-login` 设置 demo-student cookie；`GET /api/me` 返回 `{student_id, display_name}`；POST 端点校验 Origin/Referer（CSRF 防护），M1a 无独立 CSRF token。401 清空内存态并引导 dev 登录/开课页；403 显示无权限提示。`localStorage` key `ait:lesson:{student_id}`；logout 清本地存储。方案 2 原生 EventSource 可携同源 cookie。 |
| P8 | 续课与开课 | 优先免费复用 active。新课使用 single_40min，按产品 credit_cost 原子扣费。专项巩固须确认。 |
| P9 | 持久化 | 见 P3：幂等记录与 turn/timeline 日志由适配层表 `turn_idempotency` / `turn_log` 持久化在主 SQLite DB（见 `docs/contracts.md` §13），不再有“内存可先/M1b 再持久化”的临时方案。 |

---

## 1. 总体架构与职责边界

```text
┌──────────────┐    POST/GET (JSON + SSE)    ┌───────────────────────┐     Command(resume=…)     ┌──────────────┐
│  学生端 Web   │ ──────────────────────────▶ │ API 适配层 (BFF)       │ ────────────────────────▶ │ LangGraph 图  │
│  React/TS    │ ◀────────────────────────── │ - TurnRunner           │ ◀──────────────────────── │ checkpoint   │
└──────────────┘   TurnEvent 流 + Snapshot   │ - 视图模型映射          │   custom events / interrupt └──────────────┘
                                             │ - 幂等/版本/错误        │
                                             │ - timeline / turn log  │
                                             └───────────────────────┘
```

- **图（graph）**：`runtime/teaching/graph.py` + `nodes.py`，保持现状（已含 hint 修复与追问回原节点修复）。图仍用 `interrupt()` 停住、用 `get_stream_writer()` 发 `explain_chunk` / `followup_chunk`。
- **API 适配层（BFF，Backend for Frontend）**：唯一产出本契约里类型的地方。负责：
  - 把图里的 interrupt payload / `student_turn` options / `last_feedback` / `summary` / messages 翻译成 `Prompt` 与 `TimelineEntry`；
  - 编排 `TurnRunner`（见 §1.1），产出 `TurnEvent` 异步流；
  - 维护 `version`、幂等记录、turn 日志、错误映射；
  - 持久化 checkpointer（per-lesson thread，§7.2）并捕获中间节点更新以重建 timeline。
- **前端**：只依赖 `docs/frontend-contract/types.ts`；只做两件事——渲染 `Snapshot`、消费 `TurnEvent`。

### 1.1 升级接缝（方案 1 → 方案 2，修正版）

即使 M1a 只用单请求 SSE，后端也应遵守以下结构；但**升级到持久 SSE 不是纯传输替换**，至少还需处理以下事项（§9 列出完整清单）：

1. **`TurnRunner` 输出异步事件流**：`run_turn(lesson_id, action) -> AsyncIterator<TurnEvent>`，不直接写 HTTP 响应。SSE 路由只是把事件序列化到 `text/event-stream` 的适配器。
2. **事件带 `turn_id` + 会话级递增 `seq` + `at_ms`**；SSE 帧同时写入 `id: <seq>`。
3. **统一流端点粒度**：方案 2 必须标准化为 **per-lesson 流端点**（如 `GET /api/lessons/{id}/stream`），或在全局流中给事件信封增加 `lesson_id`；否则多课次复用 `seq` 无法安全多路复用。M1a 的 body 事件形状已带 `turn_id/seq/at_ms`，是否补 `lesson_id` 是方案 2 的显式决定。
4. **前端只消费「事件流 + 快照」**：传输模块（`sendTurn()`）与状态归约（reducer）分离；但切方案 2 时 HTTP 错误依赖仍在：`POST /api/lessons`、`POST turn` 的 402/409/400/404/429 仍是 HTTP JSON，不因换 SSE 传输而消失；前端传输模块仍需处理这些响应。
5. **断连不中断 turn**：turn 在服务端后台任务里跑完并落库 checkpoint；客户端重连后靠 `GET state`（返回最近已提交快照 + `in_progress_turn_id`）或流端点恢复。
6. **错误不依赖 HTTP 状态（仅流内部分）**：图执行错误是流内 `error` 事件 + 终帧快照；但请求前置校验/资源错误仍走 HTTP JSON。
7. **EventSource 认证与 CSRF**：原生 `EventSource` 不能设置自定义请求头（例如 `Authorization`），但会自动携带同源 Cookie；M1a 采用同源 BFF 的 HttpOnly + SameSite=Lax 会话 Cookie，因此方案 2 的原生 `EventSource` 可直接认证。POST 端点校验 `Origin`/`Referer` 是否属于允许来源作为 CSRF 防护，M1a 不引入独立 CSRF token。方案 1 的 POST 用 `fetch()`（自动带 Cookie）同样适用。

---

## 2. 端点契约

### 2.1 总览

| 方法 | 路径 | 请求 | 响应 | 用途 |
|---|---|---|---|---|
| GET | `/api/chapters` | — | `ChaptersResponse` | 登录后查看已发布、可教学章节，浏览不扣课时 |
| POST | `/api/lessons` | `OpenLessonRequest` JSON | `OpenLessonResponse` JSON（200） | 开课 / 复用当前 active 课次（纯 JSON，非 SSE） |
| POST | `/api/lessons/{lesson_id}/turn` | `{ action: StudentAction }` | `text/event-stream`（`TurnEvent` 序列） | 提交一个学生动作并运行图（含首轮 `start`） |
| GET | `/api/lessons/{lesson_id}/state` | — | `Snapshot` JSON | 刷新/换设备/断线后取完整快照 |
| GET | `/api/me` | — | `MeResponse` JSON `{student_id, display_name}` | 当前登录身份（401 未登录） |
| POST | `/api/auth/dev-login` | `{}`（dev-only） | `MeResponse` JSON + `Set-Cookie` | 开发登录：设置 demo-student 会话 cookie（生产禁用） |
| POST | `/api/auth/logout` | — | 204/200 | 清除会话 cookie（前端同时清本地存储） |
| GET | `/api/trace?n=50` | query `n` | `TraceResponse` JSON | 仅开发调试 |

- **旧 M0 端点废弃**：`agent/web.py` 的 `/api/session`、`/api/step`、`/api/state?sid=` 等属于旧 demo，新前端不再使用。
- **身份与会话（P7）**：
  - 认证机制：同源 BFF 的 **HttpOnly + SameSite=Lax** session cookie（生产环境加 `Secure`）；Cookie 由 BFF 设置/读取，前端 JS 不接触会话 token。
  - M1a 开发登录：`POST /api/auth/dev-login`（**dev-only**，生产禁用）建立 demo-student 会话并设置 cookie；响应返回 `MeResponse`（`student_id`/`display_name`）。前端也可用 `GET /api/me` 获取当前 `student_id`。
  - CSRF 防护：所有 POST 端点校验 `Origin`/`Referer` 属于允许来源（同源 BFF）；M1a 不发送独立 CSRF token。`SameSite=Lax` 进一步限制跨站携带 Cookie。
  - 请求体/URL 不携带 `sid`；`lesson_id` 是 URL 资源 id。前端把最近 `lesson_id` 按学生隔离存入 `localStorage`：key 为 `ait:lesson:{student_id}`（`student_id` 来自 `GET /api/me` 或 dev-login 响应）。
  - 401（未登录/会话失效）：清空内存状态，跳转/显示 dev 登录或开课页；403（无权限访问该资源）：显示无权限提示，不清除会话。登出调用 `POST /api/auth/logout` 并清除 `localStorage` 中 `ait:lesson:{student_id}`（或所有 `ait:lesson:*`）。
- **错误信封**：所有端点错误均为 `ErrorResponse` JSON（401/402/403/404/409/429 等）；仅 `/turn` 的流内错误使用 SSE `error` 事件。
- **CORS/代理**：开发期仍走 Vite proxy `/api → 127.0.0.1:8100`（同源，无 CORS；Cookie 同源生效）。

### 2.2 `POST /api/lessons`（幂等开课 / 续课，纯 JSON）

请求（JSON）：

```json
{ "chapter_id": "ch23" }
```

`chapter_id` 可省略，默认取目录中第一章。多章客户端应显式发送所选章节编号。ID 编码与别名规则见 §7.2（真实种子章节 code 为 `ch23-heating-effect-of-an-electric-current`；接受 `ch23` 别名并映射到同一章；对外响应中的 `chapter.id` 统一用不透明字符串，fixture 使用完整 code）。

目录 chapter.next 包含 kind（resume、completed、normal、remedial、unavailable）、targets（标题数组）和 credit_cost。开课请求可带布尔字段 resume_only 或 remedial，不能同时为 true。续课传 resume_only:true，确认专项巩固后传 remedial:true，普通课程可省略两项。

响应：**HTTP 200 JSON**（不是 SSE），类型 `OpenLessonResponse`：

```json
{ "lesson_id": "les_xxx", "created": true, "snapshot": { /* Snapshot v1, prompt:null */ } }
```

错误：JSON `ErrorResponse` 信封（401 `unauthorized`、402 `insufficient_credit`、403 `forbidden`、409 `chapter_complete` / `chapter_not_available` 等）。

处理顺序（P8 定稿）：

1. **认证**：未登录 → 401 `unauthorized`。
2. **复用课次**。已存在 active 时直接返回原课次，created 为 false，不扣费。包括已过期但尚未结算的课次，后续动作触发超时结算。
3. **校验新课资格**。原课已结束且请求仅续课、开课类型变化或无可用内容均返回 409 chapter_not_available。已完成章节返回 409 chapter_complete。优先继续未学完的内容，仅余待补救点时检查可评分题量。
4. **余额检查**：课时余额不足 → 402 `insufficient_credit`。
5. **开课事务（原子）**：创建 `lesson_session`（`single_40min`，40 分钟）并显式把 `version` 置 `1`（schema 默认 0，见 §7.2 开课接缝）、按产品配置扣课时（`credit_txn`，`reason=lesson_use/2`，每个 `lesson_session` 唯一）、写 `lesson_started` 与 `credit_used` 事件、**并在提交 v1 快照前 seed `kp_progress`**（首个可教学 KP 置 `current`，保证 `snapshot.progress.current_kp_id` 非 null；见 §7.2 开课接缝）→ 返回 `{ lesson_id, created:true, snapshot(v1, prompt:null, timeline:[], progress seeded) }`。
6. **M1a 无试听（P8）**：`POST /api/lessons` 新建课次使用 `single_40min` 并按配置扣费；**M1a 不实现 trial/试用逻辑**，`trial_40min` 延后到 M1b（与 PRD M1a「学生可试听」验收的偏差见 §0 D27 与决策记录）。

> 开课响应不含首轮讲解/复习题；首轮由前端在收到 `prompt==null && in_progress_turn_id==null && status=="active"` 的快照后，立即对 `/turn` 发送 `start` 动作驱动（§6.1）。首轮 SSE 流时序：

```text
POST /api/lessons { chapter_id:"ch23" }
  ◀ 200 JSON { lesson_id:"les_xxx", created:true, snapshot:{version:1, prompt:null, timeline:[], progress seeded} }

POST /api/lessons/les_xxx/turn { action:{ type:"start", action_id:"…", expected_version:1 } }
  ◀ 200 text/event-stream
  ◀ event: turn_started  { turn_id:"t_001", seq:1, action_type:"start", expected_version:1 }
  ◀ event: stream_started { stream:{ stream_id:"s_t_001_1", entry_id:"tl_1", kind:"explain", kp_id, kp_title, segment:{index:1,total:2,…}, visuals, equations } }
  ◀ event: stream_delta   { stream_id:"s_t_001_1", text:"…" } × N
  ◀ event: stream_ended   { stream_id:"s_t_001_1" }
  ◀ event: prompt         { prompt: ContinuePrompt("继续下一段") }
  ◀ event: turn_completed { snapshot(v2, prompt:ContinuePrompt, timeline:[tl_1]) }
  ── 连接关闭 ──
```

样例：`fixtures/01-open-lesson-explain.jsonl`（开课 JSON 响应后的首轮 `start` SSE 流）。若首轮先出复习题（存在上节 `lesson_summary` 薄弱点），首轮为 `prompt(QuestionPrompt stage="review")` 且 `deadlines` 同时含 `lesson` 与 `review`；样例：`fixtures/07-review-question.jsonl`；完整复习反馈链：`fixtures/10-review-submit-feedback.jsonl`。

### 2.3 `POST /api/lessons/{lesson_id}/turn`（一次学生动作 = 一条 SSE 流）

请求体：

```json
{
  "action": {
    "type": "submit",
    "action_id": "b1c2e3d4-5f6a-4b7c-8d9e-0f1a2b3c4d5e",
    "expected_version": 3,
    "input": { "kind": "numeric", "values": { "R": "4.0", "P": "36", "W": "8640" } },
    "think_s": 42.5
  }
}
```

**校验顺序（固定，P3a）**：严格按以下顺序，`action_id` 幂等查找在 `expected_version` 之前：

1. **认证**：失败 → **401** JSON `unauthorized`（未登录/会话失效）；无权限访问该 lesson → **403** JSON `forbidden`。
2. **lesson 存在且属于当前学生**：否则 → **404** JSON `lesson_not_found`。
3. **`action_id` 幂等查找（最先于 expected_version 与 single-flight）**：
   - `completed`：已完成动作的重复请求（包括客户端用旧 `expected_version` 的网络重试）→ **200 SSE 回放流**：仅含一条 `turn_completed { replayed:true, snapshot }`（无 `turn_started`/流/prompt/error；`turn_id` 沿用原 turn_id，`seq` 取新的会话级单调递增序号，`snapshot.version` 不变）。
   - `running`（同一 action_id 仍在执行）：→ **409** JSON `{ error:{code:"turn_in_progress", retryable:true, retry_after_ms} }`；客户端稍后用**同一 action_id** 重试；待原 turn 完成后重试将得到上述回放。
   - `failed`（同 action_id 上次失败）：先检查持久化 checkpoint / `snapshot.version` 是否已推进到该失败记录原 prompt/`expected_version` 之后：
     - 已推进 → 视为已完成，返回**回放流** `turn_completed{replayed:true, snapshot}`（当前快照）；
     - 未推进 → 允许用**同一 action_id 重新执行**（继续步骤 4 起；DB 写通过确定性 `submission_id` + 忽略重复保持幂等——首次写入为准、不覆盖已存 verdict/score；`event` 日志按 `client_event_id` `INSERT OR IGNORE` 去重；失败重跑若已写入则复用已存 verdict/snapshot，不再重判/覆盖；成功则正常完成并递增 version）。
   - 未找到记录 → 新动作，继续步骤 4。
4. **single-flight**：同一 lesson 有**另一个** `action_id` 的 turn 正在执行 → **409** JSON `{ error:{code:"turn_in_progress", retryable:true, retry_after_ms:400} }`。
5. **`expected_version` 乐观锁**：`expected_version != snapshot.version` → **409** JSON `{ error:{code:"version_conflict", retryable:false, message:"页面不是最新状态，已为你刷新。"}, snapshot }`。
6. **动作合法性**：动作不在当前 prompt 的 `actions` 中（例如 review 发 hint/check_step、review feedback 发 retry、在非 example 且非 explain ContinuePrompt 时发 skip、在非 explain ContinuePrompt 时发 rephrase、非 feedback 发 retry）；或 `start` 在不满足 `status=="active" && prompt==null && in_progress_turn_id==null` 时发送 → **400** JSON `{ error:{code:"action_not_allowed", retryable:false} }`。
7. **输入校验**（submit / check_step）：submit 的 `kind` 不匹配当前 prompt input；numeric `values` 缺数值键、含未知键或数值字段为空、无法完整解析、单位不兼容；short_text `text` 非字符串或 trim 后为空；check_step 的 `draft` 非字符串或超过 1000 字 → **400** JSON `{ error:{code:"invalid_input", retryable:false, details:{field:"R"} } }`。字段值非法时返回 400 `invalid_input`，`details.field` 指明字段，不扣作答机会。未知 `input.kind` → 400 `invalid_input`（或 `action_not_allowed`）。
8. 限流：→ **429** JSON `{ error:{code:"rate_limited", retryable:true, retry_after_ms} }`。

> 明确：**`action_id` 幂等查找先于 `expected_version` 校验**——网络重试一个已成功应用的动作即使携带旧 `expected_version`，也得到 200 回放流而非 409 `version_conflict`。`turn_failed` 流内错误按 §8 处理（`retryable` 视情况为 true；失败 turn 版本不变，重试同一 `action_id` 时按步骤 3 的 failed 规则回放或重执行）。

| 情况 | HTTP | 响应体 |
|---|---|---|
| `action_id` 重复（completed，或 failed 且版本/checkpoint 已推进） | 200 SSE | 回放流：**仅** `turn_completed { replayed:true, snapshot }`（原 turn_id、新 seq、version 不变） |
| `action_id` 重复（running） | **409** JSON | `{ error:{code:"turn_in_progress", retryable:true, retry_after_ms} }`；稍后同 action_id 重试 → 完成后得回放 |
| 同 lesson 有另一 turn 执行（不同 action_id） | **409** JSON | `{ error:{code:"turn_in_progress", retryable:true, retry_after_ms:400, message:"老师正在讲解，请稍候。"} }` |
| `expected_version != snapshot.version`（仅在幂等查找未命中/失败重执行后） | **409** JSON | `{ error:{code:"version_conflict", retryable:false, message:"页面不是最新状态，已为你刷新。"}, snapshot }` |
| 动作在当前 prompt 不允许，或 `start` 条件不满足 | **400** JSON | `{ error:{code:"action_not_allowed", retryable:false} }` |
| 输入不合法（kind 不匹配、numeric 缺数值键、含未知键、数值为空、无法完整解析或单位不兼容、short_text 非字符串或纯空白） | **400** JSON | `{ error:{code:"invalid_input", retryable:false, details:{field:"R"} } }` |
| 未认证 / 无权限 | **401 / 403** JSON | `{ error:{code:"unauthorized" | "forbidden", retryable:false} }` |
| lesson 不存在/不属于当前学生 | **404** JSON | `{ error:{code:"lesson_not_found", ...} }` |
| 限流 | **429** JSON | `{ error:{code:"rate_limited", retryable:true, retry_after_ms} }` |

正常流内事件顺序（不变量）：

1. **新执行的 turn** 首条一定是 `turn_started`（同一 turn 开头）。**幂等回放流**明确豁免本规则：回放流 HTTP 200 SSE 只包含一条 `turn_completed{replayed:true, snapshot}`（没有 `turn_started`/`stream_*`/`prompt`/`error`），`turn_id` = 原 turn_id，`seq` 为新的会话级单调序号，`snapshot.version` 不变。
2. 每个 `stream_started` 后跟 0..N 条 `stream_delta`，并以同 `stream_id` 的 `stream_ended` 结束；**一个 turn 可以有 0..N 个流，且可有多个时间线条目**（见下）。每个 `stream_started` 必须携带该流自己的正确 KP/segment（explain）或 question/stage（followup）元数据。
3. 可选 `error`（最多一条，表示 turn 执行失败；不会再发 `prompt`；`turn_completed` 携带未变更版本的最后快照；`turn_failed` 视情况 `retryable:true`）。
4. 若停在新的 prompt：`prompt` 事件（若发送，必须与终帧 `snapshot.prompt` 深相等）。
5. 最后一条一定是 `turn_completed`，带提交后的完整 `snapshot`；普通成功 turn 省略 `replayed` 字段（**不发送 `replayed:false`**），回放流带 `replayed:true`；之后服务端关闭连接。
6. `seq` 在整个 lesson 生命周期内单调递增（跨 turn）；回放事件也分配新的单调 `seq`（保持会话事件有序）。
7. `version` 只在**成功提交变更的非重放 turn** 递增（通常 +1）；失败 turn 保持原 version；回放（含 failed 后版本已推进的回放）不递增。

一个 turn 可能产生的内容组合（由图的节点流转决定；**0..N 流、0..N 条 timeline 新增、结束于任意 prompt/summary**）：

- **开课首轮（start）**：`explain` 流（第一段）→ `ContinuePrompt`；若有上节薄弱点则先出 `review_question` prompt（无流），此时不进入讲解流。
- **讲解继续（continue）**：
  - 还有下一段 → `explain` 流 → `ContinuePrompt`；
  - 最后一段结束 → 若本 KP 有例题 → 停 `example` 题目 prompt（注意：最后一段讲解本身在**上一条 continue turn** 中已经流出，`explain_kp` 结束后的 `student_turn` 发出下一个 prompt）；若无例题但 explanation_only 无练习 → 同 turn 内继续 `practice`（无题）→ `finish_kp` → `next_kp` → `explain_kp` 流式讲解下一个 KP（**一个 turn 内一个新 explain 流**）→ 新 `ContinuePrompt`（见下“explanation_only”）。
- **复习提交（review submit，P1）**：判分不计 mastery；无流式；`review_grade` → `student_turn` 门（`last_node="review_feedback"`）→ `prompt(FeedbackPrompt stage="review")`（含 `verdict`/`detail`/`feedback`、1-based `progress`；省略 `mastery`；`actions` 仅 `continue` primary + `question` ghost，无 retry/hint），timeline 新增 `review` 条目（含 `verdict`/`detail`/`feedback`/`attempt`）。
  - **反馈后追问**：在此门发 `question` → `followup` 流（反馈后可见性，可讨论答案）→ 返回同一 `FeedbackPrompt` 门（同一 `question_id`/`stage`/`verdict`/`feedback`/`progress`/`actions`，新 `prompt_id` 实例；timeline 追加 `followup` 条目，`stage:"feedback"`）。
  - **反馈后继续（continue）**：
    - 还有下一道复习题 → 同 turn 立即重新 interrupt 下一道 `review_question` → `prompt(QuestionPrompt stage="review")`（无流式）；
    - 最后一题（或剩余题无需再做）→ 图进入 `review_end` → 与 `explain_plan` join → `explain_kp` 在同一 turn 内流式输出讲解 → `ContinuePrompt`（一个 `explain` 流；一个 turn 可有 0..N 流、多条 timeline 的通用规则不变）。
- **复习到点 / 无提交超时**：若学生尚未提交而 review deadline 到达后发生动作/resume，deadline 检查先于反馈门：跳过剩余复习 → `review_end`（`review_timeout=true`，薄弱点回顾/本章讲解）→ `explain_kp` 流 → `ContinuePrompt`；**没有反馈门**。review 截止前收到 `continue` 时，图安全地重新 interrupt 当前同一道复习题（不推进，见 §6.5）。
- **复习反馈门到点（已判分并停在 `FeedbackPrompt(stage:"review")`）**：`continue` 时不再判分/不出反馈门——若还有剩余复习题，经 `review` 入口检查 deadline → `review_end`（`review_timeout=true`，薄弱点回顾/本章讲解）→ 同 turn `explain_kp` 流 → `ContinuePrompt`；若已是最后一题，直接 `review_end`，`review_timeout` 保持 `false`（没有剩余题被跳过），同样进入 `explain_kp` 流 → `ContinuePrompt`。反馈门上的 `question` 仍由 `followup_agent` 回答（只受 lesson 40 分钟时间盒守卫约束），回答完返回同一反馈门（新 `prompt_id`），不会因 review deadline 到期自动跳过（详见 §6.4/§6.5）。
- **复习追问问到超时**：在复习题（未提交）追问且回答期间 review deadline 到期 → 同 turn 两个流：`followup` 流 → followup 回到 `review` 入口发现截止已到 → `review_end` → `explain_kp` 流（薄弱点回顾/本章讲解）→ `ContinuePrompt`；两个 `stream_started` 各有自己的 `stream_id`/`entry_id`。在复习反馈门追问到点则不切换阶段：回答完仍回到同一反馈门，直到学生 `continue`（或 lesson 时间盒到点）。
- **例题（submit/skip）**：
  - 普通 KP（有 practice 题）：无流式；timeline 新增 `example` 条目（含 `submitted`/`skipped`/`self_check`/`solution`）→ `practice` 题目 prompt。
  - explanation_only KP 且有例题（真实 KP3 grid）：submit/skip → 无流式 `example` 条目 → `example_solution` → `practice`（no items）→ `finish_kp` → `next_kp` → `prepare` → `explain_kp` 在**同一 turn** 流式输出下一个 KP 第一段 → `ContinuePrompt`；即同 turn 新增 `example` timeline 条目 + 一个 `explain` 流。
- **explanation_only 无例题/练习（真实 KP7 rcd）**：讲解最后一段 `continue` 后 → `worked_example`（无题）→ `practice`（无题）→ `finish_kp` → `next_kp` → `explain_kp` 同 turn 流式输出下一 KP 第一段 → `ContinuePrompt`。
- **练习判分（submit）**：无流式（判分与反馈文本在节点内同步完成）；`prompt(FeedbackPrompt stage:"practice")`，timeline 新增 `practice` 条目；`actions` 依赖图 `options`（未超 `MAX_ATTEMPTS` 时无论 verdict 都可含 retry）。
- **反馈继续（feedback continue）**：`student_turn` → `decide` 可能产生：
  - 换讲法重讲：`prepare` → `explain_kp` → 同 turn `explain` 流 → `ContinuePrompt`；
  - 下一题：`practice` → `prompt(QuestionPrompt stage="practice")`（无流）；
  - 本 KP 完成 → `finish_kp` → `next_kp` → `prepare` → `explain_kp` → 同 turn `explain` 流讲解下一个 KP → `ContinuePrompt`；
  - 没有更多 KP 或时间到：`summary` → `prompt(SummaryPrompt)`。
- **追问（question）**：`followup` 流 → 回到原阶段 prompt：review/example/practice 重新 interrupt 原题（`question_id` 不变、新 `prompt_id`）；explain_kp → `ContinuePrompt`；grade → `FeedbackPrompt(stage:"practice")`；`review_feedback` → 同一 `FeedbackPrompt(stage:"review")` 门（新 `prompt_id`）。在复习追问期间到点可变成 followup + explain 双流（见上）。
- **提示（hint）**：无流式；`prompt(QuestionPrompt stage=practice, hint:{level,text}, hints:[...])`。
- **本节总结（summary）**：`prompt(SummaryPrompt)`，`snapshot.status="ended"`。

> 流式增量归约必须按 `stream_id`（并定位到 `entry_id`）分别累积；**不要假设每个 turn 只有一个流**，也不要把后一个流的文本拼进前一个流。`stream_started` 会为每个流重新下发 KP/segment 元数据。

### 2.4 `GET /api/lessons/{lesson_id}/state`

返回 `Snapshot` JSON。用于：

- 页面刷新 / 换设备 / 重开浏览器：恢复时间线、当前 prompt、进度、倒计时、版本号；
- 流断开后恢复：若 `snapshot.in_progress_turn_id != null`，说明服务端仍在跑该 turn（客户端断流不取消 turn），且返回的是**最近一次已提交快照**（首轮之后的 turn 执行中保留上一次已提交的 prompt；首轮尚未提交 prompt 时可为 null）；前端显示「老师正在讲解…」并每 1s 轮询本接口直到 `in_progress_turn_id` 变回 `null`；然后直接以新快照继续。
- **过期 active 课次（P4a）**：若 active 课次的 `ends_at` 已过（即使超过 60s grace），本接口仍原样返回 `status:"active"` 与已过期的 `{kind:"lesson"}` deadline；服务端不自动过期/丢弃、不自动结算。前端据 `deadline <= server_time_ms` 派生过期态；下一次学生动作（或晚到的 resume turn）由时间盒守卫返回 `SummaryPrompt` 并结束课次（`ended_reason:"timeout"`，写 `lesson_timeout` 事件 + `lesson_summary` memory）。本接口只读，不触发结算。
- `Snapshot.status` 的 `"expired"` 仅用于**显式过期**（如系统/管理员显式作废），不会因 overdue 自动把 active 改成 expired。
- `snapshot.server_time_ms` 每次请求现算，用于校准倒计时（`visibilitychange` 回到前台时也应重新 GET state 校准）。

### 2.5 SSE 帧格式

- 响应头：`Content-Type: text/event-stream; charset=utf-8`、`Cache-Control: no-cache`、`Connection: keep-alive`、`X-Accel-Buffering: no`。
- 每帧：

```text
id: 42
event: stream_delta
data: {"type":"stream_delta","turn_id":"t_004","seq":42,"at_ms":1765960030500,"stream_id":"s_t004_1","text":"…"}

```

- `data` 是单行 JSON，对应 `TurnEvent`；`event` 与 `type` 相同；`id` 与 `seq` 相同。
- 可穿插注释行 `: ping` 作为心跳（每 15s）；客户端解析时忽略空行/注释。
- 仅 `POST /api/lessons/{lesson_id}/turn` 返回 SSE（`POST /api/lessons` 为纯 JSON，不是 SSE）；请求用 `fetch()` + `response.body.getReader()` 解析 SSE，自动携带同源会话 Cookie（原生 `EventSource` 只支持 GET 且不能设置自定义头；方案 2 用原生 `EventSource` 时可携同源 Cookie，见 §1.1/§9）。
- 客户端断连：服务端不取消 turn；继续跑完并提交 checkpoint。客户端重新 `GET state` 恢复（见 §6.6）。

---

## 3. 学生动作契约

类型见 `types.ts` 的 `StudentAction`。所有动作都带 `action_id`（UUID 幂等键）与 `expected_version`。除 `start` 外，动作对应后端图 `EventType` 并经 interrupt resume dict 传入；`start` 是 **API 适配层专用动作**（触发首次 graph invocation / 新 thread），不是后端 `EventType`，也不作为 resume dict 传给图。

| 动作 | 何时可用（由 prompt.actions 决定） | 额外字段 | 服务端语义 |
|---|---|---|---|
| `start` | 仅初始/未开始状态：`status=="active" && prompt==null && in_progress_turn_id==null`；**不在任何 prompt 的 `actions` 中**，由前端在开课后自动发送 | — | **API 适配层专用动作（不是后端 `EventType`，不作为 interrupt resume dict 传给图）**：适配层以初始 state 触发一次新的 graph invocation / 新 thread（SSE `/turn`，`turn_started.action_type="start"`）；否则 400 `action_not_allowed`（同 action_id 已完成则回放） |
| `submit` | 题目 prompt（review / example / practice） | `input`（必填）、`think_s?` | review → 判分（不计 mastery）→ 停在复习反馈门 `FeedbackPrompt(stage:"review")`；example → 自检并展示解答；practice → 判分、写 answer、更新 kp_progress → `FeedbackPrompt(stage:"practice")` |
| `question` | 任意 prompt（`actions` 含 question 时；含复习反馈门） | `text`（非空字符串） | 调 `followup_agent` 流式回答；作答前不泄答案，反馈后（含 review feedback 门）可讨论答案/错因；不改 verdict/mastery；返回原阶段/原反馈门 |
| `hint` | 仅 `practice` prompt | — | 生成下一级提示（非流式）；不改答案、不判分、不消耗作答次数；后端没有固定上限 |
| `continue` | `ContinuePrompt`、`FeedbackPrompt`（含 review feedback）；到点结算时任何 prompt | — | 按 `last_node` 推进：讲解下一段/例题/判分后 decide/复习反馈门继续下一题或 `review_end`；到点时由守卫直接进 summary 或跳过剩余复习；review 截止前收到 `continue` 安全重停原题 |
| `retry` | 仅 `FeedbackPrompt(stage:"practice")` 且 `actions` 含 retry（`attempt < MAX_ATTEMPTS=2`）；**无论 verdict（含 `needs_judge`/`error`）只要服务端下发即可用**；review feedback 从不含 retry | — | 同一题重新作答，`answer_attempt+1`，提示等级清零；重试会重新判分，非首次作答不计 evidence（needs_judge/error 本就不计）；前端保留已输入值、清空提示区 |
| `skip` | `example` 题目 prompt；以及 explain 阶段 `ContinuePrompt`（`actions` 含 skip，对应「跳过讲解，自己试」） | — | example：跳过自检，直接展示例题解答，随后进入 practice；explain：跳过剩余讲解，图从 `student_turn(last_node="explain_kp")` 直接进 `worked_example`（无例题时继续进 practice），`explain_done=true`、`explain_index=len(explain_segments)`。其它阶段非法 |
| `rephrase` | 仅 explain 阶段 `ContinuePrompt` 且 `actions` 含 rephrase | — | API 适配层映射为图 `question` 固定讲解请求文本，复用 follow-up 讲解期路径；`explain_index` 不变，不写 answer/mastery；不清表单与 `askDraft` |
| `check_step` | 仅 practice / example 题目 prompt 且 `actions` 含 check_step（review 不含） | `draft?`（可选字符串，≤1000 字；前端由当前题目草稿组成） | API 适配层映射为图 `question`（单步检查文本；`draft` 空/缺少走通用第一步检查文本）；复用原题追问路径，回答完回到同一题并保留已填值；不提交、不判分、不消耗作答机会、不清空表单与 `askDraft` |

### 3.1 `StudentAction` → 图 resume dict 映射（适配层职责）

客户端只提交 `StudentAction`；适配层在 `Command(resume=...)` 前做**剥离、序列化与当前 prompt 校验**：

| `StudentAction` | 图 resume dict（传给 `interrupt()` 返回值） | 适配层规则 |
|---|---|---|
| `start` | **无 resume dict**：适配层以初始 state 触发首次 `graph.invoke`（新 thread / 首轮图执行），不调用 `interrupt()` resume；后端 `EventType` 与图节点从不接收 `start` | 仅当 `status=="active" && prompt==null && in_progress_turn_id==null`；否则 400 `action_not_allowed`（同 action_id 已完成则回放） |
| `submit`（numeric） | `{ "type": "submit", "answer": "<json string>", "think_s"?: number }` | `answer` = `json.dumps(values)` 的字符串（多字段；单字段也可用同形 JSON 对象字符串，判分器会解析 dict）。`values` 必须包含所有数值键 `fields[].key`，可附带 `written[].key`（缺 key/多余未知 key → 400 `invalid_input`）。每个数值字段都必须是非空白字符串，整段可解析为数值或算式，可带兼容单位。序列化时保留原始字符串 |
| `submit`（short_text） | `{ "type": "submit", "answer": "<raw text>", "think_s"?: number }` | `answer` 原样文本；`input.text` 必须为字符串且 trim 后非空（纯空白 → 400 `invalid_input`） |
| `question` | `{ "type": "question", "text": "<trimmed text>" }` | 非空；空/纯空白拒绝（`action_not_allowed` 或 `invalid_input`） |
| `hint` | `{ "type": "hint" }` | 仅当前 `actions` 含 `hint` 且 stage=practice |
| `continue` | `{ "type": "continue" }` | 仅当前 prompt 允许（或到点结算场景的服务端守卫处理；review 截止前重停原题、到点后进入 `review_end`） |
| `retry` | `{ "type": "retry" }` | 仅当前 `FeedbackPrompt(stage:"practice")` 的 `actions` 含 `retry`（与 verdict 无关；review feedback 无 retry） |
| `skip` | `{ "type": "skip" }` | 仅当前 prompt 的 `actions` 含 `skip`（example 题目提示；explain `ContinuePrompt`） |
| `rephrase` | `{ "type": "question", "text": "<固定换种讲法请求>" }` | 仅 explain 阶段 `ContinuePrompt` 的 `actions` 含 `rephrase`；复用 follow-up 讲解期路径，不写 answer/mastery |
| `check_step` | `{ "type": "question", "text": "<单步检查请求>" }` | 仅 practice / example 题目 prompt 的 `actions` 含 `check_step`；`draft` 必须是字符串且 ≤1000 字（否则 400 `invalid_input`，`details.field="draft"`），空/缺少用通用第一步检查文本；不提交、不判分、不消耗作答机会 |
| 公共字段 | **不传** `action_id` / `expected_version` | 这两个字段由 BFF 用于幂等与乐观锁；不要塞进 resume dict（`think_s` 可保留用于 grade 记录） |

适配层必须在 resume 前按 §2.3 的顺序校验：`action_id` 幂等后校验 `expected_version`；动作类型在当前 `prompt.actions` 中（`start` 是首轮特例）；`submit.input.kind` 与当前 prompt `input.kind` 匹配；numeric 的 `values` 必须包含所有数值键 `fields[].key`，可附带 `written[].key`；short_text 的 `text` 是字符串且非纯空白；未知 `input.kind` 返回 `invalid_input`（或 `action_not_allowed`）。numeric 按 P6 校验每个字段。`feedback` 重试与 review 规则见 §3 表。

### 3.2 结构化输入与序列化

前端只发送 `StudentInput`，序列化由后端适配层完成：

| `input.kind` | 前端提交 | 适配层转给 grader 的 `submitted` 字符串 |
|---|---|---|
| `numeric` | `{ values: { R:"4.0", P:"36" } }`（字段 key 来自 `input.fields[].key`） | 多字段：`json.dumps(values)`（如 `{"P": "36", "R": "4.0"}`）；单字段可同样用 JSON 对象（判分器会解析 dict） |
| `short_text` | `{ text: "..." }` | 原样文本 |
| `symbolic`（M2 预留，answer_type=1 占位） | `{ expression: "..." }` | 未来按表达式字符串序列化；M1a 不会下发 |
| `choice`（M2 预留） | `{ selected: ["b"] }` | 未来按选项 id 序列化 |
| `multi_part` | `{ parts: {...} }` | 将 parts 对象序列化成 JSON 字符串，键是小问 id，值是该问的 StudentInput |

- `think_s`：前端在题目 prompt 出现时记录 `performance.now()`，提交时计算秒数（可选）；追问/提示保留原题时不清零；retry 保留同一 `question_id` 但 `attempt.current` 递增，可作为新 form epoch 重新计时（可选）。
- 前端校验（P6 定稿）：
  - 任一答案字段 trim 后为空时禁用提交。
  - `numeric` 按 `fields[].key` 生成全部键，使用文本键盘，原样提交输入（如 `2*3*2 J`）。字段值非法时返回 400 `invalid_input`，`details.field` 指明字段，不扣作答机会。
  - `short_text`：纯空白前端禁用提交；服务端同样返回 400 `invalid_input`；不拦截其他格式。
  - 不支持/未知 `input.kind`：显示「暂不支持此题型」并禁用提交。
- `action_id`：**每个逻辑提交**生成一次（UUID）；点击后 UI 立即锁定提交按钮（防双击），直到本次 turn 终帧/可重试错误恢复；网络超时/可重试错误重发时必须复用**同一个** `action_id`，避免重复判分。用户明确发起的新动作（如 retry 后再次 submit）生成新 `action_id`。已完成动作的重复请求（包括旧 `expected_version`）由服务端按 §2.3 返回回放流。
- `version` 语义：`expected_version` 必须等于最近一次已提交快照 `version`；成功提交变更的非重放 turn 递增 version；失败 turn 保持同一 version；回放流不递增。幂等查找优先于 `expected_version` 校验。

---

## 4. 视图模型

完整 TS 定义见 `docs/frontend-contract/types.ts`。这里说明字段语义与前端职责。

### 4.1 `Prompt`（固定交互区）

`prompt.kind` 是唯一判别字段：

| kind | 来源（图） | 关键字段 | 前端渲染 |
|---|---|---|---|
| `question` + `stage:"review"` | `review` interrupt `review_question` | `stem`, `input`, `progress`（1-based 展示序号）, `deadline`（review 截止）, `actions:[submit, question]`, `hint:null`, 无 skip/check_step | 复习题卡 + 复习卡内倒计时；无 hint/辅助；提交后进入 `FeedbackPrompt(stage:"review")` |
| `question` + `stage:"example"` | `worked_example` interrupt `example_question` | `stem`, `input`, `actions:[submit, skip, check_step, question]`, `hint:null`, **无 `progress`** | 例题卡，解答隐藏；提交或跳过后的新 turn timeline 出现 `example` 条目（含自检结果/跳过标记与解答）；`check_step` 将已填草稿组成单步请求发给老师，回答后回本题保留草稿；若为 explanation_only 且有例题，同 turn 可能直接流式进入下一 KP 讲解 |
| `question` + `stage:"practice"` | `practice` interrupt `practice_question` | `stem`, `input`, `progress`, `hint`, `hints`, `attempt:{current,max}`, `actions:[submit, hint, check_step, question]` | 练习题卡 + 多字段输入 + 提示区；hint 不设前端封顶；`check_step` 将已填草稿组成单步请求（numeric `label=value 单位`、multi_part 已填小问、short_text 原文；全空时发通用第一步请求），不清表单/askDraft、不提交；提交后进入 `FeedbackPrompt(stage:"practice")` |
| `continue` | `student_turn` 且 `last_node="explain_kp"` | `prompt_id`, `stage:"explain"`, `kp_id`, `label`（服务端给主按钮文案）, `actions:[continue, rephrase, skip, question]` | 讲解停顿：继续 + 换种讲法（`rephrase`）+ 跳过讲解，自己试（`skip`，跳剩余讲解进例题/练习）+ 问老师；切换辅助不清表单与 `askDraft` |
| `feedback` | `student_turn` 且 `last_node="grade"`（practice）或 `last_node="review_feedback"`（review） | **`stage`（必填：`"practice"\|"review"`）**, `question_id`, `verdict`, `detail?`, `feedback`, `mastery?`, `progress?`（review 1-based）, `known?`, `next_step?`, `actions` | 反馈面板（全部 6 种 verdict 样式）+ `actions`（按服务端顺序/文案）。practice：`mastery` 有值，`actions` 可为 continue / retry? / question（**若 actions 含 retry 就显示，含 needs_judge/error 后**）；review：省略 `mastery`，`actions` 仅 continue（primary）+ question（ghost），无 retry/hint，可带 `progress`；`known`/`next_step` 为服务端确定性生成的学生可读「已会内容」与「下一步」（不含阈值/证据数值），旧快照缺省时回退原 support 文案；显示 verdict/feedback（及 detail 如有） |
| `summary` | `summary` 节点（或过期结算的时间盒守卫返回） | `chapter_complete`, `text`, `covered_kp_ids`, `weak_kp_ids`, `mastered_kp_ids`, `unverified_kp_ids`, `chapter_progress`, `lesson_status:"ended"`, `next`, `actions:[]` | 目录与总结共享开课资格。刷新时重新计算 next，保留原总结正文。 |

通用约定：

- **表单状态身份（P5 定稿）**：`prompt_id` 只作 prompt 实例/版本标识（用于 reducer 对齐、日志与区分同一题的新下发），**绝不用作表单 React key / 清空依据**。表单输入与草稿态以 **`question_id`（+ form epoch；retry 时 `attempt.current` 递增）** 为身份：
  - `hint` 重新下发同一题（`question_id` 不变、`prompt_id` 变化，`attempt` 不变）→ **保留**已输入值与提示区；
  - `question` 追问后回到同一题/同一反馈门（`question_id` 不变、`prompt_id` 变化）→ **保留**已输入值、`hint`/`hints` 与已展开的提示区；
  - 新题（`question_id` 变化）→ 清空输入与提示，初始化空表单；
  - `retry`（同一 `question_id`、`attempt.current` 增加）→ **保留已输入值**（学生直接修改错项）、**清空提示显示/提示历史**（对应图 `hint_level=0` / `hint_text=None`）；`attempt` 必须如实透出以便前端区分 epoch。
  - `retry` 之后重新提交是新的逻辑提交（新 `action_id`，`expected_version` 取最新反馈后的快照 version）。
- `actions`：前端**只**渲染数组里的按钮，**按服务端数组顺序**决定展示顺序；`variant` 决定主/次/幽灵样式（视觉优先级映射）；`label` 直接展示。不要按 `kind` 硬编码重复按钮（例如 `question` 已由服务端下发在 `actions` 中时不要再硬编码一个按钮）。未知 `PromptActionId` 忽略或渲染禁用占位，不崩溃；当前已知动作含 `submit`、`question`、`hint`、`continue`、`retry`、`skip`、`rephrase`、`check_step`。发送 `rephrase`/`check_step`/`skip` 不清空表单 `values`、`askDraft`，也不改变 `askOpen`；只有发送 `question` 走现有 `ASK_SENT` 清空 `askDraft`。移动端（320/390px）动作按钮换行且保持可点击。
- 「问老师」入口：折叠设计——点击 `question` 动作按钮后在当前卡片内展开单行/多行输入条，发送 `question` 动作；流式期间输入控件可打字但发送禁用（D5），且流式期间**不要禁用答案输入框**（学生可继续编辑草稿，符合 D5）。`actions` 含 `question` 才显示入口。
- 输入控件按 `input.kind` 渲染：
  - `numeric` 每个字段一行，显示 `label`、文本输入框（`inputmode="text"`）和 `unit` 后缀。任一必填字段 trim 后为空时禁用提交。
  - `short_text`：多行 textarea；**trim 后为空时禁用提交**；
  - 顶层 `symbolic` / `choice`（预留）或任意未知 kind：显示「暂不支持此题型」占位，**禁用提交**，不崩溃；其他流程仍可继续（question/continue 等）。
- 未知 `Prompt.kind`：渲染通用占位（「暂不支持此交互」）+ 保留时间线，不崩溃；刷新/状态更新继续以快照为准。
- `QuestionPrompt.deadline`（仅 review）：若存在必须等于 `Snapshot.deadlines` 中 `kind:"review"` 条目的 `at_ms`；适配层只在当前 prompt 处于 review 阶段时下发，避免泄漏过期的 `review_deadline_ms`。

### 4.2 `Snapshot`

- `version`：单调递增整数；**成功提交变更的非重放 turn** 递增（通常 +1）；失败 turn 保持同一版本；幂等回放（含 failed 后检测到版本已推进的回放）不递增；`expected_version` 必须等于最近一次快照/终帧的 `version`。version 校验在 `action_id` 幂等查找之后（§2.3）。
- `server_time_ms`：服务端生成快照的时刻（epoch ms）。倒计时剩余时间用 `deadline.at_ms - (server_time_ms + local_elapsed)` 计算，`local_elapsed` 是拿到快照后本地单调计时（`performance.now()` 差值），避免客户端时钟偏差；`visibilitychange`（页面回到前台）/重新 GET state 时用新 `server_time_ms` 重新校准。
- `lesson.started_at_ms` / `ends_at_ms`：40 分钟时间盒；`lesson.status` 与顶层 `status` 一致。过期结算后 `status:"ended"`、`lesson.ended_reason:"timeout"`。
- `lesson.plan`（T43.3 可选字段）：`mode:"versioned"|"legacy_limited"`、`capability:"structured"|"limited"`；版本化课次固定 `version_id`/`plan_key`/`rules_version`/`language`/来源与素材摘要，旧数据缺结构时返回 `legacy_limited`（含 `reason`）并保留原文顺序读法。旧快照可能没有该字段；客户端忽略未知字段即可。
- `progress.kps`：**可教学大纲节点 9 个**（PRD “10 KP” 含 1 个非教学公式表/fact sheet，`is_teachable=0`，不出现在 `progress.kps`）；`ordinal` 1-based；`status` 四态；`mastery` 0–1；`threshold`；`assessment_mode` 区分是否只有讲解（explanation_only）。
  - **Open-lesson 接缝**：开课事务必须先 seed `kp_progress`（首个可教学 KP 置 `current`）再返回 v1 快照，因此新建课次 `progress.current_kp_id` 不应为 null（fixture 01 的后续 start 快照即如此）；若章节没有可用的可教学 KP，开课直接 409 `chapter_not_available`（P8），不会产生 `current_kp_id=null` 的新课次。首轮 `start` 失败/断线按 §6.6 重试同一 action_id（失败记录持久化，见 §7.2）。
- `timeline`：服务端组装的**完整累计历史**（见 §4.3）；前端收到终帧必须用 `snapshot.timeline` **整体替换**本地时间线，不能与本地追加合并；fixture 中每个 `turn_completed.snapshot.timeline` 都是完整累计的。
- `deadlines`：数组；active 课次总有 `{kind:"lesson", at_ms}`（即使已过 `ends_at` 仍返回 active + 过去时刻的 lesson deadline，见 §6.5）；**仅当当前 prompt 处于 review 阶段**（`question` stage=review 或 `feedback` stage=review 的复习反馈门）额外有 `{kind:"review", at_ms}`（两者可同时存在且可能相等）。前端按 kind 分别映射：`lesson` 显示在页面顶栏，`review` 显示在复习卡片/反馈区；不取所谓“最早 deadline”统一显示，因为两者属于不同 UI 位置。`review` deadline 由适配层门控输出，非 review prompt 不得残留旧 `review_deadline_ms`。
- `in_progress_turn_id`：非 null 表示服务端在跑 turn；`GET state` 在 turn 执行中返回**最近已提交快照**（保留其 `prompt`）并把本字段设为该 turn_id；断连恢复/多标签页冲突时前端轮询等待变 null。
- `prompt`：当前固定交互区。
  - `prompt:null` **只**出现在：`POST /api/lessons` 返回的初始 v1 快照（尚未发送 `start` 动作）、或首轮 turn 正在执行/刚开始且尚无已提交 prompt 的瞬间。
  - 首轮之后 turn 执行中，`GET state` 返回最近已提交快照及其 prompt（不把 `prompt` 清成 null）；只有真正从未提交过 prompt 时才是 null。
  - `status === "ended"` 时 **恒为 `SummaryPrompt`**（不为 null）。
- `status`：`active | ended | expired`。`expired` **仅用于显式过期**（系统/管理员显式作废）；超过 `ends_at` 的 active 课次仍保持 `active`（前端派生过期态，任意动作触发 summary timeout 后变为 `ended`）。

### 4.3 `TimelineEntry`

时间线条目的 `id` 与流式事件的 `stream.entry_id` 对齐：

- 流式期间：前端按 `stream_started` 创建一个本地占位条目（`id = entry_id`，`text` 累加对应 `stream_id` 的 `stream_delta`），立即显示；一个 turn 可创建多个流占位条目（多个 `entry_id`）。
- 收到 `turn_completed`：用 `snapshot.timeline` 整体替换本地时间线（占位条目被服务端条目替换，保证刷新后一致）。
- 未知 `TimelineEntry.kind`：忽略该条或渲染轻量占位，不崩溃。

条目类型：

- `explain`：`kp_id`、`kp_title`、`segment_id`、`segment_index/segment_total`（**均 1-based**）、`title`、`goal`、`text`、`visuals`、`equations`、`at_ms`。渲染：小标签（`讲解 · 第 1/2 段 · title`）+ 正文段落（保留换行）+ 图示卡（`svg` 用 `<img>`；`html` 用 `sandbox="allow-scripts"` iframe）+ 公式行。
- `followup`：`question` + `answer` + `stage`（`explain` / `example` / `practice` / `review` / `feedback`；复习反馈门的追问映射为 `feedback`）+ `kp_id?` + `at_ms`。渲染为「学生气泡（右/缩进）+ 老师回答（流式或已完成）」。注意：没有 `before`/`after` 字段；可见性由服务端 prompt 保证。
- `example`：`question_id`、`stem`、`input`、`submitted`（`StudentInput | null`）、`skipped`、`self_check`（`{verdict, detail?, score?} | null`；skip 时为 null）、`solution {text, steps}`、`at_ms`。历史里折叠展示：题干 + 自检/已跳过徽标 + 可展开解答步骤；`skipped:true` 与提交自检必须区分显示。
- `practice`：`question_id`、`stem`、`input`、`submitted`、`verdict`、`detail?`、`feedback`、`hint_level`、`hints`、`attempt?{current,max}`、`at_ms`。历史里展示为已作答卡（状态徽标 + 学生答案 + 反馈摘要）。
- `review`：与 practice 相同的 `GradedQuestionEntryBase` 字段（`question_id`、`submitted`、`verdict`、`detail`、`feedback`、`attempt?{current,max}`、`at_ms`），不计 mastery、无 hint 字段；review 无重试，`attempt` 固定 `{current:1,max:1}`（对应图 `attempt_no=1`）。已提交复习题在反馈门出现时即写入 timeline（含 verdict/detail/feedback/attempt 信息）。
- `summary`：`text`、`chapter_complete`、`covered_kp_ids`、`weak_kp_ids`、`at_ms`。

Verdict 中文映射（前端统一）：

| verdict | 文案 | 样式 |
|---|---|---|
| `correct` | 答对了 | 绿 |
| `incorrect` | 还不对 | 红 |
| `partial` | 部分正确（按未通过计） | 琥珀/红 |
| `needs_judge` | 暂时无法自动判定，已记录、不计分 | 中性灰 |
| `error` | 判分服务暂时不可用，已记录、不计分 | 中性灰 |
| `not_graded` | 未判分 | 中性灰 |

> P2 文案补充：`needs_judge`/`error` 反馈若服务端 `actions` 含 `retry`，前端照常渲染「再试一次」，并说明“重试会重新判分，不计入掌握度”；不额外过滤/隐藏服务端动作。`review` 反馈（`FeedbackPrompt(stage:"review")`）无 `mastery`、无 `retry`/`hint`。

---

## 5. 事件契约

完整联合类型见 `types.ts` 的 `TurnEvent`（`POST /api/lessons/{lesson_id}/turn` 的响应流事件仅此联合；`lesson_opened` 已随纯 JSON 开课响应移除，不再存在）。

| type | 关键字段 | 前端动作 |
|---|---|---|
| `turn_started` | `turn_id`, `action_type`（含 `"start"`）, `expected_version` | 进入 `streaming/submitting` 状态；立即锁定提交按钮（防双击）；禁用 prompt 按钮与发送；记下 `turn_id` |
| `stream_started` | `stream: { stream_id, entry_id, kind, … }` | 按 `stream_id`/`entry_id` 在时间线追加流式占位条目（可多个）；explain 显示段标题/图示/公式，followup 显示学生问题气泡；显示「正在输入」光标 |
| `stream_delta` | `stream_id`, `text` | 把 `text` 追加到 `stream_id` 对应的占位条目（`text += …`），按用户滚动位置智能跟随（仅当距底 <120px） |
| `stream_ended` | `stream_id`，可选 `replacement_text` | 有替换文本时先覆盖该流全文，再移除该流光标。最终以快照为准。 |
| `prompt` | `prompt` | 更新固定交互区（若发送，必须与终帧 `snapshot.prompt` 深相等；终帧到达后统一以快照为准） |
| `error` | `error: ApiError` | 保留输入草稿；在交互区显示错误提示条（`retryable` 时显示「重试」，复用同一 `action_id`）；随后仍会收到 `turn_completed` |
| `turn_completed` | `snapshot`, `replayed?` | 用 `snapshot` 整体替换本地状态（时间线、prompt、进度、version、deadlines）；退出 streaming；若 `snapshot.status==="ended"` 进入结束态；`replayed:true` 仅用于幂等回放（回放流只含这一条事件），普通完成不带该字段（绝不发送 `replayed:false`） |

客户端事件归约原则：

- **讲解与追问未完成**　`explain` 和 `followup` 条目的可选字段 `incomplete: true` 会暂停自动阅读。讲解失败后 `rephrase` 显示“重试本段”，重跑当前段。追问失败可重新发送原问题。重试保留独立的流和追加日志，快照沿用原失败条目的 ID 并替换正文。旧条目缺省视为完整。
- **多流多条目**：`stream_started`/`stream_delta`/`stream_ended` 全部按 `stream_id` 归档并映射到 `entry_id`；一个 turn 可出现 0..N 个流、0..N 个新条目（例如追问+超时讲解双流）。未知 `TurnEvent.type` 忽略并记日志，不阻塞 `turn_completed`。
- **单飞 + 提交锁**：`streaming` 期间用户不能发新动作；一次逻辑提交只生成一个 `action_id`，点击瞬间锁定按钮，直到终帧或可重试错误恢复。
- **幂等重试**：收到 `error` 且 `error.retryable`（或网络错误）时，重试按钮再次发送同一个 action 对象（同一 `action_id`，`expected_version` 不变）。服务端先按 `action_id` 查幂等记录（先于 `expected_version`）：
  - 已完成 → HTTP 200 SSE 回放流只含 `turn_completed{replayed:true, snapshot}`（原 turn_id、新 seq、version 不变），前端按终帧快照对齐；
  - 仍在执行 → 409 `turn_in_progress`（`retryable:true`）→ 按 `retry_after_ms` 后再用同一 `action_id` 重试；
  - 原 turn 失败且版本/checkpoint 未推进 → 同 `action_id` 重执行；若已推进 → 回放当前快照；
  - 只有服务端返回 409 `version_conflict`（幂等未命中且版本落后）才以响应 `snapshot` 为准并中止重试。
- **终帧权威**：任何本地乐观更新都在 `turn_completed.snapshot` 到达时被覆盖；本地不保留未被快照确认的临时时间线条目。
- **版本/失败 turn**：成功非重放 turn 的终帧 `version` 递增；错误 turn 的终帧 `version` 不变、`snapshot` 保持旧 prompt/timeline；幂等记录状态 `running|completed|failed` 持久化，失败后重试同一 `action_id` 由适配层按 §2.3 决定重执行或回放。

---

## 6. 前端交互状态机与关键流程

### 6.1 客户端状态（UI 层）

```text
boot
 ├─ 会话：GET /api/me（401 → 显示 dev 登录/调用 dev-only POST /api/auth/dev-login → 重试）
 ├─ 读取 localStorage[`ait:lesson:${student_id}`]
 ├─ 无 lesson_id / 404 ──▶ POST /api/lessons（纯 JSON）──▶ 得到 {lesson_id, created, snapshot}
 │     └─ 写入 localStorage[`ait:lesson:${student_id}`]，设置 lesson_id + snapshot
 └─ 有 lesson_id ──▶ GET /api/lessons/{id}/state ──▶ snapshot
     若 snapshots.status=="active" && prompt==null && in_progress_turn_id==null：
       └─ 自动 POST /turn 发送 start 动作（生成 action_id；失败重试复用同一 action_id；流式期间禁用 UI）
     若 in_progress_turn_id != null：
       └─ 显示「老师正在准备/讲解…」，每 1s 轮询 GET state 直到 in_progress_turn_id==null（然后按新快照渲染）
     若 prompt != null：
       └─ 渲染 prompt 进入 idle
idle（有 prompt）
 ├─ 点击动作 ──▶ submitting/streaming（POST turn，读 SSE）──▶ idle
 ├─ 流式期间：可打字（答案与追问草稿都可编辑），发送禁用
 └─ 计时到 0 ──▶ 派生过期提示态（不自动发动作；输入禁用、显示结算按钮）
ended（summary prompt）
 ├─ next.kind="resume" → 免费续课
 ├─ next.kind="remedial" → 展示目标和费用，确认后开课
 ├─ next.kind="next_lesson" ──▶ 点击后 POST /api/lessons（纯 JSON）→ 新 snapshot
 ├─ next.kind="chapter_complete" ──▶ 完成态/禁用，不 POST
 └─ next=null ──▶ 仅展示总结
错误态：
 ├─ 409 version_conflict → 用响应 snapshot 刷新界面 + toast
 ├─ 409 turn_in_progress → 等待 retry_after_ms 后重试同一 action_id；多标签页/start 落败方可轮询 GET state
 ├─ 401 unauthorized → 清空内存状态（时间线/prompt/streaming），跳转/显示 dev 登录或开课页
 ├─ 403 forbidden → 显示无权限提示（不清会话）
 ├─ 404 lesson_not_found → 清除当前 lesson_id，回到开课页
 ├─ 网络断开 → GET state 恢复（如 in_progress_turn_id 非空则轮询；首轮失败则重试同一 start action_id）
 └─ 0 actions 的 prompt 以外的异常 → 错误条 + 刷新状态
```

- 登录/会话（P7）：M1a 开发环境页面启动时若 `GET /api/me` 返回 401，则调用 dev-only `POST /api/auth/dev-login`（或显示开发登录按钮）建立 demo-student cookie；登出时调用 `POST /api/auth/logout` 并清除本地 `ait:lesson:{student_id}` 与内存状态。
- 首轮 `start`：`POST /api/lessons` 只返回 v1 快照（`prompt:null`）；前端必须自动发 `start`（`expected_version` = snapshot.version）。若 `POST /turn` 返回流内 `error`/网络中断：保留同一 `action_id` 重试；若 `GET state` 显示版本已推进（动作已应用）则直接用新快照，若 `in_progress_turn_id` 非空则轮询；服务端按幂等规则回放或重执行。
- 多标签页同时 `start`：同课次 single-flight 使一个标签页执行，另一个得到 409 `turn_in_progress`（retryable）；落败方按 `retry_after_ms` 后重试同一 `action_id` 或轮询 `GET state` 直到拿到新快照（若旧 `expected_version` 最终触发 409 `version_conflict`，直接用响应 snapshot 对齐，不会重复执行）。

### 6.2 固定交互区 + 时间线行为（D4/D5/D7）

- 时间线只负责展示与滚动；当前 prompt 固定在主列底部（sticky dock），不随历史滚走。整体布局须保证 dock 完整在视口内（含原型顶部原型条时用 `calc(100vh - barHeight)` 或 flex body）。
- 历史条目中的已作答卡片、例题解答等**只读**；不允许回头改旧答案（`retry` 由服务端在 feedback prompt 里显式下发，复用当前题）。
- 流式期间（`streaming=true`）：
  - prompt 卡片的 `actions` 全部禁用（主按钮变「老师正在讲解…」样式，或保留但 `disabled`）。
  - 答案输入框、问老师输入条**允许打字**，但提交/发送按钮禁用，并显示提示文案「老师讲完这段后可以发送」。
  - 收到 `turn_completed` 后恢复可交互（若新 prompt 是 `feedback`/`continue` 等按新 prompt 渲染）。
- 自动滚动：初始化/切换场景时滚到底部；此后仅当用户接近时间线底部（距底 < 120px）时跟随新内容滚动；用户上翻查看历史时不抢滚动。流式数据抵达时**不要**无条件 `scrollTop = scrollHeight`。
- 移动端：侧栏不直接消失——顶部显示紧凑进度条/抽屉触发（至少当前 KP + 进度摘要），固定交互区贴底；图文单列。
- 基础无障碍：问老师输入有 label/`aria-label`；折叠按钮有 `aria-expanded`；toast 与计时器用 `aria-live`；尊重 `prefers-reduced-motion`（关闭光标闪烁动画）。

### 6.3 讲解段 → 继续 / 追问

```text
idle(ContinuePrompt) --continue--> SSE: turn_started → stream_started(explain, 下一段)
  → stream_delta… → stream_ended → prompt(ContinuePrompt 下一段) → turn_completed(snapshot)

最后一段之后：
  · 有例题 → 停 example 题目 prompt（本段流在上一 turn 已结束）
  · explanation_only 无例题/练习（如 KP7）或 example 后 practice 无题（如 KP3）：
      同一 turn 内 finish_kp → next_kp → explain_kp 流式输出下一 KP 讲解 → ContinuePrompt
  · feedback Continue → decide 也可能同 turn 输出重讲/下一 KP explain 流

任意时刻在 ContinuePrompt 点「问老师」→ 展开输入条 → 输入问题点发送
  → SSE: turn_started(action_type:"question") → stream_started(followup) → deltas → stream_ended
  → prompt(ContinuePrompt，label 同前) → turn_completed(snapshot timeline 追加 followup 条目)

在 ContinuePrompt 点「换种讲法」（rephrase）→ 同追问路径：适配层映射为固定讲解请求 question，
  explain_index 不变、不写 answer/mastery，直接重讲本段，不反问或要求作答，回答后回到同一 ContinuePrompt；
点「跳过讲解，自己试」（skip）→ turn_started(action_type:"skip")，无流式；图 student_turn(last_node="explain_kp")
  直接进 worked_example（无例题时继续进 practice），explain_done=true、explain_index=len(explain_segments)。
```

注：讲解段流式期间不能发送；学生可先打字，流结束拿到 ContinuePrompt 后发送按钮恢复。

### 6.4 例题 / 练习 / 判分

**例题（stage:"example"）**：

- 进入时展示题干 + `input`（短答 textarea 或 numeric 字段）+ 按钮由 `actions` 决定（`提交自检` primary、`看解答` skip secondary、`检查一步` check_step secondary、`问老师` ghost）；无 `progress`。
- `submit` → 新 turn：无流式；`turn_completed` 快照 timeline 追加 `example` 条目（`submitted` 为结构化输入、`skipped:false`、`self_check` 自检结果 + `solution`）。普通 KP 的新 prompt 是 `practice`（同 turn 图从 `example_solution` 自动进入 `practice`）；explanation_only 且有例题（KP3 grid）则 practice 无题 → 同 turn 继续 `finish_kp -> next_kp -> explain_kp` 流式讲解下一 KP。
- `skip` → 同上但 `submitted:null`、`skipped:true`、`self_check:null`；UI 必须显示“已看解答/已跳过”而不是自检结果。
- 追问后（图修复后）：`prompt` 仍是同一 `example` 题目 prompt（`question_id` 不变、新 `prompt_id`），已填内容按 `question_id` 保留。

**练习（stage:"practice"）**：

- 展示题干、多字段 numeric 输入（key/label/unit）、`progress`（1-based，如第 1/2 题）、`hint` 区（若已用过提示）、按钮由 `actions` 决定（提交答案 / 给点提示 / 检查一步 / 问老师）。`check_step` 将已填草稿组成单步请求（全空时通用第一步请求），不清表单与 `askDraft`、不提交、不消耗机会。
- `hint` → 新 turn：无流式；返回同一题的新 prompt（新 `prompt_id`、原 `question_id`），`hint:{level,text}` 为最新一级，`hints` 为完整历史（服务端只有最新 `hint_text`，历史由 turn 日志/提示事件补全）；按 `question_id` **不清空已填答案**。后端没有提示上限，前端不应硬编码 “最多 2 级” 禁用态；是否继续显示 hint 按钮由服务端 `actions` 决定；提示按钮文案可由服务端下发（如「再给一点提示」）。
- `submit` → 新 turn：`prompt(FeedbackPrompt stage:"practice")` + timeline 追加 `practice` 条目（含 `submitted`, `verdict`, `detail`, `feedback`, `hint_level`, `hints`, `attempt`）。
- `feedback`（practice）：固定交互区显示 verdict 徽标 + `feedback` 文本（有 `detail` 时一并展示）+ `actions`（继续 / 再试一次? / 问老师），按 verdict 6 种映射分别样式；显示服务端确定性生成的 `known`（已会内容）与 `next_step`（下一步），不含阈值/证据数值或「阈值/次数」术语；旧快照缺省时回退 support 文案。若 `verdict` 为 `needs_judge`/`error`：中性提示「已记录、不计分」，并说明重试会重新判分；**若服务端 `actions` 含 `retry` 就显示**（P2：图在 `attempt<MAX_ATTEMPTS` 时无论 verdict 都可下发 retry）；重试不计 evidence（`needs_judge`/`error` 本就不是 evidence）。前端只按服务端 `actions` 渲染。
- `继续` 之后由 `decide` 决定，可能结果（均在同一 turn 内）：换讲法重讲（`explain` 流式）、下一题（practice prompt）、完成本 KP 后进入下一 KP（`explain` 流式）、或 `summary`。
- `retry`：同一题再答（`answer_attempt+1`，`hint_level` 清零）；重试会重新判分，非首次作答不计入 mastery evidence（服务端保证）。表单策略（P5）：**保留已输入值**（学生直接修改错项），**清空提示显示/提示历史**（`hint:null`、`hints:[]`），仍停在同一 `question_id` 的练习 prompt。

**追问**：

- 任意含 `question` action 的 prompt 可展开输入条提问；流式 `followup` 期间**答案输入框仍可编辑**、发送按钮禁用。
- 回答后回到原阶段：review/example/practice 返回同一题 prompt（`question_id` 不变、新 `prompt_id`，保留输入与提示）；explain 返回 `ContinuePrompt`；practice feedback 返回 `FeedbackPrompt`；review feedback 门返回同一 `FeedbackPrompt` 门（同 `question_id`/`stage`/`verdict`/`feedback`/`progress`/`actions`，可带新 `prompt_id`，反馈后可见性可讨论答案）。复习追问期间若 review deadline 到期，返回时同 turn 变为 followup 流 + explain 流（§2.3）。

**复习（stage:"review"，P1 反馈门）**：

- 与练习相同输入/判分流程，但 `actions` 只有 `submit`/`question`（无 hint、无 skip、无 check_step），`deadline` 为 5 分钟复习截止，`hint:null`，`progress` 1-based；判分不计 mastery。
- `submit` → 新 turn：无流式；timeline 追加 `review` 条目（含 `submitted`/`verdict`/`detail`/`feedback`/`attempt`）；prompt 为 `FeedbackPrompt(stage:"review")`（含 verdict/detail/feedback、1-based `progress`、`known`/`next_step`；省略 `mastery`；`actions` 仅 `continue` primary + `question` ghost，无 retry/hint）。
- 反馈门：
  - `question`：展开问老师 → `followup` 流（stage="feedback"，反馈后可见性，可讨论答案/错因）→ 返回同一 `FeedbackPrompt` 门；
  - `continue`：若还有下一道复习题 → 同 turn 立即出下一道 `QuestionPrompt(stage:"review")`（`progress` 递增，新的 `question_id` 清空输入）；若为最后一题 → 图进入 `review_end` → `explain_kp` 在同 turn 内流式输出讲解 → `ContinuePrompt`。
- 未提交时到点（或无提交超时）：deadline 检查先执行 → `review_end`（`review_timeout=true`，薄弱点回顾/本章讲解）→ 同 turn `explain` 流 → `ContinuePrompt`；**不出现反馈门**。
- 已判分并停在反馈门后到点（`review_deadline_ms` 过期）：反馈门不再自动判分/立即结束；实际行为：
  - `continue`：若还有下一道复习题 → 进入 `review` 时 deadline 检查先执行 → `review_end`（`review_timeout=true`，即跳过剩余题）→ `explain_kp` 同 turn 流式 → `ContinuePrompt`；若当前已是最后一题 → 图直接 `review_end`，`review_timeout` 保持 `false`（没有剩余题被跳过），随后同样 `explain_kp` 流式 → `ContinuePrompt`。
  - `question`：反馈门上的追问仍由 `followup_agent` 回答（仅受 lesson 40 分钟时间盒守卫约束，review deadline 不拦截）；回答完返回同一 `FeedbackPrompt(stage:"review")` 门（同 `question_id`、新 `prompt_id`）。
- 复习截止前误发 `continue`（例如客户端时钟偏快/倒计时归零但服务端尚未到点）：图 `review` 节点会把 `continue` 当作对当前复习题的无害重停（重新 interrupt 同一题，不推进、不报错）；到/过截止后 `continue` 则先走 deadline → `review_end`。若 review deadline 与 lesson deadline 相等/同时到，lesson 超时优先 → 直接 `summary`（见 §6.5）。

### 6.5 计时与到点（D10）

- 快照 `deadlines` 给出一或多个 `{kind, at_ms}`；`server_time_ms` 用于校准；`visibilitychange` 或重新 GET state 时校准。
- 倒计时 UI 映射（不做“取最早 deadline”合并）：
  - `lesson` deadline：显示在**顶栏**（如「剩余 38:42」）；剩余 ≤ 5 分钟时变为警示色；到 0 后顶栏显示「本节时间已到」。
  - `review` deadline：显示在**复习卡片**上（如「复习剩余 03:12」），仅当前 prompt 为 review 阶段且 `deadlines` 含 review 条目时显示；到 0 显示「复习时间到」。
- **过期态必须是动态派生的**：倒计时归零（`remaining <= 0`）时界面立即进入过期态（无需等待场景切换/接口）：输入与提交按钮禁用、显示过期横幅、提供结算主按钮（`continue`）。不要只依赖静态 `expired` 场景标志。
- **前端不做任何自动动作**（不发 timeout 请求、不自动 `continue`）。到 0 后：
  - 交互区主按钮文案按 deadline 类型选：「继续」/「查看总结」（lesson）或「跳过剩余复习，进入本章讲解」（review），点击发送普通 `continue` 动作（`expected_version` 用当前快照版本）。
  - 服务端结算：lesson 到点 → 图入口时间盒守卫 `time_up_summary` 直接进 `summary`（任何学生动作都会被拦截）；review 到点 → 未提交时 `review` 节点入口检查 `review_deadline_ms`，跳过剩余复习题进入 `review_end` → `explain_kp` 讲解（`review_timeout=true`，先做薄弱点回顾）。已判分停在 `review_feedback` 反馈门时：`continue` 还有剩余题则经 `review` 入口走上述超时分支（`review_timeout=true`），已是最后一题则直接 `review_end` 且 `review_timeout` 保持 `false`（无剩余题被跳过）；反馈门上的 `question` 仅在 lesson 时间盒到点时被守卫拦截，否则仍由 `followup_agent` 回答并回到同一反馈门（见 §6.4）。
  - 如果学生在过期后仍点原来的按钮（如提交），同样会被守卫吞掉并结算为 summary/跳过复习；前端以返回快照为准。
- **过期 active 课次超过 60s grace（P4a 定稿）**：
  - active 课次超过 `ends_at`（无论是否超过 60s grace）**不会自动过期/丢弃**；`GET state` 继续返回 `status:"active"` 与已过期的 lesson deadline（前端据本地校准派生过期态）。
  - 任意学生动作（包括 `continue` /「查看总结」）或晚到的 resume 都会触发图时间盒守卫：返回 `SummaryPrompt`，结束课次 `ended_reason:"timeout"`，写 `lesson_timeout` 事件 + `lesson_summary` memory。
  - `POST /api/lessons` 遇过期 active 课次时返回该课次（`created:false`，snapshot 的 lesson deadline 已过），不创建新节、不重复扣课时；summary 结算结束后下一次开课才创建新节。
  - `Snapshot.status:"expired"` 保留给**显式过期**，不用于自动 overdue。
- **review `continue` 边界（P4a 定稿）**：
  - 前端在倒计时归零时即可发送 `continue`；若因时钟偏差/网络延迟在服务端 deadline 之前到达，图 `review` 节点会安全地重停当前同一道复习题（返回同一题新 prompt，不推进、不报错）；
  - 到达/超过 deadline 时 deadline 检查先执行 → `review_end`（`review_timeout` 回顾）→ `explain_kp`；
  - 若 review deadline 与 lesson deadline 相等/同时到期，**lesson 超时优先** → 直接 `summary`（`ended_reason:"timeout"`）。

### 6.6 刷新 / 断线 / 多标签页

- **刷新**：从 `GET /api/me` 获取当前 `student_id`，读取 `localStorage["ait:lesson:" + student_id]` → `GET /api/lessons/{id}/state` → 直接用 `snapshot.timeline + snapshot.prompt + progress + deadlines` 渲染；无需重放事件。若快照是 `active + prompt:null + in_progress_turn_id:null`，按 §6.1 自动发送 `start`。
- **流中断网**（读流抛错/连接关闭但没收到 `turn_completed`）：
  1. 显示非阻塞提示「连接中断，正在恢复…」；
  2. `GET state`：若 `version` 已大于之前且 `in_progress_turn_id=null` → 直接用新快照（turn 已跑完）；
  3. 若 `in_progress_turn_id != null` → 说明服务端 turn 还在跑：每 1s 轮询 `GET state` 直到它变 null 或超时；期间输入禁用；
  4. 若恢复后 `version` 没变且 `in_progress_turn_id=null`（turn 未执行或失败）→ 可提示「重试」发同一 `action_id`（服务端按 §2.3：已完成回放、失败未推进同 id 重执行、已推进回放当前快照）。
  5. **首轮（start）失败/断线**：同一恢复逻辑——若 `prompt==null && in_progress_turn_id==null && status=="active"` 且版本仍为 1，重发同一个 `start` 的 `action_id`（不要生成新 action_id）；服务端幂等保证只执行一次。
- **visibilitychange**：页面切回前台时重新 `GET state`（校准倒计时与服务端进度），若 `in_progress_turn_id` 非空按上轮询。
- **多标签页**：不做实时广播。标签页 B 基于旧版本提交会拿到 409 `version_conflict`（附带最新快照）→ 前端用返回快照整体替换并提示「页面已更新为最新进度」；用户重新操作即可。若 B 重试已应用过的旧 `action_id`，服务端按幂等回放返回当前快照（不会 409）。
- **开课幂等**：两个标签页同时点「开始学习」→ `POST /api/lessons` 服务端串行化；一个创建并扣费（`created:true`），另一个拿到 `created:false` 同一 `lesson_id`，不会重复扣课时。两者若同时为 `prompt:null` 发送 `start`：single-flight 只有一个执行，另一个得到 409 `turn_in_progress`（`retryable:true`）→ 按 `retry_after_ms` 重试同一 action_id 或轮询 `GET state`（之后可能收到 `start` 的幂等回放，或旧 `expected_version` 的 409 `version_conflict` + 最新 snapshot），最终以快照对齐。
- **401/403（P7 定稿）**：
  - `401 unauthorized`（未登录/会话失效）：清空内存状态（时间线、prompt、streaming、在途 action_id），显示/跳转 dev 登录页（调用 dev-only `POST /api/auth/dev-login`）或开课页；重新登录后按 `ait:lesson:{student_id}` 恢复。
  - `403 forbidden`（无权限访问该 lesson）：显示无权限提示，不循环重试、不清除会话。
  - 登出：调用 `POST /api/auth/logout`，清除 `localStorage` 的 `ait:lesson:{student_id}` 与内存状态。

### 6.7 与旧前端的迁移

- 现有 `frontend/src/api.ts` / `types.ts` / `useSession.ts` / `Stage.tsx` 是 M0 旧 demo（`Action` 单接口），本次不改；新前端实现时以 `docs/frontend-contract/types.ts` 为准重写数据层与组件。
- 旧 demo 的 `visuals`/`Lesson blocks` 渲染可复用其纯展示组件思路，但数据来自新事件与 timeline，不再依赖 `agent/web.py` 的 `blocks` 注入。

---

## 7. 后端适配层映射（实现指引）

### 7.1 图 → 视图模型

| 图信号（`runtime/teaching/nodes.py`） | 适配层输出 |
|---|---|
| `interrupt({type:"review_question", q_id, stem, answer_type, fields, index, total, deadline_ms})` | `QuestionPrompt(stage:"review", question_id=encode(q_id), input=from(answer_type,fields), progress:{index:index+1,total}, deadline:{kind:"review", at_ms:deadline_ms}, hint:null, actions:[submit,question])`；`index` 图为 0-based，必须 +1；提交后不再直接出下一题，而是停在 `review_feedback` 门 |
| `interrupt({type:"example_question", q_id, stem, answer_type, fields})` | `QuestionPrompt(stage:"example", question_id=encode(q_id), input=…, hint:null, 无 progress, actions:[submit,skip,check_step,question])` |
| `interrupt({type:"practice_question", q_id, stem, answer_type, fields, index, total, hint_level, hint})` | `QuestionPrompt(stage:"practice", question_id=encode(q_id), input=…, progress:{index,total}（图已 1-based）, hint = hint ? {level:hint_level,text:hint} : null, hints=完整历史提示, attempt={current:state.answer_attempt, max:2}（若 payload 未带 attempt，适配层从 state.answer_attempt 读取）, actions:[submit, hint, check_step, question])` |
| `interrupt({type:"student_turn", last_node:"explain_kp", options:[continue,question]})` | `ContinuePrompt(label 根据 next segment/example/practice 动态生成，actions 固定顺序 continue(primary) → rephrase(secondary，换种讲法) → skip(secondary，跳过讲解，自己试) → question(ghost))`；rephrase 映射为固定讲解请求 `question`（explain_index 不变），skip 映射为 `skip`（图进 worked_example）；同一 turn 还可能先有 explain 流 |
| `interrupt({type:"student_turn", last_node:"grade", options:[continue,question,(retry)]})` | `FeedbackPrompt(stage:"practice", question_id=encode(q_id), verdict=map(state.last_verdict), detail 可省略（TeachingState 没有 last_detail；如需明细由适配层从 turn log 捕获的判分结果补）, feedback=state.last_feedback, mastery=from(kp_progress), known/next_step 由适配层按 verdict/support/actions 确定性生成, actions from options)`；图在 `attempt<MAX_ATTEMPTS=2` 时无论 verdict（含 needs_judge/error）都可给 retry，适配层原样透出 options |
| `interrupt({type:"student_turn", last_node:"review_feedback", options:[continue,question]})` | `FeedbackPrompt(stage:"review", question_id=encode(q_id), verdict=map(state.review_result.verdict / state.last_verdict), detail=state.review_result.detail（空串可省略）, feedback=state.review_result.feedback（回退 state.last_feedback）, progress:{index:review_result.index+1,total}, attempt 固定 {current:1,max:1}（review 无 retry、attempt_no=1，不要用 2）, mastery 省略（undefined）, known/next_step 确定性生成, actions from options（仅 continue primary + question ghost，无 retry/hint）)`；`q_id` 取自 `state.review_result.item_version_id`（回退 `state.current_item_version_id`）；`TeachingState` 没有 `last_detail`，detail 只来自 `review_result.detail`；`review_result.score` 前端契约不使用（不输出）；图 `review_result.index` 为 0-based，适配层必须 +1；timeline 对应 `ReviewEntry`（含 verdict/detail/feedback/attempt={current:1,max:1}）；同 turn 若 `review_result.has_more` 为真，continue 立即出下一道 review_question，否则进入 review_end → explain_kp；反馈门 `continue` 会清 `current_item_version_id`，后续 explain 阶段追问不会把旧复习题注入 `current_item` |
| `summary` 节点返回（含过期时间盒守卫触发） | `SummaryPrompt(text=最后一条 AIMessage 内容（原始整数 KP id 需适配层渲染为标题或后处理）, chapter_complete, covered_kp_ids/weak_kp_ids 取自 lesson_summary memory.structured 或重算, lesson_status:"ended", next = 按当前开课资格映射)`；同时 `snapshot.status="ended"`。若是 lesson 时间盒超时触发：`lesson.ended_reason="timeout"`，写 `lesson_timeout` 事件 + `lesson_summary` memory |
| `get_stream_writer()` → `{type:"explain_chunk", segment_index, segment_id, text}` | 每个流一个 `StreamHeader{kind:"explain", stream_id, entry_id, kp_id, kp_title, segment:{id,index:segment_index+1,total,title,goal}, visuals, equations}` + 该流自己的 `stream_delta`；`entry_id` 每段唯一；一个 turn 可有多个 explain 流（如 continuation 到下一 KP） |
| `get_stream_writer()` → `{type:"followup_chunk", last_node, text}` | 每个流一个 `StreamHeader{kind:"followup", stream_id, entry_id, question:<来自 action 或 turn 日志>, stage:map(last_node)}`（`last_node` 为 `review_feedback` 时映射 `stage:"feedback"`，反馈后可见性可讨论答案）+ `stream_delta`；若追问后同 turn 又进入 explain_kp，则后一个 `stream_started(explain)` 有新的 `stream_id`/`entry_id` |
| `state.messages` 的 `AIMessage.response_metadata.meta`（`kind=explain/followup/summary/**solution**`） | timeline 的 `explain` / `followup` / `summary` / `example` 条目（需结合 turn 日志与 repos 数据补全） |

**`VisualView` / `EquationView` 的 DB 行映射**：

- `visual` 表：`kind 0=svg` → `VisualView.kind:"svg"`；`kind 1=html` → `"html"`（`2=canvas`/`3=video` M1a 不支持，跳过或占位）；`path` → `url`（映射到同源可访问地址，如 `/assets/...`）；`description` → `description`；`id` 用不透明 id（如 `v_<visual.id>` 或 code）。
- `equation` 表：`format 0=plain` → `EquationView.format:"plain"`，`1=latex` → `"latex"`；`text` 取 `plain`/`body`/`alt_text` 中可用文本（M1a 按纯文本展示）；`format 2=mathml/3=image/4=html` M1a 不直接支持，可降级为 `plain` 文本或跳过。
- 适配层从 `context_pack`/`explain_segments` + repos 构造每段的 visuals/equations（按 segment block_ids 归属过滤，同 `explain_kp` 内部逻辑）。

注意：

- `answer_type` 枚举只在适配层使用：`0` → `NumericInputSpec`（由 `fields` 的 key/label/unit 构造），`3` → `ShortTextInputSpec`；`1=symbolic` 预留 `SymbolicInputSpec`（M2 占位）；`4=multi_part` 映射为 `MultiPartInputSpec`。独立选择题可用仅含一个选择小问的规格。
- 原 `fields` 里若带 `kind` 字段（白名单里有）可忽略；数据实际没有。
- `_fields_from_spec` 不返回 `value/tolerance`，适配层继续保证不外泄答案。
- 图修复后追问落点：在 review/example/practice 提问 → 图回到原节点重新 interrupt 原题（适配层自然再次输出对应 `QuestionPrompt`，新 `prompt_id`、同 `question_id`）；在 explain_kp/grade 提问 → 回到 `student_turn`（输出 `ContinuePrompt`/`FeedbackPrompt(stage:"practice")`）；在 `review_feedback` 门追问 → 回到 `student_turn(last_node="review_feedback")` 输出同一 `FeedbackPrompt(stage:"review")` 门（新 `prompt_id`）；若回到 review 时已过截止则继续走 `review_end -> explain_kp`（同 turn 双流）。复习提交先停在 `review_feedback` 门；`continue` 后若还有下一道 review_question 则同 turn 下发，否则走 `review_end -> explain_kp`。已判分并停在反馈门后 review deadline 到期时：`continue` 还有剩余题会经 `review` 入口走超时（`review_timeout=true`）→ `review_end`，最后一题则直接 `review_end`（`review_timeout` 保持 `false`）；反馈门 `question` 仍由 `followup_agent` 回答（仅受 lesson 时间盒约束）并返回同一门（见 §6.4）。
- `solution` AIMessage（`example_solution` 写入，`meta.kind="solution"`）对应 timeline 的 `example` 条目；该条目还需要 turn log 提供 `submitted`/`skipped`/`self_check`/结构化 `steps` 与 `at_ms`。
- `needs_judge`/`error` 后重试（P2 定稿）：图在 `attempt<MAX_ATTEMPTS` 时无论 verdict 都可给 `retry`；前端只按服务端 `actions` 渲染（含 retry 就显示）；重试重新判分，不计 evidence（`needs_judge`/`error` 本就不计）。

### 7.2 适配层必须补的能力

1. **TurnRunner 与连接解耦**：turn 在后台任务执行，事件先进队列再写给 SSE；客户端断开不影响图跑完与 checkpoint 落库；`turn_log` / `turn_idempotency` 为主 SQLite 适配层表（`docs/contracts.md` §13）。
2. **持久 checkpointer / 每 lesson thread（必须）**：
   - 使用持久 checkpointer（如 LangGraph 的 SQLite saver / Postgres saver），`thread_id = student_id:chapter_id:lesson_session_id`（不透明内部键）。
   - 新 lesson = 新 thread；同一 lesson 的刷新/重连/断线恢复必须能从持久 checkpoint 恢复图状态，**生产/可重连环境不接受 InMemorySaver**。
3. **append-only turn log / 捕获中间节点更新（必要）**：图的持久状态/DB 不足以重建完整 timeline，适配层必须落 append-only 日志（建议每 lesson `turn_log`：`seq`/`turn_id`/`action`/`entry_id`/条目内容/`at_ms`，**支持同一 turn 多条记录**）。需显式保存/捕获的字段：
   - **FollowupEntry**：学生提问原文 `question`、提问阶段 `stage`、`at_ms`；图只在 `messages` 追加 `AIMessage`（`meta` 只有 `last_node/before_answer`，不含提问原文与 `at_ms`）。
   - **ExampleEntry**：`submitted` 结构化输入、`skipped`、`self_check {verdict, detail, score}`、结构化 `solution {text, steps}`、`at_ms`。注意 `state.example_result` 会被 `example_solution` 清空，且 `solution` AIMessage 的 meta 只有 `kind:"solution"`/`item_version_id`；适配层必须捕获 `example_grade` 中间更新或从 grader 结果 + item_version 的 `solution_steps`/`answer`/`explanation` 重建并在 turn log 记录。
   - **PracticeEntry / ReviewEntry**：`submitted`、`verdict`、`detail`、`feedback`、`hint_level`、完整 `hints` 历史（state 只保留最新 `hint_text`/`hint_level`；`HINT_USED` event `props` 没有提示文本，需适配层同时记录文本）、`attempt_no`（含 `attempt:{current,max}`；practice 重试递增，review 固定 `attempt_no=1` → `{current:1,max:1}`）、`at_ms`。`answer` 表没有 `feedback/detail/hint` 列，且 review 的 feedback 来自节点内文本（`review_feedback` 门）。复习提交写入的 `ReviewEntry` 在反馈门出现时即需完整写入。
   - **ExplainEntry**：段元信息（`title`/`goal`/`total`/`visuals`/`equations`、`kp_title`）、`at_ms`、`entry_id`/`segment_id`；`solution` AIMessage 的 meta kind 也要纳入映射（当前 mapping 表已补）。`explain_chunk` 只有 `segment_index/segment_id/text`，元信息需从 `state.explain_segments` + `context_pack`/repos 拼装。
   - **SummaryEntry / SummaryPrompt** 共用本节结果。
     - `covered_kp_ids` 只含本课涉及的知识点，`mastered_kp_ids` 表示本节已掌握，`weak_kp_ids` 表示待巩固，`unverified_kp_ids` 表示尚无足够作答证据。空数组是有效结果。
     - `chapter_progress` 保存结课时章节可考核知识点累计的 `mastered` 和 `total`。回看时保留原值，下一步动作按当前资格计算。旧快照可能缺少新增字段，客户端不得从实时进度推断历史掌握情况。
   - **Prompt 快照**：每次下发的 `prompt_id`、`question_id`、动作/`actions`、`hint`/`hints` 状态、`at_ms`，用于刷新/回放/审计，以及 `prompt` 事件与终帧深相等校验。
   - 重建方式：`GET state` 时从 `messages` + `turn_log` + `answers`/`student_memory`/repos 拼出完整累计 `timeline`；turn log 与 checkpoint 提交需保持一致顺序/事务边界。**turn/timeline 日志与幂等记录持久化在主 SQLite DB 的适配层持久化表（`turn_log` + `turn_idempotency`，见 `docs/contracts.md` §13），不再使用内存临时实现**（P9）。`turn_log` 为 append-only（trigger 拒绝 UPDATE/DELETE），每行关联 `seq`/`turn_id`/`entry_id` 或 `prompt_id`/`kind`/`payload`/`at_ms`，支持每 turn 多条目；`lesson_session.last_seq` 追踪 lesson 级单调事件序号（`turn_completed.seq` 与 `TurnEvent.seq` 复用该序号空间）。
4. **version 管理**：每次成功提交变更的非重放 `turn_completed` 前原子递增并持久化 `lesson_session.version`（见 `docs/contracts.md` §13；快照 `Snapshot.version` 即该版本），重启后仍单调；与 `expected_version` 校验原子进行；失败 turn 不递增；回放不递增。
5. **幂等记录（P3/P9）**：持久化 `(lesson_session_id, action_id)` 记录到 `turn_idempotency`（`turn_id`、`action_payload` JSON、`status: running|completed|failed`、`final_version`、completed 的 `result_snapshot` JSON 等，见 `docs/contracts.md` §13）：
   - 校验顺序固定按 §2.3：`action_id` 幂等查找先于 `expected_version` 与 single-flight；
   - completed（或 failed 但 checkpoint/version 已推进）→ 返回 200 SSE 回放流，仅一条 `turn_completed{replayed:true, snapshot}`（原 turn_id、新 seq、version 不变），豁免首事件 `turn_started`；
   - running（同 action_id）→ 409 `turn_in_progress` retryable；完成后重试得回放；
   - failed 且未推进 → 允许同 action_id 重执行；DB 写通过确定性 `submission_id` + **忽略重复（首次写入为准）**保持幂等：`SqliteAnswerRepo.insert` 对已存在的 `submission_id` / 唯一键冲突返回旧行、不覆盖已存 verdict/score；`event` 日志为 `INSERT OR IGNORE`（按 `client_event_id` 去重），不是字面 upsert；重跑若已写入则复用已存 verdict/snapshot，不再重判/覆盖；
   - 不同 action_id 的并发仍由 **API 进程内 per-lesson 单飞锁**串行化（M1a 单 API worker 假设；多 worker 部署需引入跨进程分布式锁，见 §9/§11）；
   - 一个 `action_id` 对应一个逻辑提交，前端点击即锁；不发送 `replayed:false`；
   - 约束与负载精度：`turn_idempotency.turn_id` 的唯一性由适配层保证（schema 无 `turn_id` 唯一约束）；`turn_log.turn_id` 无外键约束（仅 `lesson_session_id` 关联）；`turn_log.payload` JSON 除 §7.2 最小字段清单外可包含适配层追加字段（如 `stem`/`input`/`summary` 文本/`kp_title` 等），读取方应容忍额外字段；
   - **过期结算崩溃窗口**：`summary` 节点在返回前已提交 `lesson_session.status=ENDED` + `lesson_summary` memory + `lesson_completed`/`lesson_timeout` 事件，而 LangGraph checkpoint 在其后的 turn 提交阶段才落盘；若进程在两者之间崩溃/重试，checkpoint 仍指向未结算状态但 DB 中该 lesson 已无 active 会话。适配层在重试/恢复时若检测到该 lesson 已结算（`lesson_session.status != active` 或 summary/turn_idempotency 记录已存在），必须直接返回/回放已持久化的 summary 快照，而不是再次调用图 `begin`（`begin` 在无 active 课次时会抛“没有 active lesson_session”）。
6. **StudentAction → resume 映射与校验（P6）**：按 §3.1 表剥离 `action_id`/`expected_version`、序列化 numeric `values` 为 `answer` 字符串；numeric 必须包含所有数值键 `fields[].key`，可附带 `written[].key`（缺/多 key → 400 `invalid_input`），每个数值字段都必须是非空白字符串，整段可解析为数值或算式，可带兼容单位；short_text 非字符串或纯空白 → 400 `invalid_input`；未知 `input.kind` → 400；`start` 仅 active + prompt==null + in_progress_turn_id==null，且它是适配层触发首次 `graph.invoke` 的动作（不是后端 `EventType`，不进入 interrupt resume dict）。
7. **时间盒守卫与到期语义（P4a）**：`graph.py` 在交互节点/resume 入口调用 `time_up_summary`；review 节点入口检查 deadline（截止前 `continue` 安全重停当前题，到点后进 `review_end`；lesson 截止与 review 截止相等时 lesson 超时优先；已判分停在 `review_feedback` 反馈门时 `continue` 有剩余题走 `review` 入口超时分支 `review_timeout=true`，最后一题直接 `review_end` 且 `review_timeout` 保持 false；反馈门 `question` 只受 lesson 时间盒约束，仍由 `followup_agent` 回答后回同一门）。适配层保证 resume 动作按 §3.1 映射；过期 active 课次在任意动作/晚到 resume 时由守卫返回 `SummaryPrompt`，适配层/结算逻辑设置 `lesson.ended_reason="timeout"`、写 `lesson_timeout` 事件 + `lesson_summary` memory（幂等：同一课次只写一次；注意 §7.2 第 5 条过期结算崩溃窗口，已结算则回放 summary 快照而非再调 `begin`）。
8. **倒计时字段**：`Snapshot.deadlines` 由适配层从 `state.ends_at_ms`、`state.review_deadline_ms`（或 `lesson_session.ends_at`）计算；`server_time_ms = now_ms()`；**仅当当前 prompt 为 review 题或 `FeedbackPrompt(stage:"review")` 时输出 review deadline**（非 review prompt 不得泄漏过期值），且 `QuestionPrompt.deadline.at_ms` 必须与之一致。Open-lesson 事务必须先在 v1 快照前 seed `kp_progress`（当前 KP 置 `current`，避免 `current_kp_id=null` 接缝；fixture 01 的 start 快照即已 seed）。过期 active 课次仍按 active 输出过去时刻的 lesson deadline。
9. **ID 编码规则**：
   - 对外的 `lesson_id` / `kp_id` / `question_id`(item_version) / `chapter.id` 等均为**不透明字符串**，前端绝不解析。
   - `chapter.id`：真实种子章节 code 为 `ch23-heating-effect-of-an-electric-current`；`POST /api/lessons` 接受别名 `ch23` 并映射到同一章；快照/fixture 统一返回完整 code。
   - 示例映射：内部 `chapter.id=23` ↔ 外部 `ch23-heating-effect-of-an-electric-current`（别名 `ch23`）；`knowledge_point.id=1` ↔ `kp_1`（fixture 示例）；`item_version.id=101` ↔ `iv_1`；`lesson_session.id=42` ↔ `les_<opaque>`；`prompt_id`/`entry_id`/`stream_id`/`turn_id` 由适配层生成不透明唯一值（如 UUID/ULID 或 `lesson_id:seq` 派生），不保证可逆。
   - PRD “10 KP” 包含 1 个非教学公式表（`is_teachable=0`），`progress.kps` 只返回 9 个可教学大纲节点（见 §4.2）。
10. **章节完整性**。优先恢复进行中的课次，已完成且无进行中课次时禁用开课。
11. **开课事务与计费（P8）**：`POST /api/lessons` 为纯 JSON；严格按 §2.2 顺序处理（auth → chapter 检查 → active 复用含过期 active → 余额 → 事务创建 + 扣 1 课时 `single_40min`/`credit_txn.reason=lesson_use/2` + `lesson_started`/`credit_used` 事件 + seed `kp_progress`）。**`lesson_session.version` schema 默认 0，开课事务必须显式把它置为 `1`**（并在同一事务写入/返回 v1 快照），否则首个 `start` 动作的 `expected_version=1` 会被乐观锁拒绝；`last_seq` 从 0 开始，首个事件 `seq=1`。无 trial 逻辑（`trial_40min` 延后 M1b）；重复 POST / 过期 active 复用不重复扣费；返回 v1 快照（`prompt:null`），首轮由前端 `start` 动作驱动。

### 7.3 图规则与前端契约的对应检查表

| 图规则 | 前端表现 |
|---|---|
| `student_turn.options` 决定可用动作（含 grade 后是否 retry） | `actions` 直接映射；前端不猜；按数组顺序渲染 |
| `hint` 仅 `practice` 接受；`review` 无 hint 字段 | `actions` 不含 hint；`hint:null`；后端无提示次数上限，前端不硬编码封顶 |
| `MAX_ATTEMPTS=2` | `attempt:{current,max}`；未超限时服务端可在 feedback `actions` 给 retry（含 needs_judge/error）；超限后 `actions` 无 retry；retry **保留输入、清空提示**（P5） |
| `needs_judge`/`error` 不计 evidence | verdict 中性样式 + 文案「已记录、不计分」；若服务端 `actions` 含 retry 就显示，重试重新判分、不计 evidence（P2） |
| `partial` 按错计 mastery | verdict `partial` 显示「部分正确（按未通过计）」；progress.mastery 来自服务端 |
| example 不算 mastery | 时间线 example 卡不显示掌握度变化；`skipped` 与 `self_check` 区分展示 |
| review 提交/追问/到期（P1） | 提交 → `FeedbackPrompt(stage:"review")`（无 mastery、仅 continue/question）→ 反馈后可追问回同门；continue → 下一题或最后一道 `review_end -> explain_kp` 同 turn 流式；未提交到点无反馈门直接 `review_end`；追问期间到期同 turn followup + explain 双流；截止前 `continue` 安全重停原题 |
| 总结下一步 | resume 续课，next_lesson 普通新课，remedial 确认巩固，chapter_complete 完成，null 隐藏按钮 |
| 40 分钟时间盒 / 复习 5 分钟截止 | 顶栏 lesson 倒计时 + 复习卡 review 倒计时（可共存/相等）；动态过期态 + `continue` 结算；过期 active（含 >60s grace）不自动过期，任意动作/晚到 resume 触发 summary(timeout)；lesson 与 review 截止相等时 lesson 超时优先（P4a） |
| 输入校验（P6） | numeric 必须包含所有数值键 `fields[].key`，可附带 `written[].key`，每个数值字段都必须是非空白字符串，整段可解析为数值或算式，可带兼容单位。short_text 不可纯空白。任一必填字段为空时禁用提交。字段值非法时返回 400 `invalid_input`，`details.field` 指明字段，不扣作答机会。 |
| 开课首轮（P4b） | `POST /api/lessons` 纯 JSON 返回 v1（prompt:null）；前端自动 POST `/turn` 发送 `start`；`start` 仅在 active + prompt==null + in_progress_turn_id==null 时合法 |

---

## 8. 错误模型

### 8.1 错误对象

`ApiError = { code: string; message: string; retryable: boolean; retry_after_ms?: number; details? }`

- HTTP 非 2xx：`Content-Type: application/json`，body 为 `{ error, snapshot? }`。
- 流内错误：`event: error`，data 为 `ErrorEvent`，随后仍会收到 `turn_completed`（携带最后已提交快照，通常 `version` 未变）。前端保留草稿并恢复为可操作状态。

### 8.2 错误码表

| code | 场景 | HTTP | retryable | 前端处理 |
|---|---|---|---|---|
| `insufficient_credit` | 开课无课时余额（M1a 恒 `single_40min` 扣 1 课时，无试听） | 402 | false | 开课页提示联系管理员充值（M1a 仅提示文案） |
| `chapter_complete` | 章节已掌握，不能开新节 | 409 | false | 展示完成态（附 `snapshot` 如有） |
| `chapter_not_available` | 章节处于 `NEEDS_REVIEW` 或没有可用的可教学 KP | 409 | false | 提示当前章节暂不可开课（附原因/联系管理员） |
| `version_conflict` | `expected_version` 过期（多标签页/旧快照；**在 action_id 幂等查找未命中/失败重执行后才检查**） | 409 | false | 用响应 `snapshot` 替换本地状态；提示「进度已更新」；丢弃本次待发动作 |
| `turn_in_progress` | 同 lesson 正在跑另一 turn（同 action_id running 或不同 action_id 单飞冲突） | 409 | true | 按 `retry_after_ms` 等待后用同一 `action_id` 重试（同 action_id 完成后将得到重放）；多标签页/start 落败方可轮询 `GET state` |
| `action_not_allowed` | 动作对当前 prompt 不合法；或 `start` 不满足 active + prompt==null + in_progress_turn_id==null | 400 | false | toast 提示 + 拉取 state 对齐 |
| `invalid_input` | 输入非法：kind 不匹配、numeric 缺数值键、含未知键、数值为空、无法完整解析或单位不兼容、short_text 非字符串或纯空白 | 400 | false | 标红对应字段（`details.field`） |
| `unauthorized` | 未登录/会话失效 | 401 | false | 清空内存状态（时间线/prompt/streaming），跳转/显示 dev 登录（`POST /api/auth/dev-login`）或开课页 |
| `forbidden` | 无权限访问该 lesson | 403 | false | 显示无权限提示（不清会话） |
| `lesson_not_found` | lesson_id 不存在/不属于当前学生 | 404 | false | 清掉本地 `ait:lesson:{student_id}`，回到开课/首页 |
| `rate_limited` | 触发限流 | 429 | true | 按 `retry_after_ms` 退避重试 |
| `turn_failed` | 流内：图执行/LLM 异常且未降级 | 流内 | 视情况（转瞬异常为 true） | 错误条 + 「重试」（同 `action_id`）+「刷新状态」；失败 turn 版本不变、prompt/timeline 不变；幂等记录 failed 持久化；重试时若版本/checkpoint 已推进则回放当前快照，否则同 `action_id` 重执行 |
| `internal_error` | 未预期服务端错误 | 500 / 流内 | true | 同上 |

图内可恢复降级**不是错误**：LLM 超时/空输出由节点兜底成正常文本（explain/followup/hint/feedback），判分失败变成 `verdict: needs_judge/error` 反馈；前端按正常内容展示，不弹错误条。`needs_judge`/`error` 后若服务端 `actions` 含 retry，前端照常显示；重试重新判分，不计 evidence（P2）。

---

## 9. 方案 1 → 方案 2 升级路径（修正版）

M1a 按方案 1 实现，§1.1 接缝可复用，但升级到持久 SSE **不只是改传输层**，需要处理以下事项：

1. **后端**：
   - `TurnRunner` 事件写入 per-session broker（轻量内存广播 + 环形缓冲；**事件日志/幂等记录持久化在 `turn_log` / `turn_idempotency`**，见 §7.2/P9）；
   - **统一流端点为 per-lesson**：新增 `GET /api/lessons/{id}/stream`（按 `seq`/`Last-Event-ID` 重放）；若坚持全局 `GET /api/stream`，必须在事件信封增加 `lesson_id`（`TurnEvent` 形状需扩展）。
   - `POST turn` 改为 `202 { turn_id }`；可加服务端定时任务到点推送事件（M1a 前端不自动结算的约束可随之放宽）。
   - **开课保持纯 JSON**：`POST /api/lessons` 的 `OpenLessonResponse` 不需要合成 SSE 事件；首轮仍由前端发送 `start` 动作驱动（可选改为服务端在开课事务内自动执行首轮，届时同步调整契约）。因此方案 2 没有 `lesson_opened` 的合成/重放问题；`Last-Event-ID` 只重放 `/turn` 的 `TurnEvent`（`seq > last`）。
   - **HTTP 错误依赖仍在**：402/409/400/404/429 等 POST/开课错误仍由 HTTP JSON 返回，不会因 SSE 长连接消失；路由与错误映射需要保留。
2. **前端**：
   - 传输模块改 `sendTurn()` 为 POST 202 + 订阅 per-lesson 流，按 `turn_id/seq` 归并；增加重连回放与去重（`seq`）；
   - **EventSource 认证**：原生 `EventSource` 不能设 `Authorization` 头，但会自动携带同源 Cookie；M1a 已采用同源 BFF HttpOnly + SameSite=Lax 会话 Cookie，方案 2 可直接使用原生 EventSource；POST 端点维持 `Origin`/`Referer` 校验（M1a 无独立 CSRF token）；
   - HTTP 错误处理路径（version_conflict/turn_in_progress/402/401 等）保留；归约器、视图组件、类型定义尽量不变。
3. **契约变化**：
   - 若采用 per-lesson 流端点：`TurnEvent`、`Snapshot`、`StudentAction`、`Prompt` 无需改（`seq` 已是会话级单调，SSE `id` 已写入）；
   - 若采用全局流：需给事件信封加 `lesson_id`，并同步更新 `types.ts` 与 fixture/文档；
   - 回放流（`turn_completed{replayed:true}`）的 `seq` 规则与会话单调序号继续适用。

预估：后端约 1–2 人天 + 前端约 0.5–1 天 + 重连/补发/合成事件测试约 0.5–1 天；若还要服务端主动推送（到点/多端同步）另加 1–2 天。

---

## 10. M2 预留与扩展方式

- **输入题型**：`InputSpec` / `StudentInput` 已支持单层组合，独立符号题和顶层选择题仍预留。
  - 适配层把 `answer_type=1`（symbolic）映射为 `SymbolicInputSpec`；
  - `answer_type=2`（mc）映射为 `ChoiceInputSpec`（只发选项 id/label，不发正确答案）；
  - `answer_type=4`（multi_part）映射为 `MultiPartInputSpec`，前端渲染一层数值、短答或选择输入；
  - 前端遇到未知/未支持的 `input.kind` 显示「暂不支持此题型」占位并**禁用提交**，不影响其余流程。
- **新 prompt 类型**：若以后图新增停顿节点，优先扩成新的 `Prompt.kind`（前端 `switch` 的 default 显示兜底占位，不崩溃），不要复用 `question` 塞不兼容字段。
- **新事件/流/时间线类型**：`TurnEvent` 增加新 `type`、`StreamHeader.kind`、`TimelineEntry.kind`、`PromptActionId` 属于向后兼容扩展；前端解析时未知事件/未知流忽略并记录日志，未知 timeline 条目占位/忽略，未知动作忽略或禁用占位，不阻塞 `turn_completed` 对齐。
- **提示**：review / worked_example 目前不支持 hint；若后续图支持，适配层在对应 prompt 的 `actions` 里加 `hint` 并在 payload 给 `hint` 字段即可，前端无需改。

---

## 11. 后端对齐清单（实现前需要确认/补齐）

1. **Turn 日志表/存储（P9）**：`turn_log`（append-only，见 `docs/contracts.md` §13，位于主 SQLite DB）保存完整 timeline 所需字段（学生提问原文/stage/at_ms、例题 submitted/skipped/self_check/solution、practice/review submitted/verdict/detail/feedback/hint 历史/attempt_no/at_ms、段元信息/entry id、summary covered/weak/at_ms、prompt 快照）；支持每 turn 多条目；与 `turn_idempotency` 同库事务/顺序一致；`lesson_session.version` 与 `last_seq` 持久化版本与序号。§7.2。
2. **持久 checkpointer**：SQLite/Postgres saver，thread 按 `student_id:chapter_id:lesson_session_id`；新 lesson 新 thread；禁止生产用 InMemorySaver。§7.2。
3. **`prompt_id` / `entry_id` / `stream_id` / `turn_id`** 的生成规则与唯一性（建议 UUID/ULID 或 `lesson_id:seq`）；ID 编码与 `ch23` 别名映射。§7.2。
4. **version 持久化与幂等/并发（P3/P9）**：`turn_idempotency`（`running|completed|failed`）与 `turn_log` 持久化在主 SQLite 适配层表（`lesson_session.version`/`last_seq`，见 `docs/contracts.md` §13）；校验顺序固定为 auth → lesson → `action_id` 幂等（优先）→ single-flight → `expected_version` → action 合法性 → 输入校验；completed/failed-advanced 回放流仅 `turn_completed{replayed:true,snapshot}`（原 turn_id、新 seq、version 不变）；failed 未推进同 `action_id` 重执行（确定性 `submission_id` + 忽略重复/首次写入为准，`event` 为 `INSERT OR IGNORE`，不是字面 upsert；失败重跑若已写入则复用已存 verdict/snapshot 不重判/不覆盖）；`turn_idempotency.turn_id` 唯一性由适配层保证（schema 无唯一约束），`turn_log.turn_id` 无外键，`turn_log.payload` 可带最小清单之外的额外字段（stem/input/summary 文本/kp_title 等）；适配层须处理过期结算崩溃窗口（`summary` 已提交 session ENDED/事件/memory 但 checkpoint 未提交时，重试检测已结算并回放 summary 快照，不能重新调用 `begin`）；API 进程内 per-lesson 单飞锁，多 worker 需跨进程锁。
5. **流式元信息拼装**：`explain_chunk` 只有 segment_index/segment_id/text，需适配层从 `state.explain_segments` + `context_pack`/repos 拼每个流的 `StreamHeader`（含 Visual/Equation DB 映射）；`followup` 的 `question` 文本与 `stage` 需从 action/日志取（`review_feedback` 映射 `feedback`）；支持同 turn 多流；复习提交后停在 `review_feedback` 门输出 `FeedbackPrompt(stage:"review")`，continue 后进入下一题或 `review_end -> explain_kp`。
6. **开课事务（P4b/P8）**：`POST /api/lessons` 纯 JSON；按 §2.2 顺序（auth → chapter 检查含 `chapter_not_available` → active 复用含过期 active → 余额 → 原子建 `lesson_session` 并设 `version=1`（schema 默认 0）+ 扣 1 课时 `single_40min`/`credit_txn.reason=lesson_use/2` + `lesson_started`/`credit_used` 事件 + seed `kp_progress`）返回 `{lesson_id, created, snapshot(v1, prompt:null)}`；重复 POST 不重复扣费；无 trial 逻辑；首轮 `start` 由前端 `/turn` 驱动（`start` 合法性校验；适配层触发首次 graph invocation，不是 EventType/resume dict）。
7. **`GET /api/trace`**：开发调试用途，数据源替换为新的 trace 存储（如有）。
8. **认证/CSRF/401/403（P7）**：同源 BFF HttpOnly + SameSite=Lax session cookie；dev-only `POST /api/auth/dev-login` 设置 demo-student cookie；`GET /api/me` 返回 `MeResponse`；`POST /api/auth/logout` 清 cookie；POST 端点校验 Origin/Referer（无独立 CSRF token）；401/403 前端处理。
9. **批2定稿实现要点（P1–P9）**：P1 review_feedback 门 + `FeedbackPrompt.stage`/progress/无 mastery；P2 needs_judge/error 可带 retry；P3 幂等顺序/回放/失败重执行；P4a 过期 active 结算 + review continue 边界；P4b 纯 JSON 开课 + `start` 动作 + 移除 `lesson_opened`；P5 retry 保留输入/清提示；P6 输入校验与空表单禁用；P7 认证；P8 无试听与开课顺序；P9 主 SQLite 适配层持久化表。
10. **测试建议**：
    - 用 `docs/frontend-contract/fixtures/*.jsonl` 作为契约 fixture 做后端输出快照测试（事件字段、顺序、snapshot 完整累计、fixture 03 尾部回放事件）；
    - 前端可先用 fixtures 搭 mock transport 开发，不依赖真实后端。

---

## 12. 交付物索引

| 文件 | 内容 |
|---|---|
| `docs/frontend-api.md` | 本文档：决策、契约、交互流程、后端映射 |
| `docs/frontend-contract/types.ts` | TypeScript 契约类型（v2：`StudentAction` 含 `start`、`FeedbackPrompt.stage`、`OpenLessonResponse`、`MeResponse`、`TurnEvent`（无 `lesson_opened`）、`ReviewEntry.attempt`、`ApiError`，含 `SymbolicInput*` 预留与未知类型兜底约定；教师工作台类型 `TeacherAuditQueue*`/`TeacherItemDetail`/`TeacherChapterSource`/`TeacherStudentsResponse`/`AiGenerationPreview` 等，与 `frontend/src/api/contract.ts` 同步） |
| `docs/frontend-contract/fixtures/01-open-lesson-explain.jsonl` | 独立课次：开课 JSON 响应后的首轮 `start` SSE 流（`turn_started action_type:"start"` seq 1）→ 首段讲解流 → ContinuePrompt（`continue/rephrase/skip/question`，完整累计 timeline） |
| `docs/frontend-contract/fixtures/02-example-skip-to-practice.jsonl` | 独立课次：两段讲解 → 例题 prompt（`submit/skip/check_step/question`）→ skip 看解答 → practice prompt（`submit/hint/check_step/question`） |
| `docs/frontend-contract/fixtures/03-practice-submit-feedback.jsonl` | 独立课次：到达练习 → 提交（partial）→ `FeedbackPrompt(stage:"practice")`（含 retry、`known`/`next_step`）→ 尾部 `turn_completed{replayed:true}` 回放示例（seq 续增、version 不变） |
| `docs/frontend-contract/fixtures/04-followup-during-practice.jsonl` | 独立课次：练习中追问流式回答 → 回到原题 prompt（question_id 不变、新 prompt_id） |
| `docs/frontend-contract/fixtures/05-hint.jsonl` | 独立课次：练习请求提示 → 同题新 prompt 带 hint level 1 + 提示历史 |
| `docs/frontend-contract/fixtures/06-error-retryable.jsonl` | 独立课次：提交遇可重试流内错误（`turn_failed` retryable:true）→ 版本不变、保留原 prompt/timeline，`replayed` 省略 |
| `docs/frontend-contract/fixtures/07-review-question.jsonl` | 独立课次：首轮停在复习题 prompt，deadlines 含 lesson+review，progress.index=1（1-based） |
| `docs/frontend-contract/fixtures/08-example-submit-self-check.jsonl` | 独立课次：例题提交自检（skipped:false + self_check）→ practice prompt |
| `docs/frontend-contract/fixtures/09-chapter-complete-summary.jsonl` | 独立课次：章节完成 summary prompt（next.kind=chapter_complete，actions=[]） |
| `docs/frontend-contract/fixtures/10-review-submit-feedback.jsonl` | 独立课次：两道复习题 → 提交 1/2 → `FeedbackPrompt(stage:"review")`（进度 1/2、无 mastery、含 `known`/`next_step`）→ 反馈门追问流式回答回同门 → continue → 下一道复习题 2/2 → 提交 → 反馈门 → continue → `review_end -> explain_kp` 同 turn 流式讲解 → ContinuePrompt（`continue/rephrase/skip/question`，完整累计 timeline） |
| `docs/prototypes/student-interaction.html` | 可交互高保真原型（场景切换，模拟流式、输入、提示、追问、复习反馈门、倒计时、过期态、章节完成态；retry 保留输入/清提示、空表单禁用提交；含移动端进度条与无障碍） |
| `docs/prototypes/screens/01-explain-streaming.png` | 讲解流式进行中（可打字、发送禁用） |
| `docs/prototypes/screens/02-continue.png` | 讲解段结束，等待继续 / 问老师 |
| `docs/prototypes/screens/03-example.png` | 例题：解答隐藏，提交自检 / 看解答 / 问老师（空表单禁用提交） |
| `docs/prototypes/screens/04-practice.png` | 多字段 numeric 练习（R Ω / P W / W J；空表单禁用提交） |
| `docs/prototypes/screens/05-practice-hint.png` | 已用提示：同题保留输入 + 提示卡 |
| `docs/prototypes/screens/06-feedback.png` | 判分反馈（partial 按未通过计）：继续 / 再试一次 / 问老师 |
| `docs/prototypes/screens/07-followup-streaming.png` | 练习中追问，流式回答期间输入可编辑、发送禁用 |
| `docs/prototypes/screens/08-review-countdown.png` | 复习题 + 5 分钟倒计时（无 hint） |
| `docs/prototypes/screens/09-review-expired.png` | 复习到点提示：不自动动作，点击后由守卫结算 |
| `docs/prototypes/screens/10-summary.png` | 本节总结 + 「开始下一节」 |
| `docs/prototypes/screens/11-lesson-timeout.png` | 本节 40 分钟到点（练习卡过期态 + 顶栏提示 + 查看总结） |
| `docs/prototypes/screens/12-chapter-complete.png` | 章节完成总结（next.kind=chapter_complete 完成态） |
| `docs/prototypes/screens/13-mobile.png` | 移动端布局：顶部紧凑进度条 + 完整可见的底部交互区 |
| `docs/prototypes/screens/14-review-feedback.png` | 复习反馈门：verdict/feedback + 继续/问老师（review 无 mastery/retry），带复习倒计时与进度 |

### 事件样例说明

`fixtures/*.jsonl` 每一行是一条 SSE `data:` 的 JSON，均为 `TurnEvent`（无 `lesson_opened`；`POST /api/lessons` 的纯 JSON 响应见 §2.2）。每个 fixture 是**自洽独立的课次片段**：唯一 `lesson_id`、`seq` 从 1 连续递增（跨 turn 单调，回放事件也占用新 seq）；隐式开课快照 version=1，首个 `turn_started` 的 `expected_version=1`（`action_type:"start"`），首个成功 turn 结束 version=2；每个 `turn_completed.snapshot.timeline` 都是**完整累计历史**（不裁剪），`prompt` 事件与终帧 `snapshot.prompt` 深相等；动作对当前 prompt 合法（`skip` 只在 example 或 explain ContinuePrompt、`rephrase` 只在 explain ContinuePrompt、`check_step` 只在 practice/example、`hint` 只在 practice、`submit` 在对应题目 prompt、`start` 只在初始 active+prompt:null+in_progress:null）；所有 `FeedbackPrompt` 必带 `stage`（review 无 `mastery`、仅 continue/question；新 fixture 带 `known`/`next_step`，旧快照可缺省）；回放流只含一条 `turn_completed{replayed:true,snapshot}`（豁免 `turn_started`，version 不变，不发送 `replayed:false`，见 fixture 03 尾部）。fixtures 也用于前端 mock transport 与后端输出快照测试。

### 原型使用

直接用浏览器打开 `docs/prototypes/student-interaction.html`：

- 顶部场景条可切换：讲解流式 / 等待继续 / 例题 / 多字段练习 / 提示 / 判分反馈 / 追问流式 / 复习倒计时 / 复习反馈 / 到点提示 / 本节总结 / 本节超时 / 章节完成；
- 讲解场景点击「继续」会重新播放流式打字动画；追问可从任意题目/反馈/继续/复习反馈 prompt 发起，回答完回到原 prompt（或同一复习反馈门）且保留输入与提示；
- 练习场景可输入数字、点「给点提示」「问老师」、提交查看反馈；空表单禁用提交；反馈点「再试一次」保留已输入值、清空提示；复习场景提交答案进入复习反馈门，可继续下一道复习题或进入讲解；`?scenario=xxx&clean=1` 用于截图；
- 原型仅用于设计走查，按钮不会访问真实后端。

### 练习简写与反馈

数值框可提交原始字符串，如 `2*3*2`、`2x3x2`、`50/2`。省略单位时采用该框标注的单位。反馈中的可选 `clarification` 通过现有 `question` 操作回复，保留重试机会，不重复判分。

练习反馈的 `support` 与知识点累计答对次数 `correct_by_support` 使用 independent、hint、question、repeat、unknown。首次独立答对、提示后答对、提问后答对、重做答对和帮助情况未知分别展示。缺失记录不得推断为独立，讲解型知识点只展示讲解状态。

### 混合题输入

数值题可以附带 `input.written` 数组，每项只包含 `key` 和 `label`。文字答案和数值原文共用 `values`。文字可以省略或留空，每项最多 1000 字符，类型和长度在扣除作答机会前校验。只交正确数值最多得部分分。反馈与时间线在 `detail` 记录各部分得分与理由。

### 分值可配置的多小问

规格示例见 [数据契约](contracts.md)。提交示例如下。

```json
{"kind":"multi_part","parts":{"income":{"kind":"numeric","values":{"r":"2*3*2"}},"direction":{"kind":"choice","selected":["up"]}}}
```

未答的小问省略，至少提交一问。上例漏答解释得 6/10。文字最多 1000 字符，已填写的数值小问要求填完该问所有数值。重复选项、未知小问、输入类型不符或非法算式会在判分前返回 400，错误字段为小问 id。模拟服务没有接入多问评分，联调请使用后端。

### 选章和续课

目录返回 `chapters` 数组，每项包含 `chapter_id`、`title`、`subject` 和 `status`。状态 `available` 表示可新开课，`active` 表示有进行中的课次，`completed` 和 `review` 分别表示已完成和待复习。只有点击开课才请求 POST /api/lessons。学生可同时拥有不同章节的活动课次，切换目录不会暂停计时。续课复用同一学生同一章节的课次，不重复扣费。下一节显式沿用当前快照的 chapter.id。课前复习与讲解摘要按章节筛选，确认过的学习偏好允许跨章共享。

自 T12 起，结课摘要的 `explained_kp_ids` 单列本节涉及的纯讲解知识点。这些点参与章节完成判定，排除在 `chapter_progress.mastered` 和 `chapter_progress.total` 之外。旧摘要沿用原快照。

T42 新结课快照在总结提示和时间线中附带两个可选字段。`lesson_evidence` 按知识点 ID 汇总本课答对次数，分类沿用 `correct_by_support`。缺失的帮助信息记作 `unknown`。`unavailable_kp_ids` 是 `explained_kp_ids` 中教材有题但当前不可练的子集，不包含题目内容或审核信息。旧快照缺字段时保持原分组，切勿用后续课次的累计作答回填。

### 自动分段讲解（T16.1–3）

只有活动课次的讲解流结束，当前提示允许 continue，且同一知识点还有后续讲解段时，客户端才可定时发送一次已有的 continue。进入例题、练习或其他阶段仍由学生操作。服务端协议、课时计时及判分规则不变。

默认每秒约 5 个非空白字符，每个公式增加 4 秒，每幅图增加 6 秒，最短 6 秒，按所选速度调整。浏览器保存 0.75×、1×、1.5× 或手动偏好。暂停仅停止续讲，课时仍正常计时。上翻时暂停，回到底部或点击返回按钮恢复。主动暂停、提问、输入草稿、切后台或断网后，滚动到底部不会自行恢复。自动模式下，换种讲法完成后重新留出阅读时间。

### T08 重判原答

仅由学生明确操作触发 `POST /api/lessons/{lesson_id}/regrade`，JSON 请求只需 `submission_id`，响应是更新后的 Snapshot。重判使用原题版本及原答，和重新作答分开。读取状态、刷新和查看历史课次均不触发模型调用。

可选的 `Snapshot.regrades` 按提交返回 `submission_id`、`question_id`、`attempt`、`status`、`verdict` 和 `feedback`。仅 pending 可发起重判。processing 表示处理中，graded 显示已确定结果，review 表示待复核并保留原答。结课后仍可查看重判结果，结课统计保持当时快照。

### T21 单生学情报告与教师工作台（T23）

教师页面位于 `/teacher`，静态服务也可使用 `/?teacher=1`；支持 `?mock=1` 模拟模式和 `?tab=audit|students|content|ai` 初始标签（默认 `audit`）。模拟模式只展示合成数据，审核写回只保存在页面内存。真实模式使用同源 API，在请求头携带 `Authorization: Bearer <凭据>`（`AIT_REPORT_TOKEN`）；授权人为 `AIT_REPORT_TEACHER_ID`（effective admin，role=1），可查看学生为 `AIT_REPORT_STUDENT_IDS`。凭据仅在当前页面内存中使用，不写入 URL 或浏览器持久存储。退出时清除凭据和已加载数据。学生开发登录 Cookie 不提供教师权限。

教师工作台导航顺序：**题目审核**（默认，带例外数量角标）→ **学生** → **内容库** → **AI 出题（规划中）**。桌面为左侧导航，移动端为顶部横向标签；不引入新依赖。

**单生报告（T21，保持原 API 与交互）：**

| 只读请求 | 返回内容 |
|---|---|
| `GET /api/teacher/roster` | 已授权且在用的学生列表 students 和可选章节 chapters |
| `GET /api/teacher/students/{student_id}/report?chapter_id={章节代码}` | 所选学生和章节的 student_id、chapter_id、按作答次数统计的 totals、逐知识点的 points |

**工作台 API（T23，全部私有 `Cache-Control: private, no-store`，错误为 `{error:{code,message,retryable,details?}}` 信封）：**

| 方法与路径 | 返回 / 行为 |
|---|---|
| `GET /api/teacher/students` | 已授权学生极简列表 `students[{id,display_name,pending_count,awaiting_review_count}]` + `chapters`；仅统计已发布章节、在用且同机构学生；学生报告仍走原接口 |
| `GET /api/teacher/content/chapters` | 主库已发布章节 `chapters[{id,code,title,subject,rel_path,kp_count,item_count,pending_count,approved_count,source_available}]`（当前 ch23；草稿章节不出现） |
| `GET /api/teacher/content/chapters/{chapter_code}` | 章节内容：`knowledge_points[]` 含 `blocks`（kind/text/payload，含表格 headers/rows）、`equations`、`visuals`（svg/html + url）、`items` 摘要与审核状态、`counts`、`assessment_mode/min_evidence/threshold`；接受 `ch23` 别名 |
| `GET /api/teacher/content/items/{item_version_id}`（`iv_14` 或 `14`） | 教师视图详情：题干、`input_spec`、`answer`、`answer_spec`（字段/容差/written rubric/parts）、`solution_steps`、`media_checks`、`kp_visuals`、`source_locator`、`source_refs`、`provenance`、结构化 `review`（规则集/checks/exceptions/advisories/决策）与 `history` |
| `GET /api/teacher/content/chapters/{chapter_code}/source` | 原教材源 HTML：`{chapter,path,bytes,sha256,html}`。前端用 `iframe sandbox="" + srcDoc` 隔离预览，脚本不会执行，不向主页面注入原文脚本；路径必须为已发布章节且位于仓库内，文件不超过 5 MB；不可用返回 404 `source_unavailable` |
| `GET /api/teacher/audit/queue?chapter_code=...`（也接受 `chapter_id`） | 默认只返回 `item_version.status=3` 的例外队列：`counts{total,auto_approved,teacher_approved,pending_review,rejected,retired}`、`chapters`、`items[]`（题号/知识点/题型、stem、规则 id+detail、`review_note`、`history`、`last_review`）；自动通过 14 题不在默认队列，可在内容库复核 |
| `POST /api/teacher/audit/items/{item_version_id}/review` | 请求 `{action:"approve"\|"changes_requested"\|"pending_review", note?, expected_status?, expected_review_id?, request_id?}`。`approve` 备注可选；`changes_requested`/`pending_review` 备注必填（否则 400 `invalid_input`, `details.field=note`）。成功返回 `{replayed, review_id, item, kp?}`；`item` 为更新后的教师详情（含追加历史）。重复 `request_id` 返回 `replayed:true` 不追加历史；`expected_status`/`expected_review_id` 不匹配返回 409 `review_conflict`（`details.latest_review_id` 等）；同 `request_id` 不同请求返回 409 `idempotency_conflict`。审核人固定为 `AIT_REPORT_TEACHER_ID` |
| `GET /api/teacher/audit/items/{item_version_id}/history` | `{item_version_id, history[]}`；每行含 reviewer、action、前后 status/is_current/decision、note、request_id、created_at |

审核动作立即影响新选题（通过→`status=4,is_current=1`；需修改/转待审→`status=3,is_current=0`），并按 T10 规则重算受影响知识点的 `assessment_mode/min_evidence/threshold`；不改动 `answer`、`kp_progress`、`lesson_session`、`event`、`turn_log`，历史作答、已打开课次与旧版本保持可追溯。最新历史决定当前状态，可重新审核改判。

**AI 出题（规划中）：** 无后端端点、无数据库表、无迁移、无模型调用、无写接口。前端标签展示规划流程（T36 缺口识别 → T37 生成 → T38 独立解题与自审 → T39 去重与教师审核 → T40 投放与验证）、空态与 Mock 示例卡片；类型见 `AiGenerationStep/AiDraftPreview/AiGenerationPreview`，mock 见 `frontend/src/api/teacherDemo.ts`。

目录、内容与报告均由后端验证凭据及有效账号。未授权学生不能通过替换路径参数查看；未授权/无效凭据返回 401/403（含 `no-store`）。列表切换时清除旧报告，旧请求迟到的响应不能覆盖新选择。报告响应禁止缓存。配置方法见 README。
