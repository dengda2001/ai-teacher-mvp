# 实现 API/BFF 适配层

## Goal

按 `docs/frontend-api.md`（v2，P1–P9）与 `docs/frontend-contract/types.ts` 实现真实 API/BFF：
Cookie dev 登录/me/logout、`POST /api/lessons`（纯 JSON 开课事务）、
`POST /api/lessons/{id}/turn`（单请求 SSE + 后台 TurnRunner）、`GET /api/lessons/{id}/state`、
`GET /api/trace`；持久 SQLite checkpointer（per-lesson thread）、`turn_log` / `turn_idempotency`
落库、幂等/回放/失败重试、错误模型、规范化视图模型（Prompt/Timeline/Snapshot/StreamHeader）。

## Requirements

- 依赖：安装 FastAPI / uvicorn / langgraph-checkpoint-sqlite（持久 SqliteSaver）；`api/` 可导入并打包。
- 认证与 CSRF：HttpOnly + SameSite=Lax session cookie；`POST /api/auth/dev-login`（dev-only）、
  `GET /api/me`、`POST /api/auth/logout`；非 auth 端点未登录 401 `unauthorized`；POST 校验
  Origin/Referer（Vite 5173 + 同源）→ 403 `forbidden`；无独立 CSRF token。
- `POST /api/lessons`：`{chapter_id?}`（`ch23` 别名 → full code），返回 `{lesson_id, created, snapshot}`；
  顺序 auth → 章节检查（`chapter_complete` / `chapter_not_available`）→ active 复用（含过期 active，
  不扣费）→ 余额（`SUM(credit_txn.delta)`，不足 402）→ 原子事务：建 `lesson_session`
  （single_40min、2400s、version=1、last_seq=0、credits_charged=1）+ `credit_txn(delta=-1, reason=2)`
  + `lesson_started`/`credit_used` 事件 + seed `kp_progress`（首个可教学 KP current）→ v1 快照
  （prompt:null、timeline:[]、in_progress_turn_id:null）；并发开课只扣一次。
- `POST /api/lessons/{id}/turn`：固定顺序 auth → lesson 404 → action_id 幂等优先
  （completed 回放单条 `turn_completed{replayed:true,snapshot}` 原 turn_id/新 seq/version 不变；
  running 409 turn_in_progress retryable；failed 按版本/已结算/提交恢复决定回放或同 action_id
  重执行）→ single-flight 409 → expected_version 409 version_conflict + snapshot →
  action 合法性 400 action_not_allowed → 输入校验 P6（numeric 键集合恰好相等、空串合法、
  非数字串不拒；short_text 纯空白/非字符串拒绝；未知 kind 拒绝）→ 后台 TurnRunner 执行。
- TurnRunner 与 SSE 连接解耦：后台线程运行 graph（`stream_mode=["custom","updates"]`），
  断连继续跑完并落 checkpoint/snapshot；`GET state` 执行中返回最近已提交快照 +
  `in_progress_turn_id`；per-lesson 单飞。
- 首轮 `start`（适配层专用，无 resume dict）触发初始 graph invocation；其余动作映射为
  `Command(resume=...)`（剥离 action_id/expected_version；numeric `json.dumps(values)`；
  short_text 原文；question trim；hint/continue/retry/skip）。
- SSE 事件：`turn_started` 首事件（回放豁免）、`stream_started/delta/ended`（多流、
  `: ping` 心跳）、可选 `prompt`（与终帧深相等）、`error`（失败时先关流）、最后
  `turn_completed`（完整累计快照；普通省略 replayed，绝不发 false）。
- 视图模型：QuestionPrompt（review 0-based→1-based + deadline、example 无 progress/含 skip、
  practice hints 历史/attempt）、ContinuePrompt（动态 label）、FeedbackPrompt（stage practice/review；
  review 省略 mastery、无 retry/hint、1-based progress）、SummaryPrompt；Timeline explain/followup/
  example/practice/review/summary；Snapshot progress 9 个可教学 KP（ordinal 1..9、mastery 4 位）、
  deadlines（lesson 总有；review 仅 review 阶段）、ended => SummaryPrompt。
- 持久化：`turn_idempotency`（running/completed/failed、final_version、result_snapshot）、
  append-only `turn_log`（timeline 条目 + kind=6 prompt 快照）、`lesson_session.version/last_seq`；
  失败 turn 版本不变；成功非重放 +1；回放不变；seq 会话级单调。
- 过期结算：overdue active 不自动过期；GET state 返回 active + 过去 deadline；任意动作（含
  review continue / overdue continue）触发图时间盒守卫 → SummaryPrompt(timeout) +
  lesson_timeout + lesson_summary；过期/完成结算崩溃窗口可从已结算 DB 状态恢复 summary 快照；
  已判分停在 review_feedback 门后 answer deadline 语义遵循图与 P4a。
- 可运行入口 `python -m api.server --port 8100`（dev 兜底组件 / LLM 组件自动选择；
  dev 入口为 demo 学生发初始课时，可由 `--dev-credits 0` 关闭）；dev.sh 指向 api.server。
- 测试（离线确定性）：auth/401/403；开课事务/复用/过期复用/402/409/并发开课；
  start→explain；example skip/submit、practice hint/followup/submit/retry/needs_judge；
  review 提问/反馈/追问/下一题/超时多流/到期 continue；过期结算；chapter_complete summary；
  幂等回放/版本冲突/校验顺序/P6；失败 error + 同 action_id 重试与推进后回放/提交恢复；
  断连续跑/state 恢复/心跳/turn_in_progress；checkpoint 重启恢复。

## Acceptance Criteria

- [x] 依赖安装与 `api/` 打包/入口可运行（FastAPI + uvicorn + langgraph-checkpoint-sqlite）。
- [x] 认证、Cookie、Origin/Referer 与错误信封/错误码。
- [x] `POST /api/lessons` 原子开课/扣费/seed/复用/并发幂等。
- [x] `POST /turn` SSE、TurnRunner 后台化、断连恢复、心跳、多流、多 timeline 条目。
- [x] view model 全量映射、prompt 事件深相等、GET state turn_log 重建一致。
- [x] 幂等/版本/顺序/回放/failed 重执行/失败提交恢复/崩溃窗口恢复。
- [x] 持久 SQLite checkpointer 与重启 resume。
- [x] 离线测试覆盖全部主流程与边界（33 个 API 测试；全量排除 web_smoke 262 通过）。

## Notes

- 契约/文档未改动（`docs/frontend-api.md`、`docs/frontend-contract/**` 等由 sibling 维护）。
- `data/ch23.sqlite` 当前仍为 user_version=1（缺 turn 表）；API bootstrap 在检测到旧 schema 时会
  自动 `seed_ch23` 重建，仓库数据本体未在本次改动中修改。
- 遗留：rate_limited 未启用限流策略；多 worker 跨进程锁留待 M1b（M1a 进程内 per-lesson 单飞）；
  failed 提交恢复的非 summary 恢复信息保存在进程内存（崩溃窗口 summary 恢复走 DB）。
