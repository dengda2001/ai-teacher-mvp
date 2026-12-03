# AI Teacher Platform · 技术架构

> v0.2 · 2026-12-03
> 状态：**目标架构草案**。MVP 边界见 §14。
> 基线：当前 `ai-teacher-mvp`（单章、确定性 FSM、SQLite、React、StubTeacher）。

## 0. 一句话

只做**爱尔兰 Leaving Cert**。学生在 Web 端登录，按**免费试听 + 单节购买**上课；一节课固定 **40 分钟、最多一章**；AI 按知识点与学情做定制化教学。老师登录后**带班看学情**并审核生成题目。内容由离线流水线「生成 → 确定性校验 → 评估 agent → 老师审核 → 入库」供给。教学主循环是**确定性状态机 + LLM 内容生成**。

## 1. 目标与非目标

### 目标

- 只做**爱尔兰 Leaving Cert**（16–18 岁）；demo 先做 Physics ch23 一章，之后扩到 Physics / Maths / Chemistry 全量。
- 学生：**免费试听 + 单节购买**；一节课 **40 分钟、最多一章**；讲解随学情变化；支持图片/动画题；可中断续学。
- 老师：**带班看学情**（班级/学生进度、薄弱点、作答历史）+ **审核生成题目**。
- 内容：多学科题库；题目有来源、版本、审核记录。
- 指标：**试听→付费转化、首课完成、复购、留存**；学习增益为护栏。
- 合规：GDPR / EU AI Act（K-12 high-risk）、支付/VAT 可落地。

### 非目标（MVP）

- 模型训练/微调。
- 完整 LMS（排课、考勤、成绩单、家长端）。
- 原生 App（先响应式 Web）。
- 订阅/课包（MVP 只做试听 + 单节）。
- 教师 marketplace（老师不卖课，只带班/审题）。
- 非 Leaving Cert 学段/科目。
- 多语言 UI（先英文教材 + 管理端中文/英文，待定）。
- 未完成 DPIA/同意前的真实学生数据。

## 2. 架构原则

1. **确定性控制面，LLM 只做内容**：节点转移、掌握判定、策略选择是代码；LLM 负责讲解/题目/反馈。
2. **领域状态外置**：学生、掌握、作答、题库在 DB；LLM 通过工具读写，不“记住”学生。
3. **框架在边缘，核心可移植**：teaching core 不 import LangGraph / DeepAgents；adapter 隔离。
4. **Eval 优先**：没有 eval 的 LLM 功能不上线。
5. **人在环上**：生成题必须老师审核；关键决策可审计。
6. **结构化检索优先**：先 DB / 知识点树，向量检索是补充。
7. **多租户从数据模型开始**：即使 MVP 单租户，表上留 `tenant_id`。
8. **一题一版本**：审核通过的题目不可原地修改，编辑生成新版本。

## 3. 系统上下文

```text
Student (web)                 Teacher (web)
     │                             │
     └────── BFF / API Gateway (auth, tenancy, rate limit, SSE) ──────┐
                                                                       │
   ┌──────────────────────┬─────────────────────────┬─────────────────┴─────┐
   │ Teaching Runtime     │ Content Pipeline        │ Analytics / Eval      │
   │ LangGraph            │ DeepAgents subagents    │ events, retention,    │
   │ + deterministic core │ + validators + review   │ learning gain         │
   └──────────┬───────────┴────────────┬────────────┴───────────┬───────────┘
              │                        │                        │
        [Postgres]              [Object Store]            [Queue / Redis]
              │                        │                        │
        [LLM Gateway] ── providers ── [Observability: OTel / LangSmith]
        [Billing] ── Stripe / VAT / entitlement
```

外部系统：LLM provider、Stripe（支付/VAT）、对象存储、邮件/通知、学校 LMS（后续）、OIDC/SSO。

## 4. 分层与组件

| 层 | 组件 | 职责 |
|---|---|---|
| Client | Student App、Teacher Console | 教学界面、图片/动画、作答、学情、审核队列；SSE 流式 |
| API/BFF | FastAPI | auth、tenant、RBAC、rate limit、错误契约、SSE |
| Domain | curriculum / student model / mastery / sessions / items / review / billing / analytics | 纯 Python，无框架依赖 |
| Teaching Runtime | LangGraph | 教学图、checkpoint、interrupt、subgraph、streaming、时间预算 |
| Content Pipeline | generator / evaluator / review | 离线/异步；DeepAgents 做子 agent；人工审核 |
| LLM Gateway | middleware | 路由、重试、超时、降级、成本、trace、guardrail |
| Billing | Stripe + entitlement | 试听、单节、退款、VAT/发票、对账 |
| Data | Postgres、Object Store、Redis、Queue | 领域数据、媒体、缓存、异步任务 |
| Observability | OTel、logs、metrics、LangSmith（可选） | trace、成本、延迟、失败分类 |

### 4.1 为什么是 LangGraph（而不是 LangChain / DeepAgents）

定制化教学的难点不是“让 LLM 讲得不一样”，而是**有状态、可诊断、可验证的闭环**：

- LangGraph 让状态、条件边、checkpoint、interrupt、subgraph 显式化；教学决策可审计、可复现。
- LangChain 是工具箱：模型、工具、结构化输出、RAG、middleware。放在节点内部用，不驱动教学主循环。
- DeepAgents 是开放式任务的成品脚手架：planning / subagents / filesystem。适合出题/评估子 agent，不适合确定性教学主链路。

## 5. 数据模型

### 5.1 核心实体

| 域 | 实体 | 关键字段 |
|---|---|---|
| 租户/身份 | `tenant` `user` `role` `class` `enrollment` | tenant_id、role、班级/选课关系 |
| 课程 | `subject` `curriculum` `chapter` `knowledge_point` `kp_prerequisite` | subject_id、ordinal、anchor、DAG |
| 内容 | `lesson_block` `equation` `visual` | kp_id、kind、text/tex、asset path |
| 题库 | `item` `item_version` `item_option` `item_media` `item_review` `item_usage` `item_stats` | status、version、answer_type、answer_spec、difficulty、skill_tags、misconception、provenance |
| 交易 | `lesson_product` `trial` `purchase` `entitlement` `lesson_session` | 40 分钟/最多一章、试听、单节、时间预算、退款 |
| 学习 | `session` `turn` `answer` `mastery` `strategy_effect` `progress` | student_id、kp_id、cycle、attempt_no、passed/abandoned |
| 评测 | `eval_case` `eval_run` `eval_result` | task set、grader、metric、cost/latency |
| 运营 | `event` `consent` `audit_log` | retention 事件、同意、审计 |

### 5.2 关键决策

- **`item_version` 不可变**：审核通过后不可原地改；编辑生成新版本，旧版本 `superseded`。
- **`answer` 指向 `item_version`**：否则掌握度历史不可复现。
- **媒体走对象存储**：DB 只存 key/URL；题目图片与讲义图示分开建模（`item_media` vs `visual`）。
- **租户隔离**：所有领域表带 `tenant_id`；应用层过滤 +（后期）RLS。
- **掌握度**：per student × KP；只看每周期首次作答；最少证据数；Beta 后验；`progress.status` 区分 `passed / abandoned`。
- **课程 DAG**：`kp_prerequisite` 有结构；MVP 可线性，等真实痛点再启用。
- **一节课** = 40 分钟、最多一章；`lesson_session` 记录 `started_at / ends_at / time_budget_s`；到点 checkpoint 结束，下一节续。
- **付费** = 免费试听 + 单节购买；MVP 不做订阅/课包；退款策略待定。
- **老师** = 带班 + 审核；老师不是买家，不卖课。

### 5.3 学科无关的内容模型

- `item.item_type`：`numeric | symbolic | mc | short_text | multi_part`。
- `item.answer_spec`：机器判分 spec（数值 + 单位、符号表达式、MC 正确项、子题列表）。
- `item.media`：题干图片/动画引用。
- **validator 按 item_type / subject 注册**；没有 validator 的类型进入 `needs_human`，不计入自动掌握度。
- UI 按 item_type 注册渲染器；新增题型 = 新增 validator + renderer，不改主流程。

## 6. 教学运行时（LangGraph）

### 6.1 主图（40 分钟时间盒）

```text
START
  → load_context            # student, mastery, outline node, lesson, item bank
  → enter_node
  → explain                 # LLM；可流式
  → practice_gate           # 可选 interrupt：等学生点「开始练习」
  → select_item
  → ask_item                # interrupt：等学生作答/跳过
  → grade                   # rule grader + LLM judge（按 item_type 路由）
  → update_mastery          # 确定性：cycle / 首次作答 / 最小证据
  → decide                  # conditional edge，纯代码
      ├─ passed & evidence ≥ min → mark_passed → next_node
      ├─ 还有题 → select_item
      ├─ 还能重讲 → replan（带错答诊断）→ explain
      └─ 否则 → mark_abandoned → next_node
  → time_check              # remaining_s <= 0 → checkpoint + lesson_end
  → next_node
      ├─ 还有节点且时间够 → load_context
      └─ 没有/到点 → END
```

固定 40 分钟、最多一章：到点结束，不强行推进；下一节从 DB 恢复，不重复已过节点。

### 6.2 状态

**LangGraph state（执行态）**：

```text
session_id, lesson_session_id, student_id, tenant_id, subject_id, chapter_id,
seq, kp_id, phase, current_item_id, attempts, replans, cycle,
time_budget_s, remaining_s, strategy, context_pack, last_result, messages
```

**DB（领域态）**：`student`、`mastery`、`answer`、`progress`、`item`、`lesson_session`。

原则：图状态是“这次执行到哪”，DB 是“学生学到哪”；resume 时从 DB 重建图状态。不要两份真相。

### 6.3 关键节点边界

- **`load_context` 一个节点**：读 DB、拼 context pack；不要每个查询一个节点。
- **`explain`**：LLM；输入 = KP 材料 + 学生状态 + 策略；输出 = 讲解/图示引用。
- **`select_item`**：确定性选题（KP、难度、排除最近做过、≥N 道独立题）。
- **`ask_item`**：`interrupt()` 暂停；前端提交后 resume。
- **`grade`**：先规则判分，必要时 LLM judge；`needs_human` 不计分。
- **`decide`**：**纯代码**。LLM 只能选“讲法/题目”，不能改大纲顺序或跳过节点。
- **`update_mastery`**：确定性；规则见 §8。
- **`time_check`**：纯代码；到点结束，不调用 LLM。

### 6.4 工具

`get_student_state`、`get_kp_context`、`lookup_formula`、`select_item`、`record_answer`、`update_mastery`、`get_prerequisite`。

工具必须：schema 校验、权限检查、幂等、超时、审计。LLM 不能直接改 DB。

### 6.5 中断与恢复

- 学生输入：`ask_item` / `practice_gate` interrupt。
- 老师审核：独立图/队列，不与教学图混用。
- Checkpointer：PostgresSaver；`thread_id = lesson_session_id`。
- 恢复：从 checkpoint + DB 重建；重复请求用 `event_id` 幂等。
- 课时结束：`time_check` 到点 → checkpoint → `lesson_end`；下一节从 DB 恢复，不重复已过节点。

## 7. 内容流水线

### 7.0 现成语料（2026-12-03 实测）

| 学科 | 章 | 知识点 | 题 | 题型 |
|---|---:|---:|---:|---|
| Physics | 27 | 305 | 352 | numeric 226 / mixed 111 / text 15 |
| Maths | 18 | 253 | 316 | numeric 200 / symbolic 108 / mixed 5 / text 3 |
| Chemistry | 4 | 57 | 134 | mixed 101 / text 17 / numeric 16 |
| **合计** | **49** | **615** | **802** | — |

- 238 道例题、803 个图示/动画；资产 **872 个文件 / 14MB**（565 HTML、237 SVG、69 JS、1 MP4）。
- 判分：**550 题完全机械可判，217 partial，35 不可**；`answer_spec` 802/802。
- 覆盖不均：第 2–8 章有知识点/图示但 0 题；部分章有 42–60 题。需要「KP × 题量 × 题型」覆盖率表。
- **Demo 只做 Physics ch23**（10 KP / 14 题 / 8 例题 / 4 图示）；之后扩 Physics → Maths → Chemistry。
- 资产先一次性抽成 `corpus.sqlite + assets`；产品不重新解析 12–14MB 的源 HTML。

### 7.1 状态机

```text
draft → validated → evaluated → pending_review
                                   ├─ approve → approved → published → used → retired
                                   ├─ edit    → 新 version → evaluated
                                   └─ reject  → rejected
```

每次转移记录 `actor`、`timestamp`、`reason`、`version`。

### 7.2 三层验证

1. **确定性校验（便宜、客观）**：schema、重算答案、单位、MC 唯一正确、答案泄漏、去重、source grounding。
2. **评估 agent（对抗式）**：先独立解题，再对比；rubric 逐项（清晰度、可答性、超纲、干扰项、步骤、难度）；不同模型/prompt；结构化 verdict。
3. **老师审核（最终闸门）**：源文 + 题干 + 答案 + 步骤 + validator + evaluator + 相似题；approve / edit / reject + 原因。

### 7.3 生成器契约

```json
{
  "kp_id": "...",
  "item_type": "numeric",
  "stem": "...",
  "answer": "460",
  "unit": "W",
  "calculation": {
    "formula": "P = I * V",
    "inputs": {"I": {"value": 2.0, "unit": "A"}, "V": {"value": 230, "unit": "V"}},
    "result": {"value": 460, "unit": "W"}
  },
  "solution_steps": ["P = I × V", "P = 2.0 × 230", "P = 460 W"],
  "difficulty": 2,
  "skill_tags": ["apply_formula", "unit_consistency"],
  "misconception": "confusing power with energy",
  "source_refs": [{"anchor": "heat", "quote": "..."}],
  "media": []
}
```

生成器必须声明 `item_type` 和可校验 artifact；声明不了 → `needs_human`。

### 7.4 题库与运行时

- 只消费 `status='approved'`。
- 选题：KP + 难度 + 排除最近做过 + 每节点 ≥N 道独立题。
- 题目质量：`item_usage` 算 p-value、discrimination、exposure；坏题 retire。
- 共享策略：学科级公共题库 + 租户私有题库；审核权限按角色。

## 8. 学生模型与掌握度

### 8.1 显式状态

学生画像不交给 LLM 记忆；存在 DB，LLM 通过工具读写：

- 每 KP 掌握度、作答历史、错题、misconception 标签、提示使用、节奏。
- `strategy_effect`：哪种讲法对这个学生有效。
- `progress`：`pending / current / passed / abandoned`。

### 8.2 掌握度规则

- 只统计**每周期首次作答**；看反馈后的重做不算新证据（或降权）。
- 重讲开新周期；旧周期不拖累新周期。
- 最少证据数：≥3 道独立题（题库具备后）。
- `level = Beta(α, β)` 后验均值，`α = 1 + 首次答对`，`β = 1 + 首次答错`。
- 通过条件：后验均值 ≥ threshold **且** 证据数 ≥ min_evidence；否则重讲/放弃。
- 同一题不重复计证据；近似重复题不计为独立证据。

### 8.3 定制化讲解

- 诊断：概念 / 步骤 / 单位 / 粗心 / 前置缺失。
- 策略库：换例子、换类比、加图示、拆步骤、回前置、对比正误、苏格拉底提问。
- 策略选择：规则优先；LLM 只能在允许策略集合内选。
- 验证：换讲法后小测/追问；结果写回 `strategy_effect`。

## 9. Context 管理

| 层 | 内容 | 策略 |
|---|---|---|
| System | 角色、教学原则、输出格式 | 稳定前缀，prompt caching |
| Curriculum | 当前 KP、相邻 KP、公式 | 按需回填，不全量塞 |
| Student | mastery、错题、misconception、策略偏好 | 紧凑摘要，不塞原始记录 |
| History | 当前节点最近几轮 | 窗口 + 压缩/摘要 |
| Retrieved | 例题、题目、图示 | 工具按需取 |
| Tool results | 判分/选题结果 | 结构化，短 |

- 每轮记录 token / 成本 / 延迟。
- 预算：按模型设置 token 上限；超限压缩，不静默截断。
- 评估 context 质量：groundedness、引用、任务成功率。
- 结构化检索优先；向量检索只在结构化查不到时补充。

## 10. Middleware / LLM Gateway

- **模型 middleware**：provider 抽象、路由、重试、超时、熔断、降级、限流、成本记账、prompt 版本、缓存。
- **工具 middleware**：schema 校验、权限、幂等、超时、审计、沙箱。
- **Loop middleware**：步数上限、checkpoint、interrupt、人工审批、时间预算。
- **Guardrails**：内容审核、PII、prompt injection、输出 schema 校验。
- **观测**：trace/span、token/成本、延迟、错误分类、会话回放。

## 11. Eval 与 Analytics

### 11.1 Eval

- 任务集：按学科/KP/题型分层；含图片题、边界题、坏题。
- Grader：规则 + LLM judge + 人工抽检；judge 必须先在金标集上校准。
- 指标：pass rate、pass@k、trajectory correctness、cost/latency、失败分类。
- 回归：冻结基线；prompt/model 变更跑 diff；处理 flaky。
- 教学效果：前后测、对照班、effect size；作为留存指标的护栏。

### 11.2 Analytics

- 事件：试听开始/完成、购买、课次开始/完成、作答、提示、中断、回访、复购。
- 主指标：**试听→付费转化、首课完成、复购率、7/30-day retention、课次完成率**。
- 护栏：学习增益、老师审核通过率、题目质量、成本/延迟、退款率、满意度。
- 反指标：提示滥用、答案泄漏、单纯拉长时长、诱导复购。

## 12. 安全与合规

- **认证**：OIDC/SSO 或邮箱魔法链接；角色 `student / teacher / reviewer / admin`。
- **租户**：`tenant_id` 隔离；RBAC；审计日志。
- **GDPR**：Leaving Cert 学生多为 16–18；<16 需家长同意；DPIA、数据最小化、保留/删除、欧盟数据驻留。
- **EU AI Act**：K-12 high-risk；风险管理、日志、人类监督、透明度、准确性与鲁棒性、上市后监测。
- **支付**：Stripe/欧盟收银台、VAT/发票、退款、PCI（托管收银台，不存卡号）。
- **LLM 数据**：不与 provider 共享不必要的 PII；DPA；脱敏；不使用学生数据训练。
- **内容版权**：教材授权；生成题 provenance；老师审核记录。
- **安全**：密钥管理、加密、备份、事件响应。

## 13. 部署与运维

- 环境：dev / staging / prod。
- 基础设施：容器化 API/worker、Postgres、对象存储、Redis、队列、托管 LLM、Stripe。
- CI/CD：lint、type check、单测、集成测试、迁移、eval gate、部署。
- 观测：OTel、日志、指标、告警、成本。
- 扩展：无状态 API、队列跑生成/评测、读副本（后期）。
- 备份/容灾：Postgres 备份、对象存储版本化、恢复演练。

## 14. 迁移路径：从现状到目标

### 14.1 现状映射

| 现状 | 目标 | 动作 |
|---|---|---|
| `agent/loop.py` FSM | `runtime/langgraph/` + `domain/teaching.py` | 领域逻辑包成节点函数；phase → conditional edge |
| `agent/web.py` stdlib HTTP | `api/` FastAPI BFF | 路由/JSON 契约保留；加 auth/SSE |
| `data/ch23.sqlite` | Postgres + migrations | 先双写/迁移脚本；本地可继续 SQLite |
| `agent/llm.py` StubTeacher | LLM Gateway | 接真模型；结构化输出；middleware |
| `agent/grade_adapter.py` | `grading/rule.py` | 保留；按 item_type 路由 |
| `agent/student.py` SyntheticStudent | 测试夹具 / 模拟学生 | 删概率假人；保留固定答案流程测试 |
| `frontend/` | `apps/student` + `apps/teacher` | 共用组件；老师端新增带班/审核 |
| `scripts/extract_lesson_struct.py` | `pipeline/ingest/` | 结构化入库；图片/动画资产 |
| `tests/` | 单测 + 集成 + eval | 转移测试、eval harness |

### 14.2 阶段

| 阶段 | 时间 | 范围 | 出口标准 |
|---|---|---|---|
| **P0 现状** | 2026-12 | 单章 demo、FSM、SQLite | 能走通一章 |
| **P1 内核** | 2026-12 → 2027-02 | LangGraph 主图、真 LLM、context、eval、middleware；demo ch23 | 一条命令出 pass rate + 成本/延迟 |
| **P2 内容** | 2027-03 → 07 | 内容流水线、题库、老师审核/带班 MVP、试听+单节 | 生成→审核→入库→被教学使用 |
| **P3 平台** | 2027-07+ | auth/租户、老师带班端、Physics 多章、付费/留存 analytics | 多老师可用；付费/留存事件齐全 |
| **P4 规模化** | 2028+ | Maths/Chem、合规、LMS 集成、A/B | DPIA 完成；多租户稳定 |

### 14.3 MVP 切片（P1）

- 只做爱尔兰 Leaving Cert Physics ch23 一章；单租户（demo 老师 + demo 学生）。
- LangGraph 教学图；真 LLM；context pack；20–30 case eval。
- 学生：免费试听 → 单节购买 → 40 分钟学习 → 可续学。
- 老师：带班看进度 + 最小审核队列（1 个 KP 的生成题）。
- 支付：Stripe test mode；试听/单节 entitlement；不做订阅/课包。
- 部署：staging；Postgres（本地可 SQLite）；Docker。

## 15. 风险与开放问题

### 风险

- **合规**：K-12 + EU AI Act；真实学生数据前必须 DPIA/同意。
- **成本/延迟**：LLM 讲解 + 审核；需要预算与降级策略。
- **内容质量**：生成题错误/歧义；三层验证 + 人审。
- **课时体验**：40 分钟最多一章，可能讲不完/割裂；课前列目标 + 到点 checkpoint。
- **支付/退款/VAT**：Stripe 托管收银台；退款策略；欧盟 VAT。
- **框架耦合**：LangGraph/DeepAgents 演进快；adapter + 锁版本。
- **范围膨胀**：多学科/多老师/多端；按阶段切。
- **留存 vs 学习**：留存可被“上瘾设计”污染；学习增益做护栏。
- **单人 + agent 开发**：规格与 review 是瓶颈；数据模型不能外包。

### 开放问题

1. 课时细节：40 分钟最多一章已定；试听多长、单节定价、退款规则待定。
2. 支付：Stripe？VAT/发票/退款怎么处理？学生是否需家长代付。
3. 租户模型：老师带班是按学校 tenant，还是独立老师 tenant？
4. 老师审核组织：每个老师审自己的题，还是学科组共享题库？谁对质量负责？
5. 留存定义：试听→付费转化、复购、7/30 日留存、课次完成率的具体口径。
6. 部署与数据驻留：爱尔兰/欧盟？中国？是否允许跨境。
7. LMS 集成：是否需要 Google Classroom / Moodle / 排课/成绩回传？
8. 学生端形态：响应式 Web 够不够，是否需要 App/离线？
9. 语言：教材英文；UI 英文/中文？老师端是否需要中文。
10. AI 成本上限：每学生每月/每节课的 token 预算。
11. 教材版权：朋友提供的教材是否可商用/再分发？
12. 真实学生数据：试点是否用成年志愿者/合成学生，何时做 DPIA。
