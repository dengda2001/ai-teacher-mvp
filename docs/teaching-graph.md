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
- **END 语义（2026-12-09 更新）**：`summary` = 本节结束；每节课一个 thread（`student_id:chapter_id:lesson_session_id`），下一节新 thread，从 `kp_progress`/`answer`/`student_memory` 恢复；不再需要同 thread 重入的 W2 spike。
- **扣费移出图**：API begin-lesson 事务扣课时；graph `begin` 只读/恢复；`ux_credit_txn_lesson`。

## 0.2 完整教学流程（2026-12-08）

> 可视化版本：`docs/teaching-graph.html`（主图 + student_turn 路由 + 判分路径）。

```text
START
 → begin
 → prepare（memory 读 + context pack）
     ├→ review_prev → review → review_grade（有上节时）
     └→ explain_plan（LLM 分段，与 review 并行）
 → explain_kp（读取 plan 的当前段，流式讲解）
     → student_turn（continue / question）
     → 还有段？explain_kp；否则 worked_example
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

- **begin 的章节完成分支**：`begin` 读 `v_chapter_progress`；`status=2` → `chapter_complete=True` → `summary`，否则 → `prepare`。
- **判分拆成薄节点**：`review_grade` / `example_grade` / `grade` 共享 `grade_item()`；`review` / `worked_example` 只做 `interrupt` 收输入，不在 resume 前写库。
- **复习一题一题出 + 反馈停顿**：`review` 只问 `review_items[review_index]`；答完 `review_grade` 判当前题 → `student_turn` 的 `review_feedback` 闸门（`options=["continue","question"]`，无 retry）；学生看反馈后 `continue` → 下一道 `review` 或最后一题后 `review_end` → `explain_kp`；`review_done` 在最后一题判完/超时后才 True。反馈门 `continue` 清 `current_item_version_id`，避免后续 explain 阶段追问把旧复习题注入 `current_item`。已判分停在反馈门后 review deadline 到期：`continue` 若还有剩余题经 `review` 入口走超时分支（`review_timeout=True`），最后一题直接 `review_end`（`review_timeout` 保持 False，无剩余题被跳过）；反馈门 `question` 仍由 `followup_agent` 回答（仅受 lesson 时间盒约束）后返回同一门。
- **分段计划并行**：`prepare` 后 fan-out 到 `review` 和 `explain_plan`；`explain_plan` 只写 `explain_segments/explain_index`，不碰 review；`explain_kp` 在 join 后直接读 plan。
- **review 的追问分两处**：作答前在 `review` 提问 → `student_turn`（`last_node="review"`）→ `followup_agent` 回答完直接回 `review` 重新 interrupt 当前题，不推进、不进入 `review_grade`；判分后在 `review_feedback` 闸门提问 → `followup_agent` 按 after-feedback 回答，回答完回 `student_turn` 重新停在 `review_feedback` 闸门（`review_feedback` 不在 `FOLLOWUP_REENTER_NODES`；review deadline 到期不会在追问返回时切阶段，仅 lesson 时间盒守卫可拦截）。
- 学生随时提问：`student_turn` 是共享闸门；`last_node` 记录入口，代码静态表决定 question/continue/retry 落点；**先不设次数上限**，由 40 分钟时间/成本兜底。
- 作答前不泄漏答案/解法；feedback 后可讲错因；follow-up 不改 verdict/mastery。
- hint 按钮：`hint` 是事件，回到当前交互节点重新 `interrupt`；M1a 在 `practice` 生效：`hint_level+1` 并通过 `Teacher.hint`（失败/泄漏时确定性 fallback）生成提示文本写入 `hint_text`，在重新 `interrupt` 的 payload 里返回 `hint_level` + `hint`。不进入下一阶段、不判分；`review` / `worked_example` 暂不接受 `hint`。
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
class TeachingState(MessagesState, total=False):
    # 身份 / 会话锚点（ID 类不再展开）
    tenant_id: int
    student_id: int
    chapter_id: int
    kp_id: int | None
    lesson_session_id: int          # thread_id = student:chapter:lesson_session
    current_item_version_id: int | None  # 当前交互 item_version（review/example/practice）；interrupt 前写入

    # 讲解 / 重讲控制
    strategy: int                   # M1a: 0=default,1=worked_example,4=step_by_step
    cycle: int                      # 当前 KP 重讲周期；0=首轮
    answer_attempt: int             # 当前题第几次作答；默认 1，retry +1
    explain_segments: list[dict] | None  # explain_plan 生成的分段；None=未规划
    explain_plan_key: str | None    # kp_id:strategy:cycle；相同则复用 plan
    explain_index: int              # 当前讲到第几段；0=第一段
    explain_done: bool              # 当前 KP 的段是否已全部讲完

    # 复习（一题一题出 + 反馈停顿）
    review_done: bool               # 两题问完/超时后才 True
    review_timeout: bool            # 超时跳过剩余题；explain 先做薄弱点回顾
    review_items: list[int]         # 预选 2 个 review item_version_id
    review_index: int               # 当前第几题：0/1；判分后指向下一题
    review_deadline_ms: int         # 复习 5 分钟截止时间
    review_result: dict | None      # {item_version_id, verdict, score, detail, feedback, index, total, has_more}；review_feedback 闸门/适配层用

    # student_turn / 反馈
    last_node: str | None           # 入口阶段；查表决定 question/continue 落点（含 review_feedback）
    pending_question: str | None    # 当前学生问题原文；student_turn → followup_agent
    last_verdict: dict | None       # {verdict, level, evidence_n}；decide 用
    last_feedback: str | None       # 最近反馈文本
    last_submission: dict | None    # 最近提交；仅 after_feedback（grade/review_feedback）追问可用
    hint_level: int                 # 当前题提示等级；0=未使用
    hint_text: str | None           # 当前题最近一级提示文本；hint_level=0 时为空；跨 interrupt 复用避免重复调 LLM

    # 一次性 payload
    submission: dict | None         # review/example/practice 共用；判分后清空
    example_result: dict | None     # 例题自检结果；example_solution 用

    # 时间
    ends_at_ms: int
    # time_budget_s 从 lesson_session 读；remaining_s 现算，不存

    # 路由阈值（当前 KP）
    assessment_mode: int            # 0=evidence,1=explanation_only
    threshold: float
    min_evidence: int
    chapter_complete: bool          # 从 v_chapter_progress 读；begin → summary 的路由标记
    kp_outcome: int | None          # decide → finish_kp：KPStatus.PASSED / ABANDONED

    # 上下文 / 记忆
    context_pack: dict              # 当前 KP；换 KP 清空；不含 solution
    memory_pack: dict               # prepare 刷新；finish/summary 后清空
    # messages 由 MessagesState 提供；per-lesson thread，不跨 lesson 清空
```

**State 最小原则**：能从 `answer` / `kp_progress` / `v_chapter_progress` 重算的不进 state；只放“跨 interrupt 必须稳定 + 路由必须用”的锚点和控制值。`messages` 靠 per-lesson thread 隔离，prompt 层只取窗口，不回写压缩结果。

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
- 图里的 `begin` 只读/恢复 active session；**不扣费**；注入 `lesson_session_id / ends_at_ms`；`time_budget_s` 从 `lesson_session` 读，`remaining_s` 现算。
- **overdue active 可结算（P4a）**：`begin` 先取 active；overdue active（即使 >40min+60s grace）不静默过期，由 `route_after_begin` 的 `time_check` → `summary` 以 `ended_reason=TIMEOUT` 结算（写 lesson_summary + `lesson_timeout` 事件 + session `ENDED`）。`expire_stale` 只清理 `started_at IS NULL` 的 stale `scheduled` 课次为 `expired`。
- **`summary → END` 只表示本节结束**；每节课一个 thread；下一节新 thread，`chapter_complete` 从 `v_chapter_progress` 读。
- per-lesson thread 已替代同 thread 重入；W2 spike 不再阻塞主路径。

### 5.2 `prepare` / `load_context`（代码 + 检索）

- 选当前 KP：先看 state 的 `kp_id`（可教状态 current/pending 优先，next_kp/re-explain 已选好）；否则 `kp_progress.status=current`；再否则第一个 `pending`；没有可选 → `kp_id=None`，图去 `summary`。
- 选中 `pending` 且 KP 内容存在后，调用 `progress.mark(CURRENT)` 把它设为同章唯一 current；已 current 不重复写；内容缺失时先报错不写。
- 读：KP 标题/anchor、lesson blocks、equations、visuals、approved items、学生 kp_progress、memory。
- 拼 `context_pack`：`kp` / `blocks` / `equations` / `visuals` / `examples` / `practice_items`；**只当前 KP，不塞整章，不含 answer/answer_spec/solution**。
- 拼 `memory_pack`：`{"kp_id", "entries"}`；只取当前 KP + 最近 1–2 条 lesson_summary + confirmed 偏好。
- 初始化/保留 `strategy`/`cycle`：同一个 KP 重讲保留；新 KP 重置为 0。`answer_attempt` 每题从 1 开始。
- 首次进入章节时 `seed_for_chapter` 补 `kp_progress` pending 行；随后选中的 pending KP 标为 current；没有 approved item → `explanation_only`。

### 5.3 `plan_segments`（M2 LLM；M1a 确定性）

- 输入：当前 KP 的 blocks、items、学生状态、strategy 历史。
- 输出：`LessonPlan`。
- M1a：代码生成确定性 plan（EXPLAIN → CHECK → 可选 EXAMPLE）。
- M2：LLM 生成 + schema 校验；失败/超时 → 确定性 fallback。
- **计划是数据**，存 checkpoint；不要每次重新生成。

### 5.4 `explain_plan` / `explain_segment`

**`explain_plan`（LLM 分段，可与 review 并行）**

- 输入：当前 KP 的 `context_pack`（blocks/equations/visuals）。
- 输出：`explain_segments`（1–4 段，每段 `segment_id/title/block_ids/goal`）、`explain_index=0`。
- 只引用当前 KP 的 block；不能跳过必讲 block；不返回答案/题目。
- 失败/非法 JSON → 确定性分组（每 2 个 block 一段）；不让 explain 卡住。
- 和 review 分支并行；只写 plan 字段，不碰 review 状态。
- **防重入**：`explain_plan_key = kp_id:strategy:cycle`；同 key 已有 plan 就 no-op，不重复调用 Planner。
- **explain_segment 防重入**：最后一段讲完设置 `explain_done=True`；再次进入直接去 `worked_example`。

**`explain_segment`（M1a，流式 LLM 节点）**

- 读取 `explain_segments[explain_index]`；只把当前段的 blocks + KP 级公式/图示交给 Teacher。
- `Teacher.explain_stream(..., on_chunk)` 吐文本片段；节点用 `get_stream_writer()` 发 `explain_chunk`，前端实时渲染。
- 最终返回 `AIMessage`；trace token/成本/延迟。
- `review_timeout=True` 时先回顾 weak KP，再讲当前段；讲完清掉标记。
- prompt 统一在 `prompts/system` + `prompts/teachers/<subject>.md` + `prompts/explain/strategies`。

**M1a 已实现：explain 内有界 tool 切片（`max_steps=2`，不改主图节点）**

- `explain_kp` 仍只调用 `Teacher.explain_stream(kp, material, state, strategy, on_chunk)`；切片封装在 `LLMTeacher` 内，只对声明 `supports_tools=True` 的 provider 生效（`OpenAICompatibleProvider`）；`LLM_EXPLAIN_TOOLS=0` 或构造参数 `explain_tools=False` 可关闭；其他 provider/Fake 自动走原单次 `stream` 路径。
- 流程（最多 2 个模型步、最多 1 次工具调用）：
  1. 带 OpenAI `tools`（`lookup_formula(topic)`，schema `topic: string 1..200`）+ `tool_choice="auto"` 的非流式 planning 调用（purpose=`explain_tool_plan`）。
  2. 无 `tool_calls`：该响应正文即最终讲解（steps=1），stream chunks 经 `on_chunk` 发出。
  3. 有 `tool_calls`：只取第一个，经 `execute_tool`（Trace → Allowlist → Schema → Timeout → Tool）执行；把 assistant `tool_calls` + `role:"tool"` 结果追加到 messages，再不带 `tools` 做最终流式调用（purpose=`explain`），chunks 经 `on_chunk` 转发，`max_steps=2` 封顶。
- `lookup_formula` 只读 `equation` + `knowledge_point`（含 formula-sheet KP），不读题库/答案/学生数据；匹配主题、符号、关键词，默认最多 5 条。
- 工具策略 prompt 在 `prompts/explain/tools.md`（仅在启用切片时由 `compose_explain_prompt(..., explain_tools=True)` 加入）：只在当前段需要材料中没有的公式时调用；概念/定义/材料已有公式不调用；绝不为答案调用；最多一次；不提及工具机制。
- 失败与 fallback：
  - 工具被拒绝/参数 schema 错误/超时/异常：写 `tool_denied` / `tool_error` trace，错误作为 tool 结果交回模型继续；summary `fallback` 记录错误码。
  - planning 调用失败：降级为无工具流式讲解（仍计 2 步内）；最终 LLM 失败：`explain_kp` 原有确定性模板 fallback。
  - grounding：允许公式 = 材料 equations/公式 blocks + 工具成功返回公式；归一化后匹配（支持 `P = I²R` 等链式等价写法）；出现材料/工具之外的 `=` 公式判 ungrounded，替换为基于允许公式的确定性 fallback 并写 `fallback=ungrounded`。
- Trace：`tool_call` / `tool_result` / `tool_denied` / `tool_error` / `explain_tool_summary`（steps、tool names、denied/errors、grounded、formula_used、fallback 等，不含 prompt/参数原文/PII/答案）。
- Eval：`evals/cases/tool_slice.yaml` 6 条离线 + 1 条 live；指标见 `docs/eval.md` 的 `summary.tool_slice`。

**M2（完整 `explain_agent` 子图，未实现）**

```text
model → tool_calls? → tools → model → finalize
  ▲                                    │
  └──────────── max_steps ─────────────┘
```

- 只读工具：
  - `get_kp_context(block_ids)`
  - `lookup_formula(topic)`（M1a 已实现）
  - `get_example(kp_id, difficulty)`
  - `get_visual(kp_id)`
  - `get_student_state()`
  - `get_prerequisite(kp_id)`
- `max_steps=3`；超时/超成本 → fallback。
- 输出 schema：`{strategy, explanation, source_refs, visual_ids, check_question?}`。
- grounding：`source_refs` 必须属于当前 KP；失败重试一次，再 fallback 到确定性讲解。
- 内部 messages 只保留本节；最终只把 `explanation` 写回外层 step。

### 5.5 `practice` / `ask_check`（interrupt）

```python
interrupt({
  "type": "practice_question",
  "q_id": item_version_id,
  "stem": "...",
  "answer_type": 0,       # M1a: numeric(多字段) / short_text
  # 注意：seed 数据实际只有 key/label/unit；kind 若源数据提供则白名单透传
  "fields": [{"key":"R","label":"Resistance","unit":"Ω"}],
  "options": [],
  "index": 1,
  "total": 3,
  "hint_level": 0,        # 0=未使用
  "hint": None,           # hint_level>0 时为当前级提示文本
})
resume = Command(resume={
  "type": "submit",
  "answer": {"R":"4.0","P":"36","W":"8640"},  # 多字段
  "think_s": 12.3,
})
```

- 选当前 KP 的 approved practice item；优先复用 `current_item_version_id`；否则选当前 cycle 未做过的题。
- `submit` → `grade`；`question` → `student_turn`（`last_node="practice"`）；回答完回 `practice` 重新 interrupt 同一题（保留 `hint_level`/`hint_text`/`answer_attempt`，不重复调 LLM 生成提示）；`hint` → `hint_level+1`，生成当前级提示并重新 interrupt。
- **提示契约（无 schema 列、无 seed hint 文本）**：
  - M1a 的 22 题没有 `item_version.hint` 列/字段，提示由 `Teacher.hint(item, kp, material, state, hint_level)` 动态生成；prompt 为 `prompts/system/base.md` + `prompts/teachers/<subject>.md` + `prompts/hint/base.md`。Teacher 未实现/抛错/返回空/命中泄漏校验时使用 `runtime/teaching/hints.py` 的确定性 fallback（从 `answer_spec` 公开字段 + `solution_steps` 的无数字符号关系式按等级推导）。
  - 分级：level 1 给方向/所求量/应回忆的公式；level 2 给下一步思路或关系式；level 3+ 给方法步骤/要点；始终不给最终数值或答案句。
  - 防泄漏：numeric 题 `answer_spec` 的 `value` / `tolerance`（含常见格式化/单位缩放形式）不得出现在 `hint` 文本或 payload；`fields` 仍只白名单透传，不含 `value` / `tolerance`。short_text 不照抄 `answer` / `solution_steps` 原句、不返回结果数值。
  - 提示通过重新 `interrupt` 的 payload 返回（不新增 `hint_chunk` 流式事件）；生成结果写入 `hint_text` checkpoint，resume 重建 payload 时不重复调用 LLM。
  - `review` / `worked_example` 暂不接受 `hint`（仅 `practice` 支持）。
- 没有题 → summary；`prepare` 应已标 explanation_only。
- 学生作答后 resume；刷新/断网时 checkpoint 保留 interrupt；作答前不写 answer、不泄漏答案；hint 也不写 answer/mastery。
- `answer_attempt` 新题为 1；复用当前题时保留状态（含 `hint_level` / `hint_text`）。

### 5.6 `grade`（代码 + LLM judge）

- 按 `answer_type`：numeric（多字段）→ 逐字段规则，全对 `correct` / 部分对 `partial` / 全错 `incorrect`；short_text → LLM judge；`needs_judge` 不计分。M1a 不做 mc。
- 写 `answer`：`source=0 (practice)`；`submission_id = hash(thread_id, item_version_id, cycle, answer_attempt, source)`；`cycle`、`attempt_no=answer_attempt`、`strategy`。
- 更新 `kp_progress`：首次作答、`correct_n/wrong_n/evidence_n/level`（从 `first_attempts` 重算）；`partial` 按 wrong；`needs_judge` 不计 evidence。
- 输出 `last_verdict={verdict, level, evidence_n}`、`last_feedback`、`last_node="grade"`；不写 memory。
- `commit_step()`：T3a adapter 负责 checkpoint → answer → kp_progress → event 的事务/幂等。

### 5.7 `decide`（纯代码，返回 `Command`）

```text
if time_check false:                  → summary
if assessment_mode == explanation_only:
    → finish_kp(passed) → next_kp     # 无题 KP，讲完即过；level 不计
if verdict in (needs_judge, error):
    → 有剩余题 → practice（下一题）
    → 无剩余题 → summary（保持 current，不 abandon）
if verdict == correct:
    if level >= threshold & evidence >= min:
        → finish_kp(passed) → next_kp
    elif 有剩余题:
        → practice（下一题）
    elif cycle < MAX_CYCLES:
        → prepare(next_strategy, cycle+1)
    else:
        → finish_kp(abandoned) → next_kp
if verdict in (incorrect, partial):   # partial 按 wrong 计
    if 有剩余题:
        → practice（下一题）
    elif cycle < MAX_CYCLES:
        → prepare(next_strategy, cycle+1)
    else:
        → finish_kp(abandoned) → next_kp
```

- `MAX_CYCLES=2`；`NEXT_STRATEGY={0:1,1:4,4:None}`，不要 `strategy+1`。
- 剩余题 = `practice_items` - answers(source=practice, cycle)；下一题清 `current_item_version_id`、`answer_attempt=1`。
- 到 `finish_kp` 时带 `kp_outcome=KPStatus.PASSED/ABANDONED`。
- `needs_judge` 在 `grade` 内重试一次；仍失败不计 evidence。
- LLM 不参与路由；`partial` 按 wrong；`needs_judge` 不 abandon。

### 5.8 `finish_kp`

- 读 `kp_outcome`（`KPStatus.PASSED/ABANDONED`），更新 `kp_progress.status`；`level`/`evidence_n` 已由 grade 投影。
- 写 `strategy_effect` memory（按 `kp_id:strategy` upsert）；清空当前 KP 的 plan/临时 payload。
- `v_chapter_progress` 自动重算；`Command(goto="next_kp")`。

### 5.9 `next_kp`

- 找下一个 `pending` KP；没有 → `Command(goto="summary")`。
- 有 → mark current → `Command(goto="prepare", update={"kp_id": next_id})`。
- 清 plan/当前题状态；由 `prepare` 重新装 context/plan。

### 5.10 `summary`

- 输出：覆盖 KP、weak KP、`chapter_complete`；M1a 模板化文本；M2 可接 LLM。
- 写 `student_memory(kind=3, lesson_summary, structured={weak_kp_ids, covered_kp_ids, next_review_kp_ids})`；memory_key 按 lesson_session 幂等。
- 写 `event`（LESSON_COMPLETED/LESSON_TIMEOUT）；结束 lesson_session（`status=ENDED, ended_reason=...`）。
- **`summary` 只表示本节结束**，不代表章节完成；`chapter_complete` 从 `v_chapter_progress` 读。
- 下一节新 thread；`begin` 注入新 session/time；上一节 summary 从 `student_memory` 读。
- 记忆读在 `prepare`，写在 `finish_kp`/`summary`；不每步写。

### 5.11 `time_check`

- `remaining_s = ends_at - now`；`<= 0` → `summary`/END。
- 在每个 dispatch 前检查；不依赖客户端计时。
- 到点必须 checkpoint；下一节续。

### 5.12 `review` / `review_grade`

**`review`（interrupt，只收输入；一题一题出）**

- 目的：`interrupt` 出 `review_items[review_index]` 这一道复习题，等 `submit` 或 `question`。
- 输入：`review_items`、`review_index`、item、`answer_spec`、`review_deadline_ms`。
- 输出：`submission`（当前题答案）；下一节点 `review_grade`；`question` → `student_turn`（`last_node="review"`）。
- **continue 优雅处理**：未到 deadline 时收到 `continue` 不报错，自循环重新 interrupt 同一题（同一 `q_id`、不推进 `review_index`、不换题）；到/过 deadline 时在解析事件前直接走超时分支。`submit`/`question` 不变，其它未知事件仍报错。
- DB：只读；写 event；**不写 `answer`/`kp_progress`/mastery**。
- 追问：`question` → `student_turn`，`last_node="review"`；回答完回 `review`，继续当前 `review_index`，不进入判分。
- 不变量：每题一次 interrupt；`review_items` 预选后不重选；`interrupt` 前不判分、不写库；5 分钟到 → `review_done=True`、`review_timeout=True`、`current_item_version_id=None` → `explain_kp`（先回顾薄弱点，不结束本节）；无题/索引越界/题缺失走 `review_end` 时同样清 `current_item_version_id`。

**`review_grade`（判当前题，不等待；判完进入反馈停顿）**

- 目的：对 `submission` 调 `grade_item(source=2)`，写 `answer(source=2, attempt_no=1)`，生成当前题反馈。
- 输出：`last_feedback`、`last_submission`、`review_result={item_version_id, verdict, score, detail, feedback, index, total, has_more}`、`last_node="review_feedback"`、`review_index+1`、`review_done=not has_more`；`Command(goto="student_turn")`（反馈停顿）。
- 反馈闸门：`student_turn` payload `{type:"student_turn", last_node:"review_feedback", options:["continue","question"]}`；**无 retry/hint**。`continue`：还有题（`review_done=False` 且 `review_index < len(review_items)`）→ `review` 下一题（不重复推进 index），否则 → `review_end`（join 后 `explain_kp` 同 turn 流式）；并清 `review_result`/`last_submission`/`pending_question`/`current_item_version_id`。`question` → `followup_agent`（after-feedback 可见），回答完回 `student_turn` 重出反馈闸门（保留 `review_result`）；`retry` 被拒绝。反馈门停留期间 review deadline 到期：`continue` 有剩余题经 `review` 入口走超时分支（`review_timeout=True`），最后一题直接 `review_end`（`review_timeout` 保持 False，无剩余题被跳过）；`question` 只受 lesson 时间盒约束，仍由 `followup_agent` 回答后回同一门。
- DB：写 `answer(source=2)` + event；**不写 `kp_progress`/mastery/memory**。
- 不变量：判分节点本身不接收 `question`；`submission` 用后清空；`submission_id` 幂等（含 source）；复习不改 mastery。
- 失败：判分异常 → `needs_judge`；仍然进入反馈闸门。

### 5.13 `worked_example` / `example_grade` / `example_solution`

**`worked_example`（interrupt，只收输入）**

- 目的：出 1 道例题；学生可 `submit`、`skip` 或 `question`；解答在提交/跳过后才显示。
- 输出：`submission` 或 `skip`；`submit` → `example_grade`，`skip` → `example_solution`。
- DB：只读；写 event；**不写 `answer`/mastery**。
- 追问：`question` → `student_turn`，`last_node="worked_example"`；回答完回 `worked_example`。
- 不变量：解答先藏；例题不计 mastery；没有例题 → 直接 `practice`。

**`example_grade`（可选判分）**

- 目的：对 `submission` 调 `grade_item(source=example)`，只算结果，用于调整解答讲解。
- 输出：`example_result`；下一节点 `example_solution`。
- DB：不写 `answer`/`kp_progress`；可写 event。
- 不变量：不计 mastery；不是 agent；文本题可用单次 judge。
- 失败：判分异常 → 仍然进 `example_solution`。
- 如果例题只做演示、不接收提交，可以省略此节点，`worked_example` 直接到 `example_solution`。

**`example_solution`（展示解答）**

- 目的：展示解答/对照讲解；提交或跳过后才进入。
- 输入：example item、`submission`、`example_result`。
- 输出：解答文本；下一节点 `practice`；清空 `submission`/`example_result`。
- DB：只读；写 event；不写 answer/mastery。
- 不变量：可以引用学生答案讲错因，但不改 verdict/mastery。

### 5.14 `student_turn` / `followup_agent`

- `student_turn`：共享追问闸门（gate），不是每个阶段各建一个 `wait_*` 节点。
- 入口：`review` 作答中、`explain_kp` 后、`worked_example` 后、`practice` 中、`grade` feedback 后、`review_feedback` 后；同一个节点被多次进入。
- 输入：`event.type`、`last_node`、`pending_question`、`review_items`/`review_index`/`review_done`。
- `last_node` 静态表：
  - `review`：question → review；continue → review
  - `explain_kp`：question → student_turn；continue → 下一段 / worked_example
  - `worked_example`：question → worked_example；continue → worked_example
  - `practice`：question → practice；continue → practice
  - `review_feedback`：question → student_turn；continue → 还有题 review / 否则 review_end；**无 retry**
  - `grade`：question → student_turn；continue → decide；retry → practice（同一题）
- 分流：
  - 已有 `pending_question` → 先 `followup_agent`，不再 interrupt。
  - `question` → `followup_agent`；回答完**不**回通用 `student_turn`，按 `last_node` 直接回原阶段：`review` / `worked_example` / `practice` → 原节点重新 interrupt 同一题（同一 `q_id`，沿用 `review_index` / `current_item_version_id` / `hint_level` / `hint_text` / `answer_attempt`）；`explain_kp` / `grade` / `review_feedback` / 其它 → `student_turn` 闸门（`review_feedback` 回到反馈闸门并保留 `review_result`）。`pending_question` 用后清空。
  - `continue` → 静态表的下一节点；explain 的 continue 推进 `explain_index`，最后一段后 `explain_done=True`；`review_feedback` continue 不推进 `review_index`（`review_grade` 已推进），清 `review_result`/`last_submission`/`current_item_version_id`（回到 `review` 时 `review` 会写入下一题题号；进入 `review_end` 后不再残留旧复习题）。
  - `retry` → `practice`，复用 `current_item_version_id`，`answer_attempt+1`，不重新选题；仅 `grade` 且未超 `MAX_ATTEMPTS` 允许，`review_feedback` 拒绝。
  - `student_turn` 自身 interrupt payload 保持 `{type:"student_turn", last_node, options}`；`review_feedback` 的 options 固定 `["continue","question"]`。
- 不变量：不改 `verdict`/mastery；不写 `answer` / `kp_progress`；`last_node` 由 review/explain_kp/worked_example/practice/grade/review_feedback 写（`review_grade` 写 `review_feedback`），`example_grade` 不写。
- `followup_agent`：有界 agent；`answer_stream` 流式输出 `followup_chunk`；写 `AIMessage(kind="followup")`；清 `pending_question`；按 `last_node` 回到原交互阶段（`review`/`worked_example`/`practice` 重新 interrupt 同一题）或 `student_turn`（`explain_kp`/`grade`/`review_feedback`/其它）；after-feedback 可见性覆盖 `grade` 与 `review_feedback`；不改 verdict/mastery。空问题早退也按同一规则路由。
- 追问不设次数上限；由 40 分钟和成本兜底。

## 6. 边与路由

### 6.1 M1a（当前实现）

```text
START → begin
  chapter_complete → summary
  time_check false → summary
  else → prepare

prepare:
  kp_id is None → summary
  time_check false → summary
  review_done → explain_plan
  else → fan-out [review_prev, explain_plan]

explain_plan →（join review 分支）→ explain_kp

review_prev:
  无上节 / 无题 → review_done=True → join → explain_kp
  有上节         → review（review_index=0）

review:
  submit   → review_grade
  question → student_turn（last_node="review"）→ followup_agent → review（重新 interrupt 同题）
  continue → review（未到 deadline 重出同题，不推进 index）
  timeout  → review_done=True, review_timeout=True → join → explain_kp

review_grade:
  → student_turn（last_node="review_feedback", options=["continue","question"]）
  continue:
    还有题（review_done=False 且 review_index < len(review_items)）→ review
    没有题 → review_done=True → join → explain_kp
  question → followup_agent（after_feedback）→ student_turn（review_feedback 闸门）
  retry    → 拒绝（ValueError）

explain_kp:
  讲 explain_segments[explain_index]，流式输出
  → student_turn（last_node="explain_kp"）
  continue:
    explain_index+1 < len(explain_segments) → explain_index+1 → explain_kp
    否则 → worked_example

worked_example:
  submit   → example_grade → example_solution
  skip     → example_solution
  question → student_turn（last_node="worked_example"）→ followup_agent → worked_example（重新 interrupt 同题）

example_solution → practice

practice:
  submit   → grade
  question → student_turn（last_node="practice"）→ followup_agent → practice（重新 interrupt 同题，保留 hint）
  hint     → practice（hint_level+1）

grade → student_turn（last_node="grade"）→ decide
  question（闸门内）→ followup_agent → student_turn
  continue → decide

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

- 交互节点优先用 `Command(goto=...)`，让 `event.type` 直接决定下一节点；如果改用 conditional edge，需要额外存 `last_action`（submit/question/skip/hint/continue/retry）。
- `last_node` 由 review/explain_kp/worked_example/practice/grade/review_feedback 写（`review_grade` 写 `review_feedback`）；`example_grade` 不写。
- `student_turn` 用 `last_node` 静态表决定 question/continue/retry 的落点；不再使用 `return_to`/`turn_kind`。
- 追问回答后 `followup_agent` 按 `last_node` 落点：review/worked_example/practice 回原节点重新 interrupt 同一题；explain_kp/grade/review_feedback/其它回 `student_turn` 闸门。
- `review` 一题一题出；`review_grade` 判当前题后进入 `student_turn` 的 `review_feedback` 反馈闸门；`continue` 再决定回 `review` 还是 `review_end` → `explain_kp`。
- `explain_plan` 与 review 并行；`explain_kp` 需要等 plan 和 review 都完成（join）。
- `prepare` 首次进入 → review/plan；回边（重讲/下一 KP）→ plan/explain，不重复复习。
- `time_check()` 在 `decide` / `next_kp` 前调用，不是节点。
- 记忆读在 `prepare`；写在 `finish_kp` / `summary`，不每轮写。
- thread：`student_id:chapter_id:lesson_session_id`；每节课新 thread，messages 不跨节。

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
| `review` | 当前复习题答案 / question | `{answer, think_s}` |
| `worked_example` | 例题 submit / skip / question | `{action, answer?, think_s?}` |
| `practice` / `ask_check` | 学生作答 / question / hint | `{submission_id, answer, think_s}` |
| `student_turn` | continue / question / retry | `{type, text?}` |
| `start_lesson`（可选） | 课时不足/确认继续 | `{action: continue/end}` |
| `ToolInterceptor`（M2） | 敏感工具审批 | `{approved: bool}` |
| 内容流水线（M2） | 管理员审题 | `{action: approve/edit/reject}` |

`review_grade` / `example_grade` / `grade` 不是 interrupt（中断等待）节点，不接收 `question`；`last_node` 由 review/explain_kp/worked_example/practice/grade/review_feedback 写（`review_grade` 写 `review_feedback`），`example_grade` 不写。

## 8. Checkpoint / 对账

- `thread_id = student_id:chapter_id:lesson_session_id`；每节课一个 thread。
- `submission_id` 服务端派生：`hash(thread_id, item_version_id, cycle, answer_attempt, source)`；客户端不生成；不要用易变的 superstep。
- `commit_step()`：checkpoint → `answer`（幂等 `submission_id`）→ `kp_progress`（从 answer 重算）→ `event`。
- resume：checkpoint 为主；`answer` 缺当前 superstep 的 `submission_id` → 重放 DB 写；`kp_progress` 落后 → 从 answer 重算。
- 新 lesson：新 `lesson_session_id` → 新 thread；`begin` 注入新 session/time；上一节 summary 从 `student_memory` 读；不会带入上一节 interrupt。
- `summary → END` 只表示本节结束；下一节新 thread；`chapter_complete` 从 `v_chapter_progress` 读。
- 每节 checkpoint 需保留/清理策略；不要依赖同 thread 重入。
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
| explain tool 被拒绝/参数错/超时/异常 | 写 trace；工具错误交回模型继续或 planning 失败降级无工具流式；不崩不泄漏 |
| explain 输出编造材料/工具外公式 | grounding 拦截 → 基于允许公式的确定性 fallback |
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
      → review（interrupt 第 0 题）→ review_grade → student_turn（review_feedback）
      → continue：还有题？ review：review_end → explain_kp
      → explain_kp（LLM + 有界 tool 切片）
      → worked_example（interrupt）
      → example_grade → example_solution
      → practice（interrupt）
      → grade → student_turn → decide → ...
```

- `thread_id = student_id:chapter_id:lesson_session_id`；每节课新 thread，上一节 summary 从 `student_memory` 读。
- 无 LessonPlan；`explain` 内有界 tool 切片已实现：`lookup_formula` + `max_steps=2` + 6 条离线 + 1 条 live 工具选择 eval（grounding / fallback / trace 见 §5.4）。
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
├── edges.py            # 条件边：route_after_begin / route_after_prepare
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
├── enums.py            # KPStatus / ChapterStatus / ItemPurpose / AssessmentMode
├── teaching.py          # 纯函数：mastery、routing、gate
├── commit.py            # commit_step + 对账
└── repositories.py      # DB 访问，无框架依赖

prompts/                 # 所有 LLM prompt；节点只引用文件
├── system/
├── teachers/          # physics/chemistry/biology/maths/generic
├── explain/
│   ├── plan.md        # 把 KP 拆成段落
│   ├── strategies/    # default/worked_example/step_by_step
│   └── review_recap.md
├── followup/
├── feedback/
└── eval/
```

- `domain/` 不 import LangGraph；`runtime/` 只做编排。
- 图状态与 DB 状态分离；`kp_progress` 是查询/投影，checkpoint 是执行态。

## 13. Eval hooks

- 每个节点写 `event` + trace（LangSmith）。
- `teaching_flow` case：脚本化学生动作，断言 outcome（passed/abandoned/timeout）。
- `llm_quality` case：讲解 rubric、groundedness。
- M1a tool 切片：工具选择正确率、groundedness（最终 + model 输出）、fallback 率、步数/延迟/成本；`evals/cases/tool_slice.yaml` 覆盖需要公式/不需要公式/未知工具/参数错误/超时/编造公式；plain vs tool A/B 留 M2。
- 失败 case：timeout、judge failure、cost cap、no items、resume、abandon。
- memory：lesson_summary 命中、misconception precision、strategy_effect 是否提升。
- follow-up：作答前不泄漏答案；feedback 后 grounded；无硬上限但时间/成本可控。
- review：2 道复习题不计 mastery；`review_grade` 写 `answer(source=2)` 幂等并进入 `review_feedback` 反馈闸门（continue/question、无 retry）；`review` 中的 `question` 回 `review`，`review_feedback` 中的 `question` 回反馈闸门。
- example：`example_grade` 不写 `answer`/`kp_progress`；`skip` 直接进 `example_solution`。
- student_turn：各入口（含 review_feedback）；`last_node` 不指向判分节点；`retry` 复用同一题且仅 grade 允许；追问回答后回原阶段/闸门且不改 verdict/库。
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
