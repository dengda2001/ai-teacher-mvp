# Design · practice hint

## 为什么不改 schema / seed

- `item_version` 没有 hint 列，22 道 ch23 题也没有现成 hint 文本；新增列/手写 hint 会违反“数据来自 ai-teacher-extract、不手写、不编造”。
- 用现有 `stem` / `answer_spec` 公开字段 / `solution_steps` / 当前 KP 材料动态生成提示，不改 DB，不需要迁移。

## 数据流

```
student Turn: {type: "hint"}
  → practice(state, event)
      // 图运行：LangGraph resume 会从头重跑节点，event 入参仍是 None，
      // {"type":"hint"} 是从 interrupt(payload) 返回的；直接传参 path 也要处理。
      new_level = state.hint_level + 1
      hint_text = generate_hint(...)
      → Command(goto="practice", update={
            current_item_version_id, answer_attempt,
            hint_level: new_level, hint_text, submission: None, ...
        })
  → practice(state 无 event) 重新 interrupt(payload)
      payload = {
        type: "practice_question", ...,
        hint_level, hint: state.hint_text (缺失时确定性 fallback)
      }
```

- 修复时发现原 `practice` 的 HINT 分支写在 `interrupt(payload)` 之前；图内 resume 时 LangGraph 把 resume 值作为 `interrupt()` 返回值、不会放进 `event` 入参，会落到末尾 `raise ValueError(practice 不接受 hint)`。现在抽出 `hint_command()`，直接传参与 interrupt 返回两条路径都调用它（图级测试覆盖）。

- 提示走 interrupt payload（不新增 `hint_chunk` 流式事件）：重新 interrupt 本身就是契约里的返回点，现有前端/API 读取 `practice_question` payload；本轮不改前端与 API。
- `hint_text` 存入 checkpoint state，避免 resume/re-interrupt 重跑节点时重复调用 LLM。
- 新题/换 KP/retry/下一题等重置 `hint_level=0` 的位置同步清空 `hint_text`。

## 内容来源

1. **Teacher.hint（主路径）**
   - `Teacher` 协议新增 `hint(item, kp, material, state, hint_level) -> str`。
   - `LLMTeacher.hint()` 使用 `prompts/system/base.md` + `prompts/teachers/<subject>.md` + `prompts/hint/base.md`。
   - LLM payload 只给公开字段（stem、answer_type、fields 的 key/label/unit），不给 answer_spec 的 value/tolerance；`solution_steps` 仅作为内部思路参考并明确禁止复述结果。
   - 调用 `gateway.complete`（purpose=`hint`，带 trace_id / prompt_hash / hint_level），支持环境变量 `LLM_HINT_MAX_TOKENS`（默认 256）。
2. **确定性 fallback**
   - 位于 `runtime/teaching/hints.py`，不依赖 LLM。
   - 从 `solution_steps` 提取无数字的符号关系式（如 `V = IR`），从 `answer_spec` 只取字段 label/unit；按 hint_level 输出：
     - level 1：求哪些量 / 应回忆什么公式或要点；
     - level 2：下一步该用哪条关系式 / 如何组织要点；
     - level 3+：列出方法步骤/要点，但仍不给最终数值或答案句。
   - short_text 概念题无公式时用题干命令词给结构提示，不摘抄答案句。
3. **不泄漏校验**
   - `hint_leaks_answer(text, item)`：
     - numeric：抽取文本数字，与每个字段 `value` / `tolerance` 数值逐项比较（兼容 `4` / `4.0` / `8 640` 等格式）；命中即视为泄漏。
     - short_text/general：不得包含完整 `answer`，不得照抄任一 `solution_steps` 句；不得包含解答结果数值（取 `=` 后结果中的数字）。
   - Teacher 抛错、返回空、或命中泄漏校验 → 使用确定性 fallback；fallback 也再校验，最终兜底为不含数字的通用安全提示。

## 边界与权衡

- 只修 `practice`；`review` / `worked_example` 不接受 hint，留给后续。
- 不新增流式事件，避免未完成的 API/前端改造负担；payload 可立即展示。
- 不写 `answer` / `kp_progress` / mastery；保留 `event.name=HINT_USED` 幂等事件日志。
- 不改 `frontend/src`、schema、seed 数据。
