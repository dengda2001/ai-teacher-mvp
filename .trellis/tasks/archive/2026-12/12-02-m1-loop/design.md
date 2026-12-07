# Design — M1 前端可视化 Demo（真人交互）

## 1. 架构总览

```text
浏览器（单页，vanilla JS，无构建）
   │  fetch JSON
   ▼
HTTP 服务（Python 标准库 http.server）   agent/web.py
   │  薄适配层：路由 / JSON / 静态文件 / 错误包装
   ▼
状态机 step(ctx, sid, event) -> action   agent/loop.py（不改核心）
   │
   ▼
SQLite data/ch23.sqlite（outline / mastery / answer / session / visual）
```

**关键边界（防返工的核心）**：`loop.py` 的 `step()` 保持纯粹——只做状态推进、返回 `action`。
**所有前端特有的事物（visuals 富化、静态文件、trace 读取、错误 JSON 化）都在 `agent/web.py` 适配层完成。**
这样：换框架、加动画、加自动播放，都只动适配层或数据，不动状态机。

## 2. HTTP 契约

| Method | Path | 入参 | 出参 | 用途 |
|---|---|---|---|---|
| POST | `/api/session` | — | `{sid}` | 新建会话（demo 学生 `demo_001`），初始 `phase=start` |
| GET | `/api/state?sid=` | sid | `{phase,kp_id,seq,outline:[...],mastery:{level,threshold},student_id}` | 侧栏：大纲 9 节点进度 + 当前 mastery |
| POST | `/api/step` | `{sid,event:{type,answer?,think_s?,skip?}}` | `action`（见 §3，含 `visuals`） | 推进一步 |
| GET | `/api/trace?sid=&n=50` | sid,n | `[{turn,event,...}]` | trace 流面板（读 trace 文件尾部，按 sid 过滤 event） |
| GET | `/` | — | index.html | 单页 |
| GET | `/assets/<file>` | — | 静态资源 | svg / html 动画 |
| GET | `/api/visuals?kp_id=` | kp_id | `[{id,kind,path,desc,url}]` | 知识点的图示（从 visual 表） |

错误统一 `{“error”: "<message>"}` + 非 200；前端渲染为可见错误条，不白屏。

## 3. action → 前端渲染映射

| action.type | 前端渲染 | 学生的动作 |
|---|---|---|
| `node_enter` | 标题条（新知识点 + threshold + 有无题） | 点「开始学习」→ POST step `{type:start}` |
| `explain` | 讲解正文 + 公式 + **visuals 槽位** | 点「开始做题」→ POST step `{type:start}` |
| `ask_example` | 例题题面（**遮住解答**）+ 输入框 | 提交 / 「跳过，直接看解答」(`skip_example`) |
| `solution` | 完整解答 + 分步 `steps` | 有更多例题→「下一题」`{type:start}`；否则→进入练习题 |
| `ask_question` | 练习题题面 + 输入框 + 进度 `index/total` | 提交 `{type:submit,answer}` |
| `feedback` | 对错 + detail + 反馈 + level vs threshold；按 `outcome` 给「下一题/重讲/下一知识点」按钮 | 按按钮发对应 event |
| `needs_judge` | 黄色提示「本题需人工/后续判分，不计分」 | 「跳过」→ `{type:submit, answer:""}` |
| `node_passed` | 「本节点已过」+ 下一节点 | 「继续」`{type:start}` |
| `done` | 结算页（mastery_avg、题数、正确数） | — |
| `error` | 红色错误条 + 当前 phase | 重试 |

> `feedback.next`（`ask_question` / `re_explain` / `re_think` / `node_enter`）由前端直接渲染或转成下一条 event；状态机已在服务端落库，前端只需按 `next.type` 走。

## 4. visuals 契约（防返工的关键）

`/api/step` 返回的 `explain` action 由 web 适配层**无条件附带**：

```json
"visuals": [
  {"id":"…:v1","kind":"svg","desc":"Ohmic resistor I–V graph","url":"/assets/…_1_svg.svg"},
  {"id":"…:v4","kind":"html","desc":"rheostat circuit","url":"/assets/…_4_svg.html"}
]
```

来源：`SELECT * FROM visual WHERE kp_id=? ORDER BY ordinal`（现已把 4 个 asset 全挂在 `#filament`）。

前端固定有一个 `<figure class="visual-slot">` 渲染区：
- `kind=svg` → 内联 `<img>`/`<object>` 渲染（M1 可选，几乎零成本）
- `kind=html` → 沙箱 `<iframe sandbox>`（**动画，M1 可先不渲染**）

**因此「后面加动画」= 在 visual 表补数据 + 前端开一个 iframe 分支，契约不变、不改 loop、不返工。**

## 5. 会话与状态

- 一个页面会话 = 一个 `session` 行（`store.new_session("demo_001")`，`loop.py:81`）。
- `sid` 存 `localStorage`；刷新页面用 `GET /api/state` 重建侧栏，用当前 `phase` 决定渲染（可续），不重建 session。
- 「重新开始」：清 `demo_001` 的 `answer`/`mastery`、`outline.status='pending'`，新建 session（对齐 `run.py` 的重置逻辑）。
- 所有状态在 DB，进程无状态——符合「服务器可重启」。

## 6. 数据流（真人一次答题）

```text
点提交 → POST /api/step {sid, event:{submit,answer}}
      → step() 判分 grade_adapter → record_answer → refresh_mastery
        → mark outline.status → 返回 feedback(+next)
      → web 层序列化 + （explain 时）附 visuals
      → 前端渲染 feedback，用户点「下一题/下一节点」
GET /api/state 每次 step 后前端拉一次，刷新侧栏进度与 mastery
```

## 7. 技术选型与权衡

| 决策 | 选择 | 理由 / 权衡 |
|---|---|---|
| Web 框架 | **标准库 `http.server`** | 当前无 fastapi/flask，Python 3.14 生态兼容不确定；单用户本地 demo，零依赖=`一条命令跑起来`。**代价**：路由要手写（约 80 行），以后上服务器可换 FastAPI，只动 `web.py` |
| 前端 | **单 HTML + vanilla JS，无构建** | 符合「别过度设计外壳」；React/构建链是负资产 |
| 前端和后端耦合 | 同源静态服务 | 无需 CORS、无跨域 |
| trace 面板 | 服务端读 `trace.jsonl` 尾部 | 与 eval 的 trace 同源，能直接展示「每轮发生了什么」 |
| 会话 | 每页一次 session | 简单可复现；不做账号 |
| visuals | 适配层富化，契约内置 | 见 §4，专为「后加动画不返工」设计 |

## 8. 风险与回滚

| 风险 | 影响 | 缓解 |
|---|---|---|
| `no_more_questions` 转移不完整（`loop.py:467`：不改 phase / 不换 `current_q_id`，下一步重复判旧题、重复计分） | 真人练到题用完时卡住或脏数据 | **本任务必须先修**：题用完→不走重讲就直接 `node_abandoned`+`_enter_next_node`；或让 `re_think` 正确转 `explain`。加一个真人可走完全章的冒烟用例 |
| `needs_judge` 题提交后状态不前进 | 反复提示同一题 | 前端「跳过」发 `submit` 空答；确认 `_on_question_answer` 的 `needs_llm` 分支 `attempts+1` 且能到下一题（必要时补一个 `next_question` 动作） |
| Python 3.14 stdlib 行为差异 | 启动或用例异常 | 用一个最小 `test_web_smoke.py` 覆盖 session→start→explain |
| 静态资源路径 | svg 加载 404 | `/assets/` 显式映射，目录限定防穿越 |
| 回滚 | — | 纯新增 `agent/web.py` + `agent/static/*`；不改 DDL、不改 `loop.py` 的接口。出问题删文件即回到 CLI 形态 |

## 9. 非目标（本任务不做）

自动播放开关、真 LLM 讲解/judge、hint ladder、sub-agent 出题、用户系统、多章、部署、动画渲染（仅预留槽位与契约）。

---

## 10. 前后端分离（B1 修订，2026-12-02，supersedes §1 同源部分 / §7 前端选型）

### 10.1 架构

```text
frontend/  (Vite + React + TS, dev server :5173)
   │  fetch('/api/*')            ← dev 由 Vite proxy 转发，无 CORS
   ▼
backend: agent/web.py  (纯 JSON API, :8000)  + CORS（生产期）
   │
   ▼
SQLite data/ch23.sqlite
```

### 10.2 目录

```text
frontend/
├── package.json            # react, react-dom, vite, @vitejs/plugin-react, typescript
├── vite.config.ts          # proxy: '/api' -> http://127.0.0.1:8000
├── tsconfig.json
├── index.html              # Vite 入口
└── src/
    ├── main.tsx
    ├── App.tsx             # 三栏布局 + action 渲染调度
    ├── api.ts              # 客户端：session/reset/state/step/trace/visuals
    ├── types.ts            # Action 联合类型 / OutlineNode / State
    ├── styles.css          # 从旧 index.html 原样迁移（纯 CSS）
    └── components/
        ├── Outline.tsx
        ├── Mastery.tsx
        ├── TracePanel.tsx
        └── Stage.tsx       # 按 action.type 渲染：explain/example/question/feedback/solution/...
```

后端 `agent/web.py`：**删除** `/`、`/static/*`、`/assets/*` 的静态托管（前端由 Vite 提供；生产由前端 dist 托管）。保留 `/api/*`，新增 CORS 响应头（`Access-Control-Allow-Origin`、`-Methods`、`-Headers`，处理 `OPTIONS` 预检）。

### 10.3 契约不变

`/api/step` 返回的 action、`visuals` 契约、`/api/state` 结构**全部不变**——所以这是纯前端重写，不动状态机、不动 DDL、不动 `loop.py`。

### 10.4 迁移映射

- 旧 `index.html` 的 6 个 render 函数 → React 组件（Stage 内按 `action.type` switch）。
- `localStorage` 的 `ait_sid` / `ait_last` 逻辑 → `useSession` 自定义 hook。
- `esc()` 手动转义 → React 默认转义（不再需要，且更安全）。
- `createContextualFragment` 补丁 → 直接 JSX 渲染。
- 旧 CSS 原样进 `styles.css`，视觉不变。

### 10.5 开发 / 生产

| 场景 | 启动 | CORS |
|---|---|---|
| 开发 | 后端 `:8000` + 前端 `npm run dev`（`:5173`，proxy `/api`） | 不需要（同源代理） |
| 生产 | 后端 `:8000` + 前端 `npm run build` 的 `dist/` 由静态服务器/CDN 托管 | 后端开 CORS 或同域反代 |

### 10.6 风险

- Node 25 vs Vite 兼容：若报错，锁定 Vite 版本或 `.nvmrc`。
- React 类型：`Action` 用 discriminated union，Stage 的 switch 保证穷尽。
- 旧静态前端与新 React 版并存会造成混淆：验收以 React 版为准，旧 `agent/static/` 不参与交付。

### 10.7 讲义结构化（2026-12-02）

`explain` 除 `text` 外新增 `blocks`（按源 HTML 抽取）：

```text
data/source/ch23.html  ──scripts/extract_lesson_struct.py──▶  data/lesson_struct.json
   {anchor: [{type: eyebrow|heading|p|note|list|equation|table, ...}]}
```

后端 `explain` 附带 `blocks`；前端 `Lesson` 组件按块渲染，视觉对齐源 HTML（要点列表/公式行/表格/note），不再把讲义压成一段文本，也不再折叠。
