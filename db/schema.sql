-- AI Teacher Platform · M1 schema
-- 2026-12-03
--
-- 约定：
--   * M1 本地 SQLite；Postgres 迁移时 INTEGER PRIMARY KEY -> BIGSERIAL。
--   * 主键 INTEGER；枚举 INTEGER；时间 INTEGER epoch ms（UTC）；JSON 用 TEXT。
--   * 内容表全局共享（不带 tenant_id）；身份/学习/交易表带 tenant_id。
--   * 语料原始 ID 放 code TEXT UNIQUE；内部外键用 INTEGER。
--
-- 表：21 + 1 视图
--   tenant, app_user, subject, chapter, knowledge_point,
--   equation, lesson_block, visual, item, item_version,
--   content_review,
--   lesson_product, lesson_session, credit_txn,
--   kp_progress, answer, answer_regrade, event, student_memory,
--   turn_idempotency, turn_log
--   v_chapter_progress

PRAGMA foreign_keys = ON;

-- ---------------------------------------------------------------- 身份/租户

CREATE TABLE tenant (
  id         INTEGER PRIMARY KEY,
  code       TEXT NOT NULL UNIQUE,
  name       TEXT NOT NULL,
  status     INTEGER NOT NULL DEFAULT 0 CHECK (status IN (0, 1)), -- 0=active, 1=suspended
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL
);

CREATE TABLE app_user (
  id           INTEGER PRIMARY KEY,
  tenant_id    INTEGER NOT NULL REFERENCES tenant(id),
  email        TEXT NOT NULL,
  display_name TEXT,
  role         INTEGER NOT NULL CHECK (role IN (0, 1)),               -- 0=student, 1=admin
  status       INTEGER NOT NULL DEFAULT 0 CHECK (status IN (0, 1)),  -- 0=active, 1=disabled
  created_at   INTEGER NOT NULL,
  updated_at   INTEGER NOT NULL,
  UNIQUE (tenant_id, email)
);
CREATE INDEX ix_app_user_tenant_role ON app_user(tenant_id, role);

-- ---------------------------------------------------------------- 课程

CREATE TABLE subject (
  id         INTEGER PRIMARY KEY,
  code       TEXT NOT NULL UNIQUE,                                  -- physics / maths / chemistry
  name       TEXT NOT NULL,
  status     INTEGER NOT NULL DEFAULT 0 CHECK (status IN (0, 1)),   -- 0=active, 1=archived
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL
);

CREATE TABLE chapter (
  id         INTEGER PRIMARY KEY,
  subject_id INTEGER NOT NULL REFERENCES subject(id),
  code       TEXT NOT NULL UNIQUE,                                  -- 语料章节 ID
  title      TEXT NOT NULL,
  rel_path   TEXT,                                                  -- 源 HTML 相对路径
  ordinal    INTEGER NOT NULL,
  status     INTEGER NOT NULL DEFAULT 0 CHECK (status IN (0, 1, 2)),-- 0=draft, 1=published, 2=archived
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL,
  UNIQUE (subject_id, ordinal)
);
CREATE INDEX ix_chapter_subject ON chapter(subject_id, ordinal);

CREATE TABLE knowledge_point (
  id              INTEGER PRIMARY KEY,
  chapter_id      INTEGER NOT NULL REFERENCES chapter(id),
  code            TEXT NOT NULL UNIQUE,                             -- 语料 KP ID
  anchor          TEXT NOT NULL,
  title           TEXT NOT NULL,
  ordinal         INTEGER NOT NULL,
  is_teachable    INTEGER NOT NULL DEFAULT 1 CHECK (is_teachable IN (0, 1)), -- 1=教学节点, 0=工具/公式表
  is_required     INTEGER NOT NULL DEFAULT 1 CHECK (is_required IN (0, 1)),  -- 1=章节 gate 必须过
  threshold       REAL    NOT NULL DEFAULT 0.8 CHECK (threshold > 0 AND threshold <= 1),
  min_evidence    INTEGER NOT NULL DEFAULT 3 CHECK (min_evidence >= 0),
  assessment_mode INTEGER NOT NULL DEFAULT 0 CHECK (assessment_mode IN (0, 1)), -- 0=evidence, 1=explanation_only
  created_at      INTEGER NOT NULL,
  updated_at      INTEGER NOT NULL,
  UNIQUE (chapter_id, anchor),
  UNIQUE (chapter_id, ordinal),
  CHECK (is_teachable = 1 OR is_required = 0),
  CHECK (assessment_mode = 0 OR min_evidence = 0),
  CHECK (assessment_mode = 1 OR min_evidence >= 1)
);
CREATE INDEX ix_kp_chapter ON knowledge_point(chapter_id, ordinal);

-- ---------------------------------------------------------------- 内容

CREATE TABLE equation (
  id                 INTEGER PRIMARY KEY,
  knowledge_point_id INTEGER NOT NULL REFERENCES knowledge_point(id),
  code               TEXT UNIQUE,
  ordinal            INTEGER NOT NULL,
  format             INTEGER NOT NULL CHECK (format IN (0, 1, 2, 3, 4)), -- 0=plain,1=latex,2=mathml,3=image,4=html
  body               TEXT,
  asset_path         TEXT,
  plain              TEXT,
  alt_text           TEXT,
  created_at         INTEGER NOT NULL,
  updated_at         INTEGER NOT NULL,
  CHECK ((format = 3 AND asset_path IS NOT NULL) OR (format <> 3 AND body IS NOT NULL))
);
CREATE INDEX ix_equation_kp ON equation(knowledge_point_id, ordinal);

CREATE TABLE lesson_block (
  id                 INTEGER PRIMARY KEY,
  knowledge_point_id INTEGER NOT NULL REFERENCES knowledge_point(id),
  code               TEXT UNIQUE,
  ordinal            INTEGER NOT NULL,
  kind               INTEGER NOT NULL CHECK (kind IN (0, 1, 2, 3, 4, 5, 6, 7)), -- 0=eyebrow,1=heading,2=paragraph,3=note,4=ul,5=ol,6=equation,7=table
  text               TEXT,
  tex                TEXT,
  payload            TEXT,                                          -- JSON for list/table/equation
  equation_id        INTEGER REFERENCES equation(id),
  created_at         INTEGER NOT NULL,
  updated_at         INTEGER NOT NULL
);
CREATE INDEX ix_block_kp ON lesson_block(knowledge_point_id, ordinal);

CREATE TABLE visual (
  id                 INTEGER PRIMARY KEY,
  chapter_id         INTEGER NOT NULL REFERENCES chapter(id),
  knowledge_point_id INTEGER REFERENCES knowledge_point(id),
  code               TEXT UNIQUE,
  ordinal            INTEGER NOT NULL,
  kind               INTEGER NOT NULL CHECK (kind IN (0, 1, 2, 3)), -- 0=svg,1=html,2=canvas,3=video
  renderer           TEXT,
  description        TEXT,
  path               TEXT NOT NULL,
  created_at         INTEGER NOT NULL,
  updated_at         INTEGER NOT NULL
);
CREATE INDEX ix_visual_chapter ON visual(chapter_id, ordinal);
CREATE INDEX ix_visual_kp ON visual(knowledge_point_id);

-- ---------------------------------------------------------------- 题库

CREATE TABLE item (
  id                 INTEGER PRIMARY KEY,
  code               TEXT NOT NULL UNIQUE,                          -- question / example 原始 ID
  knowledge_point_id INTEGER NOT NULL REFERENCES knowledge_point(id),
  purpose            INTEGER NOT NULL CHECK (purpose IN (0, 1)),    -- 0=example, 1=practice
  difficulty         INTEGER CHECK (difficulty IS NULL OR (difficulty BETWEEN 1 AND 5)),
  skill_tags         TEXT,                                          -- JSON array
  misconception      TEXT,
  status             INTEGER NOT NULL DEFAULT 0 CHECK (status IN (0, 1)), -- 0=active, 1=retired
  created_at         INTEGER NOT NULL,
  updated_at         INTEGER NOT NULL
);
CREATE INDEX ix_item_kp ON item(knowledge_point_id, purpose, status);

CREATE TABLE item_version (
  id                    INTEGER PRIMARY KEY,
  item_id               INTEGER NOT NULL REFERENCES item(id),
  version               INTEGER NOT NULL,
  stem                  TEXT NOT NULL,
  stem_tex              TEXT,
  answer_type           INTEGER NOT NULL CHECK (answer_type IN (0, 1, 2, 3, 4)), -- 0=numeric,1=symbolic,2=mc,3=short_text,4=multi_part
  gradeable             INTEGER NOT NULL CHECK (gradeable IN (0, 1, 2)),          -- 0=none,1=auto,2=partial
  answer                TEXT,
  answer_tex            TEXT,
  answer_spec           TEXT,                                       -- JSON grading spec
  answer_spec_version   INTEGER NOT NULL DEFAULT 1,
  solution_steps        TEXT,                                       -- JSON array
  explanation           TEXT,
  media                 TEXT,                                       -- JSON array of media refs
  source_refs           TEXT,                                       -- JSON array
  provenance            TEXT,                                       -- JSON
  self_check            TEXT,                                       -- JSON
  status                INTEGER NOT NULL DEFAULT 0 CHECK (status IN (0, 1, 2, 3, 4, 5, 6)), -- 0=draft,1=validated,2=evaluated,3=pending_review,4=approved,5=rejected,6=superseded
  is_current            INTEGER NOT NULL DEFAULT 0 CHECK (is_current IN (0, 1)),
  supersedes_version_id INTEGER REFERENCES item_version(id),
  reviewed_by           INTEGER REFERENCES app_user(id),
  reviewed_at           INTEGER,
  review_note           TEXT,
  created_at            INTEGER NOT NULL,
  UNIQUE (item_id, version),
  CHECK (is_current = 0 OR status = 4)                              -- current 必须是 approved
);
CREATE INDEX ix_item_version_item ON item_version(item_id, version);
CREATE INDEX ix_item_version_status ON item_version(status);
CREATE UNIQUE INDEX ux_item_version_current ON item_version(item_id) WHERE is_current = 1;

-- ---------------------------------------------------------------- 课时/交易

CREATE TABLE lesson_product (
  id            INTEGER PRIMARY KEY,
  code          TEXT NOT NULL UNIQUE,                               -- trial_40min / single_40min
  kind          INTEGER NOT NULL CHECK (kind IN (0, 1)),            -- 0=trial, 1=single
  duration_s    INTEGER NOT NULL CHECK (duration_s > 0),
  max_chapters  INTEGER NOT NULL DEFAULT 1 CHECK (max_chapters > 0),
  credit_cost   INTEGER NOT NULL DEFAULT 1 CHECK (credit_cost >= 1),
  price_cents   INTEGER NOT NULL DEFAULT 0 CHECK (price_cents >= 0),
  currency      TEXT NOT NULL DEFAULT 'EUR',
  status        INTEGER NOT NULL DEFAULT 0 CHECK (status IN (0, 1)),-- 0=active, 1=archived
  created_at    INTEGER NOT NULL,
  updated_at    INTEGER NOT NULL
);

CREATE TABLE lesson_session (
  id              INTEGER PRIMARY KEY,
  tenant_id       INTEGER NOT NULL REFERENCES tenant(id),
  student_id      INTEGER NOT NULL REFERENCES app_user(id),
  product_id      INTEGER NOT NULL REFERENCES lesson_product(id),
  chapter_id      INTEGER NOT NULL REFERENCES chapter(id),
  status          INTEGER NOT NULL DEFAULT 0 CHECK (status IN (0, 1, 2, 3, 4)), -- 0=scheduled,1=active,2=paused,3=ended,4=expired
  started_at      INTEGER,
  ends_at         INTEGER,
  time_budget_s   INTEGER NOT NULL CHECK (time_budget_s > 0),       -- 快照 40 分钟
  remaining_s     INTEGER CHECK (remaining_s IS NULL OR remaining_s >= 0),
  credits_charged INTEGER NOT NULL DEFAULT 0 CHECK (credits_charged >= 0),
  ended_reason    INTEGER CHECK (ended_reason IS NULL OR ended_reason IN (0, 1, 2, 3)), -- 0=completed,1=timeout,2=user_exit,3=error
  created_at      INTEGER NOT NULL,
  updated_at      INTEGER NOT NULL,
  version         INTEGER NOT NULL DEFAULT 0 CHECK (version >= 0),  -- 适配层快照/乐观锁版本
  last_seq        INTEGER NOT NULL DEFAULT 0 CHECK (last_seq >= 0)  -- 适配层 lesson 级单调事件序号
);
CREATE INDEX ix_lesson_session_student ON lesson_session(student_id, status);
CREATE INDEX ix_lesson_session_tenant ON lesson_session(tenant_id, status);
CREATE UNIQUE INDEX ux_active_lesson ON lesson_session(student_id, chapter_id) WHERE status = 1;

CREATE TABLE credit_txn (
  id                 INTEGER PRIMARY KEY,
  tenant_id          INTEGER NOT NULL REFERENCES tenant(id),
  student_id         INTEGER NOT NULL REFERENCES app_user(id),
  delta              INTEGER NOT NULL CHECK (delta <> 0),           -- +N 加课时, -1 上课, -N 退款
  reason             INTEGER NOT NULL CHECK (reason IN (0, 1, 2, 3, 4, 5)), -- 0=trial_grant,1=cash_purchase,2=lesson_use,3=refund,4=adjustment,5=promo
  amount_cents       INTEGER NOT NULL DEFAULT 0,
  currency           TEXT,
  method             INTEGER CHECK (method IS NULL OR method IN (0, 1, 2)), -- 0=cash,1=manual,2=online(later)
  payment_ref        TEXT,
  refund_of_txn_id   INTEGER REFERENCES credit_txn(id),
  lesson_session_id  INTEGER REFERENCES lesson_session(id),
  created_by         INTEGER REFERENCES app_user(id),
  note               TEXT,
  created_at         INTEGER NOT NULL
);
CREATE INDEX ix_credit_txn_student ON credit_txn(tenant_id, student_id, created_at);
CREATE INDEX ix_credit_txn_session ON credit_txn(lesson_session_id);
CREATE UNIQUE INDEX ux_trial_once ON credit_txn(student_id) WHERE reason = 0;
CREATE UNIQUE INDEX ux_credit_txn_lesson ON credit_txn(lesson_session_id) WHERE reason = 2;

-- ---------------------------------------------------------------- 学习状态

-- progress + mastery 合并；一个学生 × 一个 KP 一行。
CREATE TABLE kp_progress (
  tenant_id       INTEGER NOT NULL REFERENCES tenant(id),
  student_id      INTEGER NOT NULL REFERENCES app_user(id),
  chapter_id      INTEGER NOT NULL REFERENCES chapter(id),
  kp_id           INTEGER NOT NULL REFERENCES knowledge_point(id),
  status          INTEGER NOT NULL DEFAULT 0 CHECK (status IN (0, 1, 2, 3)), -- 0=pending,1=current,2=passed,3=abandoned
  cycle           INTEGER NOT NULL DEFAULT 0 CHECK (cycle >= 0),    -- 重讲周期
  strategy        INTEGER NOT NULL DEFAULT 0 CHECK (strategy IN (0, 1, 2, 3, 4, 5, 6, 7)),
  current_item_id INTEGER REFERENCES item(id),
  phase           INTEGER NOT NULL DEFAULT 0 CHECK (phase IN (0, 1, 2, 3)), -- 0=explain,1=example,2=question,3=done
  attempts        INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
  replans         INTEGER NOT NULL DEFAULT 0 CHECK (replans >= 0),
  correct_n       INTEGER NOT NULL DEFAULT 0 CHECK (correct_n >= 0),
  wrong_n         INTEGER NOT NULL DEFAULT 0 CHECK (wrong_n >= 0),
  evidence_n      INTEGER NOT NULL DEFAULT 0 CHECK (evidence_n >= 0),
  level           REAL    NOT NULL DEFAULT 0 CHECK (level >= 0 AND level <= 1),
  state_version   INTEGER NOT NULL DEFAULT 0 CHECK (state_version >= 0),
  updated_at      INTEGER NOT NULL,
  PRIMARY KEY (student_id, kp_id)
);
CREATE INDEX ix_kp_progress_chapter ON kp_progress(student_id, chapter_id, status);
CREATE UNIQUE INDEX ux_kp_current ON kp_progress(student_id, chapter_id) WHERE status = 1;

CREATE TABLE answer (
  id                INTEGER PRIMARY KEY,
  submission_id     TEXT NOT NULL UNIQUE,                           -- 幂等键
  tenant_id         INTEGER NOT NULL REFERENCES tenant(id),
  student_id        INTEGER NOT NULL REFERENCES app_user(id),
  lesson_session_id INTEGER NOT NULL REFERENCES lesson_session(id),
  item_version_id   INTEGER NOT NULL REFERENCES item_version(id),
  cycle             INTEGER NOT NULL CHECK (cycle >= 0),
  attempt_no        INTEGER NOT NULL CHECK (attempt_no >= 1),       -- 1=首次
  strategy          INTEGER NOT NULL DEFAULT 0 CHECK (strategy IN (0, 1, 2, 3, 4, 5, 6, 7)),
  submitted         TEXT,
  verdict           INTEGER NOT NULL CHECK (verdict IN (0, 1, 2, 3, 4, 5)), -- 0=incorrect,1=correct,2=needs_judge,3=partial,4=error,5=not_graded
  score             REAL CHECK (score IS NULL OR (score >= 0 AND score <= 1)),
  source            INTEGER NOT NULL CHECK (source IN (0, 1, 2)),   -- 0=practice,1=example,2=diagnostic
  time_s            REAL,
  trace_id          TEXT,
  created_at        INTEGER NOT NULL,
  UNIQUE (student_id, lesson_session_id, item_version_id, cycle, attempt_no, source) -- 跨课次可重做；practice/diagnostic 可同题同 attempt
);
CREATE INDEX ix_answer_item ON answer(student_id, item_version_id, cycle, attempt_no);
CREATE INDEX ix_answer_student_time ON answer(student_id, created_at);
CREATE INDEX ix_answer_session ON answer(lesson_session_id);

-- ---------------------------------------------------------------- 分析

CREATE TABLE IF NOT EXISTS answer_regrade (
  submission_id TEXT PRIMARY KEY REFERENCES answer(submission_id),
  original_verdict INTEGER NOT NULL CHECK (original_verdict IN (2,4)),
  started_at INTEGER NOT NULL,
  finished_at INTEGER,
  feedback TEXT
);

CREATE TABLE event (
  id                INTEGER PRIMARY KEY,
  tenant_id         INTEGER NOT NULL REFERENCES tenant(id),
  student_id        INTEGER REFERENCES app_user(id),
  lesson_session_id INTEGER REFERENCES lesson_session(id),
  client_event_id   TEXT UNIQUE,                                    -- 幂等键
  name              INTEGER NOT NULL CHECK (name IN (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12)),
  props             TEXT,                                           -- JSON, whitelist only
  source            INTEGER NOT NULL DEFAULT 0 CHECK (source IN (0, 1, 2)), -- 0=web,1=api,2=system
  trace_id          TEXT,
  created_at        INTEGER NOT NULL
);
CREATE INDEX ix_event_tenant_name_time ON event(tenant_id, name, created_at);
CREATE INDEX ix_event_student_time ON event(student_id, created_at);
CREATE INDEX ix_event_session ON event(lesson_session_id);

-- ---------------------------------------------------------------- 记忆

CREATE TABLE student_memory (
  id             INTEGER PRIMARY KEY,
  tenant_id      INTEGER NOT NULL REFERENCES tenant(id),
  student_id     INTEGER NOT NULL REFERENCES app_user(id),
  chapter_id     INTEGER REFERENCES chapter(id),
  kp_id          INTEGER REFERENCES knowledge_point(id),
  kind           INTEGER NOT NULL CHECK (kind IN (0, 1, 2, 3, 4)), -- 0=misconception,1=preference,2=strategy_effect,3=lesson_summary,4=goal
  memory_key     TEXT NOT NULL,
  content        TEXT NOT NULL,
  structured     TEXT,                                          -- JSON
  confidence     REAL NOT NULL DEFAULT 0.5 CHECK (confidence >= 0 AND confidence <= 1),
  evidence_count INTEGER NOT NULL DEFAULT 1 CHECK (evidence_count >= 1),
  source         INTEGER NOT NULL DEFAULT 0 CHECK (source IN (0, 1, 2)), -- 0=observed,1=llm_inferred,2=admin
  status         INTEGER NOT NULL DEFAULT 0 CHECK (status IN (0, 1, 2, 3)), -- 0=proposed,1=confirmed,2=rejected,3=expired
  last_seen_at   INTEGER NOT NULL,
  created_at     INTEGER NOT NULL,
  updated_at     INTEGER NOT NULL,
  UNIQUE (student_id, kind, memory_key)
);
CREATE INDEX ix_student_memory_student ON student_memory(student_id, kind, status);
CREATE INDEX ix_student_memory_kp ON student_memory(student_id, kp_id);

-- ---------------------------------------------------------------- 适配层 Turn 持久化
-- 由 API/BFF 适配层读写（图节点不直接写）；支撑 action_id 幂等与 timeline 重建。

CREATE TABLE turn_idempotency (
  id                INTEGER PRIMARY KEY,
  tenant_id         INTEGER NOT NULL REFERENCES tenant(id),
  lesson_session_id INTEGER NOT NULL REFERENCES lesson_session(id),
  action_id         TEXT NOT NULL,                                  -- 客户端幂等键（每个逻辑提交一个）
  turn_id           TEXT NOT NULL,                                  -- 适配层生成的 turn 标识
  action_payload    TEXT NOT NULL,                                  -- JSON 归一化 StudentAction
  status            INTEGER NOT NULL DEFAULT 0 CHECK (status IN (0, 1, 2)), -- 0=running,1=completed,2=failed
  final_version     INTEGER CHECK (final_version IS NULL OR final_version >= 0),
  result_snapshot   TEXT,                                           -- completed 回放快照 JSON（Snapshot）
  created_at        INTEGER NOT NULL,
  updated_at        INTEGER NOT NULL,
  UNIQUE (lesson_session_id, action_id),
  CHECK (status <> 1 OR (final_version IS NOT NULL AND result_snapshot IS NOT NULL))
);
CREATE INDEX ix_turn_idempotency_lesson_status ON turn_idempotency(lesson_session_id, status);
CREATE INDEX ix_turn_idempotency_turn ON turn_idempotency(lesson_session_id, turn_id);

CREATE TABLE turn_log (
  id                INTEGER PRIMARY KEY,
  tenant_id         INTEGER NOT NULL REFERENCES tenant(id),
  lesson_session_id INTEGER NOT NULL REFERENCES lesson_session(id),
  turn_id           TEXT NOT NULL,
  seq               INTEGER NOT NULL CHECK (seq >= 1),              -- lesson 级单调递增
  entry_id          TEXT,                                           -- timeline 条目 id（kind 0..5）
  prompt_id         TEXT,                                           -- prompt 快照 id（kind 6）
  kind              INTEGER NOT NULL CHECK (kind IN (0, 1, 2, 3, 4, 5, 6)),
  -- 0=explain,1=followup,2=example,3=practice,4=review,5=summary,6=prompt_snapshot
  payload           TEXT NOT NULL,                                  -- JSON 归一化条目 / prompt 快照
  at_ms             INTEGER NOT NULL,
  created_at        INTEGER NOT NULL,
  UNIQUE (lesson_session_id, seq),
  CHECK (
    (kind = 6 AND prompt_id IS NOT NULL AND entry_id IS NULL)
    OR (kind IN (0, 1, 2, 3, 4, 5) AND entry_id IS NOT NULL AND prompt_id IS NULL)
  )
);
CREATE UNIQUE INDEX ux_turn_log_entry ON turn_log(lesson_session_id, entry_id) WHERE entry_id IS NOT NULL;
CREATE UNIQUE INDEX ux_turn_log_prompt ON turn_log(lesson_session_id, prompt_id) WHERE prompt_id IS NOT NULL;
CREATE INDEX ix_turn_log_lesson_turn ON turn_log(lesson_session_id, turn_id, seq);

-- append-only：turn_log 行不可更新/删除（需要修正时追加新条目）。
CREATE TRIGGER trg_turn_log_no_update
BEFORE UPDATE ON turn_log
BEGIN
  SELECT RAISE(ABORT, 'turn_log is append-only');
END;
CREATE TRIGGER trg_turn_log_no_delete
BEFORE DELETE ON turn_log
BEGIN
  SELECT RAISE(ABORT, 'turn_log is append-only');
END;

-- ---------------------------------------------------------------- 内容审核历史
-- append-only：教师工作台对 item_version 的每次审核决定都追加一行；最新行决定当前审核状态。
-- 迁移须用 CREATE TABLE IF NOT EXISTS（app.seed.ensure_review_schema），不重建旧库。

CREATE TABLE content_review (
  id              INTEGER PRIMARY KEY,
  tenant_id       INTEGER NOT NULL REFERENCES tenant(id),
  item_version_id INTEGER NOT NULL REFERENCES item_version(id),
  reviewer_id     INTEGER NOT NULL REFERENCES app_user(id),
  action          TEXT NOT NULL CHECK (action IN ('approve', 'changes_requested', 'pending_review')),
  prev_status     INTEGER NOT NULL CHECK (prev_status IN (0, 1, 2, 3, 4, 5, 6)),
  new_status      INTEGER NOT NULL CHECK (new_status IN (0, 1, 2, 3, 4, 5, 6)),
  prev_is_current INTEGER NOT NULL CHECK (prev_is_current IN (0, 1)),
  new_is_current  INTEGER NOT NULL CHECK (new_is_current IN (0, 1)),
  prev_decision   TEXT,
  new_decision    TEXT,
  note            TEXT,
  request_id      TEXT,                                              -- 可选幂等键（同 tenant 唯一）
  created_at      INTEGER NOT NULL,
  UNIQUE (tenant_id, request_id)
);
CREATE INDEX ix_content_review_item ON content_review(tenant_id, item_version_id, id);

CREATE TRIGGER trg_content_review_no_update
BEFORE UPDATE ON content_review
BEGIN
  SELECT RAISE(ABORT, 'content_review is append-only');
END;
CREATE TRIGGER trg_content_review_no_delete
BEFORE DELETE ON content_review
BEGIN
  SELECT RAISE(ABORT, 'content_review is append-only');
END;

-- ---------------------------------------------------------------- 章节 gate 视图

-- 假设学生在开始章节时，已为所有 KP 建了 kp_progress 行（pending）。
CREATE VIEW v_chapter_progress AS
SELECT
  p.tenant_id,
  p.student_id,
  p.chapter_id,
  SUM(CASE WHEN kp.is_required = 1 THEN 1 ELSE 0 END) AS kps_required,
  SUM(CASE WHEN kp.is_required = 1 AND p.status = 2 THEN 1 ELSE 0 END) AS kps_passed,
  SUM(CASE WHEN kp.is_required = 1 AND p.status = 3 THEN 1 ELSE 0 END) AS kps_abandoned,
  CASE
    WHEN SUM(CASE WHEN kp.is_required = 1 THEN 1 ELSE 0 END) = 0 THEN 0
    WHEN SUM(CASE WHEN kp.is_required = 1 AND p.status = 2 THEN 1 ELSE 0 END)
         = SUM(CASE WHEN kp.is_required = 1 THEN 1 ELSE 0 END) THEN 2
    WHEN SUM(CASE WHEN kp.is_required = 1 AND p.status = 3 THEN 1 ELSE 0 END) > 0 THEN 3
    WHEN SUM(CASE WHEN kp.is_required = 1 AND p.status IN (1, 2) THEN 1 ELSE 0 END) = 0 THEN 0
    ELSE 1
  END AS status,                                                     -- 0=not_started,1=in_progress,2=mastered,3=needs_review
  CASE
    WHEN SUM(CASE WHEN kp.is_required = 1 THEN 1 ELSE 0 END) = 0 THEN 0.0
    ELSE CAST(SUM(CASE WHEN kp.is_required = 1 AND p.status = 2 THEN 1 ELSE 0 END) AS REAL)
         / SUM(CASE WHEN kp.is_required = 1 THEN 1 ELSE 0 END)
  END AS coverage,
  COALESCE(AVG(CASE WHEN kp.is_required = 1 AND kp.assessment_mode = 0 AND p.evidence_n > 0 THEN p.level END), 0.0) AS avg_level
FROM kp_progress p
JOIN knowledge_point kp ON kp.id = p.kp_id
GROUP BY p.tenant_id, p.student_id, p.chapter_id;

-- schema 版本：递增后 app.seed 会重建旧库
PRAGMA user_version = 2;
