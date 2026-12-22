# T16 执行清单

按顺序实现，每步保持可运行：

1. **契约与文档先定**
   - `docs/frontend-contract/types.ts` 与 `frontend/src/api/contract.ts`：`PromptActionId` 加 `rephrase`、`check_step`；`ActionType`/`StudentAction` 加 `rephrase`、`check_step {draft?}`；`FeedbackPrompt` 加可选 `known?: string[]`、`next_step?: string`。
   - `docs/contracts.md`、`docs/frontend-api.md` 补充动作语义、服务端映射（question/skip）与反馈字段；保留旧快照兼容说明。

2. **服务端 view / service / 图**
   - `api/view.py`：`_build_continue_prompt` 追加 `rephrase`、`skip`（仅 explain 阶段）；`_build_question_prompt` 在 practice/example 追加 `check_step`（review 不加）；反馈 prompt 生成 `known`/`next_step`（practice 与 review，确定性规则，不暴露阈值/次数）。
   - `api/service.py`：允许并映射 `rephrase` → `question` 固定文本、`check_step` → `question`（校验 `draft` 字符串 ≤1000 字；空/缺少走通用单步检查文本）；`skip` 在 explain 闸门放行（action 合法性依 prompt actions 校验）。
   - `runtime/teaching/nodes.py`：`student_turn` 在 `last_node == "explain_kp"` 收到 `Skip` 时 `Command(goto="worked_example", update={"explain_done": True, "explain_index": len(explain_segments), "pending_question": None})`；其他阶段 skip 仍报错。不改 decide/过关规则。
   - 后端单测：view 动作/反馈、service 校验与映射、graph explain skip（含跳过后 worked_example/practice、追问/提示/草稿行为不变）。

3. **前端 Dock / controller / reducer / Timeline / styles**
   - `Dock.tsx`：`KNOWN_ACTION_IDS` 加 `rephrase`、`check_step`；按钮渲染与禁用态；`FeedbackBody` 渲染 `known`/`next_step` 并兼容旧 prompt；辅助动作在 320/390 宽度可换行可达。
   - `useLessonController.ts`：`performAction` 处理 `rephrase`（发动作、不清草稿）与 `check_step`（由当前草稿生成 `draft` 文本、不清表单与 askDraft、不提交、不消耗机会）；`skip` 在 continue prompt 放行（当前已允许，确认无回归）。
   - `lessonReducer.ts` / `format.ts` / `Timeline.tsx`：确认切换辅助保留 values 与 askDraft；历史条目保持学生可读；如有需要补充样式。
   - `styles.css`：辅助按钮/反馈块布局与移动端适配。

4. **mock 与 fixture**
   - `frontend/src/api/mockTransport.ts` 支持 `rephrase` / `check_step` 走追问流；相关 fixture/prompt 带出新动作与反馈字段；旧 fixture 仍可解析。

5. **验证**
   - `.venv/bin/python -m unittest discover -s tests`
   - `.venv/bin/python -m app.eval`
   - `cd frontend && npm run lint && npm run build`
   - 用 mock 与临时库回放相关 UI（Chrome/Playwright），记录宽度检查结果。
   - 在 `prd.md` 追加验证记录（复现条件、结果、未验证项），不要勾掉未验证的验收项，不要提交或归档（由主会话负责）。
