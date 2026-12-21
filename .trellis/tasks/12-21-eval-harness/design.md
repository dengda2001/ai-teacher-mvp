# T7 Eval Harness 设计

## 模块

- `app/eval.py`：YAML 加载/校验、scenario 注册表、通用断言 DSL（声明式检查）、通用 fake 组件、隔离 temp DB、指标聚合、CLI。
- `evals/cases/*.yaml`：按类别分文件（graph_flow / followup / timebox_resume / hint_review / llm_boundary / grading / live）。
- `tests/test_eval_runner.py`：unittest（项目现有测试框架，无 pytest）。
- `docs/eval.md`：使用与 schema 文档。

## Case schema

```yaml
- id: unique-id
  name: 中文名
  category: graph_flow
  tags: [offline, graph]
  description: 说明
  mode: offline            # offline | live
  scenario: practice_min_evidence
  params: {...}
  expect:
    - check: equals        # equals/not_equals/is_true/is_false/is_none/not_none/
                           # contains/not_contains/in/not_in/gte/lte/gt/lt/
                           # len_equals/len_gte/len_lte/matches
      path: final.status
      value: 2
      label: 可选
  weight: 1.0              # 可选
  failure_class: retry     # 可选：该案例验证的可靠性失败类（retry/timeout_fallback/cost_cap/tool_denied/none）
```

- Scenario 返回 JSON-friendly observation dict；`expect` 对 observation 做通用断言。
- 只有 `expect` 非空且全部通过才 PASS；失败 class：`assertion` / `scenario_error`（unexpected exception）/ `timeout`（TimeoutError）。
- 未知 scenario、非法字段、非法 check、重复 id → `EvalCaseError`，CLI 退出码 2。

## Scenario runners（注册表）

图行为：`practice_min_evidence`, `review_feedback_gate`, `review_deadline_timeout`, `followup_entry`, `needs_judge_retry`, `grader_error_flow`, `hint_progression`, `hint_leak_guard`, `explanation_only_flow`, `chapter_complete_summary`, `overdue_timeout_continue`, `checkpoint_resume_sqlite`, `new_lesson_new_thread_api`, `worked_example_skip`。

LLM/判分边界：`planner_fallback_malformed`, `explain_fallback_llm_error`, `followup_fallback_llm_error`, `gateway_retry`, `gateway_fallback`, `gateway_cost_cap`, `grader_numeric_multifield`, `grader_short_text_judge`。

Live（仅 `--live`）：`live_explain_start`, `live_hint_guard`, `live_short_text_judge`。

## 指标

- 每个 case：latency（`perf_counter` ms）、`llm_call` trace 事件数量、tokens、`cost_rmb`（按事件 `cost_rmb` 读取，兼容旧 `cost_usd`；缺省 null 记 unknown）、checks_total/passed。
- summary：pass_rate（含失败）、weighted_pass_rate、latency total/avg/max/p95、cost_rmb total/avg/known_cases/unknown_cases/calls/tokens、failure_classes、failure_class_coverage（按 YAML `failure_class` 元数据）、by_category。
- `--repeat N` 重复执行每个 case（每次独立 temp DB），汇总按运行次数计。

## 隔离与 fake

- 运行开始时用 `seed_ch23` 在临时目录生成模板 DB；每个 case 复制到自己的 `TemporaryDirectory`，不触碰 `data/`。
- 固定 `now_fn` 时钟；图用 `build_graph` + `InMemorySaver` 或真实 `SqliteSaver`；API 用 `create_app` + `TestClient`，`trace_path` 指向 temp。
- Fake teacher/grader/planner 支持脚本化 verdict、异常注入、hint 泄漏/异常；LLM 边界用真实 `LLMGateway`/`LLMPlanner`/`LLMGrader`/`LLMTeacher` + 确定性 fake provider。
- Live 使用 `api.config.load_env_file()` + `llm.build_llm_components(trace_sink=...)`，失败信息经 `redact_secrets`，不打印 key。
