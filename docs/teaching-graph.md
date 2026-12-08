# 教学图 · 详细设计

> v0.1 · 2026-12-03
> 借鉴：DeerFlow 1.x 的「固定图 + Plan/Step 数据 + agent 执行单步」。
> 原则：**大纲固定、代码控制主流程；LLM 只在当前 KP/段落内自由发挥。**
> 配套：`docs/architecture.md`、`docs/contracts.md`、`db/schema.sql`

## 0. 一句话

外层是一张**固定的 LangGraph 教学图**；每个 KP 生成一个**小的 `LessonPlan`（数据）**；条件边按 step 类型分发；`explain_agent` 只执行“讲这一段”，不碰大纲、不判分、不写 DB。

## 0.1 评审决定（2026-12-08 更新）

- **节点粒度（2026-12-08 更新）**：判分从 `review` / `worked_example` 拆成 `review_grade` / `example_grade` + `example_solution`；`review` / `worked_example` 只做 `interrupt`。5 节点最小图仍作为后续选项，不在本次重写。
- **threshold/min_evidence 按 KP 可用题量**：`n=0` explanation_only；`n=1` 0.667/1；`n=2` 0.75/2；`n>=3` 0.8/3；加可达性测试。
- **M1a 输入**：numeric 多字段 + short_text；mc/symbolic/visual/multi_part M2。
- **M1a 加有界 tool 切片**：`lookup_formula` + `max_steps=2` + 工具选择 eval；不改变主图节点。
- **END 语义**：`summary` = 本节结束；下一节同 thread 重入 START；W2 做 1h spike；不行改 per-lesson thread。
- **扣费移出图**：API begin-lesson 事务扣课时；graph `begin` 只读/恢复；`ux_credit_txn_lesson`。

## 0.2 完整教学流程（2026-12-08）

> 可视化版本：`docs/teaching-graph.html`（主图 + student_turn 路由 + 判分路径）。

```text
START
 → begin
 → prepare（memory 读 + context pack）
 → review_prev（有上节才做；选 2 题）
     → review（interrupt 收 2 题答案；不判分、不写库）
     → review_grade（grade_item(source=2) → feedback；不计 mastery）
 → explain_kp（慢讲当前 KP；分段/流式；可点 hint）
 → worked_example（interrupt：提交/跳过/提问；解答先藏）
     → example_grade（grade_item(source=example)；不写 DB）
     → example_solution（展示解答；不计 mastery）
 → practice（练习题；interrupt + hint）
 → grade
 → decide
     ├ 达标 → prepare（下一个 KP）
     ├ 未达标 → diagnose → re_explain（换 strategy）→ explain_kp / practice
     └ 时间到 → summary
 → summary（memory 写）→ END
```

- **判分拆成薄节点**：`review_grade` / `example_grade` / `grade` 共享 `grade_item()`；`review` / `worked_example` 只做 `interrupt` 收输入，不在 resume 前写库。
- **review 的追问回 review**：学生在复习作答前提问 → `student_turn` → `return_to="review"`，继续等同一组题；`review_grade` 只在 `submit` 之后运行，不能作为 `return_to`。`review_grade` 反馈后若要提问，应在它后面加 `student_turn`，`return_to="explain_kp"`。
- 学生随时提问：`student_turn` interrupt 在 review/explain/example/practice/feedback 后；`question` → `followup_agent` → return_to；**先不设次数上限**，由 40 分钟时间/成本兜底。
- 作答前不泄漏答案/解法；feedback 后可讲错因；follow-up 不改 verdict/mastery。
- hint 按钮：预生成 hint ladder；UI 取下一级，不推进图、不判分。
- 40 分钟现实覆盖 3–5 KP；summary=本节结束，章节可能 `in_progress`。

## 0.3 学生记忆（student_memory）

- 四层：working（checkpoint）、teaching（misconception/strategy_effect）、episodic（lesson_summary）、profile（preference/goal）。
- `student_memory` 表：`kind/source/status/confidence/evidence_count/memory_key`；`UNIQUE(student_id, kind, memory_key)`。
- 读：`prepare` 只取当前 KP + 最近 1–2 条 lesson_summary + confirmed 偏好；不全量注入。
- 写：`finish_kp` 更新 strategy_effect/misconception；`summary` 写 lesson_summary；**不每轮写**。
- `llm_inferred` 默认 `proposed`；`confirmed` 才强使用；`rejected/expired` 不用。
- 不写原始聊天/PII；不推断敏感特征；真实数据前 redaction（脱敏）/DPIA。
- M1a 最小：lesson_summary + 从 `answer.strategy` 聚合的 strategy_effect + misconception；M2 完整 extractor/middleware/管理员确认。

## 1. 图的层级

```text
Chapter（多 KP，大纲固定）
  └─ KP（当前节点，kp_progress）
       └─ Segment（1–3 个 lesson_block 分组）
            └─ Step（explain / example / check / re_explain）
```

- **Chapter**：40 分钟最多一章；跨课继续。
- **KP**：`kp_progress.status = pending/current/passed/abandoned`。
- **Segment**：内容分段；段后可以出检查题。
- **Step**：`LessonPlan` 里的一项，图按它分发。

## 2. 主图（M2 完整版）

> M1a 的当前节点图见 §0.2 与 §6.1；本节是 M2 的 `dispatch`（分发）版本。

```text
START
  → start_lesson              # 校验/建 lesson_session、扣课时、注入 time budget
  → load_context              # 学生 + 当前 KP + 材料 + 题目 + strategy 历史
  → plan_segments             # 生成当前 KP 的 LessonPlan（LLM + schema；失败用确定性 plan）
  → dispatch                  # 条件边：按下一个未完成 step 的 step_type
      ├─ explain_segment      # explain_agent 子图（M1a 是普通 LLM 节点）
      ├─ ask_check            # interrupt：出题，等学生
      ├─ grade                # 规则 + LLM judge
      ├─ re_explain           # strategy+1，回到 explain_segment
      ├─ finish_kp            # 更新 mastery + 章节 gate
      ├─ next_kp              # 找下一个 pending KP
      ├─ summary              # 本章/本次课总结
      └─ time_check           # 时间到 → summary / END
  → END
```

**关键**：`dispatch` 是代码；LLM 只决定“这一段怎么写”，不能决定“跳过哪个 KP”。

## 3. State schema

```python
class TeachingState(TypedDict):
    # 身份/会话
    tenant_id: int
    student_id: int
    chapter_id: int
    kp_id: int | None
    lesson_session_id: int

    # 执行态
    phase: int                     # 0=start,1=explain,2=check,3=grade,4=summary
    lesson_plan: LessonPlan | None
    step_index: int
    strategy: int
    cycle: int
    attempts: int
    replans: int
    current_item_id: int | None

    # 上下文/记忆
    context_pack: dict
    student_state: dict
    memory_pack: dict              # 当前 KP + 最近 lesson_summary + confirmed 偏好
    messages: list                 # 只保留本节最近几轮 + 摘要

    # 学生回合
    turn_kind: int                 # 0=before_answer,1=after_feedback
    followup_count: int            # 指标用；先不设硬上限
    return_to: str | None          # 追问后回到哪个节点；不指向判分节点
    last_verdict: dict | None
    last_feedback: str | None
    review_items: list[int]        # 上节回顾的 item_version_id 列表（最多 2）
    review_submission: dict | None # review interrupt 收到的 2 题答案
    review_results: list[dict] | None  # review_grade 的 2 题判分结果
    example_submission: dict | None    # worked_example 的提交；skip 时为空
    example_result: dict | None        # example_grade 的自检结果；不写 DB
    example_skipped: bool              # 例题是否跳过
    hint_level: int

    # 时间
    time_budget_s: int
    remaining_s: int

    # 提交/对账
    pending_commit_id: str | None
    state_version: int

    # 最近结果
    last_grade: dict | None
```

**Domain state** 仍在 DB：`kp_progress`、`answer`、`lesson_session`、`credit_txn`、`event`。图状态只放执行态和投影。

## 4. LessonPlan / LessonStep

```python
class StepType(IntEnum):
    EXPLAIN = 0
    EXAMPLE = 1
    CHECK = 2
    RE_EXPLAIN = 3
    SUMMARY = 4

class LessonStep(BaseModel):
    step_type: StepType
    segment_id: str                 # 稳定键，如 "heat:s1"
    block_ids: list[int] = []       # 当前 KP 的 lesson_block
    item_id: int | None = None      # CHECK/EXAMPLE
    strategy: int = 0               # 0=default,1=worked_example,2=analogy,...
    execution_res: str | None = None

class LessonPlan(BaseModel):
    kp_id: int
    strategy: int
    steps: list[LessonStep]
```

**生成约束（validator）**：

- 只能引用当前 KP 的 block/item；不能跨 KP、不能改大纲。
- 最多 4 个 step；至少一个 `CHECK`（若没有可用题，可退化）。
- 每个 block 必须被某个 step 覆盖（或不覆盖时必须说明）。
- `strategy` 必须在枚举内；重讲必须换一个本周期未用过的 strategy。

**确定性 fallback**：

```text
blocks = 当前 KP 的 lesson_block
groups = 每 2–3 个 block 一组
steps = [EXPLAIN(group) for group in groups]
        + [CHECK(item) if 有题]
        + [EXAMPLE if 有例题]
```

## 5. 节点职责

### 5.1 `start_lesson`（代码）

- **API begin-lesson 事务**：查余额 ≥ `product.credit_cost` → 建 `lesson_session` → 插 `credit_txn(-cost, reason=2, lesson_session_id)` → 提交。
- 图里的 `begin` 只读/恢复 active session；**不扣费**；注入 `lesson_session_id / time_budget_s / remaining_s`。
- 清理 stale active：`started_at + time_budget_s + grace < now → expired`。
- **`summary → END` 只表示本节结束**；下一节同 thread 重入 START；`chapter_complete` 从 `v_chapter_progress` 读。
- W2 1h spike 验证 END 重入/stale interrupt；不行改 per-lesson thread。

### 5.2 `load_context`（代码 + 检索）

- 选当前 KP：`kp_progress.status=current`；没有则第一个 `pending`；全 done → `summary`。
- 读：KP 标题/anchor、lesson blocks、equations、visuals、approved items、学生 kp_progress。
- 拼 `context_pack`：**只当前 KP**，不塞整章；相邻 KP 只在需要前置时取。
- 初始化 `strategy`/`cycle`/`attempts`/`replans`。

### 5.3 `plan_segments`（M2 LLM；M1a 确定性）

- 输入：当前 KP 的 blocks、items、学生状态、strategy 历史。
- 输出：`LessonPlan`。
- M1a：代码生成确定性 plan（EXPLAIN → CHECK → 可选 EXAMPLE）。
- M2：LLM 生成 + schema 校验；失败/超时 → 确定性 fallback。
- **计划是数据**，存 checkpoint；不要每次重新生成。

### 5.4 `explain_segment`

**M1a（普通 LLM 节点）**

- 一次 LLM 调用：当前 segment blocks + 学生状态 + strategy。
- 输出 `execution_res`；写回 step；trace token/成本/延迟。

**M2（`explain_agent` 子图）**

```text
model → tool_calls? → tools → model → finalize
  ▲                                    │
  └──────────── max_steps ─────────────┘
```

- 只读工具：
  - `get_kp_context(block_ids)`
  - `lookup_formula(topic)`
  - `get_example(kp_id, difficulty)`
  - `get_visual(kp_id)`
  - `get_student_state()`
  - `get_prerequisite(kp_id)`
- `max_steps=3`；超时/超成本 → fallback。
- 输出 schema：`{strategy, explanation, source_refs, visual_ids, check_question?}`。
- grounding：`source_refs` 必须属于当前 KP；失败重试一次，再 fallback 到确定性讲解。
- 内部 messages 只保留本节；最终只把 `explanation` 写回外层 step。

### 5.5 `ask_check`（interrupt）

```python
interrupt({
  "type": "question",
  "q_id": item_version_id,
  "stem": "...",
  "answer_type": 0,       # M1a: numeric(多字段) / short_text
  "fields": [{"key":"R","label":"Resistance","unit":"Ω","kind":"numeric"}],
  "options": [],
  "index": 1,
  "total": 3,
})
resume = Command(resume={
  "answer": {"R":"4.0","P":"36","W":"8640"},  # 多字段
  "think_s": 12.3,
})
```

- 选当前 segment/KP 的 approved item；没有则跳过或退化为 KP 级 check。
- 学生作答后 resume；刷新/断网时 checkpoint 保留 interrupt。
- 新 lesson 的 stale interrupt：`start_lesson` 清掉，重新问当前题或继续。
- 学生可以 `question` 事件提问：不提交答案，路由到 `student_turn` → `followup_agent` → 回到 `ask_check`；**作答前不泄漏答案/解法**。

### 5.6 `grade`（代码 + LLM judge）

- 按 `answer_type`：numeric（多字段）→ 逐字段规则，全对 `correct` / 部分对 `partial` / 全错 `incorrect`；short_text → LLM judge；`needs_judge` 不计分。M1a 不做 mc。
- 写 `answer`：`submission_id` 确定性/幂等；`cycle`、`attempt_no`、`strategy`。
- 更新 `kp_progress`：首次作答、`correct_n/wrong_n/evidence_n/level`（从 answer 重算）。
- `commit_step()`：checkpoint → answer → kp_progress → event。

### 5.7 `decide`（纯代码）

```text
if remaining_s <= 0:                  → summary / END
if assessment_mode == explanation_only:
    → finish_kp(passed) → next_kp     # 无题 KP，讲完即过；level 不计
if verdict == needs_judge:
    → 最多重试 1 次；仍失败 → next item / summary；全部 needs_judge 时保持 current，不 abandon
if verdict == correct:
    if 还有 segment:                  → dispatch（下一个 step）
    if KP level >= threshold & evidence >= min:
        → finish_kp → next_kp
    elif replans < MAX_REPLANS:
        → prepare(strategy+1, cycle+1) → explain
    else:
        → mark_abandoned → next_kp
if verdict in (incorrect, partial):   # partial 按 wrong 计
    if 还有题且 attempts < MAX:
        → ask_check（同一 segment/KP 下一题）
    elif replans < MAX_REPLANS:
        → prepare(strategy+1, cycle+1) → explain
    else:
        → mark_abandoned → next_kp
```

- LLM 不参与路由；策略选择也应由代码给出候选，LLM 只能在候选内选。
- `partial` 在 M1a 算错（不证明掌握）；`needs_judge` 不计 evidence。

### 5.8 `finish_kp`

- 更新 `kp_progress.status = passed/abandoned`；`level`/`evidence_n`。
- `v_chapter_progress` 自动重算；必要时写 `event(chapter_mastered)`。
- 清空当前 KP 的 plan/step。

### 5.9 `next_kp`

- 找下一个 `pending` KP；没有 → `summary`。
- 有 → 设为 `current`；`load_context`；`plan_segments`。
- 时间到 → `summary`，章节保持 `in_progress`。

### 5.10 `summary`

- 输出：本次覆盖了哪些 KP/segment、weak points、下次建议。
- M1a：模板化 + 数字；M2：LLM 总结 + source refs。
- 写 `event`；结束 lesson_session（`ended_reason=completed/timeout`）。
- **`summary` 只表示本节结束**，不代表章节完成；`chapter_complete` 从 `v_chapter_progress` 读。
- 下一节同 thread 重新进入 START；`begin` 注入新 session/time。
- 写 `student_memory(kind=3, lesson_summary)`；`MemoryExtractor` 产出 candidate（M2）。
- 记忆读在 `prepare`，写在 `finish_kp`/`summary`；不每步写。

### 5.11 `time_check`

- `remaining_s = ends_at - now`；`<= 0` → `summary`/END。
- 在每个 dispatch 前检查；不依赖客户端计时。
- 到点必须 checkpoint；下一节续。

### 5.12 `review` / `review_grade`

**`review`（interrupt，只收输入）**

- 目的：`interrupt` 出 2 道复习题，等 `submit` 或 `question`。
- 输入：`review_items`、item、`answer_spec`。
- 输出：`review_submission`；下一节点 `review_grade`。
- DB：只读；写 event；**不写 `answer`/`kp_progress`/mastery**。
- 追问：`question` → `student_turn` → `followup_agent` → `return_to="review"`；不要回 `review_grade`。
- 不变量：最多 2 题、5 分钟；答错不阻塞本节；`interrupt` 前不判分、不写库。

**`review_grade`（判分，不等待）**

- 目的：对 `review_submission` 调 `grade_item(source=2)`，写 `answer(source=2)`，生成简短反馈。
- 输出：`review_results`、`last_verdict`；下一节点 `explain_kp`。
- DB：写 `answer(source=2)`；写 event；**不写 `kp_progress`/mastery**。
- 不变量：不是交互节点，不接收 `question`；不能作为 `return_to`；`submission_id` 幂等。
- 失败：判分异常 → `needs_judge`/跳过反馈；不要卡住。

### 5.13 `worked_example` / `example_grade` / `example_solution`

**`worked_example`（interrupt，只收输入）**

- 目的：出 1 道例题；学生可 `submit`、`skip` 或 `question`；解答在提交/跳过后才显示。
- 输出：`example_submission` 或 `skip`；`submit` → `example_grade`，`skip` → `example_solution`。
- DB：只读；写 event；**不写 `answer`/mastery**。
- 追问：`question` → `student_turn` → `return_to="worked_example"`。
- 不变量：解答先藏；例题不计 mastery；没有例题 → 直接 `practice`。

**`example_grade`（可选判分）**

- 目的：对例题提交调 `grade_item(source=example)`，只算结果，用于调整解答讲解。
- DB：不写 `answer`/`kp_progress`；可写 event。
- 不变量：不计 mastery；不是 agent；文本题可用单次 judge。
- 失败：判分异常 → 仍然进 `example_solution`。
- 如果例题只做演示、不接收提交，可以省略此节点，`worked_example` 直接到 `example_solution`。

**`example_solution`（展示解答）**

- 目的：展示解答/对照讲解；提交或跳过后才进入。
- 输出：解答文本；下一节点 `practice`。
- DB：只读；写 event；不写 answer/mastery。
- 不变量：可以引用学生答案讲错因，但不改 verdict/mastery。

### 5.14 `student_turn` / `followup_agent`

- `student_turn`：共享追问闸门（gate），不是每个阶段各建一个 `wait_*` 节点。
- 入口：`review` 作答中、`explain_kp` 后、`worked_example` 后、`practice` 中、`grade` feedback 后；共 5 个入口，同一个节点被多次进入。
- 输入：`event.type`、`return_to`、`turn_kind`。
- 分流：
  - `question` → `followup_agent` → `student_turn`；回答完按 `return_to` 回原阶段。
  - `continue` → `return_to` 或下一阶段（feedback 后是 `decide`）。
  - `retry` → `practice`，复用 `current_item_version_id`，不重新选题。
- 不变量：不改 `verdict`/mastery；不写 `answer`；`return_to` **不指向** `review_grade`/`example_grade`/`grade` 这类判分节点。
- `turn_kind`：`before_answer` 时 prompt 不含 solution；`after_feedback` 才可讲错因。
- `followup_agent`：有界 agent，只读工具；超时/超步 → 模板回答，然后回 `return_to`。
- 追问不设次数上限；由 40 分钟和成本兜底。

## 6. 边与路由

### 6.1 M1a（当前实现）

```text
START → begin → prepare → review_prev

review_prev:
  无上节 / 无题 → explain_kp
  有上节         → review → review_grade → explain_kp

review:
  submit   → review_grade
  question → student_turn → return_to="review"

explain_kp:
  continue → worked_example
  question → student_turn → return_to="student_turn"（继续问/继续）

worked_example:
  submit   → example_grade → example_solution
  skip     → example_solution
  question → student_turn → return_to="worked_example"

example_solution → practice

practice:
  submit   → grade
  question → student_turn → return_to="practice"
  hint     → practice（hint_level+1）

grade → student_turn → decide

decide:
  remaining_s <= 0       → summary
  explanation_only       → finish_kp → next_kp
  同 KP 下一题            → practice
  未达标 / 可重讲         → prepare(strategy+1) → explain_kp
  达标 / 放弃             → finish_kp → next_kp
  没有 pending KP         → summary

next_kp → prepare | summary
summary → END
```

- `return_to` 只指向等待/继续节点，不指向 `review_grade` / `example_grade` / `grade`。
- `prepare` 首次进入 → `review_prev`；回边（重讲/下一 KP）→ `explain_kp`，不重复复习。
- `time_check()` 在 `decide` / `next_kp` 前调用，不是节点。
- 记忆读在 `prepare`；写在 `finish_kp` / `summary`，不每轮写。

### 6.2 M2（后续 dispatch）

```text
START → start_lesson → load_context → plan_segments → dispatch

dispatch:
  time_up?          → summary
  no plan?          → plan_segments
  next step EXPLAIN → explain_segment
  next step EXAMPLE → explain_segment
  next step CHECK   → ask_check
  no steps left     → finish_kp

explain_segment → dispatch
ask_check → grade → decide
decide:
  re_explain → explain_segment
  next_step  → dispatch
  next_kp    → next_kp
  summary    → summary
finish_kp → next_kp
next_kp → load_context | summary
summary → END
```

- `dispatch` 用条件边，不用 LLM。
- 图的 recursion limit 设上限；`MAX_REPLANS`/`MAX_ATTEMPTS`/`max_steps` 防循环。

## 7. Interrupt 清单

| 位置 | 用途 | resume |
|---|---|---|
| `review` | 2 道复习题答案 / question | `{answers, think_s}` |
| `worked_example` | 例题 submit / skip / question | `{action, answer?, think_s?}` |
| `practice` / `ask_check` | 学生作答 / question / hint | `{submission_id, answer, think_s}` |
| `student_turn` | continue / question / retry | `{type, text?}` |
| `start_lesson`（可选） | 课时不足/确认继续 | `{action: continue/end}` |
| `ToolInterceptor`（M2） | 敏感工具审批 | `{approved: bool}` |
| 内容流水线（M2） | 管理员审题 | `{action: approve/edit/reject}` |

`review_grade` / `example_grade` / `grade` 不是 interrupt（中断等待）节点，不接收 `question`，也不作为 `return_to`。

## 8. Checkpoint / 对账

- `thread_id = student_id:chapter_id`。
- `submission_id` 服务端派生：`hash(thread_id, superstep, item_version_id, attempt_no)`；客户端不生成。
- `commit_step()`：checkpoint → `answer`（幂等 `submission_id`）→ `kp_progress`（从 answer 重算）→ `event`。
- resume：checkpoint 为主；`answer` 缺当前 superstep 的 `submission_id` → 重放 DB 写；`kp_progress` 落后 → 从 answer 重算；`pending_commit_id` 仅 debug。
- 新 lesson：同 thread；`start_lesson` 注入新 session/time；清 stale interrupt。
- `summary → END` 只表示本节结束；下一节同 thread 重入 START；`chapter_complete` 从 `v_chapter_progress` 读。
- W2 1h spike 验证 END 重入/stale interrupt；不行改 `thread_id=student:chapter:lesson_session` + 从 `kp_progress/answer` 重建。
- 故障测试：checkpoint 后、DB 写前 kill；resume 后必须补写且不重复计 evidence。

## 9. Context 管理

| 层 | 内容 | 策略 |
|---|---|---|
| System | 角色、教学原则、输出格式 | 稳定前缀，缓存 |
| KP | 当前 segment blocks、公式、visual | 按需；不整章 |
| Student | kp_progress、cycle、strategy、最近错答 | 紧凑摘要 |
| History | 本节最近 N 轮 | 窗口 + 摘要 |
| Tool results | 公式/例题/图示 | 结构化、短 |
| Plan | LessonPlan / execution_res | 存 checkpoint，不进 prompt 全文 |

- `explain_agent` 每次模型调用前压缩 messages；丢弃 tool transcript。
- checkpoint 只保留最近 N 轮 + 摘要；跨节只留 KP/strategy/错答摘要。

## 10. 失败与 fallback

| 失败 | 处理 |
|---|---|
| planner 输出非法 JSON/schema | 确定性 LessonPlan |
| explain_agent 超 max_steps/超时/超成本 | fallback 到确定性 explain prompt |
| LLM provider timeout | 重试 1 次 → fallback 模型 → 结束本次课 |
| grade 抛错 | `needs_judge`/`error`；不计 evidence；继续 |
| 无 approved item | 跳过 check；explanation_only 或 abandon |
| checkpoint 与 DB 不一致 | 重放 + 从 answer 重算 |
| 时间到 | summary + checkpoint；下一节续 |

## 11. M1a vs M2

### M1a（现在）

```text
START → begin → prepare（memory 读）
      → review_prev（可选）
      → review（interrupt）→ review_grade（source=2）
      → explain_kp（LLM + 有界 tool 切片）
      → worked_example（interrupt）
      → example_grade → example_solution
      → practice（interrupt）
      → grade → student_turn → decide → ...
```

- 无 LessonPlan；`explain` 内加一个有界 tool 切片：`lookup_formula` + `max_steps=2` + 工具选择 eval。
- 输入：numeric 多字段 + short_text；mc/symbolic/visual/multi_part M2。
- 先做稳：状态、checkpoint、interrupt、eval、时间盒。
- `ask_check` 支持多字段 numeric；按 KP 出题。
- 记忆最小版：`lesson_summary` + strategy_effect + misconception；`summary` 写，`prepare` 读。
- 学生提问先不设上限；时间/成本兜底；作答前不泄漏答案。

### M2（产假/之后）

- 加 `LessonPlan/LessonStep` + `dispatch` + `explain_agent` + 只读工具 + grounding + fallback。
- 加 `ToolInterceptor`（敏感写操作审批）。
- 加 segment↔item 映射，做到“讲一段出一题”。
- 加完整 `student_memory` + `MemoryExtractor` + `MemoryRead/Write middleware` + 管理员确认。
- 加 `review_prev` 的题库选择、`worked_example`、`student_turn/followup_agent` 的完整 eval。

## 12. 代码结构建议

```text
runtime/teaching/
├── graph.py            # build_graph、节点注册、边
├── state.py            # TeachingState
├── plan.py             # LessonPlan/LessonStep + validator + deterministic fallback
├── nodes/
│   ├── start.py
│   ├── context.py
│   ├── plan.py
│   ├── review.py       # review / review_grade
│   ├── explain.py      # M1a
│   ├── example.py      # worked_example / example_grade / example_solution
│   ├── check.py        # practice / ask_check
│   ├── grade.py
│   ├── student_turn.py # student_turn / followup_agent
│   ├── decide.py
│   ├── finish.py
│   └── summary.py
├── agents/
│   └── explain_agent.py  # M2 子图
└── tools/
    └── readonly.py       # get_kp_context/lookup_formula/...

domain/
├── teaching.py          # 纯函数：mastery、routing、gate
├── commit.py            # commit_step + 对账
└── repositories.py      # DB 访问，无框架依赖
```

- `domain/` 不 import LangGraph；`runtime/` 只做编排。
- 图状态与 DB 状态分离；`kp_progress` 是查询/投影，checkpoint 是执行态。

## 13. Eval hooks

- 每个节点写 `event` + trace（LangSmith）。
- `teaching_flow` case：脚本化学生动作，断言 outcome（passed/abandoned/timeout）。
- `llm_quality` case：讲解 rubric、groundedness。
- M1a tool 切片：工具选择正确率、groundedness、fallback 率、步数/延迟/成本；plain vs tool A/B。
- 失败 case：timeout、judge failure、cost cap、no items、resume、abandon。
- memory：lesson_summary 命中、misconception precision、strategy_effect 是否提升。
- follow-up：作答前不泄漏答案；feedback 后 grounded；无硬上限但时间/成本可控。
- review：2 道复习题不计 mastery；`review_grade` 写 `answer(source=2)` 幂等；`review` 中的 `question` 回 `review`。
- example：`example_grade` 不写 `answer`/`kp_progress`；`skip` 直接进 `example_solution`。
- student_turn：5 个入口；`return_to` 不指向判分节点；`retry` 复用同一题。
- M2 agent case：strategy 多样性、完整 explain_agent。
- `LessonPlan` 可快照进 checkpoint/eval，保证可复现。

## 14. 待定问题

1. Segment 分组：按 `lesson_block` 还是老师预定义 section？需要 section↔item 映射。
2. 每段是否必须有 check item？没有时跳过、生成、还是用 KP 题。
3. `LessonPlan` 是每 KP 生成，还是每章生成？本设计选 **每 KP**。
4. M2 用 LangChain `create_agent` 还是手写 model/tools loop？建议手写有界 loop 或 `create_agent` + max_steps/middleware。
5. 图已 END 后的整章重学：M2 用 enrollment/attempt。
6. W2 END 重入 spike 结果；不行是否接受 per-lesson thread。
7. 多值 numeric 的 UI/判分细化。
8. 节点粒度：暂不改；后续是否切 5 节点。
9. 记忆保留/删除/同意；真实学生前 DPIA。
10. 追问不设上限后的成本/延迟兜底策略。
11. 上节回顾选哪些题、何时触发、是否计入 mastery（建议不计）。
