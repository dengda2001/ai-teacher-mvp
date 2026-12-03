# M1 任务拆解 · 教学内核

> v0.1 · 2026-12-03
> 目标：**LangGraph 主图 + 真 LLM + context + eval + middleware + 40 分钟时间盒；ch23 单章跑通。**
> 配套：`docs/architecture.md`、`docs/prd.md`

## 0. M1 目标与非目标

### 目标

- 一条命令起服务；学生可开始一节 40 分钟课、走完 ch23、到点/中断后可续。
- 教学图跑在 LangGraph 上；转移是确定性代码；LLM 只负责讲解/反馈。
- 真 LLM + LLM Gateway（重试/超时/降级/成本/trace/prompt 版本）。
- Context 管理 v1：外部状态、context pack、token 预算、按需检索。
- 一条命令跑 20–30 case，出 pass rate + 成本/延迟；有基线。
- 4 个流程测试 + 掌握度修复（首次作答/周期/最少证据/passed-abandoned）。

### 非目标（M1 不做）

- 真实支付/Stripe/VAT/退款（用 mock entitlement）。
- 内容生成流水线/审核工作台（只导入现有 ch23）。
- 老师带班 UI（只保留最小状态查询）。
- 多租户 UI/RLS、多学科、移动端、RAG/向量库。

## 1. 数据结构：M1 要定吗？

**要定核心契约，不要一次建全平台表。** 数据模型是最难改的；M1 只实现用到的部分，其余留形状。

### 必须定（M1 实现）

| 实体 | 关键字段 | 为什么现在定 |
|---|---|---|
| `tenant` / `user` / `role` | tenant_id、role | 后面加租户不返工 |
| `subject` / `chapter` / `knowledge_point` | subject_id、ordinal、anchor | 单章也要正确建模 |
| `lesson_product` | duration_s=2400、max_chapters=1、price | 40 分钟课的产品定义 |
| `entitlement` | student_id、product_id、kind=trial/single、status | 试听/单节的最小闭环（mock） |
| `lesson_session` | student_id、product_id、started_at、ends_at、time_budget_s、status | 时间盒、续学、审计 |
| `progress` | student_id、chapter_id、kp_id、status=pending/current/passed/abandoned | 掌握/进度唯一事实源 |
| `item` / `item_version` | chapter_id、kp_id、item_type、answer_spec、difficulty、media、status、version | 题库契约；M1 导入现有题为 v1 |
| `answer` | student_id、item_version_id、cycle、attempt_no、submitted、correct、source | 首次作答/周期/mastery 的前提 |
| `mastery` | student_id、kp_id、level、evidence_n、updated_at | 掌握度 |
| `session` / `turn` | lesson_session_id、seq、phase、state | 与 LangGraph checkpoint 对齐 |
| `eval_case` / `eval_run` / `eval_result` | case、grader、metric、cost/latency | eval harness |
| `event` | student_id、name、props、ts | 试听/购买/课次/留存 |

### 只定形状（M1 不实现）

| 实体 | 说明 |
|---|---|
| `purchase` / `refund` | mock entitlement 即可；M2 接 Stripe |
| `class` / `enrollment` | 老师带班；M2/M3 |
| `item_review` | 内容流水线；M2 |
| `item_usage` / `item_stats` | 题目质量；M2 |

### M1 不碰

完整 billing/VAT、RLS、向量库、教师 marketplace、多学科配置、移动端。

### 硬规则

- schema 写成 `db/schema.sql` + `docs/contracts.md`；**你定，不让 agent 定**。
- domain 层不 import LangGraph/DeepAgents；用 repository 接口。
- 一题一版本；`answer` 指向 `item_version_id`。
- 所有领域表带 `tenant_id`（M1 单租户也带）。

## 2. 任务表

> 估算是净工作时间；按工作日 1–1.5h 折算。总估算约 60–70h，偏紧。

| ID | 任务 | 交付物 | 验收 | 估算 | 依赖 |
|---|---|---|---|---:|---|
| M1.0 | 基线 | git 基线提交；分支/PR 约定 | 干净树、baseline tag | 2h | — |
| M1.1 | 契约与 schema | `db/schema.sql`、`docs/contracts.md`、`domain/` 接口 | schema review；domain 无框架依赖 | 6h | M1.0 |
| M1.2 | ch23 导入 | `python -m app.seed ch23` | 10 KP / 14 题 / 8 例题 / 4 图示；幂等 | 4h | M1.1 |
| M1.3 | LangGraph 骨架（Stub） | `runtime/langgraph/graph.py`；节点/边/checkpoint/interrupt | 走通一章；4 个转移测试；resume | 10h | M1.2 |
| M1.4 | 真 LLM + Gateway | `llm/gateway.py`；结构化输出；middleware | 真讲解；trace 有 token/成本/延迟；超时降级 | 10h | M1.3 |
| M1.5 | Context v1 | `context/pack.py`；压缩/预算/按需检索 | 同节点 token 下降；无全章塞入；有记录 | 6h | M1.4 |
| M1.6 | Eval harness | `python -m app.eval`；20–30 case；基线 | pass rate + 成本/延迟；回归 diff | 10h | M1.5 |
| M1.7 | 最小学生端 | 复用 React；计时器/续学/图片题 | 试听→上课→到点→续学；零 console error | 8h | M1.3 |
| M1.8 | CI/Docker/staging | Compose；CI；eval gate；staging | CI 绿；staging URL；eval gate | 6h | M1.6 |
| M1.9 | 报告/文档 | M1 报告；更新 architecture/prd | 一页结论 + 3 分钟讲法 | 2h | M1.8 |

## 3. 顺序与依赖

```text
M1.0 基线
  → M1.1 契约/schema
  → M1.2 导入
  → M1.3 图骨架（Stub）
      ├→ M1.4 真 LLM
      │    → M1.5 Context
      │         → M1.6 Eval
      │              → M1.8 CI/staging
      └→ M1.7 前端（可与 M1.4 并行）
  → M1.9 报告
```

**关键路径**：M1.1 → M1.3 → M1.4 → M1.5 → M1.6。前端/部署可并行或后置。

## 4. DoD（M1 完成）

- [ ] 学生可开始一节 40 分钟课，走完 ch23；到点 checkpoint；中断后可续。
- [ ] 教学图在 LangGraph 上；转移是代码；LLM 只出内容。
- [ ] 真 LLM 讲解 + 反馈；trace 有 token/成本/延迟；超时降级。
- [ ] context pack 生效；无全章塞入；token/延迟表。
- [ ] `python -m app.eval` 出 pass rate + 成本/延迟；基线冻结。
- [ ] 4 个流程测试 + mastery 首次作答/周期/passed-abandoned。
- [ ] 试听/购买(mock)/课次事件落库。
- [ ] staging URL + CI 绿。
- [ ] 一页报告：做了什么、数字、下一步。

## 5. 砍线（时间不够时）

1. **先砍 M1.7 前端**：复用现有 React，只做到能演示。
2. **再砍 M1.8 部署**：staging 推到产假窗口；本地 Docker 先跑。
3. **保 M1.1 / M1.3 / M1.4 / M1.5 / M1.6**：这是你的学习目标和面试资产。
4. **不要砍 M1.1**：schema 定错，后面全量重写。

## 6. 风险

| 风险 | 缓解 |
|---|---|
| LangGraph 学习曲线吃掉 2 周 | 先包现有 `loop.py` 为节点；只做主图，不做复杂 subgraph |
| 40 分钟时间盒体验割裂 | 课前列目标；到点 checkpoint；下一节续 |
| 真 LLM 成本/延迟不可控 | 模型路由/缓存/预算；先小样本 |
| eval 变成“跑通”而非“能失败” | 必须含反例/坏例；基线可回归 |
| schema 过度设计 | 只建 M1 用到的表；其余留形状 |
| agent 生成的数据模型跑偏 | schema/contracts 你写；agent 只按规格生成 |
