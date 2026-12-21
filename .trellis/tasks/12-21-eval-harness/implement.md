# T7 Eval 实现步骤

1. 更新 task.json → in_progress，写 prd/design/implement。
2. 实现 `app/eval.py` 基础层：yaml 加载校验、断言 DSL、trace/cost 聚合、fake 组件、temp DB、CLI 骨架。
3. 实现图行为 scenario runners 与 YAML cases（practice/review/followup×5/needs_judge/grader error/hint/hint leak/grid+rcd/chapter complete/overdue timeout/resume/new lesson/worked example）。
4. 实现 LLM 边界与判分 scenario runners 与 YAML cases（planner fallback/explain fallback/followup fallback/gateway retry/fallback/cost cap/numeric multi-field/short text judge）。
5. 实现 live scenarios + live YAML（3 条有界）。
6. 写 `docs/eval.md` 与 `tests/test_eval_runner.py`。
7. 运行 unittest、`python -m app.eval` 默认离线、可选 `--live`；记录基线数字到 task notes。
8. 更新 task.json → completed + completedAt 2026-12-21。
