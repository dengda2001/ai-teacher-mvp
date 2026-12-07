# Graph 核心 · 给 dd 的自然语言提示

> v0.1 · 2026-12-07
> 边界：Claude 写基础定义/签名/测试 fixture；**节点内部逻辑、边、路由由 dd 写**。
> 配套：`docs/teaching-graph.md`（完整流程）、`docs/contracts.md`（掌握/记忆规则）、`db/schema.sql`、`docs/m1a-task-plan.md`

## 0. Claude 会先给的基础定义（T1）

- `runtime/teaching/state.py`：`TeachingState` 字段 + 中文注释。
- `runtime/teaching/contracts.py`：`Teacher` / `Grader` / `MemoryStore` / `SessionRepo` / `ProgressRepo` / `ItemRepo` / `EventRepo` 协议。
- `runtime/teaching/plan.py`：`LessonPlan` / `LessonStep`。
- `runtime/teaching/nodes/*`：节点函数签名 + `NotImplementedError` + 中文 docstring。
- `domain/repositories.py`：repository 接口。
- **不给**：节点内部逻辑、边、条件路由、`decide` 实现。

## 1. 每个节点的提示

### `begin`

- **目的**：读取/恢复当前 active（进行中）课次；注入时间预算；检查章节是否已完成。
- **输入**：`student_id`、`chapter_id`、`lesson_session` repo、`v_chapter_progress`。
- **输出**：`lesson_session_id`、`time_budget_s`、`remaining_s`、`ends_at_ms`、`chapter_complete`。
- **DB**：只读 `lesson_session`；清理 stale（过期）active。
- **不变量**：一个学生同章最多一个 active；`chapter_id` 非空；**不扣课时**。
- **失败**：没有 active → 让 API 建；stale → 标记 expired；章节完成 → 去 `summary`。
- **验收**：能 resume 同一 active；expired 能清理；章节完成能识别。
- **提示**：先找 active；有就复用 `ends_at`；没有/过期就返回错误让 API 建新 session；扣费在 API，不在这里。
- **不要做**：创建 session、扣课时、读整章内容。

### `prepare`

- **目的**：选当前 KP；装配基础上下文 + memory pack（记忆包）；首次进入章节时补齐 `kp_progress` 行。
- **输入**：`student_id`、`chapter_id`、进度/内容/记忆 repo。
- **输出**：`kp_id`、`context_pack`、`memory_pack`、`strategy/cycle/attempts/replans`。
- **DB 读**：`kp_progress`、`lesson_block`、`equation`、`visual`、`item/item_version`、`student_memory`。
- **不变量**：只当前 KP；memory 取 5–10 条；不塞整章；练习前不把答案塞进 context。
- **失败**：没有 KP → `summary`；没有 approved item → explanation_only。
- **验收**：有 current 选 current；否则第一个 pending；全 done → summary；context 大小可控。
- **提示**：先看 `kp_progress.status=current`；没有就找第一个 pending；只装当前 KP；memory 只取当前 KP + 最近 1–2 条 lesson_summary + confirmed 偏好。
- **不要做**：写 DB、查整章、把 memory 全量塞入。

### `review_prev`

- **目的**：如果有上一节 lesson_summary，抽 2 道复习题；没有就跳过。
- **输入**：`student_memory(kind=3)`、weak KPs、item repo。
- **输出**：`review_items`、下一 phase。
- **DB 读**：`student_memory`、`item/item_version`。
- **不变量**：最多 2 题；最多 5 分钟；**不计 mastery**。
- **失败**：没有上节/没有题 → 直接 `explain_kp`。
- **验收**：无上节跳过；有上节 2 题；复习作答不写 mastery。
- **提示**：先找最近一条 lesson_summary；从它的 weak KPs 里选题；没有就跳过，不要为了回顾而回顾。

### `review_check` / `review_feedback`

- **review_check**：`interrupt`（中断/等输入）出 2 题；`answer.source=2`；可给 hint；**不计 mastery**。
- **review_feedback**：显示对错；如果明显薄弱，做 1 句简短补讲；然后进入 `explain_kp`。
- **不变量**：复习不阻塞本节；不写 `mastery`；不写 memory。
- **验收**：答错也能进入本节；复习记录 `source=2`。

### `explain_kp`

- **目的**：按当前 KP 慢讲；分段/流式；用 memory/strategy；允许随时提问；可点 hint。
- **输入**：`context_pack`、`memory_pack`、`strategy`。
- **输出**：讲解文本/流、`strategy`、`source_refs`、`visual_ids`、`hint_level`。
- **DB**：只读；写 trace/event；**不写 memory**。
- **不变量**：只当前 KP；不泄漏练习答案；时间预算；讲解可 grounded（有来源）。
- **失败**：模型超时/超步 → 确定性模板讲解；context 缺失 → 模板。
- **验收**：讲解只引用当前 KP；能提问；hint 可取；超时能 fallback。
- **提示**：系统 prompt + context pack + memory pack；需要公式/例题时调只读工具；输出按 schema；不要一次把整章讲完。
- **不要做**：判分、写 DB、把练习答案提前说出来。

### `worked_example`

- **目的**：讲完给 1 道例题；学生可以先想、提交、或看解答。
- **输入**：当前 KP 的 example item、context、memory。
- **输出**：例题 action；提交/跳过后才放 solution；**不计 mastery**。
- **DB**：只读；写 event；不写 `answer`/`mastery`。
- **不变量**：解答在提交/跳过前不可见；例题不计分。
- **失败**：没有例题 → 直接 `practice`。
- **验收**：解答隐藏；不计 mastery；可跳过。

### `practice` / `ask_check`

- **目的**：出当前 KP 的 approved practice item；`interrupt` 等作答；可给 hint；可提问。
- **输入**：item、`answer_spec`、memory。
- **输出**：题目 payload（多字段 numeric / short_text）；resume 收 answer 或 question。
- **DB**：只读；作答前不写 `answer`/`mastery`。
- **不变量**：不泄漏答案；多字段；`source=practice`；时间检查。
- **失败**：没有题 → explanation_only/跳过；学生提问 → `student_turn`。
- **验收**：多字段可提交；hint 可点；提问不提交答案。
- **提示**：先选题（排除最近做过）；把 `answer_spec` 转成 `fields`；等 `interrupt`；收到 question 先走追问，不判分。

### `grade`

- **目的**：判对错；写 `answer`；更新 `kp_progress`；生成 feedback 内容。
- **输入**：item、submission、`answer_spec`、`cycle`、`attempt_no`、`strategy`。
- **输出**：`verdict`/`score`/`detail`；`last_verdict`；`kp_progress` 更新。
- **DB 写**：`answer`、`kp_progress`、`commit_step`。
- **不变量**：只首次作答进 mastery；`partial` 按 wrong；`needs_judge` 不计证据；`submission_id` 服务端派生/幂等。
- **失败**：判分异常 → `needs_judge`，不崩图。
- **验收**：4 个转移测试通过；重复提交不重复计分。
- **提示**：先按 `answer_type` 走规则；text 走 LLM judge；partial/needs_judge 按 contracts；写库用 `commit_step`。
- **不要做**：让 feedback 改 verdict；在 grade 里写 memory。

### `student_turn` / `followup_agent`

- **目的**：学生随时提问；不设次数上限；作答前/feedback 后规则不同。
- **输入**：question、context、memory、`turn_kind`。
- **输出**：回答文本；`return_to`；`followup_count` 增加。
- **DB**：只读；写 trace；M2 可产出 candidate memory。
- **不变量**：作答前不给答案/完整解法；feedback 后可讲错因；**不改 verdict/mastery**；时间/成本兜底。
- **失败**：模型超时/超步 → 模板回答；然后回到原环节。
- **验收**：作答前不泄漏；feedback 后 grounded；不设硬上限；不改分数。
- **提示**：先判断 `turn_kind`；before_answer 的 prompt 不含 solution；after_feedback 可带 feedback/错答；回答后回到 `return_to`。

### `decide`

- **目的**：纯代码路由；不看 feedback 文本，只看 verdict/level/evidence/时间/次数。
- **输入**：`verdict`、`level`、`evidence_n`、`threshold`、`assessment_mode`、`remaining_s`、`attempts`、`replans`、当前 segment。
- **输出**：下一条边：下一题 / 重讲 / 下一 KP / summary。
- **DB**：不直接写；`finish_kp` 的 effect 可写。
- **不变量**：不调用 LLM；首次作答；partial=wrong；explanation_only 讲完即过；needs_judge 不 abandon。
- **失败**：没有合法路由 → summary。
- **验收**：4 个转移测试；时间到能收尾。
- **提示**：先看时间；再看 `assessment_mode=1`；再看 verdict/level/evidence；再看 replans/attempts；最后 next KP/summary。
- **不要做**：调用 LLM、读 feedback 字符串、改大纲。

### `finish_kp` / `next_kp`

- **finish_kp**：标记 passed/abandoned；更新 strategy_effect/misconception evidence；清当前 plan。
- **next_kp**：找下一个 pending；没有 → summary。
- **不变量**：只写 `kp_progress`/memory；不改 `v_chapter_progress`（视图自动算）。
- **验收**：passed/abandoned 区分；章节 gate 正确。

### `summary`

- **目的**：本节结束；写 lesson_summary memory；写 event；结束 `lesson_session`。
- **输入**：本节覆盖 KP、weak points、next review、`v_chapter_progress`。
- **输出**：总结文本；`student_memory(kind=3)`；`ended_reason`。
- **不变量**：`summary` 只代表本节结束，不代表章节完成；下一节可重入。
- **失败**：记忆写失败 → 不影响总结；记录错误。
- **验收**：lesson_summary 可被下节 `prepare` 读到；chapter_complete 从视图读。

### `time_check` / `hint`

- **time_check**：函数/条件边，不是节点；`remaining_s <= 0` → summary。
- **hint**：UI 事件，不是节点；预生成 hint ladder，取下一级，不推进图、不判分。

## 2. Claude 提供的测试 fixture（dd 写断言）

| case | 期望 |
|---|---|
| 首题答对 | 仍然问第 2 题，不提前 pass |
| 首题错 → 重讲 → 全对 | 能 pass |
| 全错两次 | abandoned |
| needs_judge | 不计 evidence；不卡死 |
| explanation_only | 讲完即 passed |
| 40 分钟到点 | summary，章节 in_progress |
| resume active | 同一 `lesson_session` |
| 作答前提问 | 不泄漏答案 |
| feedback 后追问 | verdict/mastery 不变 |
| 下节 prepare | 能读到上节 lesson_summary |

## 3. dd 的实现顺序

1. 先读 `TeachingState` / protocols / 节点签名。
2. 实现 `begin` + `prepare` + `decide` 的最小闭环，用 StubTeacher/规则 grader。
3. 加 `explain` + `practice` + `grade`，跑 4 个转移测试。
4. 加 `student_turn`/`followup_agent`、review、worked example。
5. 加 memory 读/写、hint、time_check。
6. 每完成一个节点，向 Claude 讲输入/输出/失败路径；Claude review，不代写。
