# T9 执行记录（2026-12-21）

## 1. 真实 LLM 全章运行

- 方式：临时 SQLite + 临时 trace + 空闲端口；`.venv/bin/python -m api.server --components llm --dev-credits 10 --trace-path <temp>`，`LLM_MAX_COST_RMB=1.5`；Python httpx 客户端 dev-login → `POST /api/lessons {chapter_id:"ch23"}` → SSE turn 循环（例题 skip；numeric 用 seed 标准值；short_text 用 DB 参考文本；反馈后 continue；不重试）直到 summary。
- 结果：**完整成功**。
  - `chapter_complete=true`、snapshot `status=ended`、`lesson_session.ended_reason=0 (completed)`；`v_chapter_progress` 9/9 passed、coverage 1.0、avg_level 0.75、abandoned 0；`weak_kp_ids=[]`；14/14 practice verdict=correct（9 numeric + 5 short_text）；8 例题跳过。
  - 63 turns（start 1、continue/explain 26、example skip 8、practice submit 14、feedback continue 14）；wall **236.35 s**；26 个讲解流、23,541 字符；SSE 事件 12,145；turn 内流错误 0。
  - 54 次 LLM 调用（28 complete + 26 stream：explain_plan 9、explain 26、feedback 14、judge 5）；finish_reason 54/54 stop；0 error / fallback / parse_error / cost_cap / tool 事件。
  - tokens：prompt 58,170 / completion 44,020 / total 102,190（avg 1,892/call）；cache hit 25,216 / miss 32,954。
  - 延迟：avg 4,288.0 ms / p50 3,106 ms / p95 10,934 ms / max 15,167 ms（sum 231,554 ms）。
  - 成本：**¥0.20953832**（avg ¥0.00388/call，54/54 已知；off-peak 精确核对一致；peak 价同用量 ¥0.41907664）。
  - 课时 10→9；memory：lesson_summary 1 + strategy_effect 9；事件 lesson_started/credit_used/lesson_completed 各 1、answer_submitted 14。
- 清理：服务已终止，临时 DB/trace 目录已删除；tracked `data/`、`trace.jsonl` 未改。

## 2. 真实浏览器 E2E

- 方式：临时 API（真实 LLM，`AIT_ALLOWED_ORIGINS` 指向临时 Vite 源）+ `frontend/vite.e2e.tmp.config.ts` 临时 Vite 代理 + 缓存 Playwright Chromium；脚本执行完清理临时配置、杀掉两个服务。
- 结果：**通过**（wall 22.99 s）。
  - 开发登录 → 开始学习 → 首次流式讲解 7.13 s 出现（3 个讲解段）→ continue 3 次（5.7 s / 4.5 s / 0.1 s）→ 例题 skip → numeric 练习 `R/P/W`（填 4.0/36/8640）→ hint 0.84 s / 120 字符无泄漏、输入保留 → 问老师 1.32 s / 143 字符流式回答、回原题且输入保留 → 提交 0.83 s → 反馈「答对了」掌握度 0.67/0.75。
  - 0 pageerror、0 console error；仅 2 条预期初始 `/api/me` 401 网络日志。
  - trace：7 次真实 LLM 调用、0 错误、¥0.02356052（运行期间工作树已有并行 tool 切片改动，出现 `explain_tool_plan`）。
  - 截图：`docs/portfolio-assets/real-llm-open-lesson.png`、`real-llm-explain.png`、`real-llm-practice.png`、`real-llm-feedback.png`、`real-llm-lesson.png`。
- 清理：临时配置已删除；无残留进程；未触碰 8100/5173 旧进程。

## 3. 文档与验证

- 复跑离线 eval：27/27 PASS，断言 329，duration 1868.8 ms，cost ¥0.0022（16 calls；4 案例含 unknown cost），延迟 total 1662.1 ms / avg 61.6 ms / max 221.9 ms / p95 112.2 ms。
- 更新 `README.md`（M1a 定位/快速开始/数字/架构/API/19 表+1 视图/文档索引/局限）；新建 `docs/report.md`、`docs/demo-script.md`。
- 已知并行状态：`12-21-explain-tool-slice` 仍 in_progress；文档已如实标注基线不含该切片、实际仓库 evals 以当时状态为准。
- 未发现需修复的代码 bug；未改任何兄弟任务文件，未 git commit/push。
