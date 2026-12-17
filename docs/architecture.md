# AI Teacher Platform · 技术架构

> v0.3 · 2026-12-03
> 状态：**目标架构草案**。M1 边界见 §14。
> 基线：当前 `ai-teacher-mvp`（单章、确定性 FSM、SQLite、React、StubTeacher）。
> 数据契约：`db/schema.sql` + `docs/contracts.md`。

## 0. 一句话

只做**爱尔兰 Leaving Cert**。学生在 Web 端登录，**免费试听 + 单节购买（现金，管理员后台录入课时；线上支付后期）**；一节课 **40 分钟、最多一章**。管理员（唯一老师）带班看学情、审核生成题目。内容由离线流水线「生成 → 确定性校验 → 评估 agent → 管理员审核 → 入库」供给。教学主循环是**确定性状态机 + LLM 内容生成**。

## 1. 目标与非目标

### 目标

- 只做**爱尔兰 Leaving Cert**（16–18 岁）；demo 先做 Physics ch23，之后扩 Physics / Maths / Chemistry。
- 学生：试听 + 单节；40 分钟/最多一章；讲解随学情变化；M1a 输入 numeric（多字段）+ short_text；mc / multi_part / symbolic / 带图题 M2。
- 管理员：带班看学情 + 审核题目；现金收款后手动录入课时。
- 内容：多学科题库；题目有来源、版本、审核记录；一题一个 current 版本。
- 指标：试听→付费、首课完成、复购、留存；学习增益为护栏。
- 合规：GDPR / EU AI Act（K-12 high-risk）、现金/VAT 可落地。

### 非目标（M1）

- 模型训练/微调。
- 完整 LMS（排课、考勤、成绩单、家长端）。
- 原生 App（先响应式 Web）。
- 订阅/课包（M1 只做试听 + 单节）。
- 线上支付（M1 现金 + 管理员录入；后期加 `method=2`）。
- 教师 marketplace（唯一管理员不卖课）。
- 非 Leaving Cert 学段/科目。
- 多语言 UI（先英文教材 + 管理端中文/英文，待定）。
- 未完成 DPIA/同意前的真实学生数据。

## 2. 架构原则

1. **确定性控制面，LLM 只做内容**：节点转移、掌握判定、策略选择是代码；LLM 负责讲解/题目/反馈。
2. **领域状态外置**：学生、掌握、作答、题库、课时在 DB；LLM 通过工具读写，不“记住”学生。
3. **checkpoint 主 + kp_progress 投影**：checkpoint 管精确 resume；`kp_progress` 管查询/掌握/gate；`commit_step()` 单写入口。
4. **框架在边缘，核心可移植**：teaching core 不 import LangGraph/DeepAgents；adapter 隔离。
5. **Eval 优先**：LangSmith + `evals/cases/*.yaml`；没有 eval 的 LLM 功能不上线。
6. **人在环上**：生成题必须管理员审核；关键决策可审计。
7. **结构化检索优先**：先 DB / 知识点树，向量检索是补充。
8. **单租户起步，数据模型留 tenant_id**：M1 只有 `demo`。
9. **一题一版本**：`item_version.is_current`；审核通过才可 current。

## 3. 系统上下文

```text
Student (web)                 Admin (web)
     │                             │
     └────── BFF / API Gateway (auth, tenant, rate limit, SSE) ──────┐
                                                                      │
   ┌──────────────────────┬─────────────────────────┬────────────────┴──────┐
   │ Teaching Runtime     │ Content Pipeline        │ Analytics / Eval      │
   │ LangGraph            │ DeepAgents subagents    │ events, retention,    │
   │ + deterministic core │ + validators + review   │ learning gain         │
   └──────────┬───────────┴────────────┬────────────┴───────────┬───────────┘
              │                        │                        │
        [SQLite / Postgres]     [Object Store]            [Queue / Redis]
              │                        │                        │
        [LLM Gateway] ── providers ── [LangSmith]
        [Credits: cash/manual]       [Online payment: later]
```

外部：LLM provider、LangSmith、对象存储、邮件/通知、学校 LMS（后续）、OIDC/SSO。

## 4. 分层与组件

| 层 | 组件 | 职责 |
|---|---|---|
| Client | Student App、Admin Console | 教学界面、输入控件、图片/动画、学情、审核队列；SSE |
| API/BFF | FastAPI | auth、tenant、role、rate limit、错误契约、SSE |
| Domain | curriculum / student model / mastery / sessions / items / review / credits / analytics | 纯 Python，无框架依赖 |
| Teaching Runtime | LangGraph | 教学图、checkpoint、interrupt、subgraph、streaming、时间预算 |
| Content Pipeline | generator / evaluator / review | 离线/异步；DeepAgents 做子 agent；人工审核 |
| LLM Gateway | middleware | 路由、重试、超时、降级、成本、trace、guardrail |
| Credits | credit_txn | 现金/试听/上课/退款账本；线上支付后期 |
| Data | SQLite（M1）/ Postgres、对象存储、Redis、Queue | 领域数据、媒体、缓存、异步任务 |
| Observability | LangSmith、logs、metrics | trace、成本、延迟、失败分类 |

### 4.1 为什么是 LangGraph

- 教学是**有状态、可诊断、可验证的闭环**；LangGraph 让 state、conditional edge、checkpoint、interrupt、subgraph 显式化。
- 确定性决策（pass/replan/abandon）由代码控制；LLM 只出讲解/题目/反馈。
- LangChain 只当模型/工具/结构化输出/RAG 的工具箱；DeepAgents 只做出题/评估子 agent。

**有意反转记录（2026-12-03）**：2026-11-27 的计划是“LLM 司机 / 不学 LangGraph”；本架构改为“确定性控制面 + LangGraph”。反转理由：产品需要 checkpoint / interrupt / durable 状态；代价是 LangGraph 在关键路径上。护栏：读 checkpoint/interrupt 源码；domain 不 import LangGraph；至少一个无框架单测；M2 补有界 tool-calling 切片。**没有 tool-calling 前，叙事叫 “LLM workflow runtime”，不叫 agent loop。**

## 5. 数据模型

> 完整 DDL：`db/schema.sql`；枚举与规则：`docs/contracts.md`。
> M1：**19 表 + 1 视图**。

### 5.1 表清单

| 域 | 表 | 作用 |
|---|---|---|
| 身份/租户 | `tenant` `app_user` | 工作区；`0=student / 1=admin` |
| 课程 | `subject` `chapter` `knowledge_point` | 学科→章节→KP；threshold/min_evidence/assessment_mode |
| 内容 | `lesson_block` `equation` `visual` | 讲义块、公式、图示/动画 |
| 题库 | `item` `item_version` | 题目身份/选题；不可变版本 + `is_current` |
| 课时/交易 | `lesson_product` `lesson_session` `credit_txn` | 40 分钟商品、课次、课时账本 |
| 学习 | `kp_progress` `answer` | 教学游标 + 掌握（合并）；作答证据 |
| 记忆 | `student_memory` | misconception / preference / strategy_effect / lesson_summary / goal |
| 分析 | `event` | 产品事件日志 |
| 适配层（P9） | `turn_idempotency` `turn_log` | action_id 幂等/回放快照；append-only timeline/prompt 日志（`lesson_session.version/last_seq` 计数） |
| 视图 | `v_chapter_progress` | 章节 gate/coverage |

### 5.2 关键决策

- **内容全局，学习/交易带 tenant_id**：`subject`/`chapter`/`knowledge_point`/`item` 等共享；`app_user`/`lesson_session`/`credit_txn`/`kp_progress`/`answer`/`event` 带 `tenant_id`。
- **一题一版本**：`item.status=0/1 (active/retired)`；`item_version.status` 是审核状态；`is_current=1` 最多一个且必须 `approved`。
- **课时账本**：余额 = `SUM(credit_txn.delta)`；现金购买正数、上课 -1、退款负数并关联 `refund_of_txn_id`；试听只能一次（partial unique）；扣费在 API begin-lesson 事务，图只读 session；同一课次只能扣一次（`ux_credit_txn_lesson`）。
- **40 分钟课**：`lesson_session` 快照 `time_budget_s` / `credits_charged`；一个学生同章同时只能一个 `active` 课次；`summary→END` 只表示本节结束，下一节新 thread；`chapter_complete` 从 `v_chapter_progress` 读。
- **掌握阈值**：按 KP 可用题量 n：`n=0` explanation_only；`n=1` 0.667/1；`n=2` 0.75/2；`n>=3` 0.8/3；seed 加可达性测试。
- **教学状态**：checkpoint 是执行真相；`kp_progress` 是投影（status/cycle/strategy/current_item/phase/attempts/mastery）。
- **学生记忆**：`student_memory` 存 misconception / preference / strategy_effect / lesson_summary / goal；`prepare` 读、`finish_kp`/`summary` 写；`llm_inferred` 默认 `proposed`，`confirmed` 才强使用；不存原始聊天/PII。
- **KP 重讲**：`cycle + strategy`；不加 `enrollment`；M1 单次章节学习，整章重学 M2。
- **课程 DAG**：`kp_prerequisite` M2；M1 线性。

## 6. 教学运行时（LangGraph）

### 6.1 主图（40 分钟时间盒）

```text
START
  → start_lesson            # 新/续课：注入 lesson_session_id、time_budget、ends_at；新 lesson 新 thread
  → load_context            # student, kp_progress, lesson, item bank
  → enter_node
  → explain                 # LLM；可流式
  → practice_gate           # 可选 interrupt：等学生点「开始练习」
  → select_item
  → ask_item                # interrupt：等学生作答/跳过
  → grade                   # rule grader + LLM judge（按 item_type）
  → update_mastery          # 确定性：首次作答 / cycle / partial=wrong
  → decide                  # conditional edge，纯代码
      ├─ passed & evidence ≥ min → mark_passed → next_node
      ├─ 还有题 → select_item
      ├─ 还能重讲 → replan（换 strategy，带错答）→ explain
      └─ 否则 → mark_abandoned → next_node
  → time_check              # remaining_s <= 0 → checkpoint + lesson_end
  → next_node
      ├─ 还有节点且时间够 → load_context
      └─ 没有/到点 → END
```

### 6.2 状态与线程

- `thread_id = student_id:chapter_id:lesson_session_id`（每节课一个 thread）。
- **LangGraph state（执行态，最小集）**：`tenant_id`、`student_id`、`chapter_id`、`kp_id`、`lesson_session_id`、`current_item_version_id`、`strategy`、`cycle`、`answer_attempt`、`explain_segments`、`explain_plan_key`、`explain_index`、`explain_done`、`review_done`、`review_timeout`、`review_items`、`review_index`、`review_deadline_ms`、`review_result`、`last_node`、`pending_question`、`last_verdict`、`last_feedback`、`last_submission`、`hint_level`、`hint_text`、`submission`、`example_result`、`ends_at_ms`、`assessment_mode`、`threshold`、`min_evidence`、`chapter_complete`、`kp_outcome`、`context_pack`、`memory_pack`、`messages`。
- **DB（领域态）**：`kp_progress`、`answer`、`lesson_session`、`credit_txn`、`student_memory`。
- **一致性**：`commit_step()` 唯一写入口；checkpoint 主、`kp_progress` 投影；`submission_id` 幂等；resume 时对账。

### 6.3 节点边界

- `start_lesson`：API begin-lesson 事务负责扣课时/建课次；图里的 begin 只读/恢复 active session、注入新时间预算；`summary→END` 只表示本节结束，下一节新 thread。
- `load_context`：一个节点，读 DB 拼 context pack；不要每查询一个节点。
- `explain`：LLM；输入 = KP 材料 + 学生状态 + strategy。
- `select_item`：确定性选题（KP、难度、排除最近做过、≥N 独立题）。
- `ask_item`：`interrupt()`；前端提交 resume。
- `grade`：规则优先；text/mixed 走 LLM judge；`needs_judge` 不计分。
- `decide`：纯代码；LLM 不能改大纲/跳过节点。
- `time_check`：纯代码；到点结束。

### 6.4 恢复与对账

- 同课刷新：checkpoint 直接 resume。
- 下一节：同 thread；`start_lesson` 注入新 session/time；继续。
- checkpoint 丢失：从 `kp_progress` + `answer` 重建；丢 messages/interrupt，从当前 phase/item 继续。
- **对账**：`submission_id` 服务端派生；DB 写幂等；resume 时若 `answer` 缺当前 `submission_id`，重放 DB 写；`kp_progress` 从 `answer` 当前 cycle 重算，不信任增量；补“kill between checkpoint and DB”故障测试。
- 过期语义：active 课次即使超过 40 分钟 + grace 也不静默过期（仍可 resume，由 `summary` 以 TIMEOUT 结算）；`expire_stale` 只清理未开始的 stale `scheduled`；同一学生同章只能一个 active lesson；`chapter_id` NOT NULL。

### 6.5 分段讲解与 explain_agent（M2）

- 外层图：`prepare → explain_segment → ask_check → grade → decide`。
- `prepare`：取学生、目标、当前 KP、可用题目。
- `explain_segment`：M1a 是普通 LLM 节点；M2 是 `explain_agent` 子图。
- `explain_agent`：`model → tools? → model → finalize`；只读工具；`max_steps=3–5`；schema + grounding + fallback。
- `ask_check`：`interrupt()` 等学生；段后检查题需要 section↔item 映射（M2）。
- 外层代码控制段落顺序、时间盒、pass/abandon；LLM 只决定“这一段怎么讲”。

### 6.6 Prompt 管理

- 所有 LLM prompt 统一放 `prompts/`：`system/`、`teachers/`、`explain/strategies/`、`followup/`、`feedback/`、`eval/`。
- 组合顺序：system base → subject teacher → strategy → review_recap（仅超时）→ context/memory → task。
- teacher prompt 定义“这个科目怎么讲”（physics/chemistry/biology/maths/generic）；strategy prompt 定义“这一轮用什么讲法”。
- 节点只引用 prompt 文件，不内联长 prompt；`strategy` 对应 `prompts/explain/strategies/*.md`。
- before_answer 的 prompt 不得包含 solution/完整解法；答案可见性由 `last_node` 推导。

## 7. 内容流水线

### 7.0 现成语料（2026-12-03 实测）

| 学科 | 章 | 知识点 | 题 | 题型 |
|---|---:|---:|---:|---|
| Physics | 27 | 305 | 352 | numeric 226 / mixed 111 / text 15 |
| Maths | 18 | 253 | 316 | numeric 200 / symbolic 108 / mixed 5 / text 3 |
| Chemistry | 4 | 57 | 134 | mixed 101 / text 17 / numeric 16 |
| **合计** | **49** | **615** | **802** | — |

- 238 例题、803 图示/动画；资产 872 文件 / 14MB（565 HTML、237 SVG、69 JS、1 MP4）。
- 判分：550 题完全机械可判，217 partial，35 不可；`answer_spec` 802/802。
- 多小问：310/802（39%）；带图题（question owner）：167/802（21%）。
- **M1 只做 Physics ch23**（10 KP / 14 题 / 8 例题 / 4 图示）；之后 Physics → Maths → Chemistry。
- 资产一次性抽成 `corpus.sqlite + assets`；产品不重新解析 12–14MB 源 HTML。

### 7.1 状态机

```text
draft → validated → evaluated → pending_review
                                   ├─ approve → approved(current) → used → retired
                                   ├─ edit    → 新 version → evaluated
                                   └─ reject  → rejected
```

每次转移记录 `actor`、`timestamp`、`reason`、`version`。

### 7.2 三层验证

1. **确定性校验**：schema、重算、单位、MC 唯一正确、答案泄漏、去重、source grounding。
2. **评估 agent**：先独立解题，再对比；rubric；不同模型/prompt；结构化 verdict。
3. **管理员审核**：源文 + 题干 + 答案 + 步骤 + validator + evaluator + 相似题。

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

### 7.4 题型与输入

| 题型 | M1a | M2 |
|---|---|---|
| numeric | **多字段**数字键盘 + 单位选择 | — |
| mc | —（ch23 无数据） | 选项/图片 MC |
| short_text | 文本框 + LLM judge | — |
| multi_part | — | 按小问拆 |
| symbolic | — | 公式编辑器 / 符号 MC |
| 带图题 | — | 图片 MC / 画布 |

### 7.5 题库运行时

- 只消费 `item.status=0 AND item_version.is_current=1 AND status=approved`。
- 选题：KP + 难度 + 排除最近做过 + 每节点 ≥N 独立题。
- 质量：`item_usage` / p-value / discrimination / retire（M2）。

## 8. 学生模型与掌握度

### 8.1 显式状态

- `kp_progress`：status / cycle / strategy / current_item / phase / attempts / replans + mastery。
- `answer`：每次作答证据（cycle、attempt_no、strategy、verdict）。
- `student_memory`：长期记忆（misconception、strategy_effect、lesson_summary、preference/goal）；与当前状态 `kp_progress` 分开。
- `v_chapter_progress`：章节 gate/coverage。

### 8.2 掌握规则

- 只统计：`source=practice`、`attempt_no=1`、`verdict IN (0,1,3)`。
- `correct → correct_n+1`；`incorrect/partial → wrong_n+1`；`needs_judge/not_graded/error` 不计。
- `level = (1+correct_n)/(2+correct_n+wrong_n)`。
- `assessment_mode=0`：`level ≥ threshold` 且 `evidence_n ≥ min_evidence` → passed。
- `assessment_mode=1`（rcd 等无题 KP）：讲完即 passed；level 不计；章节 avg_level 排除。
- 重讲：`cycle+1`，换 `strategy`，重置本周期 evidence；`answer` 历史保留。

### 8.3 章节 gate

- `v_chapter_progress`：所有 `is_required=1` 的 KP passed → mastered；有 abandoned → needs_review。
- 40 分钟没上完 → in_progress，下一节继续；`lesson_session.ended_reason=completed` 只表示时间到。
- 章节 checkpoint（跨 KP 抽题）M2；`chapter_progress` 需要 `mastered_at` 时再落表。

## 9. Context 管理

| 层 | 内容 | 策略 |
|---|---|---|
| System | 角色、教学原则、输出格式 | 稳定前缀，prompt caching |
| Curriculum | 当前 KP、相邻 KP、公式 | 按需回填 |
| Student | kp_progress、错题、misconception、strategy | 紧凑摘要 |
| Memory | 当前 KP 相关记忆、最近 lesson_summary、confirmed 偏好 | `prepare` 取 5–10 条；不全量 |
| History | 当前节点最近几轮 | 窗口 + 压缩/摘要 |
| Retrieved | 例题、题目、图示 | 工具按需取 |
| Tool results | 判分/选题结果 | 结构化，短 |

- 每轮记录 token / 成本 / 延迟；超预算压缩，不静默截断。
- checkpoint/messages 压缩：每节只保留最近 N 轮 + 摘要；跨节只留 KP/strategy/错题摘要；记录 checkpoint 大小。
- 结构化检索优先；向量检索只在结构化查不到时补充。

## 10. Middleware / LLM Gateway

- 模型：provider 抽象、路由、重试、超时、熔断、降级、限流、成本、prompt 版本、缓存。
- 工具：schema 校验、权限、幂等、超时、审计、沙箱。
- Loop：步数上限、checkpoint、interrupt、人工审批、时间预算。
- Guardrails：内容审核、PII、prompt injection、输出 schema。
- 观测：LangSmith trace、token/成本、延迟、错误分类、会话回放。
- **记忆**：MemoryRead（请求内注入，不改 state）、MemoryWrite（课后/节点末抽取 candidate，异步合并）；记忆存储是 DB，不是 middleware。

## 11. Eval 与 Analytics

### 11.1 Eval

- 平台：LangSmith；case source of truth：`evals/cases/*.yaml`；不建 eval 表。
- 任务集：按学科/KP/题型分层；含图片题、边界题、坏题（M2）。
- Grader：规则 + LLM judge + 人工抽检；judge 先校准。
- 指标：pass rate、pass@k、trajectory correctness、cost/latency、失败分类。
- 回归：冻结基线；prompt/model 变更跑 diff；处理 flaky。
- 记忆：misconception precision、lesson_summary 命中、strategy_effect 是否提升；A/B with/without memory。
- 教学效果：前后测/对照班/effect size；留存护栏。

### 11.2 Analytics

- 事件：试听、购买/课时、课次、作答、提示、中断、回访、复购、章节掌握。
- 主指标：试听→付费、首课完成、复购、7/30 日留存、课次完成率。
- 护栏：学习增益、审核通过率、题目质量、成本/延迟、退款率、满意度。
- 反指标：提示滥用、答案泄漏、单纯拉长时长、诱导复购。

## 12. 安全与合规

- 认证：M1a seed 用户 + dev 登录；M1b 外部 IdP（Supabase/Auth0/Clerk）或 `auth_token`；不要手写无状态魔法链接。角色 `student / admin`；M1a 一个 admin。
- 租户：`tenant_id` 隔离；M1 单租户；RBAC 后期。
- GDPR：Leaving Cert 学生多为 16–18；<16 需家长同意；DPIA、数据最小化、保留/删除、欧盟驻留。**真实学生数据是 gate，不是 M1a 功能**。
- EU AI Act：K-12 high-risk；风险管理、日志、人类监督、透明度、准确性与鲁棒性、上市后监测。
- 支付：M1 现金 + 管理员录入课时；收据/对账；线上支付后期；VAT 待定。
- LLM 数据：最小化 PII；DPA；不使用学生数据训练；LangSmith 存 prompt/output，真实学生前需脱敏或自托管。
- 记忆隐私：不写原始聊天/PII/敏感推断；真实学生前 redaction/DPIA；学生/管理员可删除记忆。
- 内容版权：教材授权；生成题 provenance；审核记录。
- 安全：密钥、加密、备份、事件响应。

## 13. 部署与运维

- 环境：dev / staging / prod。
- M1：SQLite 本地；staging 可 Postgres；Docker。
- 基础设施：API/worker、SQLite/Postgres、对象存储、Redis/Queue、托管 LLM、LangSmith。
- CI/CD：lint、type check、单测、集成、迁移、eval gate、部署。
- 观测：LangSmith、日志、指标、告警、成本。
- 扩展：无状态 API、队列跑生成/评测、读副本（后期）。
- 备份/容灾：DB 备份、对象存储版本化、恢复演练。

## 14. 迁移路径

### 14.1 现状映射

| 现状 | 目标 | 动作 |
|---|---|---|
| `agent/loop.py` FSM | `runtime/langgraph/` + `domain/teaching.py` | 领域逻辑包成节点；phase → conditional edge |
| `agent/web.py` stdlib HTTP | `api/` FastAPI BFF | 路由/JSON 契约保留；加 auth/SSE |
| `data/ch23.sqlite` | `db/schema.sql` + seed | 迁移/导入；M1 可继续 SQLite |
| `agent/llm.py` StubTeacher | LLM Gateway | 真模型；结构化输出；middleware |
| `agent/grade_adapter.py` | `grading/rule.py` | 保留；按 item_type 路由 |
| `agent/student.py` SyntheticStudent | 测试夹具 | 删概率假人；保留固定答案流程测试 |
| `frontend/` | `apps/student` + `apps/admin` | 共用组件；管理端新增 |
| `scripts/extract_lesson_struct.py` | `pipeline/ingest/` | 结构化入库；资产 |

### 14.2 阶段

| 阶段 | 时间 | 范围 | 出口标准 |
|---|---|---|---|
| **P0 现状** | 2026-12 | 单章 demo、FSM、SQLite | 能走通一章 |
| **P1a 学习内核** | 2026-12 → 2027-02 | LangGraph、真 LLM、context、eval、middleware；ch23 | 公开 repo + eval 数字 + 3 分钟录屏 |
| **P1b 产品外壳** | 产假/M2 | admin/cash UI、staging、multi_part | 可演示产品闭环 |
| **P2 内容** | 2027-03 → 07 | 内容流水线、题库、管理员审核/带班；**consent/DPIA gate** | 生成→审核→入库；真实数据 gate 完成 |
| **P3 平台** | 2027-07+ | auth/租户、管理端、Physics 多章、付费/留存 analytics | 多管理员可用；事件齐全 |
| **P4 规模化** | 2028+ | Maths/Chem、symbolic/visual、LMS、A/B | 多租户稳定 |

### 14.3 M1a / M1b 切片

**M1a 学习内核（2026-12 → 2027-02）**

- seed/migration + LangGraph + 真 LLM + context + eval + middleware；ch23。
- 输入 numeric（多字段）+ short_text；不做 mc/multi_part。
- `explain` 内加有界 tool 切片：`lookup_formula` + `max_steps=2` + 工具选择 eval。
- 记忆最小版：`lesson_summary` + 从 `answer.strategy` 聚合的 `strategy_effect` + misconception 标签；`prepare` 读、`summary` 写；不做 LLM extractor。
- 不做 admin UI/cash UI/staging；课时用 CLI。
- 出口：公开 repo + `make eval` 数字 + 3 分钟录屏 + 一页报告。

**M1b 产品外壳（产假/M2）**

- admin/cash UI、staging、multi_part、试听/复购/留存看板。
- 真实学生数据前必须完成 consent/DPIA/DPA gate。

## 15. 风险与开放问题

### 风险

- **范围**：M1a 只保学习内核；M1b（admin/cash UI/staging/multi_part）挪产假/M2；产假不能当唯一依赖。
- **跨课 END**：`summary→END` 只表示本节结束；W2 1h spike 验证同 thread 重入/stale interrupt；不行改 per-lesson thread。
- **阈值可达**：按 KP 可用题量设 threshold/min_evidence；seed 必须跑可达性测试，否则章节永远不 mastered。
- **没有 enrollment**：M1 单次章节学习；整章重学 M2；重讲只到 KP 级。
- **checkpoint 丢失**：从 `kp_progress+answer` 重建；丢 messages/interrupt。
- **双写漂移**：`commit_step` + `submission_id` 幂等；resume 对账。
- **记忆质量**：LLM 推断的 misconception/preference 可能错；用 proposed/confirmed、evidence/confidence、人工否定；不能覆盖当前证据。
- **合规**：K-12 + EU AI Act；真实数据前 DPIA/同意。
- **成本/延迟**：LLM 讲解 + 审核；预算与降级。
- **内容质量**：生成题错误/歧义；三层验证 + 人审。
- **课时体验**：40 分钟最多一章，可能讲不完；课前列目标 + checkpoint。
- **现金/VAT/退款**：人工录入需对账；线上后期。
- **范围膨胀**：多学科/多端；按阶段切。
- **留存 vs 学习**：留存可被上瘾设计污染；学习增益护栏。
- **单人 + agent**：规格/review 是瓶颈；数据模型不能外包。

### 开放问题

1. 试听多长、单节定价、退款规则。
2. 现金收款/收据/VAT 对账流程；线上支付何时接。
3. 一个 admin 是否对应学校 tenant；以后多管理员怎么分权。
4. 管理员审核组织：谁对题目质量负责；共享题库策略。
5. 留存定义：试听→付费、复购、7/30 日留存、课次完成率的口径。
6. 部署与数据驻留：爱尔兰/欧盟？中国？跨境？
7. LMS 集成、学生端 App/离线、语言。
8. AI 成本上限；教材版权；真实学生数据/DPIA。
9. LangSmith 是否可接受（真实学生数据）；否则 Langfuse 自托管。
10. 商业模型：给朋友做工具还是自己经营；谁收款/开票/做 GDPR controller。
11. M1b 认证：外部 IdP 还是 `auth_token` 表。
12. `multi_part` 是否 M2 必须；M1a 已砍。
13. 记忆保留/删除/同意；真实学生前 DPIA。
14. 学生随时提问不设上限后的成本/延迟兜底。
