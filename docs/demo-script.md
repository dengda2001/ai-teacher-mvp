# 3 分钟演示 / 录屏脚本

> 目标：3 分钟讲清「M1a 单章教学工作流运行时」——真实 LLM 驱动课堂、确定性控制与持久化、eval 与可靠性数字、成本可控。
> 说明：**当前未生成实际录屏文件**；本文件是可直接照拍的脚本/分镜，命令与数字均为 2026-12-21 实测记录。

## 录制前准备（不计入 3 分钟）

```bash
# 1. 确认 8100 / 5173 没有被旧进程占用；准备临时 DB/trace，避免污染仓库跟踪文件
.venv/bin/python -m api.server --host 127.0.0.1 --port 8100 \
  --db /tmp/ait_demo.sqlite --dev-credits 10 \
  --components llm --trace-path /tmp/ait_demo_trace.jsonl

# 2. 另一个终端起前端（vite proxy 固定指向 8100）
cd frontend && npm run dev
```

- `.env` 中配置好 `LLM_API_KEY` / `LLM_BASE_URL` / `LLM_MODEL`（**录屏时绝不展示 `.env` 内容或密钥**；可用 `.env.example` 占位画面或模糊处理）。
- 浏览器窗口 1440×900 左右，打开 <http://127.0.0.1:5173/>，提前缩放页面使左侧大纲 + 时间线 + 底部交互区同屏。
- 若不想依赖真实 API 录「章节完成/复习」镜头，可另开一个窗口用 `http://127.0.0.1:5173/?mock=1&scenario=complete` / `?mock=1&scenario=review`（标注为 mock 画面）。

## 分镜与时间戳

### 0:00–0:15 · 开场：这是什么

- **画面**：README 顶部/架构一图（或 `docs/report.md` 架构段），叠加字幕。
- **口播**：“这是 Irish Leaving Cert 物理 ch23 的单章教学工作流运行时（teaching workflow runtime）。固定 LangGraph 教学图 + 确定性控制，LLM 只负责讲解、反馈、提示和追问；真实模型走 OpenAI 兼容网关，带人民币计费、成本上限和 trace。”
- **字幕关键词**：`LangGraph`、`OpenAI-compatible`、`RMB cost cap`、`SQLite 19 表 + 1 视图`。

### 0:15–0:40 · 开发登录 → 开课 → 真实流式讲解

- **画面**：浏览器 <http://127.0.0.1:5173/>。
- **动作**：
  1. 点击 **开发登录**（HttpOnly Cookie 会话）。
  2. 点击 **开始学习**（`POST /api/lessons` 纯 JSON 开课，扣 1 课时；自动发送 `start`）。
  3. 停在流式讲解画面：左侧 9 节点大纲 + KP1 掌握度条；中间时间线逐步出现真实 LLM 讲解；底部「这一段讲完了。继续下一段？」（`ContinuePrompt`：继续 / 问老师）。
- **口播**：“开课后图在后台跑 `begin → prepare → explain_plan → explain_kp`，前端通过单请求 SSE（服务器推送事件）接收增量文本和终帧快照。”
- **录制提示**：演示当天网络耗时约 5–8 秒/段；可保留 2–3 秒流式光标，后期轻微加速。

### 0:40–1:00 · 继续分段 → 例题

- **动作**：
  1. 点击 **继续** 1–2 次，展示下一段讲解与「第 x/y 段」元信息。
  2. 到达 **例题** 卡片（`worked_example`：解答默认隐藏，actions = 提交自检 / 看解答 / 问老师）。
  3. 点击 **看解答**，时间线出现「已看解答」+ 解答步骤；底部进入练习题。
- **口播**：“例题和练习题是分开的：例题只做自检，不计掌握度；讲解分段和例题之间全部由代码控制路由。”

### 1:00–1:25 · 多字段 numeric 练习 + 分级提示 + 问老师

- **动作**：
  1. 在 KP1 数值题填入：`R = 4.0`、`P = 36`、`W = 8640`（多字段 numeric 输入）。
  2. 点击 **给点提示**：约 1 秒出现 `Hint · Lv.1`，口播强调“提示经泄漏守卫，不含答案数值；输入草稿保留”。
  3. 点击 **问老师**，输入 `Why is electrical power measured in watts?`，发送；时间线出现学生气泡 + 老师回答逐步流式输出（约 1–2 秒）；回答完回到原练习题，已填答案仍在。
- **口播**：“作答前追问不会泄漏答案；回答完回原题。提示、追问、表单状态全部走同一套契约。”

### 1:25–1:50 · 提交 → 判分反馈 → 掌握度

- **动作**：
  1. 点击 **提交答案**；约 1 秒后出现判分反馈卡片：**答对了**、detail「全部正确」、LLM 反馈文本、掌握度 `0.67 / 0.75`、已计入 1 次首次作答；actions = 继续 / 再试一次 / 问老师。
  2. 点击 **继续**：进入下一道练习题（KP1 需要 2 条证据才能通过，`min_evidence=2`）。
- **口播**：“numeric 走规则判分，short_text 走 LLM judge；只有首次作答的 correct/incorrect/partial 计 evidence，partial 按未通过计。掌握度阈值按 KP 可用题数决定。”

### 1:50–2:10 · 复习反馈门 / 章节完成总结（可选，可用 mock 快速切镜）

- **选项 A（推荐，10 秒内）**：切到已完成的完整运行结果截图或 `docs/portfolio-assets/real-llm-lesson.png` + 全章数字字幕：“真实全章运行：9/9 知识点通过，63 turns，54 次 LLM 调用，236 秒，¥0.2095，0 错误/降级。”
- **选项 B（mock 演示复习反馈门）**：打开 `http://127.0.0.1:5173/?mock=1&scenario=review` → 提交一道复习题 → 停在「复习反馈」（无 retry/hint，仅继续/问老师）→ 继续进入下一题/讲解。
- **选项 C（mock 演示章节完成）**：打开 `?mock=1&scenario=complete`，展示总结卡「本章已完成」禁用态与 9/9 大纲。
- **口播**：“复习题来自上节 lesson_summary 的薄弱点，逐题出、计诊断不计掌握度；本节结束只写 summary 和最小记忆，下一节从进度继续。”

### 2:10–2:35 · Eval 与可靠性数字

- **画面**：终端依次执行（每条停留 3–5 秒字幕高亮关键行）：

```bash
.venv/bin/python -m app.eval
# Summary: total=27 passed=27 failed=0 pass_rate=100.00% assertions=329
# Cost (RMB): total=0.002200 ... Latency: total=1662.079 avg=61.558 p95=112.198

.venv/bin/python scripts/reliability_drills.py
# kill→resume 1/1 (3153 ms) | timeout→fallback 4/4 (709.9 ms) | cost cap ¥0.01→3 calls/¥0.012/4th blocked

.venv/bin/python -m app.eval --live --tag live
# 3/3 PASS, 4 calls, cost_rmb total=¥0.009111
```

- **口播**：“离线 eval 27 条全过，覆盖图行为、追问 5 入口、hint/retry、时间盒/恢复、LLM 边界与判分；live 3 条真实调用 ¥0.009；三类可靠性演练——杀进程恢复、全超时降级、成本上限拦截——都有数字。”
- **提示**：实时录屏时命令耗时：offline ~2 秒；reliability ~8 秒；live ~12 秒。若时间紧，可只录 offline + reliability，live 用字幕贴数字。

### 2:35–3:00 · Trace / 成本与收尾

- **画面**：终端展示 trace 摘要（可预先用脚本从临时 trace 抽取，**不展示 `.env`**）：

```bash
.venv/bin/python - <<'PY'
import json, collections
rows=[json.loads(l) for l in open('/tmp/ait_demo_trace.jsonl') if l.strip()]
calls=[r for r in rows if r.get('type')=='llm_call']
print('llm_calls=', len(calls))
print('purposes=', dict(collections.Counter(c.get('purpose') for c in calls)))
print('cost_rmb=', round(sum(c.get('cost_rmb') or 0 for c in calls), 8))
print('errors=', sum(1 for c in calls if c.get('error')))
PY
```

- **字幕/口播**：“每条 `llm_call` 记录 purpose、tokens、缓存命中、延迟、`finish_reason` 与人民币成本；成本上限在调用前检查，触顶自动确定性降级。Explain tool 切片（lookup_formula + max_steps=2 + grounding/fallback）已完成并有 6 离线 + 1 live eval。M1a 还没做的：试听、admin/cash UI、多 worker 锁——下一步 M1b/M2。”
- **结束画面**：`docs/report.md` 一页报告 + 仓库地址 + `docs/portfolio-assets/real-llm-lesson.png`。

## 镜头清单（Shot List）

| # | 时间 | 画面 | 关键元素 |
|---|---|---|---|
| 1 | 0:00–0:15 | README/架构图 | 项目定位、技术栈关键词 |
| 2 | 0:15–0:40 | 浏览器登录+开课+流式讲解 | 开发登录、开始学习、SSE 讲解流、9 节点大纲 |
| 3 | 0:40–1:00 | 继续讲解→例题→看解答 | ContinuePrompt、例题解答隐藏/展示 |
| 4 | 1:00–1:25 | 多字段 numeric + 提示 + 问老师 | R/P/W 输入、Lv.1 提示、追问流式回答、回原题 |
| 5 | 1:25–1:50 | 提交与反馈 | 答对了、掌握度 0.67/0.75、actions |
| 6 | 1:50–2:10 | 复习反馈门/完成总结或全章截图 | `FeedbackPrompt(stage=review)`、`chapter_complete`、全章数字 |
| 7 | 2:10–2:35 | 终端 eval + reliability | 27/27、3/3 live、3 个可靠性数字 |
| 8 | 2:35–3:00 | 终端 trace 摘要 + 一页报告 | purpose 分布、tokens、cost_rmb、0 errors、下一步 |

## 常见录制注意事项

- 不要展示 `.env`、API key、临时日志里的 Authorization 头；trace 本身不记录 key/prompt 原文。
- 用临时 `--db`/`--trace-path`，不要改动仓库跟踪的 `data/ch23.sqlite`、`trace.jsonl` 或提交临时文件。
- 真实 LLM 延迟受网络影响；若流式讲解打开较慢，可先用一次请求预热或后期剪掉等待，保留流式增长画面。
- Mock 镜头（`?mock=1...`）请用角标注明 “mock”，避免与真实 LLM 画面混淆。
