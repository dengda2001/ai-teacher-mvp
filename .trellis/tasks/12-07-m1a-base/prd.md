# T1 基础定义

## Goal

Claude 写 graph 核心所需的**基础定义**：`TeachingState`、protocols、节点签名、`LessonPlan`、repository 接口。**不写节点内部逻辑**。

## Requirements

- `runtime/teaching/state.py`：`TeachingState` TypedDict；每个字段中文注释。
- `runtime/teaching/contracts.py`：`Teacher` / `Grader` / `MemoryStore` / `SessionRepo` / `ProgressRepo` / `ItemRepo` / `EventRepo` 协议。
- `runtime/teaching/plan.py`：`LessonPlan` / `LessonStep` + 校验函数（不写节点逻辑）。
- `runtime/teaching/nodes/*`：节点函数签名 + `NotImplementedError` + 中文 docstring。
- `domain/repositories.py`：接口签名；SQL 在 adapter。
- `tests/test_contracts.py`：类型/签名 import 测试。
- 所有字段带中文注释；不引入 LangGraph 到 domain 层。

## Acceptance Criteria

- [ ] `python3 -m unittest tests.test_contracts -v` 通过。
- [ ] `TeachingState` 字段覆盖：身份/执行/上下文/记忆/turn/时间/提交。
- [ ] 节点签名与 `docs/graph-handoff.md` 一致。
- [ ] 节点内部只有 `NotImplementedError`，没有 graph 逻辑。
- [ ] `LessonPlan`/`LessonStep` 可用；字段有中文注释。

## Links

- `docs/m1a-task-plan.md`
- `docs/graph-handoff.md`
- `docs/teaching-graph.md`
- `docs/contracts.md`
- `db/schema.sql`
