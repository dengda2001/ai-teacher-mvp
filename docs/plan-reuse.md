# 计划版本复用与教学图接入（T43.3）

2026-12-24 · 实现 `app/plan_store.py`、`infra/sqlite/plan_store.py`、`runtime/teaching/plan_runtime.py` · 测试 `tests/test_plan_reuse.py`

T43.3 在不替换现有 LangGraph（prepare → review_prev/explain_plan → explain_kp → student_turn → worked_example → practice → grade → decide/next_kp/summary）的前提下，把 T43.2 的默认计划接入讲解节点：共享计划按输入版本复用，课次固定版本引用；旧课次、旧快照和失败路径分别保留兼容读法或退回原文顺序。不修改原教材、题目审核、评分与掌握规则，不重做页面；T48/T49 独立验收教材在本次实现期间未参与开发。

## 1. 存储与迁移

新增两张共享表与 `lesson_session` 两个可空/默认列，由 `infra.sqlite.plan_store.ensure_plan_schema` 以 `CREATE TABLE IF NOT EXISTS` / `ALTER TABLE ADD COLUMN` 增量迁移（旧库不重建、`user_version` 不变；`seed_ch23`、`stage_course`、`BffService` 启动时调用）：

- `source_structure_snapshot(id, chapter_id, source_path, source_sha256, structure_sha256, schema_version, structure_json, is_current, created_at)`，唯一 `(chapter_id, source_sha256, structure_sha256, schema_version)`，每章一个当前快照（partial unique index `ux_source_snapshot_current`）。
- `lesson_plan_version(id, chapter_id, snapshot_id, plan_key, source_sha256, structure_sha256, rules_version, asset_version, language, plan_sha256, plan_json, is_current, created_at)`，唯一 `(chapter_id, plan_key)`，每章一个当前有效版本（`ux_lesson_plan_current WHERE is_current=1`）；旧版本保留给旧课次读取。
- `lesson_session.plan_version_id`：新课次创建时绑定当前有效计划版本，之后不随新版本变化；旧数据为 `NULL`。
- `lesson_session.plan_limited`：老数据缺结构时新建的课次标记为受限读法（原顺序、零模型）。

`lesson_plan_version.plan_json` 只保存来源单元 ID、顺序、标题、展示意图、素材引用和来源定位；个人草稿、作答、提示历史和会话进度留在 `kp_progress` / `answer` / `turn_log` / LangGraph checkpoint，不进入共享计划。

## 2. 复用输入与版本键

`app.plan_store.compute_plan_key` 对下列规范化 JSON 取 SHA-256：

| 输入 | 来源 | 变更效果 |
|---|---|---|
| 教材摘要 | `source_structure_snapshot.source_sha256`（源 HTML SHA-256） | 新快照/新计划版本；新课次刷新，旧课次固定旧版本 |
| 结构摘要 | `structure_digest(structure)`（schema、来源摘要、units、diagnostics 规范化哈希） | 解析规则或结构变化生成新快照/计划；回退旧结构复用旧版本 |
| 规则/策略版本 | `current_rules_version()` 动态拼合 `source-units-v1 + default-plan-v1 + plan-runtime-v1` | 版本变化刷新新课；回退后复用旧版本 |
| 审核素材版本 | `compute_asset_version`：`visual` 表按章节的 `code/ordinal/kind/renderer/description/path/knowledge_point_id` 规范化哈希 | 素材/图示元数据变更刷新新课 |
| 语言 | `plan_language`（默认 `en`，可由 `BffService(plan_language=...)` / `create_app(plan_language=...)` 或 `AIT_PLAN_LANGUAGE` 设置） | 语言变化生成独立版本 |

同一组输入命中既有 `(chapter_id, plan_key)` 行时直接复用，不重新生成计划；输入回退（如教材/规则/素材改回旧值）时提升旧版本为当前，不新增重复行。

## 3. 原子写入与并发首建

`ensure_current_plan` 在 `BEGIN IMMEDIATE` 事务内检查版本键；缺失时以 T43.2 `build_default_plan` 零模型生成、`validate_default_plan` 校验后写入，并清除同章旧 `is_current`。唯一键与 partial unique index 保证并发同输入只有一个版本；测试用 4 线程同时首建，返回同一 `version_id`、表内 1 行、构建函数只执行 1 次。命中/重试/恢复不调用规划模型：`tests/test_plan_reuse.py` 注入计数 `CountingPlanner`，版本化计划的 `plan_segments` 调用次数为 0。

## 4. 运行时接入与按单元裁剪

- `BffService.open_lesson` 建新课时调用 `ensure_current_plan`（`refresh_snapshot_from_disk` 可供显式检测源文件摘要变化），成功后传入 `open_lesson_atomic(..., plan_version_id=...)`；无计划时传 `plan_limited=True`（老数据受限）。(`legacy_planner_fallback` 仅保留给 T8 可靠性演练/旧规划器兼容测试，不用于默认学生开课路径。)
- `prepare` 读取课次固定的 `lesson_plan_version` 与其 `source_structure_snapshot`，由 `runtime/teaching/plan_runtime.session_plan` 将当前 KP 的 `section[id]` 目标映射到 `source-units-v1`：
  - `context_pack.blocks` 只含该目标计划引用到的学生可见来源单元（以单元 `order` 为段内块 ID，保留标题与完整文本，不截断到 500 字符）；`equations`、`visuals` 按来源公式/图示单元生成，并把 `block_id` 设为单元 order，`visual` 先按该目标全部来源图示顺序与当前 KP 已审核素材行对齐，再只取计划单元引用的素材（缺素材时仍保留图注/`aria-label` 正文，避免错图）。
  - `explain_segments` 投影自该版本默认计划段：`segment_id/title/goal/display_intent/block_ids = main_block_ids ∪ context_block_ids`，`main_block_ids` 与 `context_block_ids` 分开记录；标题取自计划，`goal` 由标题生成以兼容既有流式头/契约。
  - `explain_plan` 优先使用 `state.plan_segments`（校验主块按原文顺序恰好覆盖、上下文块允许跨段重复），不调用 `Planner.plan_segments`；无预置计划（旧会话）时才走原 Planner/确定性 fallback。
  - `explain_kp`、`segment_assets.rows_for_segment`、`api.view.map_visuals/map_equations`、`service._open_explain_stream` 沿用既有按段 `block_ids` 裁剪逻辑：同一图可在后续段作为 `context_units` 与素材重复出现，主讲归属仍只有一次；T41 重试/换讲法（`retry_segment`）留在同一段与同一上下文；T42 证据口径、`worked_example` / `practice` / `review` 路由与计分逻辑未改。
- 撤审题：`practice` 与 `worked_example` 在选题前用 `repos.items.by_version_id` 重新校验候选（`item_status=0`、`status=4`、`is_current=1`、purpose 一致），prepare 之后被撤审/退役的练习或例题不再投放；没有可用题时走原有 explanation_only/总结路径，不产生新作答或扣费。
- 公开投影：`lesson.plan` 为新增可选字段（`mode: versioned|legacy_limited`、`capability: structured|limited`，版本化时含 `version_id/plan_key/rules_version/language/source_sha256/structure_sha256/asset_version`；旧快照可无此字段）。同步 `docs/frontend-api.md`、`docs/frontend-contract/types.ts`、`frontend/src/api/contract.ts`。

## 5. 回退与兼容记录

| 场景 | 行为 | 证据 |
|---|---|---|
| 旧课次/旧快照（无 `plan_version_id`、`plan_limited=0`，包含直接 `sessions.create` 的测试与历史 checkpoint） | 保留 `explain_segments` 与既有 Planner/fallback 读法；快照标注 `lesson.plan = {mode:"legacy_limited", capability:"limited", reason:"no_versioned_plan"}`；不重写历史快照、不重算答案 | `test_legacy_limited_without_structure_marks_capability_and_keeps_old_path`、原有 checkpoint/时间盒/旧快照测试、可靠性演练 |
| 新接口课次落在缺结构旧库（`plan_limited=1`） | `prepare` 用旧 `lesson_block` 原文顺序生成单个“按原文顺序阅读”段，零模型调用；能力受限标记保留 | 同上用例断言 `planner.calls == 0` 与标题 |
| 固定版本记录损坏/投影失败（如 `plan_json` 非法、目标/单元缺失、校验不通过） | `prepare` 捕获后回退旧块原文顺序段并标 `legacy_limited`（`reason` 保留），`explain_plan` 做块覆盖校验，不再调用模型；不重复扣费、记分或提交；T41 重试复用同一 timeline 条目 | `test_corrupted_plan_falls_back_to_order_without_extra_charge_or_model` |
| 教材结构变更 | 新快照/新计划版本；旧课次继续固定旧 `version_id` 与旧段标题；新学生开课取新版本 | `test_source_change_refreshes_new_lesson_keeps_old_segment_and_rollback_reuses_version` |
| 规则/素材/语言变更 | 复用键不同 -> 新版本；重复输入命中旧版本不重建；回退输入提升旧版本 | `test_plan_key_inputs_hit_new_versions_and_rollback` |
| 服务重启/断线恢复 | 同一 `lesson_session` 固定 `plan_version_id`、timeline 与段进度保留；续跑后继续原段落，计划版本行数仍为 1、扣费仍为 1 次 | `test_restart_resume_keeps_plan_version_and_progress`、API T41 重试用例 |
| 两人共享/进度隔离 | 两学生课次绑定同一 `plan_version_id`，计划行 1 条；各自 timeline/进度/证据独立（`kp_progress` / `answer` 按学生隔离） | `test_two_students_share_plan_with_isolated_progress_and_zero_model_planning` |
| 并发首建 | 4 线程同键并发：1 行版本、1 次构建、全部返回同 `version_id` | `test_concurrent_first_build_creates_one_version_and_builds_once` |
| 旧库 schema 升级 | raw `db/schema.sql` 旧库执行 `ensure_plan_schema` 幂等新增表/列，既有 `lesson_session` 行字段不变、`plan_version_id` 为 NULL | `test_ensure_plan_schema_upgrades_old_schema_without_touching_rows` |
| 撤审题 | prepare 后撤审练习/例题不再被投放；全部撤审时安全进入原有下一步，不产生新作答 | `test_withdrawn_item_is_not_served_after_prepare`、`test_example_withdrawn_after_prepare_is_not_served` |
| 两科临时库 | 物理 `seed_ch23` 与数学 `stage_course` 各生成独立版本与当前快照；数学开课走版本化计划 | `test_maths_staged_course_gets_its_own_versioned_plan`（本地 V3 快照用例）、`tests/test_course_import.py` |

## 6. 首验运行说明（T48、T49 同一提交）

- **同一代码提交**：T43.3 实现提交为 `0f3cd87`（归档/日志提交不改代码，可视为同一代码树）。T48 化学平衡与 T49 长度、面积与体积首验须在该提交、同一配置（默认 `AIT_PLAN_LANGUAGE=en`，不覆盖规则/素材版本，不启用模型辅助分组 T43.4）下，用两份**全新临时库**分别按正常导入流程完成；先冻结两份首验报告，再修复共性缺陷。
- **样本摘要核对**：T48 `data/source/new-book/Chem/chemical_equilibrium.html` = `f5cf52b0084eb6c9730a79531e429dba75e441862bb1bc8e69bbcc4dca72795a`；T49 `data/source/new-book/Maths/3. length_area_volume.html` = `1c25e4d55f3acecfa628a0f724c9d41fe430d6afae9dab771bad5b956ffca241`（与对应 PRD 一致）。首验不得修改原教材或为通过而写章节特例。
- **记录字段**：源路径/摘要、导入阶段与结果、`source_structure_snapshot` 的 `id/source_sha256/structure_sha256`、`lesson_plan_version` 的 `id/plan_key/rules_version/asset_version/language`、课次 `plan_version_id`、`lesson.plan.mode/capability`、分段数与各段标题/主块数、覆盖报告与题目审核结果、异常/回退原因与耗时；缺导出或映射时保留失败阶段与原因，不自动发布。
- **复现检查**：

```sh
# 版本化检查（临时库）
.venv/bin/python -m unittest tests.test_plan_reuse -v
.venv/bin/python -m unittest tests.test_lesson_plan tests.test_source_units -v
.venv/bin/python -m unittest discover -s tests
.venv/bin/python -m app.eval
.venv/bin/python scripts/reliability_drills.py

# 检查某章当前快照与计划版本（把 <db> 换成隔离临时库）
sqlite3 <db> "SELECT id, source_sha256, structure_sha256, is_current FROM source_structure_snapshot WHERE chapter_id=<cid>;"
sqlite3 <db> "SELECT id, plan_key, rules_version, asset_version, language, is_current FROM lesson_plan_version WHERE chapter_id=<cid>;"
sqlite3 <db> "SELECT id, student_id, plan_version_id, plan_limited FROM lesson_session ORDER BY id;"
```

## 7. 本次验证结果

- 定向：`tests/test_plan_reuse.py` 11 项、`tests/test_lesson_plan.py` 20 项、`tests/test_source_units.py` 12 项通过（本地 V3 快照用例已执行，未跳过）。
- 全量：`unittest discover -s tests` 540 项通过。
- 离线评测：`app.eval` 33/33 通过，418 断言，无网络/真实模型调用。
- T8 可靠性演练：`kill`、`timeout`、`cost_cap` 全部 PASS（planner 兼容路径显式保留）。
- 前端：`npm run lint`（5 个既有 warning，无新增 error）与 `npm run build` 通过（仅类型可选字段与文档变更，未改页面/组件）。
- 未修改 `data/ch23_legacy.sqlite`、`.idea/` 等无关工作区内容；T48/T49 独立验收教材未用于本任务开发调优，仅在本文件记录首验步骤。
