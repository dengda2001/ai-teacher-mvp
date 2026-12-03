# Implement — M1 前端可视化 Demo（真人交互）

> 顺序执行。每步写完成标记 `- [x]`，并在「验证」处附实际命令与结果。

## 0. 前置（不改 DDL）

- [x] 确认 `data/ch23.sqlite` 12 张表就绪，`visual` 表 4 行全挂 `#filament`
- [x] 确认 `step()` 可被直接调用：手工建 session 后连发 `start` 能拿到 `explain`

## 1. 修 `loop.py` 的真人可跑通缺陷（先修再做前端，避免前端接一个会卡的状态机）

- [x] **修 `no_more_questions` 转移**（`agent/loop.py:467`）
  - 现状：题用完只 `attempts=MAX`，不改 `phase` / `current_q_id`，下一步会重复判旧题、重复计分。
  - 目标：题用完且未达标 → 若还能重讲则转 `replan`（phase=`explain`），否则 `node_abandoned` 并 `_enter_next_node` 前进。保证真人不会卡。
- [x] **校验 `needs_llm` 分支能前进**（`_on_question_answer` 顶部，`loop.py:394` 起）
  - 现状：`needs_llm` 只 `attempts+1` 并返回 `needs_judge`，未推进 `question_idx`/`current_q_id`。
  - 目标：返回 `needs_judge` 时附带可前进的 `next`（下一题或转 explain），或允许前端发 `submit` 空答后正确前进。
- [x] **顺带修 `run.py:58` 传参 bug**（`student.answer` → `student`），保住 CLI eval 可用
- **验证**
  ```bash
  python3 -m agent.run --seed 1 --verbose
  # 期望：9 节点走完，无 AttributeError，无死循环
  ```

## 2. HTTP 适配层 `agent/web.py`

- [x] 用 `http.server.ThreadingHTTPServer` + `BaseHTTPRequestHandler` 实现 §2 契约的路由表
- [x] `POST /api/session`：`store.new_session("demo_001")`
- [x] `GET /api/state`：拼 outline 9 行 + 当前 mastery/threshold
- [x] `POST /api/step`：`step(ctx, sid, event)`，**对 `explain` 附 `visuals`**（查 `visual` 表）
- [x] `GET /api/trace`：读 `trace.jsonl` 尾部，按当前 sid 的 event 过滤
- [x] `GET /` + `GET /assets/*`：静态文件，限定 `agent/static/` 与 `assets/`，防目录穿越
- [x] 统一异常 → `{“error”: msg}` + 500，不让页面白屏
- [x] 入口：`python3 -m agent.web`（`if __name__ == "__main__":` + `--port`）
- **验证**
  ```bash
  python3 -m agent.web --port 8000 &
  curl -s -X POST localhost:8000/api/session
  curl -s -X POST localhost:8000/api/step -d '{"sid":"<sid>","event":{"type":"start"}}'
  # 期望：先 node_enter，再 explain（含 visuals 或空数组）
  ```

## 3. 前端单页 `agent/static/index.html`

- [x] 布局：左＝大纲进度（9 节点 pending/current/done）+ mastery 仪表（level vs threshold）；中＝主教学区；右＝trace 流
- [x] 渲染 §3 的所有 `action.type`；`explain` 留 `<figure class="visual-slot">`
- [x] 交互：开始学习 / 开始做题 / 提交答案 / 跳过看解答 / 下一题 / 重讲 / 下一知识点 / 重新开始
- [x] 每次 step 后拉 `/api/state` 刷新侧栏；`done` 渲染结算
- [x] `sid` 存 `localStorage`；刷新用 `/api/state` 重建
- [x] `visuals`：`kind=svg` 用 `<object>/<img>` 内联渲染（可做）；`kind=html` 留 `<iframe sandbox>` 分支（默认不渲染，开关即可）
- [x] 无构建：纯 HTML/CSS/JS；无 CDN 也可跑
- **验证**：浏览器打开 `http://localhost:8000/`，从第 1 节点走到至少第 2 节点

## 4. 冒烟测试 `tests/test_web_smoke.py`（标准库 unittest，不引依赖）

- [x] 起 server（子进程或线程）→ 建 session → start → 断言拿到 `node_enter` / `explain`
- [x] 断言 `explain` 带 `visuals` 键（可为空）
- [x] 断言 `/api/state` 返回 9 个 outline 节点
- **验证**
  ```bash
  python3 -m unittest tests.test_web_smoke -v
  ```

## 5. 人工验收（对齐 PRD Acceptance Criteria）

- [x] 一条命令启动 → 打开页面
- [x] 讲解 → 例题（解答先藏，提交后才出步骤）→ 练习题（对错反馈）
- [x] 侧栏大纲 9 节点状态随进度变化；mastery level/threshold 实时更新
- [x] `needs_judge` 题有提示且不计分
- [x] 刷新页面不崩
- [x] 走完若干节点后：`sqlite3 data/ch23.sqlite "SELECT * FROM mastery; SELECT status,count(*) FROM outline WHERE student_id='demo_001' GROUP BY status;"` 有数据

## 6. 收尾

- [x] 更新 `README.md`：新增「前端 demo 启动方式」与截图占位
- [x] `.trellis/tasks/12-02-m1-loop/check.jsonl` / `implement.jsonl` 各填至少 1 条真实引用（spec/research）
- [x] 汇总验收结果，交给 `trellis-check`

## 风险与回滚点

- 第 1 步改 `loop.py` 是唯一动核心的一步 → 改完立即用 `run.py` 与冒烟用例双验；不通过则回退该文件。
- 第 2–3 步全是新增文件 → 出问题删除 `agent/web.py` + `agent/static/` 即回到 CLI 形态，数据库无损。

## 待你确认的实现取向（我已按推荐写入，可否决）

1. 技术栈：标准库 `http.server`，零依赖（不装 FastAPI）——为「一条命令跑起来」。
2. 会话：每页一个新 session，`student_id=demo_001`，刷新可续、有「重新开始」。
3. 动画：本任务只预留 `visuals` 契约与 iframe 分支，**不渲染 html 动画**；静态 svg 可选渲染。

---

## 执行结果（2026-12-02）

- **修 `loop.py`**：`_resolve_unmet_node()` 统一「题做完未达标」收尾（重讲或前进），删掉原地重复判旧题的 `no_more_questions`；`needs_llm` 分支推进到下一题/收尾；`run()` 处理 `next.type=='done'` 不再发非法 start；`save_session` 加列白名单。`python3 -m agent.run --seed 1` → 9 节点走完、`outline_exhausted`、无 error。
- **`run.py`**：传 `student` 而非 `student.answer`；注入 DB 答案查询 `make_lookup`，合成学生能答对可判分的题。
- **`agent/web.py`**：标准库 HTTP 适配层，路由 `/api/session|reset|state|step|trace|visuals` + `/`+`/static/*`+`/assets/*`；`explain` 附带 visuals；`_ensure_outline` 为 demo 学生物化大纲（DB 模板 → outline.json 兜底）。
- **`agent/static/index.html`**：三栏可视化；渲染全部 action 类型；`visuals` 槽位（svg 内联、html 动画由 `SHOW_ANIMATION` 开关控制）；用 `createContextualFragment` 替代 innerHTML。
- **`tests/test_web_smoke.py`**：session→state(9 节点)→start(node_enter)→start(explain+visuals)+首页，全部通过。
- **浏览器实测（Playwright）**：intro→node_enter→explain→例题→解答→练习题→反馈 全链路零 console 错误；第 2 节点渲染 3 张 svg + 1 个动画链接。

### 与清单的差异
- `/api/visuals` 原设计列出，已实现（设计 §2）。
- 动画**未实际渲染**（按 A 决定），仅留 `visuals` 契约 + iframe 分支开关；`visual.kind` 由扩展名推断修正（DB 里 .html 被误标为 svg）。
- README 加了启动说明；截图未落盘（可后续补）。

---

## 7. 前后端分离（B1 · 2026-12-02 追加）

- [x] 后端 `agent/web.py`：移除 `/`、`/static/*`、`/assets/*` 静态托管；加 CORS（含 OPTIONS 预检）；`/api/*` 不变
- [x] 脚手架 `frontend/`：`npm create vite@latest frontend -- --template react-ts`，`npm install`
- [x] `vite.config.ts`：`server.proxy['/api'] = 'http://127.0.0.1:8000'`
- [x] `src/types.ts`：`Action` discriminated union + `OutlineNode` + `State`
- [x] `src/api.ts`：`start/submit/skip/state/session/reset/trace`，base 用 `import.meta.env.VITE_API_BASE || ''`
- [x] `src/styles.css`：从旧 `index.html` 原样迁移 CSS
- [x] 组件：`Outline` / `Mastery` / `TracePanel` / `Stage`（覆盖全部 action.type + visuals 槽位）
- [x] `useSession` hook：`sid`/`lastAction` 持久化、boot 建会话、Restart
- [x] 旧 `agent/static/index.html` 退役（不参与验收；可删或留档）
- [x] README：两条启动命令 + 可选 `dev.sh`
- **验证**
  ```bash
  # 后端
  python3 -m agent.web --port 8000 &
  curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8000/            # 期望 404（不再托管）
  curl -s -X POST http://127.0.0.1:8000/api/reset                            # 期望 JSON
  # 前端
  cd frontend && npm run build && npm run dev &
  # 浏览器打开 http://127.0.0.1:5173 ，走通 intro→node_enter→explain→例题→练习题→反馈
  ```

---

## B1 执行结果（2026-12-02）

- **后端 `agent/web.py`**：删除 `/`、`/static/*`、`/assets/*` 静态托管；新增 CORS（origin 允许列表，默认 `localhost/127.0.0.1:5173`，可用 `AIT_CORS_ORIGINS` 覆盖）+ `do_OPTIONS` 预检。`GET /` → 404，`OPTIONS` → 204，`/api/*` 不变。
- **前端 `frontend/`**：Vite 8 + React 19 + TS 7（`npm create vite` 脚手架）。`vite.config.ts` 代理 `/api` → `http://127.0.0.1:8100`。`src/types.ts` / `api.ts` / `useSession.ts` / `components/{Outline,Mastery,TracePanel,Stage}.tsx` / `App.tsx` / `styles.css`（CSS 从旧单页原样迁移）。`public/assets/` 放 ch23 四张图。
- **端口**：8000 被本机其他项目（`rag_learning`）占用，后端改用 **8100**，前端 **5173**。
- **`dev.sh`**：一键起后端 + 前端。
- **测试**：`tests/test_web_smoke.py` 的“首页”用例改为断言后端 `GET /` 返回 404；其余不变。

### 验证
- `cd frontend && npm run build` → `tsc -b` + vite build 通过（22 modules，0 error）。
- `python3 -m unittest tests.test_web_smoke -v` → 2 passed。
- `GET :8100/` → 404；`OPTIONS :8100/api/step`（Origin=5173）→ 204 + CORS 头；`POST :5173/api/reset`（代理）→ JSON。
- Playwright（http://127.0.0.1:5173）：大纲 9 节点；intro→node_enter→explain→例题→提交→解答；第 2 节点渲染 3 svg + 1 动画链接；**零 console 错误**。

### 已知
- 旧 `agent/static/index.html` 仍存在但已不被后端托管（退役，不参与验收）。
- 动画仍由 `SHOW_ANIMATION` 开关控制（默认关）。

---

## 讲义渲染修复（2026-12-02 · 样式折叠 + 无分段）

问题：`lesson_block.text` 是压平文本（丢列表/公式/表格/分段），前端 `.prose` 又加了 `max-height+overflow` → 折叠、无分段、不像源 HTML。

修复：
- 新增 `data/source/ch23.html`（源教材 HTML 纳入仓库）+ `scripts/extract_lesson_struct.py`，产出 `data/lesson_struct.json`：`{anchor: [eyebrow/heading/p/list/equation/table/note]}`。
- 后端 `agent/web.py`：`explain` 附带 `blocks`（按 anchor 查 `lesson_struct.json`）。
- 前端 `Stage.tsx`：新增 `Lesson` 组件按块渲染（eyebrow/标题/段落/要点列表/公式框/表格/note）；无 blocks 时按句切段兜底。
- `styles.css`：删除 `.prose` 的 `max-height/overflow`（不再折叠），新增讲义块样式。

验证：浏览器 `.lesson` 渲染 7 条要点 + 公式框 + 表格；`maxHeight=none / overflow=visible / scrollHeight==clientHeight`；零 console 错误；`npm run build` 通过；后端冒烟 2 passed。
