# ai-teacher-mvp

面向爱尔兰 Leaving Cert 的多章节教学系统。默认教材为物理第 23 章。数学第 7 章 Financial Maths 已在隔离库完成演练，尚未发布。参见[通用导入和复现说明](docs/question-bank.md#chapter-import-and-isolated-rehearsal)。

当前实现（2026-12-21，分支 `feat/m1a-data-llm`）包括：

- **固定 LangGraph 教学图 + 确定性控制面**：知识点顺序、判分、掌握度、重讲、时间盒、追问落点全部由代码决定；LLM（大语言模型）只负责讲解、例题/练习题反馈、提示、追问与 short_text 判定。
- **真实 LLM 接入**：OpenAI 兼容 `chat/completions` 网关（Gateway），当前配置使用 DeepSeek V4.1 Flash；带人民币（RMB/CNY）计费、缓存命中/未命中 token 分价、峰谷时价、调用前累计成本上限（cost cap）与 JSONL trace（链路追踪）。
- **FastAPI BFF（Backend for Frontend，面向前端的后端）**：同源 HttpOnly Cookie 认证、开课纯 JSON、turn 单请求 SSE（Server-Sent Events，服务器推送事件）流式输出、`action_id` 幂等、乐观锁版本、append-only turn 日志与持久化 checkpoint（检查点）。
- **React 学生端**：时间线（timeline）+ 固定交互区（dock），选章、按章续课、大纲与掌握度、流式讲解、例题、数值、短答和多小问输入、分级提示、问老师、复习反馈门、倒计时/过期结算、总结/章节完成态；内置 mock（模拟）模式。
- **SQLite 数据层**：19 张表 + 1 个视图（`PRAGMA user_version = 2`），schema/seed 自动初始化与旧库升级。
- **验证与可靠性**：YAML eval（评测）harness（评测执行框架，27 条离线 + 3 条 live）、三类可靠性演练（kill→resume、timeout→fallback、cost cap）、真实 LLM 全章跑通与真实浏览器 E2E（端到端）冒烟。

> 数据来自 `ai-teacher-extract`，不手写、不编造。旧 M0 的 StubTeacher 页面 demo 已从前端移除；仓库里 `agent/` 仅保留为历史参考，新前端与 API 不再使用它。

---

## 章节数据（Physics ch23）

| 项 | 值 |
|---|---|
| 章节 code | `ch23-heating-effect-of-an-electric-current`（API 接受别名 `ch23`） |
| 标题 | Heating Effect of an Electric Current |
| 学科 | 物理（爱尔兰 Leaving Cert） |
| 知识点 | 10（9 个可教学大纲节点 `is_teachable=1`，1 个公式表工具 `formula_sheet`） |
| 练习题 | 原题 14，当前可选 13（numeric 9 + short_text 4）。Q05 绘图题已停用，保留历史版本。 |
| 例题 | 8（讲解自检用，与练习题分离，不计 mastery） |
| 讲义块 | 59 `lesson_block` / 7 条公式 / 4 个图示（svg/html） |
| 种子用户 | 2（demo 学生 + admin）；默认演示学生 `student_id=2` |

口径说明：

- **例题不是练习题**：`item.purpose=0` 是例题（`worked_example`，先藏解答，提交/跳过都不写 mastery），`purpose=1` 是练习题（判分并计 evidence）。
- **公式表是工具不是大纲节点**：`formula_sheet` 标 `is_teachable=0`，不计入大纲进度；9 个可教学节点才出现在 `progress.kps`。
- **前置关系 DAG（有向无环图）为空**：源数据没有知识点前置关系，M1 线性按教材 `ordinal` 走。

---

## 快速开始

### 1) 安装

```bash
# Python 依赖（已有 .venv 可直接用；或 uv sync 重建）
uv sync
# 或：python3 -m venv .venv && .venv/bin/pip install -e .

# 前端依赖
cd frontend && npm install && cd ..
```

### 2) 配置 `.env`

仓库根 `.env` 会被 `api.server` 与 `create_app()` 自动加载；**shell 中已存在的环境变量优先，`.env` 不会覆盖**；只加载配置，不打印值（`.env` 已在 `.gitignore` 中，不要提交）。

```dotenv
# 只写占位符；真实密钥不要写进 README/日志/commit
LLM_API_KEY=sk-...
LLM_BASE_URL=https://api.deepseek.com
LLM_MODEL=deepseek-flash
```

可选变量：

| 变量 | 作用 |
|---|---|
| `AIT_COMPONENTS` | `auto`（默认）\| `llm` \| `dev`；也可用 `AIT_DEV_COMPONENTS=1` 等价 `dev`、或 CLI `--components` |
| `LLM_MAX_COST_RMB` | 网关累计人民币成本上限（调用前检查；见下文成本上限语义） |
| `LLM_PRICE_PERIOD` | `auto`（默认，按 UTC 峰谷）\| `peak` \| `off_peak` |
| `LLM_PLAN_MAX_TOKENS` / `LLM_EXPLAIN_MAX_TOKENS` / `LLM_FEEDBACK_MAX_TOKENS` / `LLM_HINT_MAX_TOKENS` / `LLM_FOLLOWUP_MAX_TOKENS` | 各用途输出 token 预算（planner 默认 4096、最小 512；followup 默认 1024） |
| `AIT_TRACE_PATH` | trace JSONL 路径（也可用 `--trace-path`；默认仓库根 `trace.jsonl`） |
| `AIT_DB_PATH` | 默认 SQLite 路径（也可用 `--db`；默认 `data/ch23.sqlite`） |
| `AIT_ALLOWED_ORIGINS` | 额外允许的 POST Origin（逗号分隔；Vite 同源代理无需设置，跨端口浏览器联调时用） |
| `AIT_SESSION_SECRET` | 会话 Cookie 签名密钥（未设置时使用稳定默认值，仅开发） |

### 3) 启动

```bash
./dev.sh
```

- 后端：`http://127.0.0.1:8100`（`.venv/bin/python -m api.server --port 8100`）
- 前端：`http://127.0.0.1:5173`（Vite dev server，`/api` 代理到 8100）
- **端口说明**：若 8100/5173 已被旧进程占用，请先停止旧进程；`dev.sh` 支持 `BE_PORT`/`FE_PORT`，但 `frontend/vite.config.ts` 的 proxy target 写死 8100，改端口需同步修改。

打开 <http://127.0.0.1:5173/> → 点击 **开发登录** → 点击 **开始学习**。首轮自动发送 `start` 动作并流式展示讲解。

后端独立启动与组件模式：

```bash
.venv/bin/python -m api.server --port 8100            # 默认 AIT_COMPONENTS=auto
.venv/bin/python -m api.server --port 8100 --components llm
.venv/bin/python -m api.server --db /tmp/ait.sqlite --dev-credits 10 \
  --components llm --trace-path /tmp/ait_trace.jsonl
```

| 模式 | 行为 |
|---|---|
| `auto`（默认） | `LLM_API_KEY/LLM_BASE_URL/LLM_MODEL`（或 `OPENAI_*`）齐全时装配真实 LLM；否则回退确定性 Dev 组件并打印 warning |
| `llm` | 必须使用真实 LLM；配置缺失/装配失败立即退出（退出码 2），不静默回退 |
| `dev` | 强制确定性 Dev 组件（不访问网络，适合测试/演练） |

**Seed 与 schema 升级**：使用新 DB 或旧库时，`create_app`/`api.server` 会自动按 `db/schema.sql`（19 表 + 1 视图，`user_version=2`）建库或重建旧 M0/旧版本 schema，并写入 ch23 内容；注意旧库重建会 drop 旧表，**如需保留旧数据请先自行备份**（仓库中的 `data/ch23_legacy.sqlite` 为历史遗留备份文件）。也可手动执行：

```bash
.venv/bin/python -m app.seed ch23 --db data/ch23.sqlite
```

> 开发实验建议用临时 DB/临时 trace（如 `--db /tmp/ait.sqlite --trace-path /tmp/ait_trace.jsonl`），不要改动仓库跟踪的 `data/ch23.sqlite` 与根目录 `trace.jsonl`。

### 4) Mock 模式前端（不需要后端）

```bash
cd frontend
VITE_API_MODE=mock npm run dev
# 或访问 http://127.0.0.1:5173/?mock=1
```

Mock 模式由契约 fixture 驱动，支持 `?mock=1&reset=1`、`scenario=review|complete|error|expired|review-expired|unsupported`、`mockError=...` 等调试参数，详见 `frontend/README.md`。

### 5) 测试、构建、eval、可靠性演练

```bash
# 后端全量单元测试（unittest；temp DB，不碰 data/）
.venv/bin/python -m unittest discover -s tests

# 前端类型检查 + 生产构建
cd frontend && npm run build

# 离线 eval（默认，无网络、无 API key）
.venv/bin/python -m app.eval

# 可选 live eval（读取 .env 真实 LLM，3 条有界案例）
.venv/bin/python -m app.eval --live --tag live

# 三类可靠性演练（不需要 API key/网络；临时 DB/trace）
.venv/bin/python scripts/reliability_drills.py
.venv/bin/python scripts/reliability_drills.py --only kill|timeout|cost_cap
```

> `tests.test_web_smoke` 只覆盖历史 `agent/web.py`（旧 M0 标准库 demo），不代表新 API/前端路径；新路径的测试见 `tests/test_api_bff.py`、`tests/test_api_live.py`、`tests/test_graph*.py`、`tests/test_eval_runner.py`、`tests/test_reliability_drills.py` 等。

---

## 验证数字（2026-12-21）

> 以下均为本机实测记录；耗时随机器/网络/LLM 负载变化。2026-12-21 复跑：离线 eval **33/33**（含 6 条 tool 切片离线 case）；live eval **4/4**（含 `live_explain_tool_slice`）。真实 LLM 全章运行与浏览器 E2E 为 tool 切片落地前的同版本基线（全章 54 次调用 0 tool 事件；浏览器 E2E trace 已出现 `explain_tool_plan`）。

### 汇总

| 项目 | 结果 |
|---|---|
| 离线 eval | **33/33 PASS**，pass_rate 100%，断言 418/418，耗时 2030.4 ms，成本 ¥0.0033（27 次 simulated 调用；4 条案例含无 usage 调用记为 unknown） |
| Live eval（`--live --tag live`，deepseek-flash） | **4/4 PASS**（含 `live_explain_tool_slice`），6 次 LLM 调用，成本 **¥0.012973**，tokens 9,749 / 2,029 / 11,778，耗时 total 10,357.0 ms / avg 2,589.3 ms / max 4,584.7 ms |
| Explain tool 切片（离线 6 + live 1） | 离线 6/6 PASS：selection_accuracy 100%、最终 groundedness 100%、model_groundedness 83.33%、fallback_rate 66.67%、steps_max 2/2、tool_calls 5、denied 1、errors 2；live：调用 `lookup_formula` 1 次、steps 2/2、grounding_checked=true（模型输出被判 ungrounded；流式路径保留已流出文本，不做撤回替换） |
| 可靠性演练 | kill→resume **1/1**（恢复续跑 3153 ms）；timeout→fallback **4/4**（709.9 ms，0 unhandled）；cost cap **¥0.01 → 3 次放行 / ¥0.0120 / 第 4 次拦截** |
| 真实 LLM 全章（ch23，9/9 KP） | **完整成功**：`chapter_complete=true`、`status=ended`、`ended_reason=completed`；63 turns、236.35 s、54 次 LLM 调用、102,190 tokens、**¥0.20953832**、0 错误/降级 |
| 真实浏览器 E2E（真实 LLM API） | **通过**：登录→开课→流式讲解 3 段→例题跳过→numeric 练习 R=4.0/P=36/W=8640→提示→问老师→提交→「答对了」反馈；0 pageerror / 0 console error（仅初始 `/api/me` 401） |

### 离线 eval（2026-12-21 复跑）

```text
Summary: total=33 passed=33 failed=0 pass_rate=100.00% assertions=418
Latency (ms): total=1787.812 avg=54.176 max=220.556 p95=161.594
Cost (RMB): total=0.003300 avg_per_case=0.000114 known_cases=29 unknown_cases=4 calls=27
Reliability failure-class coverage: cost_cap=1/1, retry=1/1, timeout_fallback=1/1, tool_denied=2/2
Tool slice: cases=6 selection_accuracy=100.00% groundedness=100.00% model_groundedness=83.33% fallback_rate=66.67% steps_avg=1.83 steps_max=2/2 tool_calls=5 denied=1 errors=2
```

- 案例分布：`graph_flow` 7、`followup` 5、`hint_retry` 4（按 category 拆为 `feedback_retry` 2 + `hint` 2）、`timebox_resume` 3、`llm_boundary` 6、`grading` 2、`tool_slice` 6；另有 `live.yaml` 3 条 + `tool_slice.yaml` 1 条 live，共 4 条仅在 `--live` 运行。
- 成本 `unknown_cases=4` 来自失败 trace/自定义 stream 未带 usage，不伪造为 0。

### Live eval（2026-12-21 记录，deepseek-flash）

| 案例 | 结果 | 调用 | 成本 (RMB) | 延迟 |
|---|---|---:|---:|---:|
| `live_explain_start` | PASS | 2 | ¥0.005350 | 4585 ms |
| `live_hint_guard` | PASS | 1 | ¥0.001143 | 1231 ms |
| `live_short_text_judge` | PASS | 1 | ¥0.000449 | 472 ms |
| `live_explain_tool_slice` | PASS | 2 | ¥0.006030 | 4069 ms |
| 合计 | 4/4 PASS | 6 | ¥0.012973 | total 10357.0 ms / avg 2589.3 ms |

- `live_explain_tool_slice`：真实模型调用 `lookup_formula` 1 次、steps 2/2、`grounding_checked=true`；模型输出仍被保守 grounding 守卫判为 ungrounded，但**流式路径不撤回已发送 token**（仅记录 `grounded=false` / `ungrounded_detected=true`），因此 `model_groundedness=0%`、`fallback_rate=0%`；离线缓冲路径仍验证 ungrounded→确定性 fallback。

### 真实 LLM 全章运行（停用 Q05 前，2026-12-21，deepseek-flash，off-peak）

环境：临时 SQLite + 临时 trace + 空闲端口，`--components llm --dev-credits 10`，`LLM_MAX_COST_RMB=1.5` 兜底；Python HTTP/SSE 客户端自动驱动（例题跳过；numeric 用 seed 标准值；short_text 提交参考文本；反馈后继续；不重试）。

| 指标 | 值 |
|---|---|
| 章节完成 | 是：`chapter_complete=true`，snapshot `status=ended`，`lesson_session.ended_reason=0 (completed)` |
| 知识点覆盖 | **9/9 可教学 KP passed**；`v_chapter_progress`: coverage 1.0、avg_level 0.75、abandoned 0；`weak_kp_ids=[]` |
| 练习题 | 14/14 `verdict=correct`（source=practice，attempt_no=1）；9 道 numeric + 5 道 short_text（LLM judge）；8 道例题跳过 |
| 轮次（turns） | 63：start 1 + continue/explain 26 + example skip 8 + practice submit 14 + feedback continue 14 |
| 墙钟耗时 | 236.35 s（turn 内容累计 236.25 s；平均 3.75 s/turn） |
| 讲解输出 | 26 个讲解流/段，累计 23,541 字符；SSE 事件 12,145 条；turn 内流错误 0 |
| LLM 调用 | **54 次**（28 complete + 26 stream）：`explain_plan` 9、`explain` 26、`feedback` 14、`judge` 5 |
| finish_reason | 54/54 `stop`（无 `length` 截断） |
| tokens | prompt **58,170** / completion **44,020** / total **102,190**（平均 1,892/call） |
| 缓存 token | cache hit **25,216** / cache miss **32,954**（54/54 调用都带缓存字段） |
| 延迟 | avg **4,288.0 ms** / p50 3,106 ms / p95 **10,934 ms** / max **15,167 ms** / sum 231,554 ms |
| 成本 | **¥0.20953832**（平均 ¥0.00388/call；54/54 成本已知）；off-peak 计价核对：`25,216×0.02 + 32,954×1.00 + 44,020×4.00` / 1M = ¥0.20953832（若同一用量按 peak 价则 ¥0.41907664） |
| 错误/降级 | LLM error 0、fallback 0、`llm_parse_error` 0、`cost_cap_exceeded` 0；tool 事件 0（本次运行先于 tool 切片代码生效） |
| 其他落库 | 课时余额 10→9；memory：`lesson_summary` 1 条（confirmed）+ `strategy_effect` 9 条；事件 `lesson_started`/`credit_used`/`lesson_completed` 各 1、`answer_submitted` 14 |

### 真实浏览器 E2E（2026-12-21，临时 API + 临时 Vite 代理）

流程与观测：

| 步骤 | 结果 |
|---|---|
| 开发登录 → 开始学习 | 通过；首次真实流式讲解文本 7.13 s 出现（该段 92 字符），3 个讲解流/段 |
| 继续讲解段 | 点击 continue 3 次（5.7 s / 4.5 s / 0.1 s）到达例题 |
| 例题 → 练习 | 点击「看解答」跳过例题，0.12 s 到达 numeric 练习（字段 `R`/`P`/`W`） |
| 提示 | 输入 R=4.0, P=36, W=8640；点击提示 0.84 s 返回 Lv.1 提示 120 字符，无答案泄漏（不含 8640/36），输入保留 |
| 问老师 | 提问 “Why is electrical power measured in watts?”；1.32 s 返回 143 字符回答流；回到原练习题、输入保留 |
| 提交反馈 | 0.83 s 返回判分反馈「答对了 / 全部正确」，显示掌握度 0.67 / 阈值 0.75，actions 含 continue/retry/question |
| 错误 | 0 pageerror、0 console error；仅预期中的初始 `GET /api/me` 401（2 条浏览器网络日志） |
| trace | 7 次真实 LLM 调用，0 错误，成本 ¥0.02356052（运行期间并行任务 tool 切片代码已在工作树中，trace 出现 `explain_tool_plan` 调用） |

截图位于 `docs/portfolio-assets/`：`real-llm-open-lesson.png`、`real-llm-explain.png`、`real-llm-practice.png`、`real-llm-feedback.png`、`real-llm-lesson.png`。

### 人民币计费（DeepSeek V4.1 Flash）

`llm/pricing.py` 内置价格表（单位：人民币 / 1M tokens；来源 <https://api-docs.deepseek.com/quick_start/pricing/>，retrieved 2026-12-21）。模型别名：`deepseek-flash`、`deepseek-v4.1-flash`、`deepseek-v4-flash`、`deepseek-v4.1-flash-1214`、`deepseek-flash-1214`、`deepseek-v4.1-flash-20261214`；不在表内模型 `cost_rmb=null`。

| 项目 | Off-peak（闲时） | Peak（峰时） |
|---|---:|---:|
| Input cache hit（缓存命中） | ¥0.02 | ¥0.04 |
| Input cache miss（缓存未命中） | ¥1.00 | ¥2.00 |
| Output（输出） | ¥4.00 | ¥8.00 |

- Peak 时段：**UTC 周一至周五 01:00–04:00 与 06:00–10:00**（北京时间周一至周五 09:00–12:00 与 14:00–18:00）；其余时间（含周末）为 off-peak。
- `LLM_PRICE_PERIOD=auto` 按当前 UTC 星期/时间窗判断；可强制 `peak`/`off_peak` 用于测试对账。
- 缓存计费：优先用 provider 返回的 `prompt_cache_hit_tokens` / `prompt_cache_miss_tokens`，或 `prompt_tokens_details.cached_tokens`；缺省时全部按 cache miss 计费。
- **未建模中国法定节假日**：官方页面注明节假日按 off-peak，当前实现仅按 UTC 的星期与时间窗判断。

### 成本上限（Cost Cap）语义与注意

- 配置：`LLM_MAX_COST_RMB` 或 `LLMGateway(max_cost_rmb=...)` / `build_llm_components(max_cost_rmb=...)`。
- 口径：每次调用 provider **之前**检查 `spent_cost_rmb >= max_cost_rmb`；满足则抛不可重试 `LLMError("LLM cost cap exceeded")` 并写 `cost_cap_exceeded` trace，不发请求。`complete` 与 `stream` 成功响应的 `cost_rmb` 都累加（含重试/fallback 成功调用）；`cost_rmb=null` 不计入。
- **调用前检查可能导致少量超支**：`spent < cap` 时当前这次调用仍会执行，其成本可能使累计略超上限，下一次才被拦截（演练：cap ¥0.01 → 花 ¥0.012）。
- 累计值保存在**进程内 gateway 实例**，重启归零、不跨进程/多 worker 共享。
- 触顶后仍通过确定性 fallback 完成课堂：explain 模板、planner 确定性分组、grader `needs_judge`、hint 兜底提示。

### 可靠性演练数字（2026-12-21 样例运行）

| 演练 | 结果 |
|---|---|
| kill→resume（课中 SIGKILL→同 DB 重启恢复） | resume **1/1**；保留 `version=2`、timeline 1 条；恢复续跑 **3153 ms**（重启就绪 2949.7 ms + 读 state 17.8 ms + 续跑 turn 127 ms）；续跑成功 `v2→v3` |
| timeout→fallback（planner/explain/grader/hint 全超时） | fallback **4/4**，0 unhandled errors，每次重试 1 次，wall **709.9 ms**；planner 确定性分段 4 段覆盖 7/7 blocks；grader verdict=2 (needs_judge) |
| cost cap（¥0.0100） | 放行 **3** 次，spent **¥0.0120**，第 4 次拦截，触顶后 fallback OK；API 集成场景 planner 成功后 explain/grader/hint 全部降级 |

详见 `docs/reliability.md`。

---

## 架构与教学流程

```text
React 学生端（Vite/TS）
   │  JSON + POST SSE（fetch ReadableStream）
   ▼
FastAPI BFF（api/：认证 / 视图模型映射 / 幂等 / 版本 / turn log / SSE）
   │  Command(resume=...) / stream writer
   ▼
LangGraph 教学图（runtime/teaching/：固定图 + 确定性路由）
   │  协议调用
   ├── LLM Gateway + OpenAI 兼容 provider（llm/）→ 真实模型 / fallback
   ├── 规则判分 + LLM judge（llm/grader.py）
   ├── SQLite repositories + commit_step（infra/sqlite/）
   └── SqliteSaver per-lesson checkpoint
```

教学主流程（M1a 节点图，per-lesson thread `student_id:chapter_id:lesson_session_id`）：

```text
START → begin（读取 active 课次，注入时间盒；章节已完成则去 summary）
  → prepare（读 memory pack + 拼 context pack，不塞答案）
      ├─ 有上节弱项 → review_prev → review（interrupt 复习题）
      │               → review_grade（source=diagnostic，不计 mastery）
      │               → student_turn（review_feedback 反馈门：continue / question）
      │               → 下一题 或 review_end → explain_kp
      └─ explain_plan（LLM 把 KP 讲义拆为 1–4 段；失败确定性分组）
  → explain_kp（逐段流式讲解 → continue/question）
  → worked_example（interrupt：提交自检 / 跳过看解答 / 提问；解答先藏）
      → example_grade（不计 DB/mastery）→ example_solution
  → practice（interrupt：提交 / 分级 hint / 提问；多字段 numeric 或 short_text）
  → grade（numeric 规则判分；short_text LLM judge；needs_judge/error 不计 evidence）
  → student_turn（FeedbackPrompt：verdict / feedback / mastery；continue / retry? / question）
  → decide（纯代码）：达标 → finish_kp → next_kp → prepare
                    未达标且有余量 → 换 strategy 重讲 → explain_kp
                    否则放弃 → next_kp
                    时间到/无 KP → summary（写 lesson_summary；ended）
  → END（本节结束；下一节新 thread，从 kp_progress/answer/student_memory 继续）
```

要点：

- **掌握度**：只统计 `source=practice` 且 `attempt_no=1` 且 `verdict ∈ {incorrect, correct, partial}` 的 evidence；`partial` 按未通过计；`needs_judge/error/not_graded` 不计。`level = (1+correct_n)/(2+correct_n+wrong_n)`。阈值按 KP 可用题数 `n`：`n=0` explanation_only（讲完即过）；`n=1` 0.667/1；`n=2` 0.75/2；`n>=3` 0.8/3。
- **章节 gate**：`v_chapter_progress` 实时计算；所有 `is_required=1` 的 KP passed → `status=2 (mastered)`，有 abandoned → `needs_review`。
- **时间盒**：40 分钟；过期 active 课次不会静默过期/丢弃，任意动作或晚到 resume 都会由时间盒守卫结算为 summary（`ended_reason=timeout`），并写 `lesson_timeout` 事件与 `lesson_summary` memory；下一节由学生主动开新 lesson。
- **追问（student_turn 共享闸门）**：讲解/例题/练习/反馈/复习反馈门后均可提问，先不设次数上限；作答前不泄漏答案/完整解法，反馈后可讨论错因；回答完按 `last_node` 回到原阶段/原题或同一反馈门；不写 `answer`/`kp_progress`。
- **提示（hint）**：仅 `practice` 支持；`hint_level+1`，`Teacher.hint` 生成，泄漏/失败时确定性 fallback；`review`/`example` 暂不支持。
- **例题与复习**：例题 `source=example`；复习 `source=diagnostic`，均不计 mastery。复习逐题出，判分后停在 `FeedbackPrompt(stage="review")` 反馈门（仅 continue/question，无 retry/hint）。
- **记忆（最小版）**：`student_memory` 存 `strategy_effect`（`finish_kp` 写）、`misconception`、`lesson_summary`（`summary` 写，含 `weak_kp_ids`/`covered_kp_ids`）；`prepare` 读当前 KP + 最近 lesson_summary；不存原始聊天/PII。
- **LLM 失败降级**：planner 非法 JSON/失败 → 确定性分段（同时写 `llm_parse_error`）；explain/followup 失败 → 确定性模板；grader → `needs_judge`；hint → 兜底提示。

### API 端点（`api/app.py`）

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/auth/dev-login` | 开发登录，设置 HttpOnly + SameSite=Lax 会话 Cookie（`dev_mode` 外禁用） |
| POST | `/api/auth/logout` | 清除 Cookie |
| GET | `/api/me` | 当前学生 `{student_id, display_name}`；未登录 401 |
| POST | `/api/lessons` | 开课/续课（纯 JSON）；请求 `{chapter_id?}`；返回 `{lesson_id, created, snapshot}`；扣 1 课时（M1a 无试听）；章节完成 409 `chapter_complete`、余额不足 402 `insufficient_credit` |
| POST | `/api/lessons/{lesson_id}/turn` | 提交学生动作（`start`/`submit`/`continue`/`hint`/`question`/`retry`/`skip`），返回单请求 SSE 事件流（`turn_started` / `stream_started` / `stream_delta` / `stream_ended` / `prompt` / `error` / `turn_completed`） |
| GET | `/api/lessons/{lesson_id}/state` | 获取完整 `Snapshot`（刷新/断线/换设备恢复；只读，不触发结算） |
| GET | `/api/trace?n=50` | 读取最近 trace JSONL 事件（需登录 Cookie；仅开发调试） |

- 认证：同源 HttpOnly Cookie；POST 校验 Origin/Referer；无独立 CSRF token。
- 幂等与并发：`action_id` 幂等查找先于 `expected_version`；completed 回放只含 `turn_completed{replayed:true,snapshot}`；running/另一 turn 执行返回 409 `turn_in_progress`；版本冲突 409 `version_conflict`（附 snapshot）；非法动作 400 `action_not_allowed`；输入非法 400 `invalid_input`。
- 持久化：`turn_idempotency` 幂等记录 + `turn_log` append-only 时间线/prompt 快照；`lesson_session.version`/`last_seq` 计数；每课 `SqliteSaver` checkpoint。
- 错误信封：JSON `{error:{code,message,retryable}}`；流内错误走 SSE `error` 事件后仍发 `turn_completed`。

### 数据模型（`db/schema.sql`，19 表 + 1 视图）

| 域 | 表 |
|---|---|
| 身份/租户 | `tenant`、`app_user`（0=student / 1=admin） |
| 课程 | `subject`、`chapter`、`knowledge_point`（`is_teachable`/`is_required`/`threshold`/`min_evidence`/`assessment_mode`） |
| 内容 | `lesson_block`（59）、`equation`（7）、`visual`（4） |
| 题库 | `item`（purpose 0=example / 1=practice）、`item_version`（不可变版本 + `is_current`，approved 才可 current） |
| 课时/交易 | `lesson_product`、`lesson_session`（40 分钟时间盒、`version`/`last_seq`）、`credit_txn`（账本：余额 = `SUM(delta)`） |
| 学习 | `kp_progress`（游标 + 掌握投影）、`answer`（作答证据，确定性 `submission_id` 幂等） |
| 记忆 | `student_memory`（misconception / preference / strategy_effect / lesson_summary / goal） |
| 分析 | `event`（学习/交易事件日志） |
| BFF 适配层 | `turn_idempotency`、`turn_log`（append-only trigger） |
| 视图 | `v_chapter_progress`（章节 gate/coverage/avg_level） |

枚举映射、掌握规则、恢复/幂等语义见 `docs/contracts.md`。

---

## 文档索引

| 文档 | 内容 |
|---|---|
| [OpenMAIC 集成决策](docs/openmaic-integration.md) | 原版课堂 × LangGraph AI 私教的边界、双课样本、分镜验收与后续任务 |
| [OpenMAIC 双课验收](docs/openmaic-pilot.md) | 物理 ch23 与数学圆/扇形的原版和融合课堂试跑清单 |
| [OpenMAIC 能力清单](docs/openmaic-capabilities.md) | 上游源码核对、能力证据、限制与复用入口 |
| [OpenMAIC 能力全景与差距](docs/openmaic-capability-map.md) | 动态讲解/白板/动画、互动/Quiz/答疑/多智能体、布局与生成能力全景；对照本项目的业务差距与优先级 |
| [教学诊断](docs/teaching-diagnosis.md) | M1a 技术和师生体验诊断，含误判与续课证据 |
| [离线审题库](docs/question-bank.md) | 1,276 条待审练习、452 条例题、数值与分问复核、知识点覆盖 |
| [教材适配](docs/material-audit.md) | 三学科教材盘点、可用范围与缺口 |
| [教学改进任务](docs/teaching-backlog.md) | T01–T29 依赖、改动位置与验收场景 |
| `docs/prd.md` | 产品需求：目标、用户故事、M1a/M1b 切片与验收 |
| `docs/architecture.md` | 目标架构、数据模型、运行时与中间件设计 |
| `docs/contracts.md` | 数据模型契约、枚举、掌握度/记忆/恢复/幂等与 turn 日志 |
| `docs/teaching-graph.md` | 教学图节点/路由/状态/失败降级详细设计（可视化 `docs/teaching-graph.html`） |
| `docs/frontend-api.md` | 学生端 API/SSE/视图模型/动作契约与决策记录（D1–D27、P1–P9） |
| `docs/frontend-contract/` | TypeScript 契约类型 + JSONL 事件样例 |
| `docs/prototypes/` | 交互原型 HTML 与截图 |
| `docs/llm-setup.md` | LLM 接入、`.env`、组件模式、RMB 计费、cost cap 与 trace 字段 |
| `docs/eval.md` | Eval harness 用法、YAML schema、断言 DSL、指标定义与缺口 |
| `docs/reliability.md` | 三类可靠性演练实现、证明点、数字与边界 |
| `docs/m1a-task-plan.md` | M1a 任务分解与协作 ownership |
| `docs/report.md` | M1a 一页报告（问题、产出、数字、成本、局限、下一步） |
| `docs/demo-script.md` | 3 分钟演示/录屏脚本（分镜、时间戳、命令） |
| `docs/portfolio-assets/` | 真实 LLM 浏览器 E2E 截图 |
| `frontend/README.md` | 前端开发、mock 模式、目录与行为要点 |

---

## M1a 已知局限与未做项

- **Explain tool 切片（已完成）**：`lookup_formula` 只读工具（Trace → Allowlist → Schema → Timeout → Tool）+ `max_steps=2`（最多 1 次工具调用）+ grounding 守卫，仅在 `explain_stream` 生效，`LLM_EXPLAIN_TOOLS=0` 可关闭；OpenAI 兼容 provider 第 1 步即真流式（流中累积 `delta.tool_calls`），无工具时边生成边出 token。离线 6 条 + live 1 条 eval 通过（离线工具选择 100%、最终 groundedness 100%；live 模型输出被保守守卫判 ungrounded，流式路径保留已流出文本并在 trace 标记，不回撤替换；空输出/非流式缓冲路径仍替换确定性 fallback）。未做：followup/hint/feedback 工具、plain-vs-tool A/B、M2 多步工具。
- **无试听**：M1a 开课恒用 `single_40min` 扣 1 课时，`trial_40min` 延后到 M1b（PRD M1a「试听」验收偏差）。
- **无 admin/cash UI 与课时管理 CLI**：管理员带班/审题、现金录课时 UI、`app.credits` CLI 均未实现；开发期通过 `api.server --dev-credits 10` 发放初始课时；`lesson_product`/`credit_txn`/`app_user` 表与种子数据已就绪。
- **无多 worker 跨进程锁**：API 的 per-lesson 单飞锁是进程内锁；多 worker 部署需跨进程锁（M1b+）。单请求 SSE/断连不取消 turn 已实现。
- **成本上限**：调用前检查，当前调用可能略超；进程内累计、重启归零、不跨进程共享；`cost_rmb=null` 不计入；峰谷判断不建模中国法定节假日。
- **提示支持范围**：`hint` 仅 `practice` 支持；`review`/`worked_example` 暂不支持 hint。
- **旧 M0 demo**：旧 StubTeacher 前端 demo 已移除；`agent/` 目录和 `tests/test_web_smoke.py` 作为历史遗留保留，新前端/API 不再依赖。
- **判分与质量**：short_text 走 LLM judge（可能 `needs_judge`）；graph eval 验证状态机行为，不含 LLM 讲解质量 rubric；未接入 LangSmith 同步（case source of truth 为 `evals/cases/*.yaml`，结果 JSON 可导出）。
- **范围**：仅 Physics ch23、单租户、单演示学生 dev 登录；无真实 auth/IdP、无 RBAC、无真实学生数据合规（consent/DPIA gate 未做）；无 `mc`/`multi_part`/`symbolic`/带图题；无内容生成流水线与管理员审核工作台；无整章重学（单次章节学习）；无知识点前置 DAG（线性大纲）；无 analytics/留存看板。
- **40 分钟时间盒**：真实人类节奏下 40 分钟现实覆盖约 3–5 个 KP；到点结算 timeout 后下一节续学（同章节进度保留，新 thread）。
- **测试说明**：全量 unittest 数量随并行任务演进（tool 切片 + 流式修复后 343 tests OK）；`full` 测试/演练均使用临时目录，不改 `data/` 与根 `trace.jsonl`。

## 来源

- 数据集与抽取/判分脚本：`~/projects/ai-teacher-extract/`
- 原始语料：`~/Downloads/new book/`（49 个 HTML，未修改）

### 教师工作台与单生学情报告

前端启动后，打开 [模拟工作台](http://127.0.0.1:5173/teacher?mock=1) 可查看示例（`?tab=audit|students|content|ai` 可直达标签，默认题目审核）。模拟模式不使用真实学生数据，审核写回只保存在页面内存。真实入口为 [教师工作台](http://127.0.0.1:5173/teacher)，没有单页应用回退的静态服务可打开 `/?teacher=1`。

工作台包含题目审核（例外队列交互审核写回与历史）、学生（授权学生极简列表与现有单生报告）、内容库（已发布章节知识点/讲义/公式/图示/例题/练习、教师详情与沙箱原教材预览）以及 AI 出题入口（仅规划占位，无模型调用与写库）。真实数据访问与审核写回共用下方同一 `AIT_REPORT_*` 配置，写入响应与错误均为 `Cache-Control: private, no-store`。

真实工作台默认关闭。服务端通过以下配置启用一个教师工作台查看与审核人（内容只读；审核动作写回主库的 `item_version` 与只追加的 `content_review` 历史表，不修改学生作答/进度）。更改配置后重启后端。

| 后端环境变量 | 用途 |
|---|---|
| `AIT_REPORT_TEACHER_ID` | 有效管理员的用户编号（需 `role=1` active），同时作为审核人写入审核历史。示例库管理员为 1 |
| `AIT_REPORT_STUDENT_IDS` | 该管理员可查看的同机构学生编号，多个用英文逗号分隔。示例学生为 2 |
| `AIT_REPORT_TOKEN` | 独立随机访问凭据，32 到 256 个非空白可打印 ASCII 字符。可用 `openssl rand -hex 32` 生成 |

只在教师入口输入凭据。不要把凭据放入网址、前端构建变量或提交到仓库。真实部署使用 HTTPS 和同源 API 代理。学生开发登录不提供教师权限。当前实现适合单个查看人，多教师独立账号和授权管理尚未实现。
