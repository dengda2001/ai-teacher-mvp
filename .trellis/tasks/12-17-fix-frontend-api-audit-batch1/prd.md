# 清理前端接口契约与交互原型（批1）

## Goal

按两份只读审计修复 `docs/frontend-api.md`、`docs/frontend-contract/types.ts`、`docs/frontend-contract/fixtures/*.jsonl`、`docs/prototypes/student-interaction.html` 与 `docs/prototypes/screens/*.png` 的自洽性、文档、fixture 与原型正确性问题；不涉及后端/运行时/前端业务代码，不做产品决策，不提交 git。

## Requirements

1. **Turn 形状与图现实**：记录一个 turn 可产出 0..N 个流与多个 timeline 条目；覆盖复习提交/继续、example -> practice、explanation_only 无例题/练习、追问期间复习到点双流、feedback continue decide 的多种落点；delta 按 `stream_id`/`entry_id` 累积；`stream_started` 每个流都有正确 KP/segment 元数据；turn log 支持每 turn 多条目。
2. **时间线重建与持久化**：列清需要服务端 append-only turn log/中间节点更新捕获的字段（追问原文/stage/at_ms、example 提交/跳过/self_check/solution、practice/review 的 submitted/verdict/detail/feedback/hint 历史/attempt_no/at_ms、explain 段元信息/entry id、summary covered/weak/at_ms 与 raw id 渲染、prompt 快照）；给出 `StudentAction -> graph resume dict` 映射表与恢复前校验。
3. **Prompt/表单/截止/总结/类型一致性**：表单身份用 `question_id`+attempt/epoch（`prompt_id` 只做实例标识）；1-based 展示索引与 review 0-based 转换；example 无 progress；移除 followup 不存在字段注释；`prompt` 空值/ended 语义；deadline 映射与 `QuestionPrompt.deadline` 一致性、时钟校准；summary `next` 分支与 chapter_complete；未知类型/未知 prompt 兜底；`SymbolicInput` 预留；`VisualView`/`EquationView` DB 映射；open-lesson snapshot 进度种子；持久 checkpointer/thread 要求；ID 编码规则；方案2升级声明修正；auth TODO(批2)。
4. **Fixtures 重写**：每个 fixture 是语义合法、自洽的独立课次/链条；snapshot.timeline 完整累积；prompt 事件与终帧一致；version/seq 单调；动作对当前 prompt 合法；含 01–06 及稳定复习题 fixture（如适用）；运行校验脚本验证。
5. **原型修复 + 截图**：KP ordinal、动态过期态、通用追问回原题且保留输入/提示、example 提交自检/跳过区分、契约形状对齐（`evidence_n`、summary 字段、`actions` 渲染顺序）、全部 verdict 样式、summary 正常完成不显示超时、智能自动滚动/首屏滚底、布局/mobile（dock 完整可见 + 移动进度条）、基础无障碍、无 console/pageerror；重生成全部 clean 截图。
6. **文档索引**：更新 §12 交付物索引与 fixture/原型说明；`tsc --strict` 通过。

## Constraints

- 只修改 task 指定的 owned 文件；不触碰后端/runtime/frontend/agent 代码。
- 所有批2待决事项（P1–P7）只保留清晰 `TODO(批2)` 标记，不发明最终策略。
- 不 git commit / push。

## Acceptance Criteria

- [x] `docs/frontend-api.md`、`types.ts` 与 fixtures 语义一致，含全部批次1修复与 `TODO(批2)` 标记。
- [x] Python fixture 校验通过（JSON 合法、snapshot 完整、prompt 深相等、seq/version 单调、actions 合法）。
- [x] `frontend/node_modules/.bin/tsc --noEmit --strict --target ES2020 --module ES2022 docs/frontend-contract/types.ts` 通过。
- [x] Playwright 遍历所有场景无 console/pageerror，关键交互验证通过，桌面/移动 dock 完整可见。
- [x] 全部 clean 截图重新生成，无 `KP undefined`。

## 实施记录（批1）

- 更新 `docs/frontend-api.md`：turn 形状/多流、timeline 重建字段清单、StudentAction→resume 映射、表单/进度/deadline/summary 语义、持久 checkpointer、ID 编码、方案2修正、P1–P7 `TODO(批2)` 标记；§12 索引同步。
- 更新 `docs/frontend-contract/types.ts`：补 `SymbolicInput*`、`PracticeEntry.attempt`、去掉 followup before/after 注释、统一 `TurnEvent`/`LessonOpenedEvent` 信封、快照与未知类型兜底注释、回放字段注释；`tsc --strict` 通过。
- 重写 `docs/frontend-contract/fixtures/01–09*.jsonl`：独立课次、完整累计 timeline、seq/version 从 1 单调、prompt 事件与终帧深相等、动作合法；校验脚本通过。
- 修复 `docs/prototypes/student-interaction.html`：KP ordinal、动态过期态、通用追问回原阶段并保留输入/提示、example submit/skip 区分、契约字段与 actions 顺序、全部 verdict 样式、summary 正常/章节完成态、智能滚动、非 clean 布局与移动进度抽屉、无障碍、新场景 timeout/complete；重生成 13 张截图。
- Playwright 交互测试 76/76 通过；额外非 clean 布局（1280×800 / 390×844）与多阶段追问测试通过。
