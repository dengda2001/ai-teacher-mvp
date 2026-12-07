# M1a 教学内核

## Goal

2027-02-01 前交付一个可公开展示的教学内核：LangGraph 固定教学图 + 真 LLM + context + eval + 最小可靠性；graph 核心由 dd 写，shell/base 由 Claude 写。

## Requirements

- **数据与契约**：17 表 + 1 视图；`db/schema.sql` 为 DDL；字段中文注释；17 表含 `student_memory`。
- **学生流程**：上节回顾（2 题）→ 逐 KP 讲解 → 例题 → 练习 → 反馈 → 随时提问 → 达标下一 KP / 未达标换讲法 → 本节总结。
- **记忆**：`student_memory` 沉淀 misconception/preference/strategy_effect/lesson_summary/goal；`prepare` 读、`finish_kp`/`summary` 写；不存原始聊天/PII。
- **分工**：graph 核心（节点/边/路由/decide/转移测试）由 dd 写；seed/LLM Gateway/tools/obs/API/前端/eval/文档由 Claude 写。
- **评测**：LangSmith 可选 sink；本地 `evals/cases/*.yaml` + `python -m app.eval` 为 source of truth；4 类失败 case。
- **交付**：公开 repo + README 数字 + 3 分钟录屏 + 一页报告。

## Acceptance Criteria

- [ ] 学生可开始一节 40 分钟课，覆盖 ≥3 KP；到点 checkpoint；下一节可续。
- [ ] 教学图在 LangGraph 上；转移是代码；LLM 只出内容。
- [ ] 真 LLM 讲解/反馈；trace 有 token/成本/延迟；超时降级。
- [ ] context pack 生效；无整章塞入。
- [ ] eval 一条命令出 pass rate + 成本/延迟；4 类失败 case 通过。
- [ ] 掌握度按首次作答/cycle/partial=wrong；seed 阈值可达性测试通过。
- [ ] memory v0：下节 `prepare` 能读到上节 lesson_summary。
- [ ] 学生随时提问；作答前不泄漏答案；feedback 后不改 verdict。
- [ ] 公开 repo + 3 分钟录屏 + README 数字；CI 绿。

## Task Map

| 子任务 | Owner | 范围 |
|---|---|---|
| `12-07-m1a-base` | Claude | T1 基础定义 |
| `12-07-m1a-graph` | **dd** | T2 graph 核心 |
| `12-07-m1a-shell` | Claude | T3–T6 seed/LLM/API/前端 |
| `12-07-m1a-eval` | Claude + dd | T7–T9 eval/可靠性/作品集 |

## Constraints

- 9 周、现实 35–50h；M1a 约 58–78h；不够就砍 tool 切片/context 压缩/Docker。
- M1a 只用合成/成人数据；真实学生前 DPIA/consent gate。
- 不做 admin UI、cash UI、staging、multi_part、DeepAgents、内容流水线。

## Links

- `docs/m1a-task-plan.md`（协作分工/任务表）
- `docs/teaching-graph.md`（图结构）
- `docs/graph-handoff.md`（dd 的节点提示）
- `docs/contracts.md`（掌握/记忆/枚举）
- `db/schema.sql`（DDL）
