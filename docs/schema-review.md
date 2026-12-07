# M1 数据模型 · 对抗式审查

> 审查者：独立 fork · 2026-12-03
> 范围：18 张表（合并前）+ 已确认决策。
> 结论：**方向成立，但不能直接冻结；先补 3 个 P0。**

## 0. 结论

方向成立：内容 / 交易 / 学习 / 分析分层清楚；`item`/`item_version`、`credit_txn`、`lesson_session` 的边界是对的。

不能冻结：缺少“重学/attempt”维度；掌握度对无题/partial 题没有完整语义；`kp_progress` 与 LangGraph checkpoint 是双写。

**最大 3 个风险**：

1. **没有 attempt/enrollment**：同一章第二次学习会覆盖 `kp_progress`，`thread_id=student:chapter` 也会撞上旧 checkpoint。
2. **掌握度/gate 语义不完整**：`needs_judge`、`partial`、无题 KP（rcd）没有明确计分规则；章节 gate 可能误判。
3. **双写/双状态无单一写入者**：`kp_progress` 快照 vs checkpoint；`item.status` vs `item_version.status`；`credit_txn` vs `event`。

## 1. Findings

### P0

| ID | 表/字段 | 问题 | 改法 |
|---|---|---|---|
| P0-1 | `kp_progress` PK、`lesson_session`、thread | 没有 attempt；重学会覆盖历史，thread 复用旧 checkpoint | 加 `enrollment(student_id, chapter_id, attempt_no)`；`kp_progress`/`lesson_session` 带 `enrollment_id`；`thread_id=student:chapter:attempt` |
| P0-2 | `kp_progress` vs LangGraph checkpoint | 两个写入者；崩溃/重试会漂移；mastery 不可复现 | 单写路径 `commit_step(transaction)`：checkpoint + kp_progress + answer 原子提交；resume 以 checkpoint 为主、kp_progress 校验；加 `state_version` 乐观锁 |
| P0-3 | `item.status` / `item.current_version_id` / `item_version.status` | 双状态；`current_version_id` 无 FK；可能选到未审核版本 | 单一状态机：`item_version.status` 为源；`item.current_version_id` 只在 approve 事务更新；partial unique `item_version(item_id) WHERE is_current=1` 或触发器 |

### P1

| ID | 表/字段 | 问题 | 改法 |
|---|---|---|---|
| P1-1 | `answer.verdict` / `kp_progress` | `partial`、`needs_judge`、`not_graded` 没有计分规则；partial 计对还是错未定 | 明确：correct→correct_n；incorrect→wrong_n；partial→按 score 或记 wrong_n；needs_judge/not_graded 不计 evidence；写进 contracts |
| P1-2 | `knowledge_point` | 无题 KP（rcd）`min_evidence=0` 与 Beta `threshold` 冲突；`is_teachable`/`is_required` 语义重叠 | 加 `assessment_mode`：0=evidence、1=explanation_only；explanation_only 讲完即 passed，level 不计；CHECK `is_teachable=0 → is_required=0` |
| P1-3 | `chapter_progress` 视图 | 视图无法存 `mastered_at`/`needs_review`；checkpoint 失败无法表达 | M1 视图只做 gate/coverage；M2 加 checkpoint 时落表或加 `chapter_review` 表 |
| P1-4 | `lesson_session` | 没快照 `credits_charged`；商品改 credit_cost 后审计不清 | 加 `credits_charged INTEGER NOT NULL`；开课事务写入 |
| P1-5 | `credit_txn` | 退款没关联原购买；对账难；负余额靠应用保证 | 加 `refund_of_txn_id`；余额检查用 `BEGIN IMMEDIATE`/行锁；加 `balance_after` 可选 |
| P1-6 | `lesson_session` | 无“一个学生同章只能一个 active 课次”约束 | partial unique `(student_id, chapter_id) WHERE status=1`，或开课事务锁 |
| P1-7 | thread/恢复 | 新 lesson 必须注入 `lesson_session_id/time_budget/remaining`；stale interrupt 未清；图已 END 时无法续 | 加 `start_lesson` 节点：校验/更新 session、清 stale interrupt、END→新 attempt 或报错 |
| P1-8 | docs | `architecture/prd/m1-tasks` 仍写 Stripe、online、`entitlement`、`teacher/reviewer`、`eval_case/eval_run/eval_result`、独立 `mastery`、`session/turn` | 冻结 schema 前统一改 docs；见 §4 |
| P1-9 | 合规 | 无 `consent`/`audit_log`；LangSmith 存 prompt/output；现金/课时人工修改无审计 | M1 用合成/成人数据；真实学生前加 consent/DPIA；管理操作加 audit_log；LangSmith 脱敏/自托管 |
| P1-10 | `event` | 与 `credit_txn`/`answer` 重复；双写可能漂移；props 可能含 PII | 定义 event 为投影；同事务或幂等异步；props 白名单；加 `client_event_id` 幂等 |

### P2

| ID | 表/字段 | 问题 | 改法 |
|---|---|---|---|
| P2-1 | `item_version.answer_spec` | JSON 无 schema/版本；校验与迁移难 | 加 `answer_spec_version`；用 JSON Schema 校验 |
| P2-2 | `media` JSON / `visual` / `equation.asset_path` | 资产路径三套；无 asset 表/完整性 | M2 加 `asset` 表或统一 storage key；M1 保持 |
| P2-3 | `event.props` | chapter/kp 查询走 JSON，难索引 | 需要时加生成列/索引，或落 PostHog |
| P2-4 | `tenant`/内容全局 | tenant 一行；内容无 owner；未来私有内容无位置 | 加 `owner_tenant_id NULL`（全局=null）或内容版本表；M2 |
| P2-5 | `lesson_product` | M1 两行，像配置 | 保留；以后多商品/价格 |
| P2-6 | `kp_prerequisite` | M1 线性，无表 | 保留线性；M2 加 DAG |
| P2-7 | SQLite/Postgres | AUTOINCREMENT/BIGSERIAL、JSONB、partial index 差异 | M1 定 SQLite DDL + PG 兼容注释；迁移脚本 |
| P2-8 | `session/turn` | docs 仍有，但方案用 checkpoint+event | 从 docs 删除；不要建表 |

## 2. 冗余/合并结论

- `progress` + `mastery` → **合并为 `kp_progress`**：成立；两者同键同生命周期。
- `chapter_progress` → **M1 视图**：成立，但只做 gate/coverage；`mastered_at`/`needs_review` 需要表。
- `item` + `item_version`：保留；版本化必需。
- `equation` + `lesson_block(kind=equation)`：保留；公式复用。
- `visual` + `item_version.media`：保留；讲义 vs 题目。
- `event` vs 业务表：保留；投影，不是事实源。
- `lesson_product` / `tenant`：不冗余；保留。
- `session` / `turn`：删除（不建）。

## 3. 修订后的表清单

**M1 表（17）+ 1 视图**：

1. `tenant`
2. `app_user`
3. `subject`
4. `chapter`
5. `knowledge_point`（+ threshold, min_evidence, is_required, assessment_mode）
6. `lesson_block`
7. `equation`
8. `visual`
9. `item`
10. `item_version`（+ answer_spec_version；+ is_current 或 current_version 约束）
11. `lesson_product`
12. `credit_txn`（+ refund_of_txn_id）
13. `lesson_session`（+ credits_charged）
14. `enrollment`（新增：attempt）
15. `kp_progress`（progress+mastery 合并；+ enrollment_id）
16. `answer`
17. `event`（+ client_event_id）

**视图**：`v_chapter_progress`（gate/coverage；M2 需要 mastered_at 时落表）。

**M2 再加**：`consent`、`audit_log`、`kp_prerequisite`、`strategy_effect`、`item_media`/`asset`、chapter checkpoint、purchase/refund（线上）。

## 4. 文档不一致（冻结前必修）

- `docs/architecture.md`：
  - §3 / §4 / §12 / §14：Stripe、entitlement、`teacher/reviewer` 角色。
  - §5.1：`eval_case/eval_run/eval_result`、`session/turn`、独立 `mastery`。
  - §14.3：Stripe test mode、entitlement。
- `docs/prd.md`：
  - §5.1 S1b、§5.2、§8.1、§9：entitlement、Stripe、test mode。
- `docs/m1-tasks.md`：
  - §0 / §1 / §5：mock entitlement、Stripe、`eval_*` 表、独立 `mastery`。
- 建议：先改 docs 再写 `db/schema.sql`；否则 schema 会按旧决策落盘。

## 5. 开放问题

1. 重学/attempt 是否 M1 必须？若必须，加 `enrollment`；否则明确“M1 单次，重置即新 attempt”。
2. `chapter_progress` M1 视图 vs 表？需要 `mastered_at` 吗？
3. `partial` 在 mastery 里算对、算错还是按 score？
4. 退款是否必须关联原 purchase？现金对账要求多高？
5. 真实学生数据前，LangSmith 是否可接受？若否，换 Langfuse 自托管。
6. M1 用 SQLite 还是直接 Postgres？JSON/partial index/事务差异。
7. `event` 是否保留 `credit_added`/`answer_submitted`？还是只留行为事件，财务/作答查业务表？
8. `item.current_version_id` 用 partial unique `is_current` 还是触发器？

## 6. 一句话

模型方向对，但**先补 attempt、单一写入者、无题/partial 的 mastery 语义**，再冻结；否则 M2 会为“重学、状态漂移、gate 误判”返工。

## 7. 处理结果（2026-12-03）

- **P0-1**：接受，但 M1 不做整章重学；只做 KP 内 `cycle + strategy`；`enrollment` 留 M2；线程 `student:chapter`。
- **P0-2**：采用 A：checkpoint 主 + `kp_progress` 投影 + `commit_step` + `state_version` 对账。
- **P0-3**：采用 1：`item_version.is_current` + partial unique；`item.status=active/retired`；删 `current_version_id`。
- **P1-1**：`partial` 算错；M1 规则判分可暂不产生。
- **P1-2**：`assessment_mode=explanation_only` + `is_required`；rcd 讲完即过。
- **P1-3**：`chapter_progress` 用视图；`mastered_at` M2。
- **P1-4/5/6**：`credits_charged`、`refund_of_txn_id`、active lesson partial unique 已加；`tests/test_schema.py` 13 tests 通过。
- **P1-7**：`start_lesson` 节点写入 contracts/architecture。
- **P1-8**：`architecture/prd/m1-tasks` 已同步到 v0.3 / v0.3 / v0.3；M1 切 M1a/M1b。
- **P1-9**：M1a 成人/合成数据；consent/audit 作为 P2 入口 gate；LangSmith 隐私待定。
- **P1-10**：`event.client_event_id` + props 白名单。
- **P1 schema fixes applied**：`lesson_session.chapter_id` NOT NULL、`ux_kp_current`、`answer` 去重、`v_chapter_progress.avg_level` 只算 `evidence_n>0`；schema 已重跑验证。
- **最终**：16 表 + 1 视图（review 时）；后续新增 `student_memory`，现 **17 表 + 1 视图**。
