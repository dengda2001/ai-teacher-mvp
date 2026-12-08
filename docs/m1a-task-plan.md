# M1a 任务计划 · 协作分工

> v0.1 · 2026-12-07
> 目标：2027-02-01 前拿到可公开展示的教学内核；graph 核心由 dd 练手，Claude 写外壳与基础层。
> 配套：`docs/teaching-graph.md`、`docs/graph-handoff.md`、`docs/contracts.md`、`db/schema.sql`

## 0. 协作契约

### Claude 写

- 数据层：`db/schema.sql`、迁移/seed、repositories、类型与字段中文注释。
- 基础定义：`TeachingState`、Protocols、节点函数签名、`LessonPlan/LessonStep`、repository 接口。
- LLM 边界：`llm/types.py`、`llm/gateway.py`（Observe/Reliability）、`tools/readonly.py`、`runtime/obs.py`。
- 后端：FastAPI/BFF、session/step/resume/state/hint/trace API、dev 登录。
- 前端：React 页面、多字段 numeric、提示按钮、追问输入、上节回顾/例题/练习、计时/续学。
- 评测（eval）：harness、YAML、4 类失败 case、汇总。
- 文档、README、录屏脚本、部署脚本。

### dd 写（graph 核心）

- `runtime/teaching/graph.py`：节点、边、条件路由。
- `runtime/teaching/nodes/*`：`begin/prepare/review_prev/review/review_grade/explain_kp/worked_example/example_grade/example_solution/practice/grade/student_turn/decide/finish_kp/next_kp/summary` 的核心逻辑。
- 状态转移、掌握度决策、追问返回、时间盒收尾。
- graph 转移测试（Claude 提供 fixture 和测试表格）。
- review Claude 的基础层代码（契约层，不逐行看 UI）。

### 硬规则

1. **Claude 不写 graph 核心逻辑**，只写签名/`NotImplementedError`/自然语言提示；除非 dd 明确要求。
2. **每个字段有中文注释**：SQL、Python dataclass/TypedDict、TypeScript interface。
3. **Claude 不擅自改 dd 的 graph 代码**；review 时只给建议。
4. **dd 每实现一个节点，能讲清**：输入、输出、DB 写入、失败路径、为什么这样路由。
5. 一次只推进一个任务；每个任务有可验收的终点物。

## 1. Ownership matrix

| 区域 | Claude | dd |
|---|---|---|
| DB schema / contracts | 写 | review |
| seed / import | 写 | — |
| repositories / API | 写 | review |
| LLM gateway / tools / middleware | 写 | review |
| frontend | 写 | review |
| eval harness | 写 | 看结果 |
| TeachingState / protocols / 签名 | 写 | review |
| graph nodes / edges / routing | 只给提示 | **写** |
| graph 转移测试 | fixture/表格 | **写** |
| reliability drill | harness | 跑/看数字 |
| docs / 录屏 / 报告 | 写 | review |

## 2. 任务表

| ID | Owner | 任务 | 交付物 | 验收 | 估算 | 依赖 |
|---|---|---|---|---|---|---:|---|
| T0 | Claude | 基线与契约 | git 提交；schema/contracts | 工作树干净 | 2h | ✅ |
| T1 | Claude | 基础定义 | `runtime/teaching/state.py`、`contracts.py`、`plan.py`、`domain/repositories.py`、节点签名 | 类型可 import；字段中文注释；无节点逻辑 | 4–6h | T0 |
| T2 | **dd** | graph 核心 | `runtime/teaching/graph.py` + `nodes/*` | 走通 ≥3 KP；4 个转移测试；resume；能讲清每步 | 12–18h | T1 |
| T3 | Claude | seed/import | `python -m app.seed ch23` | 17 表 + 1 视图；58 blocks；按 KP 阈值；多值 answer_spec；幂等 | 6–8h | T1 |
| T4 | Claude | LLM 边界 | `llm/types.py`、`llm/gateway.py`、`tools/readonly.py`、`runtime/obs.py` | Observe/Reliability/ToolPermission；4 类失败测试 | 6–9h | T1 |
| T5 | Claude | API/BFF | FastAPI：session/step/resume/state/hint/trace | 冒烟通过；SSE/JSON 契约；dev 登录 | 6–8h | T1 |
| T6 | Claude | 前端 | 学生端：讲解/例题/练习/反馈/提示/追问/回顾/计时/续学 | Playwright 跑通；多字段 numeric | 8–12h | T5 |
| T7 | Claude + dd | Eval | `app/eval.py`、`evals/cases/*.yaml`、4 类失败 case | 一条命令出 pass rate/成本/延迟；dd 补 graph case | 6–8h + 2–3h | T2/T4 |
| T8 | Claude + dd | 集成/可靠性 | kill→resume、timeout→fallback、cost cap | 3 个数字；本地 demo | 4–6h | T2/T4/T5 |
| T9 | Claude | 作品集 | 公开 repo、README 数字、3 分钟录屏、一页报告 | 能讲 3 分钟；有数字 | 3h | T6/T7/T8 |

**总估算**：Claude 约 39–54h；dd 约 14–21h（graph + 测试 + review）。dd 的 35–50h 主要花在 graph 核心与理解上。

## 3. 关键路径

```text
T0 ✅
 → T1（Claude 基础定义）
     ├→ T2（dd graph 核心）──────────────┐
     ├→ T3（Claude seed）                 │
     ├→ T4（Claude LLM 边界）             │
     └→ T5（Claude API）                  │
          → T6（Claude 前端）             │
                 → T7（eval）             │
                        → T8（可靠性）    │
                               → T9（作品集）
```

T2 与 T3/T4/T5 可并行：dd 写 graph，Claude 写外壳。T6 依赖 T5；T7 依赖 T2/T4。

## 4. 每个任务的交接物

### T1 · 基础定义（Claude）

- `runtime/teaching/state.py`：`TeachingState` TypedDict，每个字段中文注释。
- `runtime/teaching/contracts.py`：`Teacher` / `Grader` / `MemoryStore` / `SessionRepo` / `ProgressRepo` / `ItemRepo` / `EventRepo` 协议。
- `runtime/teaching/plan.py`：`LessonPlan` / `LessonStep` + 校验函数（不写节点逻辑）。
- `domain/repositories.py`：接口签名（SQL 在 Claude 的 adapter 里）。
- `runtime/teaching/nodes/__init__.py`：节点函数签名 + `NotImplementedError` + 中文 docstring。
- `tests/test_contracts.py`：类型/签名 import 测试。
- **不给**：节点内部逻辑、边/路由、`decide` 实现。

### T2 · graph 核心（dd）

- 按 `docs/graph-handoff.md` 的提示实现。
- 先用 StubTeaacher/规则 grader 跑通，再接 T4 的真 LLM。
- 4 个转移测试：首题对也问完；首题错重讲后能过；全错两次 abandoned；needs_judge 不计证据。
- Claude 只 review，不代写。

### T3 · seed/import（Claude）

- 从 `lesson_struct.json`（58 blocks）导入，不用旧库的 9 个压平 block。
- 按 KP 可用题量设 threshold/min_evidence；grid/rcd explanation_only；加可达性测试。
- 多值 numeric `answer_spec`；`item_version.status=4, is_current=1`。
- 记忆最小版：lesson_summary/strategy_effect/misconception 的写入函数（不写 graph 调用）。

### T4 · LLM 边界（Claude）

- `LLMGateway.complete(req, ctx)`：Observe → Reliability → Provider。
- `execute_tool(name, args, ctx)`：Trace → Allowlist → Schema → Timeout → Tool。
- `runtime/obs.py`：trace schema + `TraceContext`；不写完整 prompt。
- 4 类失败 case：retry、timeout_fallback、cost_cap、tool_denied。

### T5 · API/BFF（Claude）

- `POST /api/session`、`POST /api/step`、`POST /api/resume`、`GET /api/state`、`GET /api/hint`、`GET /api/trace`。
- dev 登录/seed 用户；`sid`；SSE 可选。
- 不写 graph 逻辑；只调用 dd 的 graph。

### T6 · 前端（Claude）

- 学生端：讲解、例题、练习、反馈、提示按钮、追问输入、上节回顾、计时/续学。
- 多字段 numeric 输入；short_text；不提前显示答案。
- Playwright 跑通“回顾→讲解→例题→练习→反馈→追问→下一 KP”。

### T7 · Eval（Claude + dd）

- Claude：runner、YAML schema、4 类失败 case、汇总 JSON。
- dd：graph 行为 case（例如首题对也问第二题、首题错重讲后通过、needs_judge 不计数）。
- 指标：pass rate、成本、延迟、失败分类。

### T8 · 可靠性（Claude + dd）

- Claude：kill/resume、timeout、cost cap 脚本。
- dd：跑并解释 3 个数字。
- 结论写进 README/报告。

### T9 · 作品集（Claude）

- 公开 repo、README 数字、3 分钟录屏、一页报告。
- 叙事：workflow runtime + eval + 可靠性；有 tool 切片才讲 tool dispatch。

## 5. 时间与砍线

- M1a 总估算 **58–78h**；dd 的 35–50h 可用时间足够覆盖 graph + review，但 Claude 的外壳也要在日历内并行完成。
- 如果滑：先砍 Docker → context 压缩 → M1.4b tool 切片（挪 M2）→ 部分 eval case。
- **不砍**：eval、trace/gateway、multi-value numeric、memory v0、END spike。
- 产假不是保底；2027-02-01 前必须有可独立展示的 M1a。

## 6. 下一步

1. Claude 做 T1（基础定义）。
2. dd 读 `docs/graph-handoff.md`，开始 T2。
3. Claude 并行 T3/T4/T5。
4. 每周一个可运行终点物；不把时间花在纯读文档上。
