# PRD · AI Teacher Platform

> v0.3 · 2026-12-03
> Owner: dd
> 状态：**草案**。M1 切片见 §8。
> 配套：`docs/architecture.md`、`docs/contracts.md`、`db/schema.sql`

## 0. 摘要

一个面向**爱尔兰 Leaving Cert** 的**师生双端** AI 教学平台：

- **学生**：免费试听 + 单节购买（**现金支付，管理员后台录入课时；线上支付后期**）；一节课 **40 分钟、最多一章**；AI 按知识点和学情做定制化教学；M1a 支持 numeric（多字段）+ short_text；mc / multi_part / symbolic / 带图题 M2。
- **管理员（唯一老师）**：带班看学情、审核 AI 生成题目；现金收款后手动录入课时。
- **内容**：离线流水线「生成 → 确定性校验 → 评估 agent → 管理员审核 → 入库」；demo 先做 Physics ch23，之后扩 Physics / Maths / Chemistry。
- **主指标**：试听→付费、首课完成、复购、留存；学习增益为护栏。

## 1. 背景与问题

### 1.1 用户问题

- 学生需要 1:1 讲解与练习反馈，老师无法按人头规模化。
- 市面 AI 家教多为通用对话，不围绕教材知识点，也不给老师可见性。
- 题目/讲义生产成本高；LLM 生成题缺少 ground truth，直接上线有错误风险。
- 老师需要“可审核、可追溯”的内容，而不是黑盒生成。
- 学生付费决策需要低门槛：先试听，再按单节购买；现金场景需要管理员手动记课时。

### 1.2 已有资产

- 爱尔兰 Leaving Cert 语料：**49 章 / 3 学科**（Physics 27、Maths 18、Chemistry 4）、**615 知识点、802 题、238 例题、803 图示/动画**。
- 题量：Physics 352（numeric 226 / mixed 111 / text 15）；Maths 316（numeric 200 / symbolic 108 / mixed 5 / text 3）；Chemistry 134（mixed 101 / text 17 / numeric 16）。
- 判分：550 题完全机械可判，217 partial，35 不可；`answer_spec` 802/802。
- 多小问：310/802（39%）；带图题：167/802（21%）。
- 已有单章 MVP：确定性教学 FSM、SQLite、React、trace、冒烟测试；ch23：10 KP / 14 题 / 8 例题 / 4 图示。

### 1.3 产品判断

- 不作为“通用 AI 家教”竞争；先从**一个学科、一章、一节课**验证。
- 差异化：**管理员可控的内容管线 + 可审计的定制化教学 + 可测量的效果**。
- 商业化路径：学生试听 → 单节购买 → 复购；管理员带班 + 审题保障质量；线上支付后期。

## 2. 用户与场景

| 角色 | 描述 | 核心诉求 |
|---|---|---|
| 学生（付费方） | 16–18 岁，爱尔兰 Leaving Cert | 试听、单节；讲得懂、练得对、能续学 |
| 管理员（唯一老师） | 兼带班 + 审题 | 看学情、找薄弱点、审核内容、录课时 |
| 运营 | 平台运营 | 租户、权限、课时、成本、质量、合规 |

### 2.1 核心场景

1. **试听 → 购买**：学生免费试听 → 线下现金支付 → 管理员后台录入课时。
2. **学生上课**：40 分钟、最多一章 → 讲解 → 例题 → 练习 → 反馈 → 到点结束/续学。
3. **管理员带班**：登录 → 班级/学生 → 进度、掌握度、薄弱知识点、作答历史。
4. **管理员审题**：审核队列 → 源文/题干/答案/步骤/校验/评估 → 通过/编辑/拒绝。
5. **运营看质量**：eval pass rate、成本、延迟、题目统计、试听转化/复购/留存。

## 3. 目标与非目标

### 3.1 目标

- 只做**爱尔兰 Leaving Cert**；demo 先做 Physics ch23，之后扩 Physics / Maths / Chemistry。
- 学生：试听 + 单节；40 分钟/最多一章；讲解随学情变化；M1a 输入 numeric（多字段）+ short_text；mc / multi_part / symbolic / 带图题 M2。
- 管理员：带班看学情 + 审核生成题 + 现金录入课时。
- 题目有来源、版本、审核记录；一题一个 current approved 版本。
- 主指标：试听→付费、首课完成、复购、留存；护栏：学习增益。

### 3.2 非目标（M1）

- 模型训练/微调。
- 完整 LMS（排课、考勤、成绩单、家长端）。
- 原生 App（先响应式 Web）。
- 订阅/课包（M1 只做试听 + 单节）。
- 线上支付（M1 现金 + 管理员录入；后期加）。
- 教师 marketplace（唯一管理员不卖课）。
- 非 Leaving Cert 学段/科目。
- 多语言 UI（先英文教材；管理端语言待定）。
- 未完成 DPIA/同意前的真实学生数据。

## 4. 用户故事

### 学生

- 作为学生，我可以先免费试听一节课，再决定是否购买。
- 作为学生，我可以按单节购买；现金支付后管理员为我录入课时。
- 作为学生，我在 40 分钟内完成一节（最多一章），到点后可续学。
- 作为学生，我看到的讲解会根据我的掌握度和错题调整，而不是固定讲义。
- 作为学生，我可以输入数字（可多字段）、短答；M1a 不要求输入复杂公式或选择题。
- 作为学生，我中途离开/到点结束后可以续学。
- 作为学生，我能看到自己的进度和薄弱点。
- 作为学生，AI 会记住我的薄弱点、有效讲法和偏好，并在下节课用上。
- 作为学生，我可以在讲解、例题、练习、反馈后随时提问，不设次数限制。

### 管理员

- 作为管理员，我可以带班：看到学生进度、掌握度、薄弱知识点。
- 作为管理员，我可以查看学生作答历史，判断卡在哪。
- 作为管理员，我可以审核 AI 生成题：看源文、题干、答案、步骤、校验与评估。
- 作为管理员，我可以批准、编辑（新版本）或拒绝，并填写原因。
- 作为管理员，我可以录入现金收款和课时，查看学生课时余额/流水。
- 作为管理员，我可以按学科/知识点/状态筛选题库。

## 5. 功能需求

### 5.1 学生端

| # | 功能 | 说明 |
|---|---|---|
| S1 | 登录/会话 | 邮箱魔法链接或 SSO；学生角色；tenant |
| S1b | 试听/课时 | 试听一节；管理员录入课时后可用；余额不足阻止开课 |
| S2 | 学科/章节选择 | 按课程树选择；显示进度 |
| S3 | 教学会话 | 40 分钟、最多一章；上节回顾 → 讲解 → 例题 → 练习 → 反馈；到点 checkpoint；可续学 |
| S4 | 定制化讲解 | 依据 kp_progress、错题、misconception、strategy 选择讲法 |
| S5 | 输入 | M1a：numeric 多字段数字键盘 + 单位；short_text。mc/multi_part M2 |
| S6 | 反馈 | 对错、解释、下一步；不提前泄漏答案；可随时提问 |
| S7 | 进度 | 每 KP 状态、掌握度、薄弱点、章节 coverage |
| S8 | 续学 | 刷新/换设备/下课后续学，从 DB/checkpoint 重建 |
| S9 | 记忆 | 记住 misconception、有效 strategy、上节摘要；学生可查看/删除 |
| S10 | 随时提问 | 讲解/例题/练习/反馈后都可问；作答前不泄漏答案/解法 |

**验收**：学生可试听、可单节；40 分钟内可完成计划内容；到点 checkpoint；首题答对也问完本节点；答错重讲后能通过；放弃记 `abandoned`。

### 5.2 管理员端

| # | 功能 | 说明 |
|---|---|---|
| A1 | 登录/角色 | 管理员；M1 唯一 admin |
| A2 | 带班 | 学生列表；进度、掌握度、最近活动 |
| A3 | 学生详情 | 每 KP 掌握度、作答历史、薄弱点、章节 gate |
| A4 | 审核队列 | 待审题目；按学科/KP/状态筛选 |
| A5 | 审核卡片 | 源文、题干、答案、步骤、validator、evaluator、相似题 |
| A6 | 审核动作 | approve / edit（新版本）/ reject（原因）/ 重新生成 |
| A7 | 课时录入 | 现金收款 → 录入课时/金额/收据；查看余额/流水/退款 |
| A8 | 题库 | 搜索、筛选、覆盖率、版本历史 |

**验收**：管理员能带班看进度；2 分钟内审完一道题；编辑产生新版本；通过后题目进入教学；现金录入后余额可查。

### 5.3 内容流水线

| # | 功能 | 说明 |
|---|---|---|
| C1 | 生成 | 结构化 item（stem/answer/solution_steps/calculation/source_refs/media） |
| C2 | 确定性校验 | schema、重算、单位、MC 唯一正确、答案泄漏、去重、source grounding |
| C3 | 评估 agent | 独立解题 + rubric + 不同模型/prompt；结构化 verdict |
| C4 | 管理员审核 | 最终闸门；approve/edit/reject + 原因 |
| C5 | 入库/版本 | `item_version.is_current` 最多一个；approved 才能 current；新版本 supersedes |
| C6 | 覆盖率 | 每 KP × 难度 × 题型；缺口报表（第 2–8 章目前 0 题） |
| C7 | 多学科 | 按 item_type/subject 注册 validator/renderer；M1 只做 ch23 |

### 5.4 教学运行时

| # | 功能 | 说明 |
|---|---|---|
| R1 | 教学图 | LangGraph：start_lesson → load → explain → practice → grade → decide → time_check |
| R2 | 确定性决策 | 通过/重讲/放弃/下一节点由代码决定 |
| R3 | 状态外置 | `kp_progress`（投影）+ checkpoint（执行态）+ `answer`（证据）+ `student_memory`（长期记忆） |
| R4 | 中断/恢复 | 等学生输入；checkpoint/resume；`start_lesson` 注入新时间预算；`student_turn` 可追问 |
| R5 | 时间预算 | 40 分钟；到点结束；下一节续 |
| R6 | 工具 | 读画像、取知识点、查公式、选题、记作答、更新掌握 |
| R7 | Context | context pack、压缩、按需检索、token 预算、缓存 |
| R8 | Middleware | 重试/超时/降级/限流/成本/trace/guardrail |
| R9 | 掌握度 | 首次作答、cycle、strategy、partial=wrong、explanation_only |
| R10 | 章节 gate | `v_chapter_progress`：required KP coverage |
| R11 | 记忆 | `prepare` 读 memory pack；`finish_kp`/`summary` 写 `student_memory`；不每轮写 |

**验收**：一条命令跑 20–30 case 出 pass rate；有 token/成本/延迟；prompt 改动可回归；40 分钟到点能正确收尾。

### 5.5 管理与合规

| # | 功能 | 说明 |
|---|---|---|
| M1 | 租户/用户/角色 | tenant、admin/student、审计 |
| M2 | 课程管理 | 学科、章节、知识点、DAG（M2） |
| M3 | 教材/资产 | 教材导入、图片/动画、版权记录 |
| M4 | 同意/隐私 | 家长同意（<16）、DPIA、数据删除、保留策略 |
| M5 | 内容版权 | 教材授权、生成题 provenance |
| M6 | 观测/成本 | LangSmith、eval、留存、成本、延迟 |
| M7 | 课时/对账 | 现金收款、课时流水、退款、收据、VAT（待定） |

## 6. 非功能需求

| 维度 | 目标（M1） |
|---|---|
| 延迟 | 首 token p95 < 2s；讲解 p95 < 6s（可配置） |
| 可用性 | staging 99%；生产目标 99.5% |
| 成本 | 每活跃学生每月预算上限；超限降级/限流 |
| 安全 | RBAC、tenant 隔离、加密、密钥管理 |
| 隐私 | GDPR、EU AI Act、DPIA、同意、数据最小化 |
| 可访问性 | WCAG 2.1 AA（学生端优先） |
| 可观测 | LangSmith、logs、metrics、成本、失败分类 |
| 扩展 | 无状态 API；生成/评测走队列 |
| 内容质量 | 三层验证 + 人审；题目统计 |
| 课时 | 现金录入可对账；余额 = 账本 SUM；防负余额 |

## 7. 成功指标

### 7.1 主指标：付费与留存

- **试听→付费转化率**：试听学生中购买单节的比例。
- **首课完成率**：购买后完成第一节的比例。
- **复购率**：购买第二节课的比例。
- **7 日 / 30 日留存**：回访/复购学生比例。
- **课次完成率**：40 分钟内完成计划内容的比例。

### 7.2 护栏指标

- **学习增益**：前测/后测，effect size；对照班。
- **管理员审核通过率 / 编辑率 / 拒绝原因分布**。
- **题目质量**：p-value、discrimination、曝光。
- **成本 / 延迟**：每活跃学生成本；p95 延迟。
- **退款率 / 满意度**。

### 7.3 反指标

- 提示滥用、答案泄漏、单纯拉长时长、诱导复购、低质量题进入题库。

## 8. M1 切片与验收

### 8.1 M1a 学习内核（2027-02-01 前必须）

- 只做 Irish Leaving Cert Physics ch23；单租户；一个 admin + 学生。
- **17 表 + 1 视图**（`db/schema.sql`）；SQLite；seed/migration ch23。
- 学生：试听 → CLI 录入课时 → 40 分钟 → 续学；输入 numeric（多字段）/short_text。
- 管理员：`python -m app.credits` CLI（加课时/查余额/退款）；不做 admin UI。
- 内容：只导入现有 ch23；不做生成流水线/审核工作台。
- 运行时：LangGraph、真 LLM、context、LangSmith + YAML eval、middleware、时间预算。
- `explain` 内有界 tool 切片：`lookup_formula` + `max_steps=2` + 工具选择 eval。
- 记忆最小版：`lesson_summary` + strategy_effect + misconception；`prepare` 读、`summary` 写；不做 LLM extractor。
- 学生可随时提问；先不设次数上限，时间/成本兜底。
- 交付：公开 repo + `make eval` 数字 + 3 分钟录屏 + 一页报告。
- **不做**：admin/cash UI、staging、multi_part、DeepAgents、内容流水线、试听/复购/留存看板。

### 8.1b M1b 产品外壳（产假/M2）

- admin 控制台、现金课时 UI、staging、multi_part、试听/复购/留存看板。
- 真实学生数据前必须完成 consent/DPIA/DPA gate。

### 8.2 验收标准

- [ ] 学生可试听；管理员 CLI 可录入课时，余额可查。
- [ ] 一节课 40 分钟、最多一章；**一节覆盖 ≥3 KP**；到点 checkpoint；下一节可续。
- [ ] 刷新/换设备可续；W2 END 重入 spike 通过（或采用 per-lesson thread）。
- [ ] 多值 numeric 可提交、逐字段判分；partial 按 wrong 计 mastery。
- [ ] 一条命令跑 20–30 case，出 pass rate + 成本/延迟（LangSmith + YAML）。
- [ ] tool 切片 5 条工具选择 eval；groundedness/fallback 有数字。
- [ ] 掌握度按首次作答/cycle/partial=wrong 计算；seed 阈值可达性测试通过。
- [ ] 试听/课时/课次事件落库。
- [ ] 无 PII 进 LLM 日志；M1a 只用合成/成人数据；真实数据 gate 清单已定义。
- [ ] schema 测试（17 表 + 1 视图 + 关键约束）在仓库里。
- [ ] 记忆：`student_memory` 有 lesson_summary/strategy_effect/misconception；`prepare` 能读到；不存原始聊天/PII。
- [ ] 追问：讲解/例题/练习/反馈后都能提问；作答前不泄漏答案；不设硬上限。
- [ ] reliability drill：mid-lesson kill → resume、LLM timeout → 降级、成本上限。
- [ ] 公开 repo + 3 分钟录屏 + README 数字；CI 绿（staging 可后置）。
- [ ] M2（不在 M1a 验收）：管理员带班/审题、内容流水线、生成题 validate→evaluate→review。

## 9. 约束与风险

| 风险 | 影响 | 缓解 |
|---|---|---|
| GDPR / EU AI Act（K-12 high-risk） | 不能碰真实学生数据 | M1a 成人/合成数据；consent/DPIA/DPA 作为 P2 入口 gate；之后再试点 |
| 现金/课时人工录入 | 对账、错录、退款 | 账本不可变；收据号；管理员审计 |
| 40 分钟时间盒 | 内容讲不完/体验割裂 | 课前列目标；到点 checkpoint；下一节续 |
| LLM 成本/延迟 | 体验差、不可持续 | 模型路由、缓存、预算、降级 |
| 生成题质量 | 错题进入教学 | 三层验证 + 管理员审核 + item 统计 |
| 范围膨胀 | 9 周做不完 | 单章/单学科 J；按阶段切 |
| 留存 vs 学习 | 上瘾设计污染指标 | 学习增益护栏；反指标 |
| 单人 + agent | 规格/Review 是瓶颈 | 数据模型/契约自己定；agent 写外壳 |
| 框架耦合 | LangGraph/DeepAgents 演进 | adapter + 锁版本 + 读源码 |
| 教材版权 | 不能商用/再分发 | 明确授权；生成题 provenance |
| 重学 | M1 单次章节，重学 M2 | 文档写明；M2 加 attempt |

## 10. 里程碑

| 里程碑 | 时间 | 交付 |
|---|---|---|
| **M0 现状** | 2026-12 | 单章 demo 跑通（已有） |
| **M1 内核** | 2026-12 → 2027-02 | schema/contracts、LangGraph、真 LLM、context、eval、middleware；ch23 |
| **M2 内容** | 2027-03 → 07 | 内容流水线、题库、管理员审核/带班；试听+单节 |
| **M3 平台** | 2027-07+ | auth/租户、Admin Console、Physics 多章、付费/留存 analytics |
| **M4 多学科** | 2028+ | Maths/Chem pilot、symbolic/visual、复购/留存实验 |
| **M5 合规规模化** | 2028+ | DPIA、EU AI Act、LMS 集成、线上支付 |

## 11. 开放问题

1. **课时细节**：试听多长、单节定价、退款规则。
2. **现金/VAT**：收据、对账、VAT/发票怎么处理；线上支付何时接。
3. **租户模型**：一个 admin 是否对应学校 tenant；以后多管理员怎么分权。
4. **审题组织**：谁对题目质量负责；共享题库策略。
5. **留存定义**：试听→付费、复购、7/30 日留存、课次完成率的口径。
6. **部署与数据驻留**：爱尔兰/欧盟？中国？跨境？
7. **LMS 集成**：Google Classroom / Moodle / 排课/成绩回传。
8. **学生端形态**：响应式 Web 够不够，是否需要 App/离线。
9. **语言**：教材英文；UI 英文/中文？管理端是否需要中文。
10. **AI 成本上限**：每学生每月/每节课 token 预算。
11. **教材版权**：朋友提供的教材是否可商用/再分发。
12. **真实学生数据**：试点是否用成年志愿者/合成学生，何时做 DPIA。
13. **商业模型**：dd 是给朋友做工具，还是自己经营？谁收款/开票/做 GDPR controller？
14. **认证**：M1b 用外部 IdP（Supabase/Auth0/Clerk）还是 `auth_token` 表？
15. **multi_part**：M2 是否必须；M1a 已砍。
16. **记忆**：保留/删除/同意；真实学生前 DPIA；LLM 推断的记忆是否要学生/管理员确认。
17. **追问**：不设次数上限后的成本/延迟兜底；是否按课预算限制。

## 12. 决策记录

| 日期 | 决策 | 选择 |
|---|---|---|
| 2026-12-02 | 产品形态 | 师生双端：学生自学 + 管理员看学情/审核 |
| 2026-12-02 | 最终范围 | 多学科、多管理员 |
| 2026-12-02 | 内容生产 | 生成 → 评估 → 管理员审核 → 入库 |
| 2026-12-02 | 成功指标 | 使用/留存为主，学习增益为护栏 |
| 2026-12-02 | 教学编排 | LangGraph 主循环；LangChain 工具层；DeepAgents 出题/评估子 agent |
| 2026-12-03 | 学段 | 只做爱尔兰 Leaving Cert（16–18） |
| 2026-12-03 | 付费 | 学生现金付费；再试听 + 单节；线上后期 |
| 2026-12-03 | 课时 | 40 分钟、最多一章；demo 只做 ch23 |
| 2026-12-03 | 角色 | 只有 admin / student；一个 admin |
| 2026-12-03 | 数据结构 | 17 表 + 1 视图；无 enrollment；kp_progress 合并；chapter gate 视图；student_memory |
| 2026-12-03 | 版本 | item_version.is_current + partial unique；item.status=active/retired |
| 2026-12-03 | 掌握 | 首次作答；partial=wrong；explanation_only 讲完即过 |
| 2026-12-03 | 恢复 | thread=student:chapter；checkpoint 主 + kp_progress 投影 |
| 2026-12-03 | Eval | LangSmith + evals/cases/*.yaml；不建 eval 表 |
| 2026-12-03 | M1 范围 | 切 M1a 学习内核 / M1b 产品外壳；M1b 挪产假/M2 |
| 2026-12-03 | LangGraph | 有意反转：确定性控制面 + LangGraph；读源码 + 核心可移植；M2 补 tool-calling |
| 2026-12-03 | DeepAgents | 只做 M2 出题/评估子 agent；不进教学主循环 |
| 2026-12-03 | explain_agent | M2：外层图 + 内层有界子图；M1a 用普通 explain |
| 2026-12-03 | eval 节奏 | eval v0 第 1 周；20–30 case 后冻结基线 |
| 2026-12-03 | 输入 | M1a numeric（多字段）/short_text；mc/multi_part/symbolic/visual M2 |
| 2026-12-07 | 阈值 | 按 KP 可用题量：n=0 explanation_only；n=1 0.667/1；n=2 0.75/2；n≥3 0.8/3；加可达性测试 |
| 2026-12-07 | 记忆 | `student_memory`；prepare 读、finish_kp/summary 写；llm_inferred 默认 proposed；不存原始聊天/PII |
| 2026-12-07 | 追问 | 学生可随时提问；先不设次数上限；作答前不泄漏答案；时间/成本兜底 |
| 2026-12-07 | 节点粒度 | 暂不改；保留当前节点图，5 节点最小图作为后续选项 |
| 2026-12-07 | tool 切片 | M1a 加 `lookup_formula` + `max_steps=2` + 工具选择 eval |
| 2026-12-07 | 跨课 END | `summary`=本节结束；下一节同 thread 重入；W2 spike 验证 |
