# M1 任务拆解 · 教学内核

> v0.2 · 2026-12-03
> 目标：**LangGraph 主图 + 真 LLM + context + eval（LangSmith + YAML）+ middleware + 40 分钟时间盒；ch23 跑通。**
> 配套：`docs/architecture.md`、`docs/prd.md`、`docs/contracts.md`、`db/schema.sql`

## 0. M1 目标与非目标

### 目标

- 一条命令起服务；学生可开始一节 40 分钟课、走完 ch23、到点/中断后可续。
- 教学图跑在 LangGraph 上；转移是确定性代码；LLM 只负责讲解/反馈。
- 真 LLM + LLM Gateway（重试/超时/降级/成本/trace/prompt 版本）。
- Context 管理 v1：外部状态、context pack、token 预算、按需检索。
- LangSmith + `evals/cases/*.yaml`：一条命令跑 20–30 case，出 pass rate + 成本/延迟。
- 4 个流程测试 + 掌握度修复（首次作答/cycle/partial=wrong/passed-abandoned）。
- 输入：numeric / mc / short_text / multi_part。

### 非目标（M1 不做）

- 线上支付/Stripe/VAT/退款（现金 + 管理员录入课时）。
- 内容生成流水线/审核工作台（只导入现有 ch23）。
- 多管理员/多租户 UI、多学科、移动端、RAG/向量库。
- symbolic 公式编辑器、带图题/画图（M2）。

## 1. 数据结构：16 表 + 1 视图（已定）

> 完整 DDL：`db/schema.sql`；枚举/规则：`docs/contracts.md`。

| 域 | 表 |
|---|---|
| 身份/租户 | `tenant` `app_user` |
| 课程 | `subject` `chapter` `knowledge_point` |
| 内容 | `lesson_block` `equation` `visual` |
| 题库 | `item` `item_version`（`is_current`） |
| 课时/交易 | `lesson_product` `lesson_session` `credit_txn` |
| 学习 | `kp_progress`（progress+mastery 合并）`answer` |
| 分析 | `event` |
| 视图 | `v_chapter_progress` |

**M2 再加**：`enrollment`（整章重学）、`kp_prerequisite`、`consent`、`audit_log`、`strategy_effect`、`item_media`/`asset`、章节 checkpoint、线上支付。

**不建**：`eval_case/eval_run/eval_result`（用 LangSmith + YAML）、`session/turn`（用 checkpoint + event）、独立 `mastery`。

## 2. 任务表

> 估算是净工作时间；按工作日 1–1.5h 折算。总估算约 55–65h。

| ID | 任务 | 交付物 | 验收 | 估算 | 状态 |
|---|---|---|---|---:|---|
| M1.0 | 基线 | git 基线提交 | 干净树、baseline | 2h | ✅ |
| M1.1 | 契约与 schema | `db/schema.sql`、`docs/contracts.md` | 16 表 + 1 视图；SQLite 加载/约束测试通过 | 6h | ✅ |
| M1.2 | ch23 seed | `python -m app.seed ch23` | 10 KP / 14 题 / 8 例题 / 4 图示；为所有 KP 建 `kp_progress`；幂等 | 4h | 下一步 |
| M1.3 | LangGraph 骨架（Stub） | `runtime/langgraph/graph.py`；start_lesson/节点/边/checkpoint/interrupt | 走通一章；4 个转移测试；resume | 10h | |
| M1.4 | 真 LLM + Gateway | `llm/gateway.py`；结构化输出；middleware | 真讲解；trace 有 token/成本/延迟；超时降级 | 10h | |
| M1.5 | Context v1 | `context/pack.py`；压缩/预算/按需检索 | 同节点 token 下降；无全章塞入 | 6h | |
| M1.6 | Eval | LangSmith + `evals/cases/*.yaml` + `python -m app.eval` | pass rate + 成本/延迟；回归 diff | 8h | |
| M1.7 | 学生端 + 管理端最小 | 输入控件（numeric/mc/short_text/multi_part）、计时/续学、现金课时录入 | 试听→上课→到点→续学；余额可查 | 10h | |
| M1.8 | CI/Docker/staging | Compose；CI；eval gate；staging | CI 绿；staging URL；eval gate | 6h | |
| M1.9 | 报告/文档 | M1 报告；docs 同步 | 一页结论 + 3 分钟讲法 | 2h | |

## 3. 顺序与依赖

```text
M1.0 基线 ✅
  → M1.1 契约/schema ✅
  → M1.2 seed
  → M1.3 图骨架（Stub）
      ├→ M1.4 真 LLM
      │    → M1.5 Context
      │         → M1.6 Eval
      │              → M1.8 CI/staging
      └→ M1.7 前端（可与 M1.4 并行）
  → M1.9 报告
```

**关键路径**：M1.1 → M1.3 → M1.4 → M1.5 → M1.6。

## 4. DoD（M1 完成）

- [ ] 学生可开始一节 40 分钟课，走完 ch23；到点 checkpoint；中断后可续。
- [ ] 教学图在 LangGraph 上；转移是代码；LLM 只出内容。
- [ ] 真 LLM 讲解 + 反馈；trace 有 token/成本/延迟；超时降级。
- [ ] context pack 生效；无全章塞入；token/延迟表。
- [ ] LangSmith + `evals/cases/*.yaml` 出 pass rate + 成本/延迟；基线冻结。
- [ ] 4 个流程测试 + 掌握度首次作答/cycle/partial=wrong/passed-abandoned。
- [ ] `v_chapter_progress` 正确；required KP coverage 可查。
- [ ] 试听/课时/课次事件落库；余额 = 账本 SUM。
- [ ] staging URL + CI 绿。
- [ ] 一页报告：做了什么、数字、下一步。

## 5. 砍线（时间不够时）

1. **先砍 M1.7 前端**：复用现有 React，只做到能演示。
2. **再砍 M1.8 部署**：staging 推到产假窗口；本地 Docker 先跑。
3. **保 M1.1 / M1.3 / M1.4 / M1.5 / M1.6**：学习目标和面试资产。
4. **不要砍 M1.1**：schema 定错，后面全量重写。

## 6. 风险

| 风险 | 缓解 |
|---|---|
| LangGraph 学习曲线吃掉 2 周 | 先包现有 `loop.py` 为节点；只做主图 |
| 40 分钟时间盒体验割裂 | 课前列目标；到点 checkpoint；下一节续 |
| 真 LLM 成本/延迟不可控 | 模型路由/缓存/预算；先小样本 |
| eval 变成“跑通”而非“能失败” | 必须含反例/坏例；基线可回归 |
| checkpoint 漂移 | checkpoint 主 + kp_progress 投影 + state_version 对账 |
| schema 过度设计 | M1 只建 16 表；enrollment/checkpoint 表 M2 |
| agent 生成的数据模型跑偏 | schema/contracts 自己写；agent 只按规格生成 |
| 现金课时错录 | 账本不可变 + 收据号 + 管理员审计 |
