# M1a 任务拆解 · 教学内核

> v0.3 · 2026-12-03
> 目标：**2027-02-01 前拿到一个可公开展示的教学内核：LangGraph + 真 LLM + context + eval + middleware + 40 分钟时间盒；ch23 跑通。**
> M1b（产品外壳）挪产假/M2；产假不能当唯一依赖。
> 配套：`docs/architecture.md`、`docs/prd.md`、`docs/contracts.md`、`db/schema.sql`。

## 0. M1a 目标与非目标

### 目标

- 一条命令起服务；学生可开始一节 40 分钟课、覆盖 ≥3 KP、到点/中断后可续。
- 教学图跑在 LangGraph 上；转移是确定性代码；LLM 只负责讲解/反馈。
- 真 LLM + 最小 LLM Gateway（重试/超时/降级/成本/trace）。
- Context 管理 v1：外部状态、context pack、token 预算、按需检索。
- LangSmith + `evals/cases/*.yaml`：eval v0 第 1 周（5 条），第 5 周 20–30 条。
- 4 个流程测试 + 掌握度修复（首次作答/cycle/partial=wrong/passed-abandoned）。
- 输入：numeric（多字段）/ short_text；mc M2。
- 出口：公开 repo + `make eval` 数字 + 3 分钟录屏 + 一页报告。

### 非目标（M1a 不做）

- admin 控制台、现金课时 UI、staging、multi_part。
- DeepAgents、内容流水线、审核工作台、试听/复购/留存看板。
- 多租户 UI、多学科、移动端、RAG/向量库、真实学生数据。

## 1. 数据结构（17 表 + 1 视图）

> 完整 DDL：`db/schema.sql`；枚举/规则：`docs/contracts.md`。

| 域 | 表 |
|---|---|
| 身份/租户 | `tenant` `app_user` |
| 课程 | `subject` `chapter` `knowledge_point` |
| 内容 | `lesson_block` `equation` `visual` |
| 题库 | `item` `item_version`（`is_current`） |
| 课时/交易 | `lesson_product` `lesson_session` `credit_txn` |
| 学习 | `kp_progress`（progress+mastery 合并）`answer` |
| 记忆 | `student_memory`（misconception/preference/strategy_effect/lesson_summary/goal） |
| 分析 | `event` |
| 视图 | `v_chapter_progress` |

**M1a 实现用到**：ch23 seed、`lesson_session`、`credit_txn`（CLI）、`kp_progress`、`answer`、`item`/`item_version`、`student_memory`（最小版）、`event`。

**M2 再加**：`enrollment`（整章重学）、`kp_prerequisite`、`consent`、`audit_log`、`strategy_effect`、`item_media`/`asset`、章节 checkpoint、线上支付。

**不建**：`eval_*` 表（LangSmith + YAML）、`session/turn`（checkpoint + event）、独立 `mastery`。

### 已应用的 P1 schema 修正

- `lesson_session.chapter_id` NOT NULL；active unique 才可靠。
- `kp_progress` 单 current：`ux_kp_current(student_id, chapter_id) WHERE status=1`。
- `answer` 去重：`UNIQUE(student_id, item_version_id, cycle, attempt_no)`。
- `v_chapter_progress.avg_level` 只算 `evidence_n > 0`。
- 同一课次只能扣一次：`ux_credit_txn_lesson`。
- seed 按 KP 可用题量设 `threshold/min_evidence`，并跑可达性测试。
- 约束验证：schema 加载 + 6 组负向测试通过。

## 2. 每周交付物（每周一个能看见的终点）

| 周 | 日期 | 交付物 | 说明 |
|---|---|---|---|
| W0 | 12-03/04 | `tests/test_schema.py` + 对账算法 | ✅ 补 M1.1 证据 |
| W1 | 12-07/11 | **eval v0**：5 条 case 在现有 FSM 上出 pass rate | 先建反馈回路 |
| W2 | 12-14/18 | LangGraph stub 跑通 ≥3 KP + END/interrupt spike + trace | seed 拆到 W1；1h 第一切片 |
| W3 | 12-21/25 | 真 LLM 讲解 + token/成本/延迟 trace | 圣诞周 50% 产能 |
| W4 | 12-28/01 | context pack + 压缩；同节点 before/after token 表 | 元旦周 50% 产能 |
| W5 | 01-04/08 | **eval v1**：20–30 case + 基线冻结 | 核心作品集数字 |
| W6 | 01-11/15 | tool 切片 + 改一版 prompt/strategy + 回归 diff 表；4 个流程测试 | 证明能失败/能回归 |
| W7 | 01-18/22 | 多字段 numeric UI + reliability drill + 本地 3 分钟 demo | 生产可靠性证据 |
| W8 | 01-25/29 | 公开 repo + README 数字 + 录屏 + 本地 Docker | 作品集最小包 |
| W9 | 02-01 | buffer + 一页报告；不加新范围 | 预产期留缓冲 |

> 每周交付物必须“能跑/能看/有数字”，不是“读完了文档”。

## 3. 任务表（M1a）

> 现实可用 35–50h；按多值输入 + tool 切片 + memory v0，M1a 约 58–78h，缺口 20–30h。要么砍到 M1b/M2，要么接受延期。

| ID | 任务 | 交付物 | 验收 | 估算 | 状态 |
|---|---|---|---|---:|---|
| M1.0 | 基线 | git 基线提交 | 干净树 | 2h | ✅ |
| M1.1 | schema/contracts | `db/schema.sql`、`docs/contracts.md` | 17 表 + 1 视图；DDL/约束通过 | 6h | ✅ |
| M1.1b | schema 测试 | `tests/test_schema.py` | 表/视图/CHECK/partial unique；15 tests | 3h | ✅ |
| M1.2 | ch23 seed/migration | `python -m app.seed ch23` | `lesson_struct.json` 58 blocks；10 KP/14 题/8 例题/4 图示；按 KP 设阈值 + 可达性测试；grid/rcd explanation_only；多值 numeric answer_spec；幂等 | 7–9h | W1–W2 |
| M1.3 | LangGraph 骨架（Stub） | `runtime/langgraph/graph.py` | 走通 ≥3 KP；4 个转移测试；resume；begin 不扣费 | 10–14h | W2 |
| M1.3b | END/interrupt spike | 1h spike | `invoke→END→同 thread invoke`、stale interrupt、resume；结论写入 docs | 1h | W2 |
| M1.3c | memory v0 | `prepare` 读 memory_pack；`summary` 写 lesson_summary/strategy_effect/misconception | 下节能读到；不存原始聊天/PII | 3–5h | W2/W4 |
| M1.4 | 真 LLM + 最小 Gateway | `llm/gateway.py` | 真讲解；trace token/成本/延迟；超时降级 | 8–10h | W3 |
| M1.4b | tool 切片 | `explain` 内 `lookup_formula` + `max_steps=2` | schema/grounding/fallback；5 条工具选择 eval；plain vs tool A/B | 4–6h | W4/W6 |
| M1.5 | Context v1 | `context/pack.py` | 同节点 token 下降；无全章塞入；压缩/摘要 | 4–6h | W4 |
| M1.6 | Eval | LangSmith + `evals/cases/*.yaml` + `python -m app.eval` | eval v0 W1；eval v1 20–30 case；多值/超时/judge/resume/tool/memory/followup case | 8–10h | W1/W5 |
| M1.7 | 前端多值输入 | numeric 多字段 + short_text + 计时/续学 | 多字段提交/判分；刷新续学 | 6–8h | W6–W7 |
| M1.8 | reliability drill | kill→resume、timeout→降级、成本上限 | 3 个数字；本地 demo | 3–5h | W7 |
| M1.9 | 作品集 | 公开 repo + README 数字 + 3 分钟录屏 + Docker | 一条命令可跑；有数字 | 3h | W8 |
| M1.10 | 报告 | 一页结论 + 3 分钟讲法 | 能讲清取舍与数字 | 2h | W9 |

**M1b（产假/M2）**：admin 控制台、现金课时 UI、staging、multi_part、内容流水线、DeepAgents、RAG、学习增益 pre/post、tool-calling、完整 `student_memory` + `MemoryExtractor` + MemoryRead/Write middleware。

## 4. DoD（M1a 完成）

- [ ] 学生可开始一节 40 分钟课，**覆盖 ≥3 KP**；到点 checkpoint；下一节可续。
- [ ] 教学图在 LangGraph 上；转移是代码；LLM 只出内容。
- [ ] 真 LLM 讲解 + 反馈；trace 有 token/成本/延迟；超时降级。
- [ ] context pack 生效；无全章塞入；token/延迟表。
- [ ] LangSmith + `evals/cases/*.yaml` 出 pass rate + 成本/延迟；基线冻结。
- [ ] 4 个流程测试 + 掌握度首次作答/cycle/partial=wrong/passed-abandoned。
- [ ] `v_chapter_progress` 正确；required KP coverage 可查；**seed 阈值可达性测试通过**。
- [ ] 多值 numeric 可提交/逐字段判分；partial 按 wrong 计 mastery。
- [ ] tool 切片 5 条工具选择 eval；groundedness/fallback 有数字。
- [ ] W2 END/interrupt spike 结论写入 docs；不行已切 per-lesson thread。
- [ ] memory v0：`prepare` 读到 lesson_summary/strategy_effect/misconception；`summary` 写；不存原始聊天/PII。
- [ ] 学生可随时提问；作答前不泄漏答案；feedback 后能讲错因。
- [x] `tests/test_schema.py` 覆盖 17 表 + 1 视图 + 关键约束（15 tests）。
- [x] 对账算法写入 `contracts.md`：`submission_id` 服务端派生 + 从 `answer` 重算。
- [ ] 故障测试：kill between checkpoint and DB（M1.3 实现）。
- [ ] reliability drill 3 个数字；课时 CLI 可加/查/退。
- [ ] 公开 repo + 3 分钟录屏 + README 数字；CI 绿。

## 5. 砍线（时间不够时）

1. **先砍 M1.9 的 Docker**：保留 README + 录屏 + 本地跑；Docker 后置。
2. **再砍 M1.5 的压缩**：保留 context pack + 按需检索；摘要后置。
3. **时间不够时，M1.4b tool 切片挪 M2**：叙事降级为 workflow runtime。
4. **不砍 M1.1b / M1.3 / M1.4 / M1.6**：schema 测试、图、真 LLM、eval 是核心。
5. **eval 永远不砍**：它是作品集和“能失败”的证明。
6. **不碰 M1b**：admin/cash UI/staging/multi_part 一律后置。

## 6. 风险

| 风险 | 缓解 |
|---|---|
| 9 周时间不足 | M1a 只保内核；每周一个交付物；砍 M1b |
| LangGraph 学习曲线 | 1h 第一切片；只做主图；读 checkpoint/interrupt 源码 |
| 旧库→新库迁移 | 按 6–8h 重估；先 seed 再重接 loop/web |
| checkpoint 双写漂移 | 服务端 `submission_id` + 从 answer 重算 + 故障测试 |
| 真 LLM 成本/延迟 | 最小 gateway；预算；先小样本 |
| eval 变成“跑通” | 含反例/坏例；基线可回归 |
| 动力 | 每周一个能看见的 demo；周复盘 30 分钟 |
| 合规 | M1a 只用合成/成人数据；真实数据 gate 在 P2 |
| agent 生成代码跑偏 | schema/contracts 自己写；限制前端范围；每个 diff 有测试 |

## 7. explain_agent（M2）

- 外层图：`prepare → explain_segment → ask_check → grade → decide`。
- `explain_agent` 是内层子图：`model → tools? → model → finalize`。
- 工具只读：`get_kp_context` / `lookup_formula` / `get_example` / `get_visual` / `get_student_state` / `get_prerequisite`。
- `max_steps=3–5`；schema：`{strategy, explanation, source_refs, visual_ids, check_question?}`。
- grounding 检查；失败重试一次，再 fallback 到确定性讲解。
- eval：工具选择正确率、groundedness、strategy 多样性、fallback 率、步数/延迟/成本。
- 需要 section↔item 映射（M2）；M1a 先按 KP 出题。

## 8. M1b / M2 backlog

- admin 控制台、现金课时 UI、staging。
- 内容流水线 + 审核队列（DeepAgents 子 agent）。
- multi_part、symbolic、带图题/画图。
- 完整 `student_memory` + extractor + MemoryRead/Write middleware + 管理员确认。
- 学习增益 pre/post + 对照班。
- RAG/检索 eval、tool-calling loop + 工具选择 eval。
- 负载/故障演练、公开 URL、试听/复购/留存看板。
