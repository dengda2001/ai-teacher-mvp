# T16 学生节奏与反馈

P1 · 前置任务 [T12](../archive/2026-12/12-21-teach-t12/prd.md) · [任务表与公共验收](../../../docs/teaching-backlog.md) · [设计](../12-21-teaching-quality/design.md)

## 目标与入口

Dock、controller、Timeline.tsx、view。按阶段提供换种讲法、自己试、检查一步，反馈显示已会内容与下一步。

## 验收

- [x] 讲解中提问保留草稿，移动端可操作，切换辅助不丢答案，学生无需理解阈值即可行动。
- [x] 按任务表执行相关验证，记录复现条件、结果与未验证项。

## 2026-12-22 实现与验证

复现条件：macOS 本地仓库 `feat/m1a-data-llm` 工作区（未提交）；离线单测使用临时 SQLite；前端构建与浏览器回放使用 `?mock=1&reset=1` 的 mock transport（Vite preview，Playwright headless Chromium）。

结果：
- `.venv/bin/python -m unittest discover -s tests`：426 项全部通过（含新增 view 动作/反馈、service `rephrase`/`check_step` 校验与映射、graph explain skip 路由及回归用例）。
- `.venv/bin/python -m app.eval`：33/33 通过，418 条断言全部通过。
- `cd frontend && npm run lint && npm run build`：oxlint 无报错，`tsc -b && vite build` 成功。
- mock 浏览器回放（1440×900 / 390×844 / 320×640）：讲解 ContinuePrompt 显示「继续/换种讲法/我想自己试/问老师」；`rephrase` 保留 `askDraft` 且追问进入时间线；例题与练习 `check_step` 草稿（短答/数值字段）带入追问并保留已填值；提交后 FeedbackPrompt 渲染「已会内容/下一步」且不展示阈值/证据数值；320px 下动作按钮换行成两行、全部可点击，dock/页面无横向溢出。截图输出在 `/tmp/t16_feedback_*.png`（未入库）。

未验证项：
- 真实模型下「换种讲法」「检查一步」的回答质量与不泄露答案的稳定性（仅验证提示词与确定性映射/回退路径）。
- 真实学生试用（留给 T20）。
- 真实后端 + 浏览器联调（浏览器回放仅用 mock；后端路径由 unittest 与 `app.eval` 覆盖）。
