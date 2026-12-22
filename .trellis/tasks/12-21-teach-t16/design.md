# T16 学生节奏与反馈 · 技术设计

## 范围与原则

- 不改教学主图流程、判分规则、掌握度统计和过关阈值；只补充按阶段下发的辅助动作和学生可读反馈。
- 服务端是动作列表的唯一来源：`api/view.py` 在 prompt `actions` 里下发辅助动作，前端原样渲染未知/已知动作按白名单执行。
- 不新增图事件类型。新增辅助动作在 API 适配层 `api/service.py` 映射为既有图事件：
  - `rephrase` → `{"type": "question", "text": <固定讲解请求>}`，复用 followup_agent 讲解期追问路径（作答前可见性，不泄露答案），回答完回到原 explain 闸门。
  - `check_step` → `{"type": "question", "text": <由草稿组成的单步检查请求>}`，复用 followup_agent 原题追问路径，回答完回到原题并保留已填值。
  - `skip` → 既有 `{"type": "skip"}`，图 `student_turn(last_node="explain_kp")` 收到 SKIP 时跳到 `worked_example`（跳过剩余讲解 = "我想自己试"）。
- 新增前端字段全部可选，旧快照/旧 fixture 缺少字段时前端走原有渲染，不崩。

## 阶段辅助动作

| 阶段 | prompt | 新动作 id | 文案 | 行为 |
|---|---|---|---|---|
| 讲解段落停顿 | `ContinuePrompt`（stage explain） | `rephrase` | 换种讲法（secondary） | 发 `rephrase` → 服务端转 `question` 固定文本请老师换讲法；`explain_index` 不变，不写作答/掌握证据 |
| 讲解段落停顿 | `ContinuePrompt`（stage explain） | `skip` | 我想自己试（secondary） | 发 `skip` → 图学生闸门直接进 `worked_example`（无例题时自动进 practice），`explain_done=True`、`explain_index=len(explain_segments)` |
| 练习/例题作答 | `QuestionPrompt`（stage practice/example） | `check_step` | 检查一步（secondary） | 发 `check_step {draft}`（前端把已填草稿组成一句话）；服务端转 `question`，老师只检查当前一步；不提交、不消耗作答机会、不清空草稿 |
| 复习题、反馈门 | — | — | — | 不提供上述辅助（复习无 hint/辅助） |

动作顺序（服务端 `actions`）：continue(primary) → rephrase(secondary) → skip(secondary) → question(ghost)；练习提交 submit(primary) → hint(secondary) → check_step(secondary) → question(ghost)；例题 submit(primary) → skip(secondary) → check_step(secondary) → question(ghost)。

### 草稿保留

- 发送 `rephrase` / `check_step` / `skip` 不清空 `form.values`、`form.askDraft`，也不改变 `askOpen`。
- 只有真正发送 `question`（问老师）时才沿用现有 `ASK_SENT`（清 `askDraft`）。
- 讲解流式期间 `askDraft` 保留、发送按钮禁用（现有行为）；切换辅助不丢答案。
- 新题仍按 `question_id` + attempt epoch 清空；提示/追问/辅助回到同一题时保留值（沿用 P5）。

### 前端交互

- `PromptActionId` 增加 `rephrase`、`check_step`；`StudentAction` / `ActionType` 增加同名动作（`check_step` 携带 `draft?: string`，≤1000 字）。
- `Dock.tsx` / `useLessonController.ts`：
  - `performAction('rephrase')` 直接发 `rephrase`，不动表单和 `askDraft`；
  - `performAction('check_step')` 从当前 `prompt.kind === 'question'` 的 `state.form.values` 生成草稿摘要：numeric 取已填字段 `label=value（unit）`；multi_part 取已填小问；short_text 取已填文字；全部为空时发通用请求（"请提示我这道题第一步从哪里开始，先不要给完整答案"）。
  - `ActionRow` 按服务端顺序渲染；`KNOWN_ACTION_IDS` 加新 id；未知 id 仍忽略。
- 移动端：动作按钮可换行、不遮挡输入区；检查 320/390 宽度下按钮可达。
- 流式/忙碌时新按钮与现有按钮一样禁用；追问流式提示沿用 "老师正在回答你的追问…"。

## 反馈：已会内容与下一步

`FeedbackPrompt`（practice 与 review）新增可选字段：

```ts
known?: string[];      // 学生已会/已经完成的，1–2 条短句
next_step?: string;    // 明确下一步动作，与当前 actions 一致
```

`api/view.py` 确定性生成（不调 LLM，不暴露 `threshold`、`evidence_n`、`level` 数值或"阈值/次数"术语）：

- practice `correct`：`known` 用 support 对应的学生句（独立答对 / 提示后答对说明方法会了 / 提问后答对 / 重做验证 / 情况未知但要肯定）；若 `mastery.level >= mastery.threshold` 可补一句"这个知识点已经达到通过标准"（只给结论不给数值）。`next_step`：按 actions 有 continue → "点「继续」进入下一步"。
- practice `incorrect` / `partial`：`known` 说明这次作答已保存、不扣正确记录；若该 KP 已有答对记录可补"这个知识点你已经有过答对记录"；`next_step`：actions 含 retry → "先看上面的反馈，改好后点「再试一次」；也可以点「检查一步」或「问老师」"；否则 → "先看反馈确认哪一步出错，再点「继续」；也可以「问老师」"。
- `needs_judge` / `error`：`known` 说明作答已保存、不计分不判错；`next_step` 按是否有 retry 给"点「再试一次」重新判分"或"点「继续」，老师之后会复核"。
- review（practice 之外的诊断题）：`known` 说明复习不计入本章掌握记录；`next_step` 按 actions 给"点「继续下一题」"或"点「继续」回到讲解/学习"。

前端 `Dock.tsx` `FeedbackBody`：

- 新版 prompt 有 `known` / `next_step` 时，渲染「已会内容」列表和「下一步」提示（样式与 `mastery-line` 协调，移动端不挤）。
- 旧快照缺字段时退回现有 support 文案，不显示阈值数字。
- `Timeline.tsx`：历史练习/复习条目统一使用学生可读的 support 文案；不展示阈值/证据次数；新追问（换种讲法/检查一步）按 `FollowupEntry` 正常展示，阶段标签保持"讲解中/练习中/例题中"。

## 契约、mock 与兼容

- 同步 `docs/frontend-contract/types.ts` 与 `frontend/src/api/contract.ts`（二者保持一致）。
- `docs/contracts.md`、`docs/frontend-api.md` 记录新动作语义、服务端映射与反馈字段。
- mock transport 支持 `rephrase` / `check_step`（按 question 追问流处理）并在相关 fixture/prompt 中带出新动作与 `known`/`next_step`；旧 fixture 保持可解析。
- 旧客户端遇到未知动作 id 仍忽略，不影响提交；旧快照缺新字段按缺省渲染。

## 验证与未验证

- 单测：view 生成的动作/反馈字段、service 动作校验与映射（rephrase/check_step、长度/阶段限制）、图 explain 阶段 skip 路由与幂等、既有回归全部通过；`app.eval` 离线场景通过。
- 前端：`npm run lint`、`npm run build`；Chrome mock 回放讲解辅助、练习检查一步、反馈已会/下一步，检查 1440/390/320 宽度。
- 未验证：真实模型讲解换讲法质量、真实学生试用（留给 T20）。
