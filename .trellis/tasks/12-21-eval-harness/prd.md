# T7 Eval：案例集与一条命令评测

## Goal

实现 `evals/cases/*.yaml`（20–30 条有意义案例）与 `app/eval.py`：覆盖图行为（dd graph 行为）、LLM 边界/失败分类（offline 确定性 fake provider）、评分边界与可选 live 子集；一条命令输出 pass rate（通过率）、RMB 成本、延迟、失败分类；含单元测试与 `docs/eval.md`。

## Requirements

- 案例 YAML：`id/name/category/tags/description/mode(offline|live)/scenario/params/expect/weight(可选)/failure_class(可选)`；不执行 YAML 内联 Python；scenario 在 `app/eval.py` 注册。
- 案例覆盖：
  - 首题答对仍需第二题（min_evidence/threshold）；
  - 复习逐题 + `review_feedback` 闸门（continue→下一题；最后一题→讲解；不改 mastery）；复习超时；
  - 5 个追问入口（review / explain_kp / worked_example / practice / grade）返回原阶段且不改 verdict/mastery/DB；
  - needs_judge / grader error 不计 evidence、允许 retry（P2）；
  - per-lesson resume（SqliteSaver）、新 lesson 新 thread、checkpoint 连续性；
  - overdue active lesson 经 continue/direct 结算为 summary（TIMEOUT）；
  - explanation_only（grid / rcd）无 practice 流程；
  - hint 分级/不泄漏/retry 重置；hint 泄漏校验 fallback；
  - chapter_complete summary；
  - planner malformed JSON fallback、explain/followup LLMError fallback、numeric 多字段判分（correct/partial/incorrect/empty）、short_text judge（correct/incorrect/needs_judge）、gateway retry / timeout_fallback / cost_cap、hint 泄漏守卫；
  - 可选 live 子集（3 条，真实 `.env` provider，gated by `--live`，有界调用，临时 DB/trace，不打印 API key）。
- CLI：`.venv/bin/python -m app.eval`；支持 `--cases`、`--tag`、`--case`、`--live`、`--json-out`/`--out`、`--verbose`、`--repeat`；退出码 0 全过 / 1 有失败 / 2 用法或配置错误。
- 指标：total/pass rate/weighted pass rate、每次运行延迟（total/avg/max/p95）、RMB 成本（`cost_rmb` total/avg、calls/tokens、未知 cost 计数；兼容旧 `cost_usd` 字段）、失败分类（assertion/exception/timeout 等）与 reliability failure class 覆盖；失败案例计入分母。
- 隔离：每个 case 独立 `/tmp` 临时 SQLite（由 `seed_ch23` 生成模板再复制），固定时钟；不写 data/、不写 trace.jsonl。
- 任务文档：`docs/eval.md` 说明 schema、如何加 case、指标定义、offline vs live、`tool_denied`/tool 切片现状说明。

## Acceptance Criteria

- [x] `evals/cases/*.yaml` 共 20–30 条有意义案例（27 offline + 3 live）。
- [x] `.venv/bin/python -m app.eval` 默认离线全部 PASS，输出 pass rate / cost_rmb / latency / failure classes。
- [x] `tests/test_eval_runner.py` 覆盖 schema 校验、断言与指标聚合、CLI `--case`/`--json-out`、unknown scenario、无 tracked DB 变更、全离线 smoke。
- [x] `docs/eval.md` 完整；`tool_denied`/tool 切片未实现状态如实记录。
- [x] 可选 `--live` 在有 `.env` 配置时跑 3 条有界 case，报告 token/延迟/cost_rmb（null 不硬失败）。
- [x] 不修改 runtime/api/frontend/llm；不提交 git。

## Notes

- 计费币种：RMB（人民币）；trace/usage 字段由 pricing 任务从 `cost_usd` 改为 `cost_rmb`，eval harness 优先读 `cost_rmb` 并兼容旧 `cost_usd`。
- `tool_denied` / `lookup_formula` tool 切片当前仓库未实现，只在文档说明，不伪造。
