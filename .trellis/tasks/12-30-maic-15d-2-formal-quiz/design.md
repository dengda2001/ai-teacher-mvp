# MAIC-15D-2 技术设计

## 原生 Quiz 判分与正式判分的隔离

de331b9 原版行为：`components/scene-renderers/quiz-view.tsx` 提交后进入 `lib/quiz/session.ts` 的 `submit`：
- `single` / `multiple` 由浏览器本地 `lib/quiz/grading.ts`（`gradeChoiceQuestions`）按 `answer` key 精确比对判分；
- `short_answer` 提交到 runtime `/quizzes` 判分服务，`lib/server/quizzes/grade.ts` 调 LLM 按 `commentPrompt` 打分并返回 `aiComment`。

正式练习不能使用这两条原生判分链路作为 verdict、成绩或掌握证据。实现约束：

1. **提交拦截**：标准题的 `single` / `multiple` / `short_answer` 和自定义多空题提交前，在本地/runtime 层拦截（例如替换/包装 `QuizSession.submit` 或使用受控提交按钮，仅调用版本/身份/顺序/答案结构校验），**不调用** `gradeChoiceQuestions`、不向 runtime `/quizzes` 发起判分请求，也不把原生 `answer` / `analysis` / `commentPrompt` 当作正式判分依据。
2. **答案隔离**：正式题目的正确选项、参考答案、`analysis`、`commentPrompt` 不进入学生可见课件内容；只保存在服务端/LangGraph 侧。正式题面只携带题干、选项文本（若有）和空白结构。
3. **唯一正式路径**：校验通过后由 BFF 生成唯一 `formal.answer_submitted`（携带学生/课程版本、`questionVersionId`、`attemptId`、`answers[]`、幂等键），送入 LangGraph；LangGraph 唯一判分并写 verdict/证据/掌握度/补救/路由/必答锁/进度。
4. **呈现**：OpenMAIC 只显示 LangGraph 返回的反馈/verdict；提交后界面不应出现原生本地判分或 AI 评分结果。重复提交按幂等键回放，不生成第二次正式尝试。
5. **题源约束**：教材原题是正式题目唯一来源；开放题保持 `short_answer` / 多空语义，不把原题改成 `single` / `multiple`。`single` / `multiple` 仅用于原题本身为选择题或非正式的教学自测（15D-0）。
6. **验收证据**：网络与服务端日志证明本地、runtime、原生控件和任何 AI 旁路均未判分（无 runtime 判分写请求、无本地 `QuestionResult` 作为正式结果）；仅 BFF → LangGraph 一条正式判题路径。`app/openmaic_quiz.py` 与 `scripts/openmaic_inject_quiz.mjs` 的隔离预览可作为“无判分拦截 + 草稿/提交/回放”的参考实现，但不是生产链路，也不能替代 BFF/LangGraph 接入。

## 回退

原生提交被拦截后若 LangGraph 不可用或校验失败，只显示原题只读/重试状态并保留草稿，不把本地或原生结果当正式反馈；不覆盖旧答案或旧版本。
