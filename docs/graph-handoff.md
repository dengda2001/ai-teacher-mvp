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
- **输出**：`lesson_session_id`、`ends_at_ms`、`chapter_complete`；`time_budget_s` 从 `lesson_session` 读，`remaining_s` 现算；章节完成由 `v_chapter_progress` 判断。
- **DB**：先 `get_active` 读 `lesson_session`；只有没有 active 时才调用 `expire_stale`（只清理 `started_at IS NULL` 且超时的 `scheduled` → `expired`）。
- **不变量**：一个学生同章最多一个 active；`chapter_id` 非空；**不扣课时**；**overdue active 不静默过期**。
- **失败**：没有 active → 让 API 建；章节完成 / 时间到 → 去 `summary`。
- **验收**：能 resume 同一 active（含超过 40 分钟 + 60s grace 的 overdue active，由 `route_after_begin` 的 `time_check` → `summary` 结算 TIMEOUT）；scheduled 过期能清理；章节完成能识别。
- **提示**：先找 active；有就复用 `ends_at`（即使已超时，也交给 summary 以 `ended_reason=TIMEOUT` 收尾）；没有才让 API 建新 session；扣费在 API，不在这里。
- **不要做**：创建 session、扣课时、读整章内容、静默过期 active 课次。

### `prepare`

- **目的**：选当前 KP；装配 context_pack + memory_pack；首次进入章节时补齐 `kp_progress` 行。
- **输入**：`student_id`、`chapter_id`、进度/内容/记忆 repo。
- **输出**：`kp_id`、`context_pack`、`memory_pack`、`strategy`/`cycle`/`answer_attempt`、`assessment_mode`/`threshold`/`min_evidence`。
  - `context_pack`：`kp`、`blocks`、`equations`、`visuals`、`examples`、`practice_items`；**不含 answer/answer_spec/solution**。
  - `memory_pack`：`{"kp_id", "entries"}`。
- **DB 读**：`kp_progress`、`lesson_block`、`equation`、`visual`、`item/item_version`、`student_memory`。
- **DB 写**：首次进入章节时 `seed_for_chapter` 补 pending 行；选中 pending 且 KP 内容校验通过后 `mark(current)`（同章旧 current 自动降回 pending）；已 current 不重复写。跨课次继续同一 current KP 时从 `kp_progress` 恢复 `cycle/strategy`。
- **不变量**：只当前 KP；同学生同章最多一个 current；memory 取 5–10 条；不塞整章；练习前不把答案塞进 context。
- **失败**：没有可选 KP → `kp_id=None`（图去 summary）；超时 → 路由到 summary；没有 approved item → explanation_only；KP 内容缺失 → 报错且不 mark。
- **验收**：state 的 `kp_id` 为 current/pending 时优先；否则 current；否则第一个 pending；选中 pending 后 DB 状态为 current；全 done/passed → `kp_id=None`；context 不含答案。
- **提示**：先看 state 的 `kp_id`（next_kp/re-explain 已选好）；否则 current；再否则 pending。同一个 KP 重讲保留 `strategy/cycle`；新 KP 重置。
- **不要做**：查整章、把 memory 全量塞入、把答案塞进 context_pack。

### `review_prev`

- **目的**：读最近一条 lesson_summary，从 `structured.weak_kp_ids` 抽最多 2 道 approved practice；没有就跳过。
- **输入**：`student_memory(kind=3)`、`structured.weak_kp_ids`、item repo、`now_ms`（用于 5 分钟 deadline）。
- **输出**：有题 → `review_items`、`review_index=0`、`review_done=False`；没题 → `review_done=True`、`review_items=[]`。
- **DB 读**：`student_memory`、`item/item_version`。
- **不变量**：最多 2 题；按 weak KP 顺序；同一 version 不重复；**不计 mastery**；不随机复习。
- **失败**：没有上节 / 没有 weak KPs / 没有可用题 → 直接 `explain_kp`。
- **验收**：无上节跳过；有 weak KPs 时选 1–2 题；没有 weak 信息不硬凑。
- **提示**：先找最近一条 lesson_summary（按 `last_seen_at`）；`structured` 支持 `weak_kp_ids` / `weak_kps` / `weak_points`；`weak_points` 里的 dict 取 `kp_id`。

### `review`

- **目的**：`interrupt` 出 `review_items[review_index]` 这一道复习题，只收学生答案；不判分、不写库。
- **输入**：`review_items`、`review_index`、item、`now_ms`、`review_deadline_ms`。
- **输出**：`submission`（当前题答案）→ `review_grade`；`question` → `student_turn`（`last_node="review"`）。
- **continue**：未到 deadline 时收到 `continue` 视为无害重发：自循环重新 interrupt 同一题（同一 `q_id`，不推进 `review_index`）；到/过 deadline 时在解析事件前直接走超时分支。
- **DB**：只读；写 event；**不写 answer/mastery**。
- **不变量**：一题一题出；`review_items` 预选后不重选；5 分钟；复习不阻塞本节。
- **失败**：学生提问 → `student_turn`，`last_node="review"`；followup 回答完直接回 `review` 重新 interrupt 当前题；超时 → `review_done=True`、`review_timeout=True` → `explain_kp`（先做薄弱点回顾，不结束本节）。
- **不要做**：不要在 `review` 里判分；不要重新选 `review_items`。
- **验收**：resume 后回到同一 `review_index`；continue 重发不换题/不推进；超时不直接 summary；`review` 本身不产生 mastery。

### `review_grade`

- **目的**：对 `submission` 调用 `grade_item(source=2)`，写 `answer(source=2, attempt_no=1)`，生成当前题反馈；不计 mastery。
- **输入**：`submission`、`review_index`、`review_items`、`now_ms`。
- **输出**：`last_feedback`、`last_submission`、`review_result={item_version_id, verdict, score, detail, feedback, index, total, has_more}`、`last_node="review_feedback"`；`review_index+1`、`review_done=not has_more`；`Command(goto="student_turn")`。
- **DB**：写 `answer(source=2)` + `answer_submitted` event；**不写 `kp_progress`/mastery/memory**。
- **不变量**：`source=2`；`attempt_no=1`；`submission_id` 含 source；`submission` 用后清空；不接收 `question`；判分后必须经 `student_turn` 的 `review_feedback` 闸门（`options=["continue","question"]`，无 retry）。
- **反馈闸门边界**：`continue` 清 `review_result`/`last_submission`/`current_item_version_id`（避免后续 explain 阶段追问把旧复习题注入 `current_item`）；还有题回 `review` 出下一题，否则 `review_end` → `explain_kp`。已判分停在反馈门后 review deadline 到期：`continue` 若还有剩余题经 `review` 入口走超时分支（`review_timeout=True`），最后一题直接 `review_end`（`review_timeout` 保持 False，无剩余题被跳过）；反馈门 `question` 仍由 `followup_agent` 回答（仅受 lesson 时间盒约束）并返回同一门。
- **失败**：判分异常 → `needs_judge`；仍然进入反馈闸门。
- **验收**：`answer(source=2)` 幂等；mastery 不变；`review_index` 正确推进；同题 practice/diagnostic 不撞唯一键；feedback 闸门 payload 正确。

### `explain_plan`

- **目的**：用 Planner（LLM）把当前 KP 拆成 1–4 个讲解段；和 review 分支并行。
- **输入**：`context_pack`（kp/blocks/equations/visuals）。
- **输出**：`explain_segments`、`explain_plan_key=kp_id:strategy:cycle`、`explain_index=0`、`explain_done=False`。
- **防重入**：同 key 且已有 `explain_segments` → 直接 no-op，不再调用 Planner；strategy/cycle/KP 变化才重规划。
- **Prompt**：`prompts/system/base.md` + `prompts/teachers/<subject>.md` + `prompts/explain/plan.md`。
- **不变量**：只引用当前 KP 的 block；不漏 block；不返回答案/题目；最多 4 段。
- **失败**：LLM 超时/非法 JSON/漏 block → 确定性分组（每 2 个 block 一段）。
- **不要做**：写 review 状态、写 DB、把 plan 当教学内容。

### `explain_kp`

- **目的**：读取 `explain_segments[explain_index]`，只讲当前段；流式输出。
- **review_timeout**：如果 `review_timeout=True`，先用一小段回顾 weak KPs，再进入当前段；讲完清掉标记。
- **输入**：`context_pack`、`memory_pack`、`strategy`、`explain_segments/explain_index`。
- **输出**：流式 `explain_chunk` 事件 + 最终 `AIMessage`；`last_node="explain_kp"`；`review_timeout=False`；最后一段时 `explain_done=True`。
- **防重入**：`explain_done=True` 时再次进入 → 直接 `Command(goto="worked_example")`，不重复讲。
- **流式**：`Teacher.explain_stream(..., on_chunk)` 吐文本片段；节点用 `get_stream_writer()` 转成 `{"type":"explain_chunk",...}`。
- **Prompt**：`prompts/system/base.md` + `prompts/teachers/<subject>.md` + `prompts/explain/strategies/{default,worked_example,step_by_step}.md`；review 超时加 `prompts/explain/review_recap.md`。
- **DB**：只读；写 trace/event；**不写 memory/answer**。
- **不变量**：只当前段/当前 KP；不泄漏练习答案；不重复其他段。
- **失败**：模型超时/超步/空输出 → 确定性模板讲解。
- **验收**：前端能收到逐段 chunk；最终 message 完整；`explain_index` 由 `student_turn` 的 continue 推进；超时能 fallback。

### `worked_example`

- **目的**：`interrupt` 出 1 道例题；学生可以提交、跳过或提问；解答在提交/跳过后才显示。
- **输入**：`context_pack.examples`、`current_item_version_id`、item。
- **输出**：`Command`：`submit → example_grade`，`skip → example_solution`，`question → student_turn`（`last_node="worked_example"`）；followup 回答完直接回 `worked_example` 重新 interrupt 同一例题。
- **DB**：只读；写 event；**不写 `answer`/`mastery`**。
- **不变量**：解答在提交/跳过前不可见；例题不计分；interrupt 重跑复用当前例题。
- **失败**：没有例题 → `practice`；学生提问 → `student_turn`（回答完回 `worked_example`）。
- **验收**：解答隐藏；`skip` 直接进 `example_solution`；不写 mastery。

### `example_grade`

- **目的**：对 `submission` 调 `grader`，只算结果；写 `example_result`；不写库。
- **输入**：example item、`submission`。
- **输出**：`example_result={item_version_id, verdict, score, detail}`；下一节点 `example_solution`。
- **DB**：不写 `answer`/`kp_progress`；不更新 `last_verdict`。
- **不变量**：不计 mastery；不是 agent；文本题可用单次 judge。
- **失败**：判分异常 → `needs_judge`；仍然进 `example_solution`。
- **验收**：结果只影响讲解，不产生 evidence。

### `example_solution`

- **目的**：展示例题解答/对照讲解；不计 mastery。
- **输入**：example item、`submission`、`example_result`、context。
- **输出**：`AIMessage(kind="solution")`；下一节点 `practice`；清空 `submission`/`example_result`/`current_item_version_id`。
- **来源**：`solution_steps` / `explanation` / `answer`；当前为确定性文本，不调 LLM。
- **DB**：只读；写 event；不写 answer/mastery。
- **不变量**：提交/跳过后才进入；可以引用学生答案讲错因。
- **验收**：解答可见；不改变 verdict/mastery。

### `practice` / `ask_check`

- **目的**：出当前 KP 的 approved practice item；`interrupt` 等作答；可给 hint；可提问。
- **输入**：`context_pack.practice_items`、`current_item_version_id`、`cycle`、`answer_attempt`、`hint_level`、`hint_text`、answers 历史。
- **输出**：题目 payload（多字段 numeric / short_text，含 `hint_level` + `hint`）；resume 收 `submit/question/hint`，用 `Command` 分流。
- **选题**：优先复用 `current_item_version_id`；否则选当前 cycle 未做过的题；全做过才复用第一题。
- **hint**：`Teacher.hint(item, kp, material, state, hint_level)`（prompt 在 `prompts/hint/base.md`）；Teacher 未实现/异常/空输出/泄漏答案时走确定性 fallback；结果写 `hint_text` 并随重新 `interrupt` 的 payload 返回，不新增流式事件。numeric 的 `answer_spec` value/tolerance 不得出现在提示文本或 payload。
- **DB**：只读；作答前不写 `answer`/`mastery`；`hint` 只写 state（`hint_level` / `hint_text`）和 `HINT_USED` 事件。
- **不变量**：不泄漏答案；多字段；`source=practice`；interrupt 重跑不换题；提示不重复调 LLM。
- **失败**：没有题时 explanation_only → `finish_kp(passed)`；非 explanation_only 无题 → summary；学生提问 → `student_turn`，`last_node="practice"`，followup 回答完直接回 `practice` 重新 interrupt 同一题（保留 `hint_level`/`hint_text`/`answer_attempt`）；提示生成失败 → 确定性 fallback。
- **验收**：多字段可提交；hint 可点且有分级内容/不泄漏；提问不提交答案；resume 同题；`review` / `worked_example` 暂不支持 hint。

### `grade`

- **目的**：practice 判分；写 `answer`；更新 `kp_progress` 投影；生成 feedback 内容。
- **输入**：item、`submission`、`answer_spec`、`cycle`、`answer_attempt`、`strategy`、`now_ms`。
- **输出**：`last_verdict`（verdict/level/evidence_n）、`last_feedback`；`last_node="grade"`。
- **DB 写**：`answer`（source=0 practice，submission_id 确定性幂等）、`kp_progress`（从首次作答重算）。
- **不变量**：只首次作答（attempt_no=1）进 mastery；`partial` 按 wrong；`needs_judge` 不计 evidence；重复提交不重复计分；不写 memory。
- **失败**：判分异常/needs_judge → 内部重试一次；仍失败 → `needs_judge`，不崩图；仍然写 answer，但 evidence 不变。
- **验收**：4 个转移测试通过；重复提交幂等；level = (1+correct)/(2+correct+wrong)。
- **提示**：先把 answer 序列化成字符串；source=0；写库后从 `first_attempts` 重算，不信任增量。T3a 的 adapter 负责事务/`commit_step`。
- **不要做**：让 feedback 改 verdict；在 grade 里写 memory；把 review/example 的 source 混进 practice 统计。

### `student_turn` / `followup_agent`

- **目的**：共享追问/反馈闸门；入口（review 作答中 / explain_kp 后 / worked_example 后 / practice 中 / grade feedback 后 / review_feedback 后）；不设次数上限。
- **输入**：`event.type`、`last_node`、`pending_question`、`review_items`/`review_index`/`review_done`、question、context、memory。
- **输出**：`Command(goto=...)`；`pending_question` 用后清空；`messages` 按需追加；`student_turn` interrupt payload 为 `{type:"student_turn", last_node, options}`。
- **已有 pending_question**：先 `followup_agent`，不要重复 interrupt。
- **continue 落点**：review→review；explain→下一段/worked_example；worked→worked；practice→practice；**review_feedback→还有题 review / 否则 review_end（清 `current_item_version_id`、`review_result`、`last_submission`）**；grade→decide。
- **question 落点**：`question` 进 `followup_agent`；回答完按 `last_node` 回原阶段：review/worked_example/practice → 原节点重新 interrupt 同一题（不换题、不推进 index、不判分、保留 hint）；explain_kp/grade/**review_feedback** → `student_turn` 闸门。
- **retry**：只有 grade feedback 允许，复用当前题，`answer_attempt+1`；不增加 mastery evidence；`review_feedback` 不提供并拒绝 retry。
- **DB**：只读；写 trace；M2 可产出 candidate memory。
- **不变量**：`last_node` 由 review/explain_kp/worked_example/practice/grade/review_feedback 写（`review_grade` 写 `review_feedback`），`example_grade` 不写；不改 verdict/mastery；不写 `answer`/`kp_progress`；review_feedback continue 不推进 `review_index`，但会清 `current_item_version_id`/`review_result`/`last_submission`。
- **可见性**：`last_node in {grade, review_feedback}` → after_feedback；其余 → before_answer。before_answer 不给答案/完整解法；after_feedback 可讲错因。
- **followup_agent**：`Teacher.answer_stream(question, kp, context_pack, state, on_chunk)`；发 `followup_chunk`；写 `AIMessage(kind="followup")`；清 `pending_question`；按 `last_node` `Command(goto=原阶段 | "student_turn")`（空问题早退同规则）。`review_feedback` 不在 `FOLLOWUP_REENTER_NODES`，回答后回 `student_turn` 重出反馈闸门，保留 `review_result`。
- **失败**：模型超时/超步 → 模板回答；然后按 `last_node` 回原阶段。
- **验收**：各入口的 continue 落点正确；追问回答后回原阶段/闸门正确且不换题；review feedback 阶段 options 仅为 continue/question；explain 的 `explain_index` 能推进；`retry` 只回 practice；追问不改 verdict/库。

### `decide`

- **目的**：纯代码路由；不看 feedback 文本，只看 verdict/level/evidence/时间/剩余题/cycle。
- **输入**：`last_verdict`（verdict/level/evidence_n）、`threshold`、`min_evidence`、`assessment_mode`、`strategy`、`cycle`、`practice_items`、answers 历史、`now_ms`。
- **输出**：`Command`：`practice` / `prepare` / `finish_kp` / `summary`；finish 时带 `kp_outcome=PASSED/ABANDONED`。
- **常量**：`MAX_CYCLES=2`、`MAX_ATTEMPTS=2`；strategy 映射 `0→1→4→None`，不要 `strategy+1`。
- **顺序**：时间到 → summary；explanation_only → finish_kp(passed)；needs_judge/error → 有题下一题、无题 summary（不 abandon）；correct 且达标 → finish_kp(passed)；否则有剩余题 → 下一题；否则 cycle 未用尽 → prepare(next strategy, cycle+1)；否则 finish_kp(abandoned)。
- **下一题**：清 `current_item_version_id` / `answer_attempt=1` / `hint_level=0` / `hint_text=None` / `submission`，让 practice 重新选题。
- **不变量**：不调用 LLM；partial=wrong；needs_judge 不计 evidence 且不 abandon；时间优先。
- **验收**：4 个转移测试；时间到能收尾；`strategy 0→1→4` 正确；剩余题按 answers 计算。

### `finish_kp` / `next_kp`

- **finish_kp**：读 `kp_outcome` 标记 passed/abandoned；写 strategy_effect memory；清 plan/临时 payload；返回 `Command(goto="next_kp")`。
- **next_kp**：找下一个 pending；找到 → mark current → `Command(goto="prepare", update={"kp_id": next_id, "strategy": 0, "cycle": 0})`；没有 → `Command(goto="summary")`。到点时直接 summary，不提前 mark 下一 KP。
- **不变量**：只写 `kp_progress`/memory；不改 `v_chapter_progress`（视图自动算）；strategy_effect 按 kp/strategy 幂等 upsert。
- **验收**：passed/abandoned 区分；章节 gate 正确；next_kp 不重复选 current。

### `summary`

- **目的**：本节结束；写 lesson_summary memory；写 event；结束 `lesson_session`。
- **输入**：本节覆盖 KP、weak points、next review、`v_chapter_progress`、`now_ms`。
- **输出**：`AIMessage(kind="summary")`；`student_memory(kind=3, structured={weak_kp_ids, covered_kp_ids, next_review_kp_ids})`；`chapter_complete`。
- **DB**：`memory.upsert`（memory_key=`lesson_summary:{lesson_session}`，幂等）；`session.update(status=ENDED, ended_reason=COMPLETED/TIMEOUT)`；`event.log(LESSON_COMPLETED/TIMEOUT)`。
- **不变量**：`summary` 只代表本节结束，不代表章节完成；下一节新 thread 可重入；不写原始聊天/PII。
- **失败**：记忆写失败 → 不影响总结；记录错误。
- **验收**：lesson_summary 可被下节 `review_prev`/`prepare` 读到；chapter_complete 从视图读；重复写幂等。

### `time_check` / `hint`

- **time_check**：函数/条件边，不是节点；`remaining_s <= 0` → summary。
- **hint**：事件，不是新节点；回到当前交互节点重新 `interrupt`，不进入下一阶段、不判分。M1a 仅在 `practice` 生效：生成提示文本写入 `hint_text`，payload 带 `hint_level` + `hint`；`review` / `worked_example` 暂不接受 hint。
- **路由方式**：交互节点优先用 `Command(goto=...)`；若改用 conditional edge，需要额外存 `last_action`。

## 2. Claude 提供的测试 fixture（dd 写断言）

| case | 期望 |
|---|---|
| 首题答对 | 仍然问第 2 题，不提前 pass |
| 首题错 → 重讲 → 全对 | 能 pass |
| 全错两次 | abandoned |
| needs_judge | 不计 evidence；不卡死 |
| explanation_only | 讲完即 passed |
| 40 分钟到点 | summary，章节 in_progress |
| overdue active（>40min+60s） | resume/continue 仍加载 → summary 结算 TIMEOUT（lesson_summary + lesson_timeout + ENDED） |
| resume active | 同一 `lesson_session` |
| 作答前提问 | 不泄漏答案 |
| review 一题一题出 | `review_index` 0→1；resume 不重选 `review_items`；continue 重发不推进 |
| review 作答中提问 | `last_node="review"`，followup 回答完回 `review` 重新 interrupt 同题，不进入 `review_grade` |
| review 提交后 | `review_grade` → `student_turn` payload `{last_node:"review_feedback", options:["continue","question"]}`；state 有 `review_result` |
| review feedback continue | 还有题 → 下一道 `review_question`（不重复推进）；最后题 → `review_end` → `explain_kp` 流式；清 `current_item_version_id`，后续 explain 追问不注入旧复习题 |
| review feedback 提问 | after_feedback 可见；回答完回 `student_turn` 重新停在 `review_feedback`；不改 verdict/库；review deadline 到期仍回答并回同一门（仅 lesson 时间盒可拦截） |
| review feedback 到点后 continue | 还有剩余题 → 经 `review` 入口超时 → `review_end`（`review_timeout=True`）；最后一题 → 直接 `review_end`（`review_timeout` 保持 False） |
| worked/practice 提问 | followup 回答完回原节点重新 interrupt 同题（practice 保留 hint） |
| explain/grade 提问 | followup 回答完回 `student_turn` 闸门 |
| review_grade | 写 `answer(source=2)`；mastery 不变；index+1；写 `last_node="review_feedback"` |
| worked_example skip | 直接进 `example_solution`；不写 `answer` |
| example_grade | 只算结果；不写 `answer`/`kp_progress` |
| feedback 后追问 | verdict/mastery 不变 |
| `last_node` | 由 review/explain_kp/worked_example/practice/grade/review_feedback 写；example_grade 不写 |
| 下节 prepare | 新 thread；能读到上节 lesson_summary |

## 3. dd 的实现顺序（对应 T2 D1–D8）

> 条件边统一放 `runtime/teaching/edges.py`：节点只准备 state，边只读 state 返回下一节点名。

1. 先读 `TeachingState` / protocols / 节点签名；确认 `Command` vs conditional edge 的选择。
2. **D1**：`graph.py` 骨架 + `begin` + `prepare` + `review_prev`；per-lesson thread、state 默认值。
3. **D2**：`review` + `review_grade`：一题一题出、resume 不重选、`source=2` 不写 mastery。
4. **D3**：`explain_kp` + `worked_example` + `example_grade` + `example_solution`：解答先藏、skip 直接 solution。
5. **D4**：`practice` + `grade`：`submission`、`answer_attempt`、首次作答计 evidence、幂等。
6. **D5**：`student_turn` + `followup_agent`：`last_node` 静态表、`pending_question`、各入口（含 `review_feedback`）。
7. **D6**：`decide` + `finish_kp` + `next_kp` + `summary` + `time_check`：四条出口。
8. **D7/D8**：interrupt 重跑/恢复、per-lesson checkpoint、转移测试与 graph eval case。
9. 每完成一个节点，向 Claude 讲输入/输出/失败路径；Claude review，不代写。
