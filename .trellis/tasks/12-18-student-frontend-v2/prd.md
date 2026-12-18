# 学生端前端 v2（原型风格）

## Goal

按 `docs/frontend-contract/types.ts` 与 `docs/prototypes/student-interaction.html` 重写 `frontend/` 学生端：时间线 + 固定交互区、SSE 传输抽象与 mock fixtures、全部 Prompt/事件/错误/恢复状态、响应式与可访问性；`npm run build`/`npm run lint` 通过并用 Playwright 验证 mock 流程。

## Requirements

- 视觉/交互对齐原型：暖纸配色 tokens、衬线标题/无衬线正文/等宽数字、顶栏（wordmark/课程/倒计时/退出）、左栏 9 个可教学 KP 大纲 + 掌握度阈值条 + 公式卡、可滚动时间线（讲解/追问/例题/练习/复习/总结，含 `/assets` 图示与公式）、固定底部交互区、折叠「问老师」输入条、反馈判定框、复习倒计时、过期横幅、总结/章节完成态、移动端进度条 + 抽屉。
- 数据层：契约类型副本 `src/api/contract.ts`；SSE 解析（POST fetch ReadableStream、分块/CRLF/注释/abort）；HTTP JSON 客户端（同源 Cookie、错误信封、409 snapshot、401/403 处理）；`LessonTransport` 抽象（endpoints 按契约：dev-login/me/logout/lessons/state/turn SSE；可选 trace 客户端）。
- Mock 模式：`VITE_API_MODE=mock` 或 `?mock=1`（默认 live），基于 `src/mocks/fixtures` 的 10 个 JSONL 副本模拟开课 JSON + SSE 流、提示、追问、错误重试、复习反馈门、章节完成、过期结算、版本冲突/单飞冲突与幂等回放。
- 状态管理：Snapshot + TurnEvent 归约、多流占位按 `stream_id/entry_id`、终帧整体替换时间线、prompt 事件对齐、错误保留草稿与同一 `action_id` 重试、单飞锁、`expected_version`。
- 启动/恢复：`GET /api/me`（401 显示开发登录）→ `localStorage["ait:lesson:{student_id}"]` → `GET state` 或开课页 `POST /api/lessons`；`active + prompt:null + in_progress:null` 且未过期时自动发 `start`；`in_progress_turn_id` 轮询；过期 active 不自动发动作、由 `continue` 结算；`visibilitychange/focus` 校准 server_time。
- 表单与题型：表单身份 `question_id` + attempt epoch；hint/followup 保留输入与提示；retry 保留输入清提示；新题清空；numeric 多字段/`short_text`；仅全空禁用提交；暂不支持题型占位并禁用提交；未知 prompt/timeline/stream/action 安全兜底。
- 倒计时：lesson 顶栏 / review 复习卡分开显示；服务端时间校准；归零派生过期态不自动动作；lesson 与 review 同时到点 lesson 优先。
- 文档与构建：更新 `frontend/README.md`；不修改 frontend/ 之外的仓库文件（除本任务目录）；不提交。

## Acceptance Criteria

- [x] `cd frontend && npm run build` 通过（tsc -b + vite build）
- [x] `cd frontend && npm run lint` 通过（oxlint 无 warning/error）
- [x] Playwright mock 冒烟通过：登录/开课 → start 流式 → continue → 例题提交/跳过 → 练习填值/提示/提交/重试/追问 → 反馈 → 总结/下一节 → 复习反馈门/追问/下一题/复习结束讲解 → 章节完成；另有错误重试、过期、复习过期、刷新恢复、多标签页版本冲突、开课错误、未支持题型、移动端抽屉流程
- [x] 无 pageerror / console.error，无页面「undefined」文本
- [x] mock/live 模式、环境变量与调试参数写入 `frontend/README.md`
