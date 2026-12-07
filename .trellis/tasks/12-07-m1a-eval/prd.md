# T7–T9 Eval/可靠性/作品集

## Goal

Claude 写 eval harness、可靠性脚本、作品集；dd 补 graph case 并跑数字。

## Requirements

### T7 Eval

- `evals/cases/*.yaml` 为 source of truth；`python -m app.eval` 出 pass rate/成本/延迟。
- LangSmith 可选 sink；本地 JSON 为 source of truth；不建 eval 表。
- 4 类失败 case：retry、timeout_fallback、cost_cap、tool_denied。
- dd 补 graph case：首题对也问完、首题错重讲后通过、needs_judge 不计数、explanation_only、resume、followup 不泄漏。
- 指标：pass rate、成本、延迟、失败分类、memory 命中/精度。

### T8 可靠性

- kill→resume；timeout→fallback；cost cap。
- 3 个数字写入 README/报告。
- 不要求 staging；本地 Docker + 录屏可接受。

### T9 作品集

- 公开 repo、README 数字、3 分钟录屏、一页报告。
- 叙事：workflow runtime + eval + 可靠性；有 tool 切片才讲 tool dispatch。

## Acceptance Criteria

- [ ] `python -m app.eval` 一条命令出 pass rate + 成本/延迟；基线冻结。
- [ ] 4 类失败 case 通过；graph case 覆盖关键转移。
- [ ] reliability drill 3 个数字可复现。
- [ ] 公开 repo + 3 分钟录屏 + README 数字；一页报告。
- [ ] LangSmith 仅可选；本地 JSON 可 diff。

## Links

- `docs/m1a-task-plan.md`
- `docs/teaching-graph.md`
- `docs/contracts.md`
- `docs/graph-handoff.md`
