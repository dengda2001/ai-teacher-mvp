# ai-teacher-mvp

单章教学 agent 的最小数据集与实验场。**数据来自 `ai-teacher-extract`，不手写、不编造。**

> 本文描述当前 **M0 demo**。M1 目标架构、PRD、数据契约见 `docs/architecture.md`、`docs/prd.md`、`docs/contracts.md`、`db/schema.sql`。

## 这一章是什么

| 项 | 值 |
|---|---|
| 章节 | `ch23-heating-effect-of-an-electric-current` |
| 标题 | Heating Effect of an Electric Current |
| 学科 | 物理（爱尔兰 Leaving Cert） |
| 知识点 | 10（9 个入大纲，1 个是公式工具） |
| 练习题 | 14（答案 100% 齐备）+ 8 例题可转化 |
| 例题 | 8（讲解用，与练习题分离） |
| 讲解 | 9 块 / 约 1 万字 |
| 图示 | 4（svg / html 动画） |

选它的理由：小、全、够验证。10 个知识点走完约 1 节课，材料足够让 LLM 讲而不必编。

## 文件

```text
data/
├── ch23.sqlite          # 单章数据库（内容 + 测量 + 状态，共 11 张表）
├── context_pack.json    # 按知识点打包的讲课素材，agent 的输入单元（26 KB）
└── outline.json          # 线性大纲（教材顺序），loop 的锚
assets/                   # 该章 4 个图示/动画
```text

## 表的两层

**内容层（讲什么）** — `knowledge_point` `lesson_block` `equation` `example` `visual`

**测量层（学到了没）** — `question` `answer_spec`

**状态层（agent 的 memory）** — `student` `answer` `mastery` `outline`

两层必须分开：`example` 是举例用的，`question` 是判分用的。混用等于作弊。

## 三条已知缺陷（别当它是完整的）

### 1. DAG 是空表

`kp_prerequisite` 有结构无数据。大纲走**线性策略**：顺序 = 教材 `ordinal`。

不做 DAG 的理由：源数据里没有前置关系（615 个知识点全为空），硬做只能让 LLM 编，且编出来无法验证。等出现真实痛点（学生卡住但无法回溯前置）再加。

### 2. 例题可以当练习题用（已修正）

全量数据：615 个知识点中，**285 个有练习题（46%），42 个只有例题（7%），288 个纯讲解（47%）**。

例题（`card worked`）本身就带完整解答（`worked-step` 分步解）——**把解答遮住就是一道高质量的练习题**，而且比练习题更好：学生答错时能直接给针对性解释。

→ 可测的知识点从 285 增至 **327（53%）**。本章 `grid`（高压降线损）就属于这一类。

**本章实际只有 1 个节点无法判分**：`rcd`（漏电保护器）——既无练习题也无例题。

### 3. `formula-sheet` 是工具，不是大纲节点（已修正）

它是本章 4 条公式的汇总（R=V/I、P=I²R、Ploss=I²R、E=mcΔT 等），覆盖全章。

- 大纲节点 = 学生要“学会”的东西，需判掌握 → **它不该在里面**
- 工具 = agent 讲课卡住时“查”的东西 → 它应该是 `lookup_formula(topic)` function call

→ 已从 `outline` 移出（现 9 节点），标 `is_teachable=0`，作为工具保留。

公式集中存储是**对的**——同一公式全章多处复用，分散存会不一致。**

## 大纲与掌握判定的口径

`outline.threshold`：有题的节点 0.8，无题节点（仅 1 个：`rcd`） 1.0（讲完即过，不判分）。

这个 0.8 是**拍的**，没有依据。第一次跑完 loop 后按实际数据调。

## 前端 demo（M1 · 前后端分离）

前端和后端是两个独立进程：

| 部分 | 技术 | 启动 | 端口 |
|---|---|---|---|
| 前端 | Vite + React + TypeScript | `cd frontend && npm install && npm run dev` | 5173 |
| 后端 | Python FastAPI（`api.server`，JSON API + SSE） | `.venv/bin/python -m api.server --port 8100` | 8100 |

开发期前端通过 Vite `server.proxy` 把 `/api` 转发到后端，**无需 CORS**；生产期由后端 CORS（`AIT_CORS_ORIGINS`）或同域反代解决。

一键起两个（开发）：

```bash
./dev.sh
```

打开 **http://127.0.0.1:5173/**

三栏：左＝大纲 9 节点进度 + mastery 仪表；中＝讲解 → 例题 → 练习题；右＝trace 流。

- 后端 `GET /` 返回 404（已分离，不再托管页面）；`GET /api/*` 返回 JSON。
- 真人在浏览器当学生，规则判分走 `ai-teacher-extract/grade.py`；判不了的题标 `needs manual grading` 且**不计分**。
- 状态全在 SQLite；刷新按 `localStorage` 的 sid 续上。
- LLM / Dev 组件：仓库根 `.env` 会自动加载（不覆盖 shell 已有变量）；`AIT_COMPONENTS=auto`（默认，配置完整 `LLM_*`/`OPENAI_*` 即用真实 `LLMTeacher`/`LLMGrader`/`LLMPlanner`，否则回退 Dev 并告警）、`llm`（必须真实 LLM，失败即退出）、`dev`（强制 Dev；`AIT_DEV_COMPONENTS=1` 等价）。真实 LLM 调用 trace（purpose/tokens/latency/cost）写入 `trace.jsonl`（可用 `AIT_TRACE_PATH` 或 `--trace-path` 指定）并通过 `GET /api/trace` 查看。详见 `docs/llm-setup.md`。
- **讲义按源 HTML 结构渲染**：`scripts/extract_lesson_struct.py` 从 `data/source/ch23.html` 抽 `data/lesson_struct.json`（eyebrow / 标题 / 段落 / 要点列表 / 公式 / 表格 / note），后端 `explain` 附带 `blocks`，前端按块渲染（不再压成一段、不折叠）。改了源 HTML 或想重抽：
  ```bash
  python3 scripts/extract_lesson_struct.py
  ```
- 图示：`explain` 自动带 `visuals`；静态 svg 直接渲染，`.html` 动画在 `frontend/src/components/Stage.tsx` 的 `SHOW_ANIMATION` 开关后以沙箱 iframe 渲染。**后加动画 = 补数据 + 翻开关，不改后端、不返工。**

构建与检查：

```bash
cd frontend && npm run build                 # tsc -b + vite build
python3 -m unittest tests.test_web_smoke -v   # 后端冒烟
```

> 端口说明：本机 8000 可能被其他项目占用，后端默认用 **8100**。若改端口，需同时改 `frontend/vite.config.ts` 的 proxy target 与 `dev.sh`。

## 从 0 到 M1

## 从 0 到 M1

```bash
# 1. 看数据
sqlite3 data/ch23.sqlite "SELECT kp_id,title,has_questions FROM knowledge_point ORDER BY ordinal;"

# 2. 看大纲
cat data/outline.json

# 3. 看一个知识点的完整素材
python3 -c "import json;c=json.load(open('data/context_pack.json'));print(json.dumps(c[0],indent=2,ensure_ascii=False)[:2000])"
```text

M1 的判定标准：**agent 跑完这一章，有 trace，能看到每轮读了哪个节点、出了哪道题、判了什么、更新了什么。**

## 刻意不做的事

- 不做 CRUD 后台、不做用户系统、不做前端 —— 那些是外壳，不验证任何假设
- 不做 RAG / 向量库 —— 知识点是结构化查表，不是语义检索
- 不做 BKT/IRT —— 先用“连续答对 / 正确率阈值”这种最朴素的规则
- 不做多章 —— 一章跑不通，四十九章毫无意义
- 不让 LLM 现场出题 —— 例题足以补位，现场出题会引入幻觉且不可复现

## 来源

`~/projects/ai-teacher-extract/`（extract.py + grade.py）。
原始语料：`~/Downloads/new book/`（49 个 HTML，未修改）。
