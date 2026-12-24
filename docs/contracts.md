# M1 Contracts · 数据模型契约

> v0.1 · 2026-12-03
> 配套：`db/schema.sql`、`docs/architecture.md`、`docs/prd.md`
> 原则：**枚举用 INTEGER；时间用 epoch ms；JSON 用 TEXT；内容表全局，学习/交易表带 tenant_id。**

## 0. 全局约定

- 主键：`INTEGER PRIMARY KEY`（SQLite 自增；PG 用 `BIGSERIAL`）。
- 外部稳定键：`code TEXT UNIQUE`（语料原始 ID）。
- 枚举：INTEGER + CHECK；映射只在本文件定义。
- 时间：INTEGER，Unix epoch 毫秒 UTC。
- 布尔：INTEGER `0/1`。
- JSON：TEXT；PG 迁移时换 JSONB。
- 无软删除；M1 单租户 `demo`。
- Schema 对象：**21 表 + 1 视图**（`db/schema.sql`，`PRAGMA user_version = 2`）；其中 `content_review` 为教师审核历史表，`turn_idempotency` / `turn_log` 为 API/BFF 适配层持久化表，图节点不直接写。

## 1. 枚举映射

### 身份/课程

| 表.字段 | 值 |
|---|---|
| `tenant.status` | `0=active`, `1=suspended` |
| `app_user.role` | `0=student`, `1=admin` |
| `app_user.status` | `0=active`, `1=disabled` |
| `subject.status` | `0=active`, `1=archived` |
| `chapter.status` | `0=draft`, `1=published`, `2=archived` |
| `knowledge_point.is_teachable` | `0=工具/公式表`, `1=教学节点` |
| `knowledge_point.is_required` | `0=可选`, `1=章节 gate 必须过` |
| `knowledge_point.assessment_mode` | `0=evidence`, `1=explanation_only` |

### 内容

| 表.字段 | 值 |
|---|---|
| `equation.format` | `0=plain`, `1=latex`, `2=mathml`, `3=image`, `4=html` |
| `lesson_block.kind` | `0=eyebrow`, `1=heading`, `2=paragraph`, `3=note`, `4=list_unordered`, `5=list_ordered`, `6=equation`, `7=table` |
| `visual.kind` | `0=svg`, `1=html`, `2=canvas`, `3=video` |

### 题库

| 表.字段 | 值 |
|---|---|
| `item.purpose` | `0=example`, `1=practice` |
| `item.status` | `0=active`, `1=retired` |
| `item_version.answer_type` | `0=numeric`, `1=symbolic`, `2=mc`, `3=short_text`, `4=multi_part` |
| `item_version.gradeable` | `0=none`, `1=auto`, `2=partial` |
| `item_version.status` | `0=draft`, `1=validated`, `2=evaluated`, `3=pending_review`, `4=approved`, `5=rejected`, `6=superseded` |
| `item_version.is_current` | `0/1`；每题最多一个，且必须 `status=4` |
| `content_review.action` | `approve`（通过）/ `changes_requested`（需修改）/ `pending_review`（转待审） |

### 课时/交易

| 表.字段 | 值 |
|---|---|
| `lesson_product.kind` | `0=trial`, `1=single` |
| `lesson_session.status` | `0=scheduled`, `1=active`, `2=paused`, `3=ended`, `4=expired` |
| `lesson_session.ended_reason` | `0=completed`, `1=timeout`, `2=user_exit`, `3=error` |
| `credit_txn.reason` | `0=trial_grant`, `1=cash_purchase`, `2=lesson_use`, `3=refund`, `4=adjustment`, `5=promo` |
| `credit_txn.method` | `0=cash`, `1=manual`, `2=online(later)` |

### 学习/分析

| 表.字段 | 值 |
|---|---|
| `kp_progress.status` | `0=pending`, `1=current`, `2=passed`, `3=abandoned` |
| `kp_progress.phase` | `0=explain`, `1=example`, `2=question`, `3=done` |
| `kp_progress.strategy` | `0=default`, `1=worked_example`, `2=analogy`, `3=visual`, `4=step_by_step`, `5=prerequisite_review`, `6=contrastive`, `7=socratic` |
| `answer.verdict` | `0=incorrect`, `1=correct`, `2=needs_judge`, `3=partial`, `4=error`, `5=not_graded` |
| `answer.source` | `0=practice`, `1=example`, `2=diagnostic` |
| `event.name` | `0=trial_started`, `1=trial_completed`, `2=credit_added`, `3=credit_used`, `4=lesson_started`, `5=lesson_completed`, `6=lesson_timeout`, `7=answer_submitted`, `8=hint_used`, `9=session_resumed`, `10=revisit`, `11=chapter_mastered`, `12=refund` |
| `event.source` | `0=web`, `1=api`, `2=system` |
| `student_memory.kind` | `0=misconception`, `1=preference`, `2=strategy_effect`, `3=lesson_summary`, `4=goal` |
| `student_memory.source` | `0=observed`, `1=llm_inferred`, `2=admin` |
| `student_memory.status` | `0=proposed`, `1=confirmed`, `2=rejected`, `3=expired` |

## 2. 掌握度规则

### 2.1 什么算 evidence

只统计：

- `answer.source = 0 (practice)`
- `answer.attempt_no = 1`（首次作答）
- `answer.verdict IN (0, 1, 3)`（incorrect / correct / partial）

计法：

| verdict | 计 |
|---|---|
| `correct` | `correct_n += 1` |
| `incorrect` | `wrong_n += 1` |
| `partial` | **`wrong_n += 1`**（M1 规则判分可暂不产生 partial） |
| `needs_judge` / `not_graded` / `error` | 不计 evidence |

`evidence_n = correct_n + wrong_n`。

- `answer.submission_id` 必须确定性/幂等（如 `hash(thread_id, item_version_id, cycle, attempt_no, source)`）。
- `answer` 有 `UNIQUE (student_id, lesson_session_id, item_version_id, cycle, attempt_no, source)`；同一课次同一 attempt/source 不能重复；practice 和 diagnostic 可以同题同 attempt 各存一条；跨课次重做同一题允许新记录。
- 复习题（`source=2 diagnostic`）只保存诊断答案，不计 mastery、不写 `kp_progress` 投影；`review_grade` 只写 `answer` / `event` 与 state `review_result`。
- `kp_progress.correct_n/wrong_n/evidence_n/level` 是**投影**，不是事实源；resume 或对账时从 `answer` 重算当前 cycle，不信任增量。

### 2.1.1 待判作答

- **记录**：复用 `answer` 行，`source = 0 (practice)` 且 `verdict IN (2 needs_judge, 4 error)`。保留原提交 `submitted` 与 `item_version_id` / `lesson_session_id` / `cycle` / `attempt_no` / `strategy` / `time_s` / `trace_id` / `created_at`；不计 evidence、不算错、不进入 `weak_kp_ids`。若 `grade` 内重试后仍异常或 `needs_judge`，按该形态保存；`last_verdict` 带 `submission_id`，`last_submission` 保留原提交。
- **唯一键**：沿用 `submission_id = sha256("{thread_id}:{item_version_id}:{cycle}:{attempt_no}:{source}")`（`answer.submission_id UNIQUE`），并受自然键 `UNIQUE(student_id, lesson_session_id, item_version_id, cycle, attempt_no, source)` 约束。重复保存/请求复用首次写入的行：不重复调用 grader、不新建待判记录、不覆盖 verdict/score；`commit_practice_answer` 返回 `stored` 行供调用方复用。
- **找回与重判**：`SqliteAnswerRepo.get_by_submission_id(submission_id)`、`list_pending(student_id, kp_id/lesson_session_id/cycle/source)` 返回待判行及元数据。T08 复用原 `submission_id` 更新同一行并重算当前 cycle 投影，成功只形成一次证据；持续失败保留原答转待复核。
- **不永久消费题目 / 不因故障重学**：`decide` 在当前 cycle 存在待判作答且无剩余题时不 `replan`（不 `cycle+1`、不换讲法）、不 `abandon`，转 `summary` 保持 KP `current`；`practice` 选题把待判行视为未消费（先出本轮未作答题，其次待判题，最后兜底复用）；`_remaining_practice_versions` 仍排除当前 cycle 所有已提交练习，避免失败循环。已满足阈值的已确认证据仍按原规则 `passed`。

### 2.2 level / pass

```
level = (1 + correct_n) / (2 + correct_n + wrong_n)   # Beta(1,1) 后验均值
```

- `assessment_mode = 0 (evidence)`：`level >= threshold` 且 `evidence_n >= min_evidence` → `status=2 passed`。
- `assessment_mode = 1 (explanation_only)`：讲完即 `status=2 passed`；`level` 不计；`avg_level` 排除。

**threshold/min_evidence 按 KP 可用题量设**：

- `n = 该 KP 的 approved practice item 数（gradeable=1）`。
- `n=0`：`assessment_mode=1 (explanation_only)`，`min_evidence=0`。
- `n>=1`：`min_evidence=min(3,n)`；`threshold=(1+min_evidence)/(2+min_evidence)`（n=1→0.667；n=2→0.75；n≥3→0.8）。
- seed 必须断言 `min_evidence <= n` 且 `threshold <= (1+min_evidence)/(2+min_evidence)`；否则不可达。
- text/mixed 接上 LLM judge 后 n 会变大，需重算。
- 重讲：`cycle += 1`，换 `strategy`，`correct_n/wrong_n/evidence_n/level` 清零；`answer` 历史保留。
- 同一题不重复计 evidence；近似重复题不算独立证据。

## 3. 章节 gate

`v_chapter_progress` 实时计算：

- `status=2 (mastered)`：所有 `is_required=1` 的 KP 都 `status=2`。
- `status=3 (needs_review)`：有 required KP `status=3 (abandoned)`。
- `coverage = kps_passed / kps_required`。
- `avg_level` 只算 `assessment_mode=0` 的 required KP；explanation_only 排除。
- 前置：学生开始章节时，为所有 KP 建 `kp_progress` 行（`pending`）；`prepare` 选中要开始教学的 KP 后将其标为 `current`，同学生同章最多一个 `current`（`next_kp` 对后续 KP 做同样的事）。

## 4. 课时账本

- 余额：`SELECT COALESCE(SUM(delta),0) FROM credit_txn WHERE student_id=?`。
- 加课时（现金）：`(+N, reason=1, amount_cents=..., method=0, payment_ref='收据号', created_by=admin)`。
- 试听：`(+1, reason=0, amount_cents=0)`；`ux_trial_once` 保证一个学生只有一次。
- 上课：`(-1, reason=2, lesson_session_id=?)`；`lesson_session.credits_charged` 快照扣几节。
- 退款：`(-N, reason=3, refund_of_txn_id=原购买流水)`。
- **扣费在 API 的 begin-lesson 事务**：查余额 ≥ `product.credit_cost` → 建 `lesson_session` → 插 `credit_txn(-cost, reason=2, lesson_session_id)` → 提交；失败回滚。图里的 `begin` 只读/恢复 session，不再扣费。
- 一个学生同一章同时只能一个 `active` 课次：`ux_active_lesson`。
- 同一课次只能扣一次：`ux_credit_txn_lesson ON credit_txn(lesson_session_id) WHERE reason=2`。
- 线上支付：以后 `method=2` + `payment_ref`；账本模型不变。

## 5. 题库版本

- `item.status`：`0=active / 1=retired`（整体下架）。
- `item_version.status`：内容审核状态。
- `item_version.is_current`：每题最多一个；`ux_item_version_current`。
- `is_current=1` 必须 `status=4 (approved)`（CHECK）。
- 运行时选题：

```sql
SELECT iv.*
FROM item i
JOIN item_version iv ON iv.item_id = i.id
WHERE i.knowledge_point_id = ?
  AND i.purpose = 1
  AND i.status = 0
  AND iv.is_current = 1
  AND iv.status = 4;
```

- approve 事务：旧 current 置 0 → 新版本 `status=4, is_current=1`；旧版本 `status=6 (superseded)`。
- `answer.item_version_id` 指向具体版本；历史可复现。
- `supersedes_version_id` 必须同 `item_id`；SQL 不便约束，应用层校验。

### 5.1 自动通过 + 例外队列（`import-review-v1`）

教材导入不再把全部题目写成教师已审。`app.import_review.evaluate_item` 对每道题跑确定性规则：

- **自动通过**：`status=4 (approved)`、`is_current=1`、`reviewed_by=NULL`（不冒充教师）、`reviewed_at` 为规则检查时间、`review_note` 以 `auto-approved: import-review-v1 (...)` 开头；`provenance.review` 记录 `rule_set`、`decision=auto_approved`、`decided_by=auto_rules`、`checks`、`rules_passed`、`exceptions`、`advisories`、`checksum`（题目内容 SHA-256）与 `source_sha256`。
- **待审例外**：`status=3 (pending_review)`、`is_current=0`、`reviewed_by=NULL`、`reviewed_at` 同为规则检查时间，`review_note` 以 `pending review: import-review-v1 (规则...)` 开头；`provenance.review.exceptions` 保存失败规则与证据。因 `is_current=0` 不满足 §5 选题条件，待审题不进入新题池；不需要改选题 SQL 或重建库。
- **规则 id**：`missing_stem`、`missing_answer`、`invalid_answer_spec`、`unscorable_item`、`manual_drawing_grading`、`multi_subpart_without_rubric`、`wide_tolerance`（绝对容差 ≥1 且相对值 >2%）、`missing_media_asset`、`seed_value_missing_from_source`、`extracted_spec_mismatch`；以及在 `data/rules/practice.json` 的 `review_flags` 中声明的规则（检查项 `declared_review_flags`，异常规则名取声明值，如 `intermediate_fields`）。非阻断 advisory：`short_text_without_rubric`、`visual_reference_unbound`、`extracted_spec_mismatch`（种子值已由参考答案验证时）。
- **阈值**：`min_evidence`/`threshold` 仅按自动通过（或教师批准）的 `gradeable=1` 当前练习数计算；`n=0` → `explanation_only`。待审题被批准后才会恢复为可判分练习。
- **例外队列**：即 `item_version.status=3` 的题（`is_current=0`），或 `app.import_review.pending_review_queue(conn, chapter_code)` / `app.import_review.report_for_db(db, chapter_code)`；`seed_ch23(..., report_path=...)` 与 `python -m app.seed ch23 --report <json>` 写出 `auto_approved` / `pending_review` 计数、逐题规则与 checksum，CLI 同时打印待审清单。V3 提取差异只作审计证据，不覆盖已与教材参考答案核对一致的种子规格；AI 生成候选（`bank_draft`）仍不自动发布。
- **教师复核**：通过时把版本置 `status=4, is_current=1, reviewed_by=<admin>, reviewed_at=<now>`，`provenance.review` 保留原自动检查证据并追加 `decided_by=teacher, decision=teacher_approved`；驳回置 `status=5 (rejected)`、`is_current=0`。再次导入时若内容 checksum 未变，保留教师决定；内容变化则重新评估。
- **旧库迁移**：`ensure_schema` 不升 `user_version`、不重建；API 启动时对缺少 `provenance.review` 的旧 ch23 种子行执行 `migrate_legacy_review`（仅补审核状态与按新规则重算阈值），保留 `answer`、`kp_progress` 和原 `item_version.id`。手工重跑 `seed_ch23` 同样按主键 upsert，不写学习表、不覆盖历史作答。

### 5.2 教师审核写回（教师工作台）

教师工作台（`/teacher`）通过同一 `AIT_REPORT_*` 凭据对已发布章节的 `item_version` 审核并写回主库；审核人记为 `AIT_REPORT_TEACHER_ID`（需 active 管理员）。

- **审核历史表 `content_review`**：`id, tenant_id, item_version_id, reviewer_id, action, prev_status, new_status, prev_is_current, new_is_current, prev_decision, new_decision, note, request_id, created_at`；`UNIQUE(tenant_id, request_id)`；`UPDATE`/`DELETE` trigger 拒绝，只追加不改写。迁移由 `app.seed.ensure_review_schema` 用 `CREATE TABLE IF NOT EXISTS` 增量补齐（`ensure_schema` 与 API 启动都会调用），不升 `user_version`、不重建旧库、不触碰学习表。
- **动作语义**（单事务，`BEGIN IMMEDIATE`）：
  - `approve`：`status=4, is_current=1, reviewed_by=<teacher>, reviewed_at=<now>`；备注可选（空时 `review_note='teacher approved'`）；`decision=teacher_approved`。若同题另有 current 版本，旧 current 置 `is_current=0, status=6 (superseded)`（契约 §5）。
  - `changes_requested`：`status=3, is_current=0`，备注必填，`decision=teacher_changes_requested`；`review_note=note`。
  - `pending_review`：`status=3, is_current=0`，备注必填，`decision=teacher_pending_review`；`review_note=note`。
  - `provenance.review` 保留原自动规则证据（`rule_set/checks/rules_passed/exceptions/advisories/checksum/source_sha256`），首次教师决定时保留 `auto_decision`/`auto_decided_by`，并写入 `decided_by=teacher`、`decision`、`teacher_action`、`teacher_note`、`teacher_reviewed_by`、`teacher_reviewed_at`。重跑 `seed_ch23` 且 checksum 未变时保留教师决定。
  - 每次动作追加一行 `content_review`（记录前后 status/is_current/decision、备注、reviewer、可选 `request_id`）；可再次审核改判，最新历史决定当前状态。
- **乐观锁与幂等**：请求可带 `expected_status` 与 `expected_review_id`（该题最新历史行 id，无历史为 0）；不匹配返回 `409 review_conflict`（`details.latest_review_id/current_status/current_is_current`）。带 `request_id` 时先于乐观锁查找：同题同动作同备注返回 `200 replayed=true` 且不追加历史；同 `request_id` 不同请求返回 `409 idempotency_conflict`。
- **阈值重算**：同一事务内仅重算受影响知识点的 `assessment_mode/min_evidence/threshold`：`n = active(item.status=0) 且 current 且 approved 且 gradeable=1 的练习数`；`n=0` → `explanation_only`；否则 `min_evidence=min(3,n)`、`threshold=(1+min_evidence)/(2+min_evidence)`（与 T10 `app.seed.kp_modes` 一致）。
- **生效范围**：写回立即影响运行时新选题（`item.status=0 AND iv.is_current=1 AND iv.status=4`）；不修改 `answer`、`kp_progress`、`lesson_session`、`event`、`turn_log`，历史作答、已打开课次与旧版本仍可追溯；已退役 `item.status=1` 的题目（如 Q5）即使版本通过也不进入新题池。自动通过题目不在默认例外队列，但可在内容库对任意题发起复核。

## 6. 恢复语义

- `thread_id = student_id:chapter_id:lesson_session_id`（每节课一个 thread）。
- **checkpoint 是本节执行真相**；`kp_progress` 是跨课投影/查询态。
- `submission_id` 由服务端派生：`hash(thread_id, item_version_id, cycle, answer_attempt, source)`；客户端不生成；不要用易变的 superstep。
- DB 写幂等：`answer.submission_id` UNIQUE；`kp_progress` 从 `answer` 当前 cycle 重算，不信任增量。
- `pending_commit_id` 不进 state；仅 debug/replay 时用日志。
- 新 lesson：
  - API 的 begin-lesson 事务扣课时、建 `lesson_session`；图里的 `begin` 只读/恢复；
  - `begin` 注入 `lesson_session_id / ends_at_ms`；`time_budget_s` 从 session 读，`remaining_s` 现算；
  - 新 lesson 新 thread，不会带入上一节 interrupt；
  - **过期语义（P4a）**：active 课次即使超过 40 分钟 + grace 也不静默过期；`begin` 先加载 active，仍由 `time_check` 路由到 `summary` 以 `ended_reason=TIMEOUT` 结算（写 `lesson_summary`、发 `lesson_timeout` 事件、session 置 `ENDED`）。`expire_stale` 只清理从未开始（`started_at IS NULL`）且已超时的 `scheduled` 课次为 `expired`；`GET state`/resume 在结算前持续返回该 overdue active 课次；同学生同章唯一 active 不变量保持；
  - **`summary → END` 只表示本节结束**；下一节新 thread；
  - `chapter_complete` 从 `v_chapter_progress` 读，不从图 END 推断。
- per-lesson checkpoint 需要保留/清理策略；不要依赖同 thread 重入。
- 同一学生同章只能一个 active lesson；`lesson_session.chapter_id` 必须 NOT NULL。
- 认证：M1a 用 seed 用户 + dev 登录；M1b 用外部 IdP（Supabase/Auth0/Clerk）或 `auth_token`；不要手写无状态魔法链接。
- **记忆写入**：`finish_kp`/`summary` 写，不每步写；`student_memory` 是长期状态，不进 checkpoint。

## 7. M1a 输入模式

M1a 先实现：

| `answer_type` | UI | 判分 |
|---|---|---|
| `0=numeric` | **多字段**：数字键盘 + 单位选择 | 规则；全对 correct / 部分对 partial / 全错 incorrect |
| `3=short_text` | 文本框 | LLM judge / 人工；`needs_judge` |

M1a 不做 mc（ch23 无数据）；M2 再加：

- `2=mc`：选项按钮/图片 MC。
- `4=multi_part`：按小问拆。
- `1=symbolic`：公式编辑器或符号 MC。
- 带图题：图片渲染 / 图片 MC / 画图。
- 分段检查：`lesson_block` 分组 + 段后 check item（需要 section↔item 映射）。
- 全量：167 道带图题、108 道 symbolic（Maths）、Chemistry 大量 text/mixed。

numeric 多字段 `answer_spec`：

```json
{"type":"numeric","fields":[
  {"key":"R","label":"Resistance","value":4.0,"unit":"Ω","tolerance":0.05},
  {"key":"P","label":"Power","value":36.0,"unit":"W","tolerance":0.5},
  {"key":"W","label":"Energy","value":8640,"unit":"J","tolerance":10}
]}
```

interrupt payload 带 `fields: [{key,label,unit}]`（`_fields_from_spec` 白名单允许 `kind`，但 seed 数据只有 `key/label/unit`；绝不带 `value`/`tolerance`）；提交 `{"R":"4.0","P":"36","W":"8640"}`。

**practice 提示（hint，不改 schema）**：`item_version` 没有 hint 列，提示运行时生成：
- `hint` 事件 → `hint_level+1`；`Teacher.hint(...)`（`prompts/hint/base.md`）失败/空/泄漏时用确定性 fallback；
- 重新 `interrupt` 的 `practice_question` payload 带 `hint_level` 和 `hint`（文本）；不使用 `hint_chunk` 流式事件；
- numeric 题提示文本与 payload 不得包含 `answer_spec` 的 `value` / `tolerance`；short_text 不照抄参考答案/解答步骤；
- 生成结果写 state `hint_text`，resume 重建 payload 不复调 LLM；只记 `event.name=8 (hint_used)`，不写 `answer` / mastery。

**学生提问**：在 `review` / `explain` / `worked_example` / `practice` / `feedback` 后都允许 `question` 事件，**先不设次数上限**；由 40 分钟时间预算和成本上限兜底。`question` 先进入 `student_turn` 闸门并交给 `followup_agent`；回答完按 `last_node` 回原阶段：`review` / `worked_example` / `practice` 回到原节点重新 interrupt 同一题（不换题、不推进 `review_index`、保留 `hint_level`/`hint_text`/`answer_attempt`），`explain_kp` / `grade` / `review_feedback` 回到 `student_turn` 闸门；`student_turn` 的 interrupt payload 为 `{type:"student_turn", last_node, options}`。作答前的追问不能给答案/完整解法；feedback（`grade` / `review_feedback`）后的追问可以讲错因，但不能改 verdict/mastery；追问不写 `answer` / `kp_progress`。`last_node` 由 review/explain_kp/worked_example/practice/grade/review_feedback 写（`review_grade` 写 `last_node="review_feedback"`），`example_grade` 不写；落点由静态表决定。

**学生节奏辅助动作（T16）**：不新增图事件类型。服务端 `api/view.py` 在 prompt `actions` 下发阶段辅助动作，`api/service.py` 映射为既有图事件；前端只原样渲染并按已知 id 白名单执行，未知 id 忽略。

- 未完成的讲解保留教材段和出处，`explain_done=false`。此时 `rephrase` 通过内部 `question.retry_segment` 回到 `explain_kp` 重试原段，不推进游标。普通追问仍回原阶段。
- explain `ContinuePrompt`：`actions` 顺序 `continue(primary) → rephrase(secondary，换种讲法) → skip(secondary，跳过讲解，自己试) → question(ghost)`。`rephrase` → 图 `question` 固定讲解请求文本（复用 `followup_agent` 讲解期追问路径，作答前可见性不泄露答案；`explain_index` 不变，不写 answer/mastery）；`skip` → 图 `skip`，图 `student_turn` 在 `last_node="explain_kp"` 收到 SKIP 时跳转 `worked_example`，置 `explain_done=true`、`explain_index=len(explain_segments)`、`pending_question=null`（无例题时继续进入 practice）；其它阶段收到 `skip` 仍报错。
- practice / example `QuestionPrompt`：`actions` 追加 `check_step(secondary，检查一步)`（practice 顺序 `submit → hint → check_step → question`；example 顺序 `submit → skip → check_step → question`）；review 题不提供 hint/辅助。`check_step {draft?}` → 图 `question` 文本（服务端校验 `draft` 为字符串且 ≤1000 字；空/缺省用通用第一步检查请求），复用原题追问路径，回答后回同一题；不提交、不判分、不消耗作答机会、不写 answer/mastery。
- 发送 `rephrase` / `check_step` / `skip` 不清空表单 `values`、`askDraft`，也不改变 `askOpen`；只有真正发送 `question` 才按现有 `ASK_SENT` 清空 `askDraft`。新题仍按 `question_id` + attempt epoch 清空，hint/追问/辅助回到同一题时保留已填值（沿用 P5）。
- `FeedbackPrompt`（practice 与 review）新增可选字段 `known?: string[]`（1–2 条学生已会/已完成内容）与 `next_step?: string`（明确下一步，与当前 actions 一致），由 `api/view.py` 确定性生成，不调用 LLM，不暴露 `threshold`/`evidence_n`/`level` 数值或“阈值/次数”术语；旧快照缺字段时前端回退原 support 文案。

**复习反馈停顿**：`review_grade` 判分后写 `review_result = {item_version_id, verdict, score, detail, feedback, index, total, has_more}`（0-based index）并保留 `last_feedback`，推进 `review_index`/`review_done`，进入 `student_turn` 且 `last_node="review_feedback"`；payload 为 `{type:"student_turn", last_node:"review_feedback", options:["continue","question"]}`（**无 retry/hint**）。`continue`：还有复习题 → 下一道 `review`（不重复推进 index），否则 → `review_end` → join `explain_kp`；清 `review_result`/`last_submission`/`pending_question`/`current_item_version_id`（避免后续 explain 阶段追问把旧复习题注入 `current_item`）；`question` → `followup_agent` 按 after-feedback 处理，回答后回 `student_turn` 重新停在 feedback gate；`retry` 报错拒绝。复习不写 `kp_progress`/mastery，answer source 仍为 `2 (diagnostic)`；`review` 无重试，`answer.attempt_no` 固定 1（`attempt={current:1,max:1}`）。`review` 在未到 deadline 时收到 `continue` 无害重出同一题（不推进 `review_index`）；到/过 deadline 时 `continue` 仍走 `review_end` + `review_timeout=True`。已判分停在反馈门后 deadline 到期：反馈门 `question` 仍由 `followup_agent` 回答（仅受 lesson 时间盒约束）后回同一门；`continue` 还有剩余题时经 `review` 入口走超时（`review_timeout=True`），最后一题直接 `review_end` 且 `review_timeout` 保持 False（无剩余题被跳过）。

### `answer_spec` JSON 示例

numeric：

```json
{"type":"numeric","values":[{"label":"P","value":460,"unit":"W","tolerance":0.01}]}
```

mc：

```json
{"type":"mc","options":[{"id":"A","text":"...","correct":false},{"id":"B","text":"...","correct":true}],"correct":"B"}
```

symbolic（M2）：

```json
{"type":"symbolic","expr":"(3*x-5)*(4*x+2)","variables":["x"]}
```

multi_part：

```json
{
  "type": "multi_part",
  "parts": [
    {"id":"income","label":"求营业收入","marks":4,"input":{"kind":"numeric","fields":[{"key":"r","label":"收入","unit":"EUR","value":12,"tolerance":0}]}},
    {"id":"direction","label":"销量翻倍时收入如何变化","marks":2,"input":{"kind":"choice","multiple":false,"options":[{"id":"up","label":"增加"},{"id":"down","label":"减少"}],"correct":["up"]}},
    {"id":"why","label":"说明理由","marks":4,"input":{"kind":"short_text","rubric":"单价不变时收入与销量成正比"}}
  ]
}
```

题目版本使用 `answer_type=4`，上例适用于单价 2 欧元、售出 6 件的情境。仅支持一层小问。每问有唯一 id 和正分值。短答可设置 `input.distinct_group`，同组内重复内容只能得一次分。数值框允许省略单位，已有换算表以外的单位支持原样输入，不做跨单位推断。

`domain.multipart.parse_spec` 校验数据，`public_spec` 仅输出作答所需字段。参考数值、容差、正确选项、评分说明和去重组不发给学生。未答计零分。数值小问内各字段等权，选择题须完全匹配，短答一次批量判定。按各问所得分之和除以满分计算。文字待复核时保留明细，整题待复核。

## 8. Eval

- 平台：LangSmith。
- case source of truth：`evals/cases/*.yaml`。
- **eval v0 在第 1 周**：先在现有 FSM 跑 5 条 case，出 pass rate + 成本/延迟；再增长到 20–30。
- 运行：`python -m app.eval` → `eval-results/<git_sha>.json`；可同步到 LangSmith dataset。
- 指标：pass rate、pass@k、cost/latency、失败分类；M1a tool 切片加工具选择正确率、groundedness、fallback 率。
- 不建 `eval_*` 表。

YAML 示例：

```yaml
- code: ch23-heat-first-correct
  kind: teaching_flow        # teaching_flow | llm_quality | grading
  chapter: ch23-heating-effect-of-an-electric-current
  grader: rule               # rule | llm_judge | human | exact
  input:
    student: demo_student
    script:
      - action: start
      - action: answer
        value: "4.0"
  expected:
    outcome: passed
```

## 9. 常用查询

```sql
-- 余额
SELECT COALESCE(SUM(delta), 0) FROM credit_txn WHERE student_id = ?;

-- 章节 gate
SELECT * FROM v_chapter_progress WHERE student_id = ? AND chapter_id = ?;

-- 当前上课
SELECT * FROM lesson_session WHERE student_id = ? AND status = 1;

-- 当前 KP
SELECT * FROM kp_progress WHERE student_id = ? AND status = 1;

-- 最近作答
SELECT * FROM answer WHERE student_id = ? ORDER BY created_at DESC LIMIT 20;
```

## 10. 文档同步

已于 2026-12-03 同步：

- `architecture.md` v0.3
- `prd.md` v0.3
- `m1-tasks.md` v0.2

已去掉 Stripe / entitlement / teacher / reviewer / `eval_*` 表 / 独立 `mastery` / `session-turn` / 18 表等过时描述。

## 11. explain_agent / tool 切片

### 11.1 M1a 已实现（bounded tool slice）

- 代码：`tools/readonly.py`（`tool` + 执行管道）、`tools/__init__.py`、`llm/explain_agent.py`（grounding/fallback 纯函数）、`llm/teacher.py`（有界循环）、`llm/openai_compat.py`（OpenAI tool_calls 解析）、`prompts/explain/tools.md`（工具策略 prompt）。
- **工具 `lookup_formula(topic: str)`**（只读）：
  - 数据源只读 `equation` + `knowledge_point`（讲义公式 / formula-sheet KP）；绝不查询 `item_version` / `answer` / `answer_spec` / 学生数据；SQLite 文件以 `mode=ro` 打开。
  - 匹配：大小写不敏感的主题/标题/符号/关键词（含少量同义词扩展，如 power/resistance/kWh/efficiency/water）；公式表 KP（`is_teachable=0`）同分优先；结果上限默认 5（最大 20）。
  - 返回：`{topic, count, truncated, source, grounded, results[]}`；每条 result 含 `equation_id/code/topic/text/plain/latex/format/formulas/symbols/kp{id,title,anchor}/source_refs[]`。
  - 可由 `repos` / `db_path` / `conn` 驱动；无 DB 时可回退当前材料 `fallback_equations`（source=`material:equations`）。
- **执行管道 `execute_tool(name, args, ctx, *, allowlist, timeout_s=1.0, registry=None, ...)`**：
  - 顺序：Trace（`tool_call`，只记工具名/args hash/键名/kp_id）→ Allowlist（未知/未授权 → `error_code=tool_denied` + `tool_denied` trace）→ Schema 校验（缺字段/类型错/额外字段/空串/非法 JSON → `error_code=invalid_args` + `tool_error stage=schema`）→ Timeout（线程 future 超时 → `error_code=timeout` + `tool_error stage=timeout`）→ Tool call（异常捕获 → `error_code=tool_error`）。
  - 返回冻结 dataclass `ToolResult(ok, name, data, error_code, error, elapsed_ms)`；任何异常不逃逸；trace 不写 prompt/参数原文/PII/答案。
  - 默认 allowlist 只含 `lookup_formula`；OpenAI `tools` 定义由 `openai_tool_definitions()` 从同一 schema 生成（`additionalProperties=false`）。
- **有界 explain tool loop（`LLMTeacher.explain_stream`）**：
  - 启用条件：`LLM_EXPLAIN_TOOLS`（默认开；`0/false/no/off/disabled` 关闭）且 provider 声明 `supports_tools=True`（`OpenAICompatibleProvider` 支持；未声明的 fake/旧 provider 自动走原流式路径，不改变旧行为）。构造参数 `LLMTeacher(explain_tools=..., tool_context=..., tool_timeout_s=..., tool_registry=...)` / `build_llm_components(explain_tools=..., tool_context=...)` 可覆盖。
  - 最多 2 个模型步（`max_steps=2`）/ 最多 1 次工具调用：
    1. 带 `tools` + `tool_choice="auto"` 的非流式 planning 调用（purpose=`explain_tool_plan`）。无 tool_calls 时该响应正文即最终讲解（steps=1，不额外调用）；有 tool_calls 时只执行第一个。
    2. 执行 `execute_tool`，把 assistant `tool_calls` 消息 + `role:"tool"` 结果消息追加到消息列表，再不带 `tools` 做最终流式调用（purpose=`explain`）；chunks 经 `on_chunk` 转发。
  - 工具失败（拒绝/参数/schema/超时/异常）时把错误作为 tool 结果交给最终讲解继续，或 planning 失败时降级为无工具流式讲解；最终 LLM 失败仍由 `explain_kp` 的确定性模板兜底。
  - **Grounding**（`llm/explain_agent.py`）：允许公式 = 当前材料 `equations` / 含 `=` 的 `blocks` + 工具成功返回的 `formulas`；对文本做归一化（空白/×/上下标/下标记号/大小写）后匹配允许公式及链式等式组合（如 `P = I²R` ← `P = VI = I²R`）；残留无法匹配的 `=` 公式判为 ungrounded。ungrounded/空输出时用基于允许公式的确定性 fallback 文本替换，并标记 `fallback=ungrounded`。
  - **Trace/元数据**（经 gateway trace_sink，无 prompt 原文/PII/答案）：`tool_call`、`tool_result`、`tool_denied`、`tool_error`、`explain_tool_summary`（`enabled/max_steps/steps/tool_calls_requested/tool_names/tool_ok/tool_result_count/denied/errors/error_codes/grounded/formula_used/ungrounded_detected/fallback/fallback_used/grounding_checked/kp_id/segment_id/latency_ms`）；`LLMTeacher.last_tool_summary` 保留同形 dict。gateway `llm_call`（complete）在响应含 tool_calls 时附加 `tool_calls:[name...]`。
  - 数据库来源解析：`ToolContext` / `state.db_path` / `state.tool_repos` / 环境变量 `LLM_TOOL_DB_PATH`、`AIT_DB_PATH` / 默认 `data/ch23.sqlite`；缺少时退回材料 equations。
- **工具选择 eval**：`evals/cases/tool_slice.yaml` 6 条离线（需要公式/不需要公式/未知工具拒绝/参数 schema 错误/超时/编造公式 grounding fallback）+ 1 条可选 live；`app/eval.py` 新增 scenarios `explain_tool_slice`、`live_explain_tool_slice` 与 summary `tool_slice` 指标（`tool_selection_accuracy`、`groundedness_rate`、`model_groundedness_rate`、`fallback_rate`、`steps_avg`、`steps_max`）。

### 11.2 M2 完整 explain_agent（未实现）

- `prepare → explain_segment → ask_check → grade → decide`；工具 `get_kp_context` / `lookup_formula` / `get_example` / `get_visual` / `get_student_state` / `get_prerequisite` / `get_student_memory`；`max_steps=3–5`；输出 schema `{strategy, explanation, source_refs, visual_ids, check_question?}`；`source_refs` 必须属于当前 KP；A/B eval 证明价值。
- 只读工具；失败 fallback 到确定性讲解；DeepAgents 不进教学 loop。当前 tool 切片只作用在 `explain_stream`，followup/hint/feedback 与主图节点不变。

## 12. 学生记忆（student_memory）

记忆不是聊天记录；只沉淀可复用、带证据的事实。

| 层 | 内容 | 存哪 | 读/写 |
|---|---|---|---|
| working | 当前课最近几轮、当前 KP、最近错答 | checkpoint | 每步，课末丢弃/摘要 |
| teaching | misconception、strategy_effect、提示使用、节奏 | `student_memory` | `finish_kp` 写，`prepare` 读 |
| episodic | 每节 lesson_summary、薄弱 KP、下次复习 | `student_memory(kind=3)` | `summary` 写，`review_prev` 读 |
| profile | 偏好图示/类比/拆步骤、目标 | `student_memory(kind=1/4)` | 学生/管理员确认 |

- 去重：`UNIQUE(student_id, kind, memory_key)`；合并时 `evidence_count` 累加（`lesson_summary` 同内容重复写保持幂等）、`confidence` 取较高值；confirmed 状态不被普通写入降级。
- `llm_inferred` 默认 `proposed`，不能直接当事实用；`confirmed` 才强使用；`rejected/expired` 不用。
- 写时机：`finish_kp` 更新 strategy_effect/misconception evidence；`summary` 写 lesson_summary；**不每轮写**。
- 读时机：`prepare` 读 memory pack（当前 KP + 最近 1–2 条 lesson_summary + confirmed 偏好）；不全量注入。
- `lesson_summary.structured` 最小契约：`{"weak_kp_ids": [..], "covered_kp_ids": [..], "next_review_kp_ids": [..]}`；`review_prev` 只从 `weak_kp_ids` 选复习题，没有就跳过。
- 新课按学生和课次限定本节范围。仅听过讲解、使用提示或判分未完成且无其他有效作答时，归入 `unverified_kp_ids`。本节已掌握项写入 `mastered_kp_ids`。各组允许为空，不用章节累计进度填补空组。
- `chapter_progress` 记录结课时章节可考核知识点的已掌握数量 `mastered` 和总数 `total`。后续开课可改变下一步操作，保留历史结课统计。
- 隐私：不写原始聊天/PII；不推断敏感特征；真实学生前做 redaction（脱敏）/DPIA（数据保护影响评估）。
- M1a 最小：lesson_summary + 从 `answer.strategy` 聚合的 strategy_effect + misconception 标签；不做 LLM extractor。
- M2 完整：`student_memory` + `MemoryExtractor` + `MemoryRead/MemoryWrite middleware`（读写中间件）+ 管理员确认。

## 13. Turn 适配层持久化（P9 schema）

适配层（未来 API/BFF，当前只建表 + 契约）使用两张主库表；图节点不直接写。

| 表 | 作用 | 关键约束 |
|---|---|---|
| `turn_idempotency` | `(lesson_session_id, action_id)` 幂等记录：`turn_id`、归一化 `action_payload` JSON、`status`、`final_version`、completed 回放 `result_snapshot` JSON、`created_at/updated_at` | `UNIQUE(lesson_session_id, action_id)`；`status=1 (completed)` 必须有 `final_version` 与 `result_snapshot`；failed 可同 `action_id` 重跑；completed 直接回放；`action_id` 查询先于 `expected_version` 版本冲突 |
| `turn_log` | append-only timeline 条目 + prompt 快照：`seq`、`turn_id`、`entry_id`/`prompt_id`、`kind`、`payload` JSON、`at_ms`；`lesson_session.last_seq` 追踪 lesson 级单调序号 | `UNIQUE(lesson_session_id, seq)`；entry/prompt id per lesson 唯一；`kind=6` prompt snapshot 必须 `prompt_id` 且 `entry_id IS NULL`，`kind 0..5` 必须 `entry_id` 且 `prompt_id IS NULL`；UPDATE/DELETE trigger 拒绝 |

`lesson_session` 追加 `version`（快照/乐观锁版本，默认 0）与 `last_seq`（monotonic 事件序号，默认 0）。

**适配层落库与边界说明**：
- `lesson_session.version` schema 默认 0；开课事务必须显式置 `version=1`（并据此返回 v1 快照），才能让首个 `start` 的 `expected_version=1` 通过乐观锁；`last_seq` 从 0 开始，首个事件 `seq=1`。
- `turn_idempotency.turn_id` 的唯一性由适配层保证（schema 无 `turn_id` 唯一约束）；`turn_log.turn_id` 无外键（仅 `lesson_session_id` 外键）；`turn_log.payload` JSON 除下表最小字段外可包含适配层追加字段（如 `stem`/`input`/`summary` 文本/`kp_title` 等），读取方须容忍额外字段。
- 写幂等不是字面 upsert：`SqliteAnswerRepo.insert` 对已存在 `submission_id`（或唯一键冲突）返回旧行、**首次写入为准**（不覆盖 verdict/score）；`event` 日志按 `client_event_id` 使用 `INSERT OR IGNORE` 去重。适配层失败重跑时若 answer/event 已写入，应复用已存 verdict/snapshot，不再重判/覆盖。
- **过期结算崩溃窗口**：`summary` 节点在返回前已提交 `lesson_session.status=ENDED` + `lesson_summary` memory + `lesson_completed`/`lesson_timeout` 事件，而 LangGraph checkpoint 在其后的 turn 提交阶段才落盘；适配层若检测到该 lesson 已结算（无 active 会话/已有 summary），必须返回或回放已持久化的 summary 快照，不能再次调用图 `begin`（无 active 课次时 `begin` 会抛错）。

| 表.字段 | 值 |
|---|---|
| `turn_idempotency.status` | `0=running`, `1=completed`, `2=failed` |
| `turn_log.kind` | `0=explain`, `1=followup`, `2=example`, `3=practice`, `4=review`, `5=summary`, `6=prompt_snapshot` |

`turn_log.payload` 归一化 JSON 约定（最少字段；适配层追加字段向后兼容）：
- `explain`: 段元信息（`segment_id`/`index`/`total`/`title`/`goal`/`kp_id`/`visuals`/`equations`）与文本/流关联；
- `followup`: 学生问题原文 `question`、`stage`（`last_node`）、回答 `answer`；
- `example`: `submitted`/`skipped`/`self_check {verdict, detail, score}`/`solution {text, steps}`；
- `practice` / `review`: `submitted`、`verdict`、`detail`、`feedback`、`hint_level`、`hints`、`attempt`（`{current,max}`；review 固定 `{current:1,max:1}`）、`question_id`、`item_version_id`；
- `summary` 保存本节覆盖、已掌握、待巩固和尚未验证的知识点，以及结课时的 `chapter_progress` 和 `chapter_complete`。旧记录允许缺少新增字段。
- `prompt_snapshot`（`kind=6`）: `prompt_id`、`question_id`、prompt 类型/`actions`、`hint`/`hints`、`at_ms` 等下发时快照。


## Offline review bank

See [snapshot contract and release boundaries](question-bank.md). Review candidates have no live item IDs. Never serve extracted scores or reference answers directly to students. Only active items with approved current versions can be selected.

### 练习证据与反馈候选

练习提交事件保存 support、hint_level 和是否就本题提问的 asked。再次尝试、后续轮次或该学生此前已练习或诊断过同一题目版本，优先记 repeat。首次作答再区分提示 hint、提问 question 和独立 independent。历史首答缺少有效提示记录或无法确认帮助情况时记 unknown。仅统计可考核知识点的有效练习答对次数，复习诊断不计入。评分和过关阈值保持不变。

反馈可附带未确认的 diagnosis。候选引用学生原始输入，前端只接收澄清问题。反馈后追问会将当前候选标为 discussed，不改变成绩，不代表学生确认了错因。

#### 补充思路后的修订

练习反馈存在候选时，追问沿用一次模型请求，完整解析后只向客户端发送回复正文。新证据须能在本轮学生原话中定位。仅有最终数值无法成为修订依据。若缺少有效修订，首次候选转为 discussed，后续普通追问保留已有状态。有效修订使用 revised，仍属于模型推断。

原作答与后续修订分别写入 turn_log 对应条目的内部字段 `_diagnosis`，学生时间线过滤此字段。追问不新增作答、修改成绩或消耗重试次数。无诊断上下文时继续使用原有流式问答。

## 续课和专项巩固

目录、总结和开课共用资格判断。优先免费恢复原课，其次继续常规学习。仅余待补救知识点时，只列出有足够已审核可评分题目的目标。学生确认目标和费用后，事务内重新检查资格与余额，创建课次、扣费并启动新轮次。失败时一起回滚。历史答案保留，新轮次独立累计掌握证据。

自 T12 起，结课摘要的 `explained_kp_ids` 单列本节涉及的纯讲解知识点。这些点参与章节完成判定，排除在 `chapter_progress.mastered` 和 `chapter_progress.total` 之外。旧摘要沿用原快照。

## T08 判分恢复

学生只可重判本人课次的待判练习。原提交以 submission_id 唯一标识，首次显式恢复在调用评分前持久化占用记录。并发请求不重复发起判分，已完成的重复请求返回当前结果。重判不新建作答或课次，不扣课时。原判分已做过自动重试，显式恢复仍无法判分时显示待复核。处理中断超过五分钟显示待复核，避免盲目重复调用。

成功时保留原输入，使用原题版本写回结果。当前轮的首次有效练习证据按题目版本去重，历史轮的重判不得覆盖新轮次进度。已结课的时间线允许显示更新的判分，结课摘要保留原快照。

## T21 单生学情报告

报告按在用机构、授权管理员、显式学生名单和已发布章节限定范围。学生会话与教师凭据独立。一个报告请求使用同一个只读数据库快照，查询已有记录，不调用模型，不写进度，不扣课时。

每个知识点区分未测、已讲解、待判和已判结果。最近表现取最后一次作答。累计次数按作答统计，重复练习和复习单列，帮助情况缺失不推断为独立。错因候选需要可定位的原答或澄清原文，讨论过不代表学生确认。报告引用作答时的题目版本，重新判分后的结果以当前持久化判分为准。教师建议仅用于安排后续教学。
