# M1 前端可视化 Demo：真人交互式单章教学

## Goal

给 ai-teacher-mvp 做一个**前端可视化页面**：真人在浏览器里当学生，跟着 ch23 单章走完教学 loop（讲解 → 例题 → 练习题 → 判分 → mastery 更新），页面实时可见教学流程与内部状态。

相比原「CLI 跑通」，交付物主体从命令行换成可交互的网页；`run.py` 降级为后台 eval / 自动播放（非本任务主体）。

## Background（已核实的事实）

- loop 已是服务端状态机：`step(ctx, sid, event) → action`，`action` 即前端渲染协议（`explain` / `ask_example` / `ask_question` / `feedback` / `solution` / `node_passed` / `done` / `needs_judge` / `error`）。前端复用，不重写。
- 当前**没有** `api.py`、没有前端；**未安装** fastapi/flask/uvicorn（Python 3.14.5）。
- `run.py` 的传参 bug 在 eval 驱动层，**不影响 `step()`**。
- `assets/` 有 ch23 的 3 个 svg + 1 个 html 动画。
- 教材内容为英文（面向爱尔兰学生），合成/真人学生的作答落 `answer` 表，mastery 落 `mastery` 表，进度落 `outline.status`。

## Requirements

- **HTTP 服务（后端）**：`agent/web.py` 只提供纯 JSON API（`step` / `state` / `session` / `reset` / `trace` / `visuals`），**不再托管前端静态页面**；开启 CORS 供独立前端跨域调用。
- **前端工程（独立）**：`frontend/`，**Vite + React + TypeScript**，有自己的开发服务器；通过 `VITE_API_BASE`（默认走 Vite 代理 `/api` → 后端）访问后端。
- **真人当学生**：浏览器端输入答案并提交，走 `event_submit`；不接合成学生自动播放（本任务范围外）。
- **状态可视化**：页面可见当前节点、大纲进度（9 节点 status）、当前 mastery（level vs threshold），以及每轮动作（trace 流）。
- **依赖边界**：后端保持**标准库零第三方依赖**；前端允许 npm 依赖（Vite / React / TypeScript）。
- **启动方式（分离后）**：后端 `python3 -m agent.web --port 8000`；前端 `cd frontend && npm install && npm run dev`（Vite dev server 代理 `/api` 到后端）。另提供可选 `dev.sh` 一键起两个。
- **可构建**：`cd frontend && npm run build` 产出静态 `dist/`，类型检查通过。

## Constraints

- **不引入 LLM judge**：`needs_llm` 的题页面提示「本题需人工/后续判分」，不计分。
- **讲解用 StubTeacher**（M1 既定：拼接教材原文，零 LLM、可复现）；接真 LLM 是 M2。
- **例题不判分、不计入 mastery**；提交后给完整解答与分步过程。
- **mastery.level = 练习题正确数 / 尝试数**（`source='question'`）。
- **无题节点**（仅 `rcd`）讲完即过，不判分。
- **不建 `hint` / `generated_question` 表**（M2/M3）。
- **不做用户系统 / 权限 / 部署 / 多章**：单章、单 demo 学生、本地跑。
- **可视化范围（已定）**：本任务做流程/状态可视化（A）；`assets` 动画延后，但 `visuals` 契约与前端 iframe 槽位必须预留，后加动画不改契约、不返工（dd 2026-12-02 决定）。
- 复用 `ai-teacher-extract/grade.py` 判分，不重写。

## Acceptance Criteria

- [ ] `cd frontend && npm run build` 成功，`tsc`/类型检查通过
- [ ] 浏览器：React 版页面从第 1 节点走到至少第 2 节点，功能与旧单页一致
- [ ] 无 CORS 报错（开发走 Vite 代理；接口 200）
- [ ] 后端 `GET /` 不再返回 HTML（已分离，返回 404/JSON）
- [ ] 刷新页面不崩；mastery/outline 落库可查
- [ ] 真人输入答案提交后，例题看到完整解答+步骤；练习题看到对错反馈
- [ ] 页面实时显示大纲 9 节点进度（pending/current/done）
- [ ] 页面实时显示当前知识点 mastery level 与 threshold
- [ ] 走完（或走若干节点后）刷新页面不崩；mastery/outline 落库可查
- [ ] `needs_judge` 题有明确提示且不计分
- [ ] 无 `illegal event` 导致白屏；异常有可见错误提示

## 架构决策（2026-12-02 · B1 前后端分离）

- 采用 **B1：前端 `frontend/`（Vite + React + TypeScript）**，后端保持纯 API。理由：dd 明确「前端功能会越来越复杂」，需要组件化/路由/状态管理/热更新（dd 2026-12-02 决定）。
- **样式不变**：把现有 `agent/static/index.html` 的 CSS 原样搬进 React 工程（纯 CSS，不引 UI 库/Tailwind），视觉与现在一致。
- **状态管理**：用 React 内置 `useState/useReducer + Context`，不引 Redux/Zustand（当前规模不必要）。
- **开发期免 CORS**：Vite `server.proxy` 把 `/api` 代理到后端；**生产期**后端开 CORS（或同域反代）。两者都保留。
- **旧前端退役**：`agent/web.py` 去掉静态托管路由；`agent/static/index.html` 不再作为主交付（保留或删除由实现时定，不参与交付验收）。

## Out of Scope

- 合成学生自动播放（后续可作为开关加上）
- 接真 LLM 讲解 / LLM judge（M2）
- hint ladder（M2）、sub-agent 出题（M3）
- 实际渲染 `assets/` 动画（本任务只在契约中预留 `visuals` 槽位与 iframe 分支，静态 svg 可选渲染；动画渲染延后）
- 用户系统、多学生、多章节、部署上线

## Notes

- 复杂任务：需要 `design.md`（架构/契约/权衡）+ `implement.md`（执行清单）。
- 设计依据：`~/wiki/projects/ai-teacher.md` + 上一轮 session（loop 状态机形态、例题流程、mastery 口径均已敲定）。
