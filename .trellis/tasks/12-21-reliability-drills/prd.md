# T8 可靠性演练：kill→resume、timeout fallback、cost cap

## Goal

实现并运行三类可靠性演练：mid-lesson kill→resume、LLM timeout→fallback、cost cap；记录 3 个数字与脚本/测试/文档。

## Requirements

- 一条命令 `.venv/bin/python scripts/reliability_drills.py` 运行 3 个演练，输出简洁表格 + 3 个数字；支持 `--only kill|timeout|cost_cap`、`--json-out <path>`；全部通过才退出 0。
- Drill 1 kill→resume：真实 API 子进程（临时 DB/trace、dev 组件）开课→start turn 到 prompt→SIGKILL→确认进程消失→同 DB 新端口重启→复用旧 cookie 读取 state（lesson/version/prompt/timeline 保留）→发送合法续跑 action 完成新快照。
- Drill 2 timeout→fallback：fake provider 的 complete/stream 抛 `LLMError("timeout", retryable=True)`，经真实 gateway + LLMTeacher/LLMPlanner/LLMGrader 走 API/图：planner 确定性 segments、explain 确定性模板、grader needs_judge、hint fallback，0 未处理错误，记录重试/调用次数与 trace 证据。
- Drill 3 cost cap：RMB 成本上限直接网关路径（0.004/次、cap 0.01 → 放行 3 次、第 4 次拦截、provider 停止、spent/remaining/trace 正确）、`LLM_MAX_COST_RMB` 环境变量路径（patch.dict 安全恢复）、触顶后 explain/grader/hint 仍通过确定性 fallback 完成（无 500）。
- 临时目录存放 DB/trace 并始终清理；不改 `data/`、仓库根 `trace.jsonl`；不访问网络、不需要 API key、不打印 `.env` 密钥。

## Acceptance Criteria

- [x] `scripts/reliability_drills.py` 实现 3 个演练 + CLI（`--only`、`--json-out`、退出码）。
- [x] `tests/test_reliability_drills.py` 覆盖 3 个演练断言/指标与 CLI（成功/失败路径）。
- [x] `docs/reliability.md` 记录运行方式、每个演练证明什么、2026-12-21 样例数字、局限性与边界。
- [x] 脚本运行通过并记录 3 个数字：kill resume 1/1；timeout fallback 4/4、0 unhandled errors；cost cap ¥0.0100 放行 3 次、spent ¥0.0120、第 4 次拦截。
- [x] `tests.test_reliability_drills` 5 个测试通过；全量 unittest discover 322 个测试通过；`data/ch23_legacy.sqlite` 已恢复干净。

## Notes

- Keep `prd.md` focused on requirements, constraints, and acceptance criteria.
- Lightweight tasks can remain PRD-only.
- For complex tasks, add `design.md` for technical design and `implement.md` for execution planning before `task.py start`.
