# Student Frontend v2 (React + TypeScript + Vite)

学生端前端，按 `docs/frontend-api.md`（v2 / D1–D27 + P1–P9）与交互原型
`docs/prototypes/student-interaction.html` 实现：时间线课堂记录 + 固定底部交互区、
9 个可教学知识点大纲、掌握度进度条与阈值标记、公式卡、复习倒计时、过期结算、
总结/章节完成态、移动端进度条与抽屉、问老师折叠输入条与无障碍基础。

旧的 M0 demo（`src/api.ts`、`src/types.ts`、`src/useSession.ts` 与
`components/Stage|Outline|Mastery|TracePanel`）已移除，数据层与组件全部替换。

## Quick start

```bash
cd frontend
npm install
npm run dev        # Vite dev server，默认 http://localhost:5173
npm run build      # tsc -b && vite build
npm run lint       # oxlint
npm run preview    # 预览 dist/
```

### Mock 模式 vs Live 模式

**默认是 Live 模式**（请求真实 BFF，同源 Cookie 认证；开发期走 Vite proxy
`/api → http://127.0.0.1:8100`）。

Mock 模式不依赖后端，由 `src/api/mockTransport.ts` 驱动
`src/mocks/fixtures/01..10*.jsonl`（契约 fixture 的副本）模拟开课 JSON、SSE 流式讲解/追问、
幂等回放、版本冲突、单飞冲突、流内错误 + 重试、复习反馈门、过期结算与章节完成。

启用方式（二选一）：

- 环境变量：`VITE_API_MODE=mock npm run dev`
- 查询参数：`http://localhost:5173/?mock=1`（`?mock=0` 可强制 live）

Mock 调试参数（可组合）：

| 参数 | 作用 |
|---|---|
| `reset=1` | 清除 mock 状态（`localStorage` 的 `ait:mock:v1`）与已存课次，从登录/开课重新开始 |
| `scenario=review` | 开课首轮直接进入复习题（fixture 10 全链路：复习反馈门、反馈后追问、下一题、复习结束讲解） |
| `scenario=complete` | 首轮直接返回章节完成总结（fixture 09，`chapter_complete` 禁用态） |
| `scenario=error` | 练习提交首次返回可重试流内错误（fixture 06）；同一 `action_id` 重试成功 |
| `scenario=expired` | 返回已过 lesson deadline 的 active 课次（prompt 非 null），展示过期态并由 `continue` 结算 |
| `scenario=review-expired` | 复习题已过 review deadline，点击结算后走 `review_end → explain` |
| `scenario=unsupported` | 下发未支持的 `choice` 题型，展示「暂不支持此题型」并禁用提交 |
| `mockError=insufficient_credit \| chapter_complete \| chapter_not_available` | `POST /api/lessons` 返回对应错误信封，验证开课错误态 |

Mock 默认完整流程：登录 → 开课 → 自动 `start` 讲解流 → 继续 → 例题自检/看解答 → 练习
（提示、追问、提交、反馈、重试）→ 本节总结 → 开始下一节（复习反馈门流程）→ 章节完成。
Mock 状态保存在 `localStorage`，刷新页面会通过 `GET state` 恢复。

### 环境变量

| 变量 | 默认 | 说明 |
|---|---|---|
| `VITE_API_MODE` | `live` | `mock` 启用内置 mock 传输；其他值为 live |
| `VITE_API_BASE` | 空（同源） | 后端地址前缀（如 `https://api.example.com`）；空时走同源 `/api`（Vite dev proxy） |

Vite 配置保持 `/api` 代理到 `127.0.0.1:8100`。

## 目录结构

```text
src/
  api/
    contract.ts       # 与 docs/frontend-contract/types.ts 同步的契约类型副本
    sse.ts            # POST fetch ReadableStream 的 SSE 解析（分块/CRLF/注释/心跳/abort）
    http.ts           # JSON 请求封装、ApiError、错误信封解析（含 409 snapshot）
    client.ts         # Live 传输：/api/me、dev-login、logout、lessons、state、turn(SSE)
    transport.ts      # LessonTransport 接口与 mock/live 模式选择
    mockTransport.ts  # 基于 fixture 的脚本化 mock（含复盘/错误/过期等场景）
  mocks/fixtures/     # docs/frontend-contract/fixtures 的副本（供 mock 使用）
  state/
    lessonReducer.ts  # Snapshot + TurnEvent 归约、流式占位、表单策略、错误与恢复
    useLessonController.ts # 启动、开课、SSE 动作、重试/恢复、visibility 校准
    timing.ts         # server_time_ms + performance.now 校准倒计时与过期派生
  components/         # Login/Open/Loading/Forbidden、AppHeader、Rail、MobileProgress、
                      # Timeline、Dock、Toast
  format.ts           # verdict/阶段/KP 标题等展示辅助
  styles.css          # 原型暖纸风格 tokens 与响应式/无障碍样式
```

## 行为要点

- **启动流程**：`GET /api/me`（401 显示开发登录按钮 `POST /api/auth/dev-login`）→
  读取 `localStorage["ait:lesson:{student_id}"]` → 有则 `GET state`，无则开课页
  `POST /api/lessons`（纯 JSON）→ 写入课次 id。课次处于 `active + prompt:null +
  in_progress_turn_id:null` 且未过期时自动发送 `start` 动作（SSE）；`in_progress_turn_id`
  非空时每秒轮询 `GET state` 直至落定；已过 lesson deadline 的 active 课次不自动发 `start`，
  显示过期提示与结算按钮（不发定时自动请求）。
- **动作与流**：只渲染 `prompt.actions` 的按钮（服务端顺序/文案/variant）；一个 turn
  支持 0..N 个流与多个时间线条目（按 `stream_id → entry_id` 累积占位），终帧
  `turn_completed.snapshot` 整体替换时间线。SSE 期间输入框/追问草稿仍可编辑，发送与
  actions 禁用。
- **表单状态（P5/P6）**：以 `question_id` + attempt epoch 为身份；hint/followup 保留输入与
  提示；retry 保留输入并清空提示显示（由新 prompt 下发）；新题清空输入。numeric 提交
  包含全部 `fields[].key`（允许空串/部分作答），short_text 纯空白禁用提交；未知/未支持
  题型显示「暂不支持此题型」并禁用提交。
- **错误与恢复**：
  - 流内 `error`：保留草稿，交互区错误条 +「重试」（复用同一 `action_id`）+「刷新状态」，
    随后仍以 `turn_completed` 对齐。
  - 409 `version_conflict`：用响应 `snapshot` 整体替换并 toast。
  - 409 `turn_in_progress` / 429：按 `retry_after_ms` 自动重试同一 `action_id`；
    超过次数显示重试/刷新。
  - 401：清空内存状态回到登录；403：无权限页（不清会话）；404：清本地课次回开课页。
  - SSE 断连：`GET state` 恢复；`in_progress_turn_id` 非空则每秒轮询；未推进则显示
    重试/刷新。`visibilitychange` / `focus` 时重新拉取 state 校准 `server_time_ms`。
- **倒计时与过期**：顶栏 lesson deadline 与复习卡 review deadline 分开显示；剩余时间基于
  `snapshot.server_time_ms + (performance.now() - 收到快照时刻)` 计算，不信任本地时钟；
  归零只派生过期态，不自动发送；点击结算按钮发送普通 `continue`；lesson 与 review
  同时到期时 lesson 优先。
- **复习**：`FeedbackPrompt(stage:"review")` 无 mastery/retry/hint，仅 continue/question；
  反馈后追问返回同一门；`continue` 进入下一题或 `review_end → explain` 流。
- **无障碍**：表单 label/`aria-label`、`aria-expanded`/`aria-controls`、`role="alert"`、
  `aria-live` 计时与 toast、`prefers-reduced-motion` 关闭光标/过渡动画、移动端抽屉
  Escape 关闭。

## 契约说明

- `src/api/contract.ts` 是 `docs/frontend-contract/types.ts` 的副本，便于前端独立构建；
  契约更新时需同步复制。
- 说明：`ApiError` 线上形状不含 HTTP 状态码与 `snapshot`；`409 version_conflict /
  chapter_complete` 的 `snapshot` 位于顶层错误信封 `{ error, snapshot }`，前端在
  `http.ts` 中解析并附加到 `ApiError` 实例上供 reducer 使用。


## Markdown 渲染

讲解/追问/反馈/提示等 LLM 文本由 `src/markdown.tsx` 渲染为安全的 React 节点（标题、粗斜体、行内代码、代码块、列表、引用、表格、链接；不使用 `dangerouslySetInnerHTML`；流式期间自动补齐未闭合标记）。
