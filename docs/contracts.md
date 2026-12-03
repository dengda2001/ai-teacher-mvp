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

### 2.2 level / pass

```
level = (1 + correct_n) / (2 + correct_n + wrong_n)   # Beta(1,1) 后验均值
```

- `assessment_mode = 0 (evidence)`：`level >= threshold` 且 `evidence_n >= min_evidence` → `status=2 passed`。
- `assessment_mode = 1 (explanation_only)`：讲完即 `status=2 passed`；`level` 不计；`avg_level` 排除。
- 重讲：`cycle += 1`，换 `strategy`，`correct_n/wrong_n/evidence_n/level` 清零；`answer` 历史保留。
- 同一题不重复计 evidence；近似重复题不算独立证据。

## 3. 章节 gate

`v_chapter_progress` 实时计算：

- `status=2 (mastered)`：所有 `is_required=1` 的 KP 都 `status=2`。
- `status=3 (needs_review)`：有 required KP `status=3 (abandoned)`。
- `coverage = kps_passed / kps_required`。
- `avg_level` 只算 `assessment_mode=0` 的 required KP；explanation_only 排除。
- 前置：学生开始章节时，为所有 KP 建 `kp_progress` 行（`pending`）。

## 4. 课时账本

- 余额：`SELECT COALESCE(SUM(delta),0) FROM credit_txn WHERE student_id=?`。
- 加课时（现金）：`(+N, reason=1, amount_cents=..., method=0, payment_ref='收据号', created_by=admin)`。
- 试听：`(+1, reason=0, amount_cents=0)`；`ux_trial_once` 保证一个学生只有一次。
- 上课：`(-1, reason=2, lesson_session_id=?)`；`lesson_session.credits_charged` 快照扣几节。
- 退款：`(-N, reason=3, refund_of_txn_id=原购买流水)`。
- 开课事务：查余额 ≥ `product.credit_cost` → 建 `lesson_session` → 插 `credit_txn(-cost)` → 提交；失败回滚。
- 一个学生同一章同时只能一个 `active` 课次：`ux_active_lesson`。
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

## 6. 恢复语义

- `thread_id = student_id:chapter_id`（教学线程跨 40 分钟课）。
- **checkpoint 是执行真相**；`kp_progress` 是投影/查询态。
- 唯一写入口 `commit_step()`：
  1. 写 checkpoint；
  2. 幂等写 `answer`（`submission_id`）；
  3. 更新 `kp_progress`（`state_version += 1`）；
  4. 写 `event`（`client_event_id`）。
- resume：以 checkpoint 为准；若 `kp_progress` 落后，按 checkpoint + `answer` 重算。
- 新 lesson：
  - 建 `lesson_session`；
  - `start_lesson` 节点注入 `lesson_session_id / time_budget_s / remaining_s`；
  - 清 stale interrupt；
  - 若图已 `END`：M1 标记章节完成，不续；整章重学 M2。
- 同一学生同章只能一个 active lesson。

## 7. M1 输入模式

M1 先实现：

| `answer_type` | UI | 判分 |
|---|---|---|
| `0=numeric` | 数字键盘 + 单位选择 | 规则 |
| `2=mc` | 选项按钮 | 规则（唯一正确） |
| `3=short_text` | 文本框 | LLM judge / 人工；`needs_judge` |
| `4=multi_part` | 按小问渲染上述控件 | 规则 + LLM judge；partial |

M2 再加：

- `1=symbolic`：公式编辑器或符号 MC。
- 带图题：图片渲染 / 图片 MC / 画图。
- 全量：167 道带图题、108 道 symbolic（Maths）、Chemistry 大量 text/mixed。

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
{"type":"multi_part","parts":[{"type":"numeric","values":[...]},{"type":"short_text","rubric":[...]}]}
```

## 8. Eval

- 平台：LangSmith。
- case source of truth：`evals/cases/*.yaml`。
- 运行：`python -m app.eval` → `eval-results/<git_sha>.json`；可同步到 LangSmith dataset。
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
