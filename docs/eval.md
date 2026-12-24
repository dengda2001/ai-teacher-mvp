# Eval harness（评测框架）

> 对应 T7：`app/eval.py`、`evals/cases/*.yaml`、`tests/test_eval_runner.py`。
> 一条命令跑离线确定性案例，输出 pass rate（通过率）、成本（人民币 RMB）、延迟、失败分类。

## 1. 快速开始

```bash
# 默认：只跑 offline 确定性案例（无网络、无 API key、临时 DB）
.venv/bin/python -m app.eval

# 单案例 / 按 tag / 写汇总 JSON
.venv/bin/python -m app.eval --case grader_numeric_multifield --verbose
.venv/bin/python -m app.eval --case heat_first_correct_asks_second_practice --json-out /tmp/eval.json
.venv/bin/python -m app.eval --tag graph --tag followup --out /tmp/eval.json
.venv/bin/python -m app.eval --repeat 3

# 可选 live（真实 .env provider；4 个有界案例，预计 ~6 次 LLM 调用）
.venv/bin/python -m app.eval --live --tag live --json-out /tmp/eval-live.json

# M1a tool 切片（6 条离线工具选择/grounding/fallback 案例）
.venv/bin/python -m app.eval --tag tool --verbose
```

选项：

| 选项 | 含义 |
|---|---|
| `--cases <path/glob>` | 案例文件、目录或 glob（默认 `evals/cases/*.yaml`；相对路径先按 cwd，再按仓库根） |
| `--tag <tag>` | 按 tag（标签）过滤；可重复/逗号分隔，匹配任意一个 |
| `--case <id>` | 按 case id 过滤；可重复/逗号分隔；未知 id 报错退出码 2 |
| `--live` | 同时运行 `mode: live` 的案例；不加时 live 案例被排除 |
| `--json-out` / `--out <path>` | 写汇总 JSON（不会自动写仓库内路径，由调用者指定） |
| `--verbose` | 打印选中案例与每个 case 的 observation（观察结果）摘要（脱敏、截断） |
| `--repeat N` | 每个 case 重复运行 N 次（每次独立临时 DB），汇总按运行次数计 |

退出码（exit code）：

- `0`：所有执行的案例 PASS。
- `1`：至少一个案例 FAIL（断言失败或 scenario（场景）异常）。
- `2`：用法/配置/案例校验错误（无匹配案例、YAML/schema 错误、未知 scenario、live 缺配置等）。

默认离线案例数量与基线数字不写死在本文件；最近一次基线记录在
`.trellis/tasks/12-21-eval-harness/task.json` 的 `notes`（带日期）。

## 2. 目录与案例分布

```text
evals/
└── cases/
    ├── graph_flow.yaml       # 练习证据 / 复习逐题闸门 / 复习超时 / 例题 / explanation_only / 章节完成
    ├── followup.yaml         # 5 个追问入口（review / explain_kp / worked_example / practice / grade）
    ├── hint_retry.yaml       # needs_judge & grader error 不计 evidence、retry、hint 分级与泄漏守卫
    ├── timebox_resume.yaml   # SqliteSaver resume / 新 lesson 新 thread / overdue timeout
    ├── llm_boundary.yaml     # planner/explain/followup fallback、gateway retry/fallback/cost_cap
    ├── grading.yaml          # numeric 多字段规则判分、short_text LLM judge
    ├── tool_slice.yaml       # M1a 有界 tool 切片：6 条离线（选择/grounding/fallback）+ 1 条 live
    └── live.yaml             # 可选 live 子集（3 条，仅 --live）
```

离线共 33 条 + live 4 条 = 37 条。案例只声明 `scenario` + `params` + `expect`，
**不允许内联 Python**；所有 runner 逻辑在 `app/eval.py` 的 `SCENARIOS` 注册表中。

## 3. YAML schema（案例格式）

每个 `*.yaml` 顶层是 case 列表：

```yaml
- id: heat_first_correct_asks_second_practice   # 必填，全局唯一
  name: 首题答对仍要求第二题证据                  # 必填
  category: graph_flow                          # 必填，用于 by_category 汇总
  tags: [offline, graph, practice, decide]      # 必填，字符串列表
  description: >-                               # 必填，说明验证的行为
    KP1 有 2 道题、min_evidence=2；首题答对后仍需第二题。
  mode: offline                                 # 必填：offline | live
  scenario: practice_min_evidence               # 必填，必须已注册
  params:                                       # 可选 mapping，传给 scenario
    kp_id: 1
    verdicts: [correct, correct]
  expect:                                       # 必填且非空；全部通过才 PASS
    - check: is_true
      path: second_question_asked
      label: 可选标签
    - check: equals
      path: final_progress.status
      value: 2
  weight: 1.0                                   # 可选，正数；用于 weighted pass rate
  failure_class: retry                          # 可选：reliability 失败类覆盖标签
```

字段约束（加载时校验，出错抛 `EvalCaseError`，CLI 退出码 2）：

- 顶层必须是 case 列表且不能为空；`id` 全局唯一。
- 未知字段、未知 `check`、未知 `scenario`、缺少必填字段、空 `expect` 都会被拒绝。
- `mode: live` 只能配 live scenario；`mode: offline` 不能配 live scenario。
- `failure_class` 可选值：`retry`、`timeout_fallback`、`cost_cap`、`tool_denied`、`none`。
  它标记该案例验证的是哪类可靠性失败行为（用于 summary 的
  `failure_class_coverage`）；实际失败案例的分类见 §5。

### 3.1 声明式断言（`expect`）

`expect` 条目按 `path` 读取 scenario 返回的 observation（JSON 风格 dict），
支持 dict 键与列表下标（如 `review_results.0.has_more`）：

| `check` | 含义 | 需要 `value` |
|---|---|---|
| `equals` / `not_equals` | 相等/不等（区分 `true` 与 `1`） | 是 |
| `is_true` / `is_false` / `is_none` / `not_none` | 布尔/None 判断 | 否 |
| `contains` / `not_contains` | 字符串子串、列表成员、dict 键 | 是 |
| `in` / `not_in` | 实际值是否在期望列表中 | 是 |
| `gte` / `lte` / `gt` / `lt` | 数值比较（排除 bool） | 是 |
| `len_equals` / `len_gte` / `len_lte` | 长度比较 | 是 |
| `matches` | 正则搜索（`re.search`） | 是 |

路径不存在算断言失败；不会把“没检查到”当成 PASS。

### 3.2 如何新增案例

1. **复用已有 scenario**：在 `evals/cases/*.yaml` 加一条 case，选择最接近的
   scenario，填 `params`，然后运行 `--verbose` 查看 observation 的键，补全 `expect`。
2. **新增 scenario**：在 `app/eval.py` 写 `@scenario("name")` 函数，签名
   `(case: EvalCase, ctx: EvalContext) -> dict[str, Any]`，配合通用 helper
   （`_new_harness` / `_drive_to` / `_progress_fields` / `FakeTeacher` /
   `ScriptedGrader` / `ScriptedProvider` 等）返回可 JSON 序列化的 observation。
   若需要真实 LLM，加 `@scenario("live_xxx", live=True)` 并限制调用次数。
3. 在 `tests/test_eval_runner.py`（或 `tests/test_eval*.py`）补测试，至少确认
   新 case 能被 `load_cases()` 加载且 `python -m app.eval --case <id>` 通过。

## 4. Scenario（场景）runner 列表

图行为：

- `practice_min_evidence`：首题答对仍需第二题 / min_evidence & threshold。
- `review_feedback_gate`：复习逐题、`review_feedback` 闸门、不改 mastery。
- `review_deadline_timeout`：复习 5 分钟超时 → explain_kp（weak_kps 回顾）。
- `followup_entry`：`entry` = `review` / `explain_kp` / `worked_example` / `practice` / `grade`；
  断言回到原阶段/闸门、payload 不变、DB/verdict 不变、followup 消息与 after-feedback 可见性。
- `needs_judge_retry`：needs_judge 内部重试一次、不计 evidence、允许 retry 一次。
- `grader_error_flow`：grader 异常 → needs_judge、不计 evidence、不 abandon。
- `hint_progression`：hint level 递增、不泄漏、retry 重置 hint。
- `hint_leak_guard`：Teacher hint 泄漏时确定性 fallback。
- `explanation_only_flow`：grid（有例题无练习）/ rcd（无例题无练习）直接 finish_kp。
- `chapter_complete_summary`：章节已掌握 → summary + API 409 `chapter_complete`。
- `overdue_timeout_continue`：overdue active lesson 经 continue 结算 TIMEOUT。
- `checkpoint_resume_sqlite`：真实落盘 `SqliteSaver` 跨实例恢复同一 thread。
- `new_lesson_new_thread_api`：API 结束旧课后开新 lesson：新 session/thread、空 timeline、kp_progress 保留。
- `worked_example_skip`：例题先藏解答、skip 后展示、不计 mastery。

LLM 边界 / 判分（确定性 fake provider，不访问网络）：

- `planner_fallback_malformed`：planner 返回非法 JSON → 确定性分组覆盖全部 blocks。
- `explain_fallback_llm_error`：explain 抛 `LLMError` → 确定性 fallback 讲解。
- `followup_fallback_llm_error`：followup 抛 `LLMError` → 兜底回答并回到原题。
- `gateway_retry`：可重试错误重试一次成功（`failure_class: retry`）。
- `gateway_fallback`：主 provider 失败切 fallback（`failure_class: timeout_fallback`）。
- `gateway_cost_cap`：RMB 累计成本上限，调用前检查并抛 `LLMError`（`failure_class: cost_cap`）。
- `grader_numeric_multifield`：numeric 多字段 correct/partial/incorrect/empty（不调 LLM）。
- `grader_short_text_judge`：short_text judge correct/incorrect/非法 JSON→needs_judge/空答案。

M1a 有界 tool 切片（真实 LLMTeacher + Gateway + tools 执行器 + 临时 SQLite；确定性 fake provider 模拟 OpenAI `tool_calls`）：

- `explain_tool_slice`：`params.behavior` 控制 6 种行为：
  - `formula_needed`：材料缺公式 → 调用 `lookup_formula`（1 次）→ grounded 最终流式讲解引用工具公式；steps=2。
  - `no_tool`：概念讲解无需公式 → 不调用工具（0 次）；steps=1。
  - `unknown_tool`：请求未授权工具 → `tool_denied` trace、不执行、继续最终讲解；`fallback=tool_denied`。
  - `invalid_args`：参数类型错/额外字段 → `invalid_args` + `tool_error stage=schema`；`fallback=invalid_args`。
  - `timeout`：注入慢工具 + 短 timeout → `timeout` + `tool_error stage=timeout`；`fallback=timeout`。
  - `ungrounded`：工具成功但模型编造材料外公式 → grounding 命中 `ungrounded_detected`，替换为允许公式的确定性 fallback；`fallback=ungrounded`。
  - 所有行为断言 `steps <= 2`、`tool_calls_requested <= 1`、无敏感内容泄漏，并输出 `tool_selection_correct` / `grounded` / `fallback_used` / `steps` 等字段供汇总。

Live（仅 `--live`）：

- `live_explain_start`：真实组件经 API 开课 + start，planner + explain 流式非空。
- `live_hint_guard`：真实 Teacher.hint 经 `generate_hint` 泄漏守卫。
- `live_short_text_judge`：真实 LLMGrader short_text judge。
- `live_explain_tool_slice`：真实 LLMTeacher.explain_stream（tool 默认开启）对缺公式 segment 做一次有界讲解；记录是否调用 `lookup_formula`、grounded/fallback、steps<=2、llm_calls<=4（含重试），不打印 API key。

## 5. 指标定义

每条 case 结果字段（summary JSON 的 `results[]`）：

- `status`：`pass` / `fail`；只有 `expect` 非空且全部通过才是 `pass`。
- `failure_class`（仅失败时）：`assertion`（断言不满足）、`scenario_error`
  （scenario 抛异常，含 `EvalScenarioError`）、`timeout`（`TimeoutError`）、
  `llm_error`（未捕获的 `LLMError`）。
- `failure_detail`：失败断言路径或异常摘要（已脱敏）。
- `checks_total` / `checks_passed`：断言检查数。
- `latency_ms`：单次 case 墙钟耗时（`time.perf_counter`，毫秒，含临时 DB 准备）。
- `cost_rmb`：该 case 所有 `llm_call` trace 事件的已知 RMB 成本之和；无 LLM 调用为 `0.0`。
- `cost_known`：所有 `llm_call` 事件都带数字成本（或无调用）时为 `true`；
  有失败/缺用量等原因导致成本为 `null`/缺失时为 `false`（`cost_unknown_calls` 记录数量）。
- `llm_calls` / `prompt_tokens` / `completion_tokens` / `total_tokens`：从 trace 汇总。
- `exercises_failure_class`：YAML 可选 `failure_class` 元数据。
- `weight`：YAML 可选权重（默认 1.0）。
- tool 切片结果字段（仅 tool 案例带）：`tool_slice_case`、`tool_selection_correct`、`grounded`、`ungrounded_detected`、`fallback_used`、`steps`、`max_steps`、`tool_calls_requested`、`tool_denied_count`、`tool_error_count`、`selected_tools`、`tool_called`。

summary 字段（summary JSON 顶层 `summary`）：

- `total` / `passed` / `failed` / `pass_rate`：失败案例计入分母；
  `pass_rate = passed / total`。
- `weighted_pass_rate = sum(通过权重) / sum(总权重)`。
- `assertions_checked`：所有运行断言检查总数。
- `latency_ms`：`total` / `avg` / `max` / `p95`（nearest-rank（最近秩）百分位）。
- `cost_rmb`：`{currency: "RMB", total, avg_per_case, known_cases, unknown_cases,
  calls, unknown_calls, prompt_tokens, completion_tokens, total_tokens}`。
  `avg_per_case = total / known_cases`（没有 known case 时为 0）。
  币种为 **人民币（RMB / CNY）**；trace/usage 字段优先读 `cost_rmb`，兼容旧
  `cost_usd` 键（fake/旧 trace）。缺失成本不伪造为 0，计入 `unknown_cases` /
  `unknown_calls`。
- `failure_classes`：失败案例按实际失败分类计数（无失败时为 `{}`）。
- `failure_class_coverage`：按 YAML `failure_class` 元数据统计每个可靠性类别的
  `{total, passed, failed}`（如 `retry`、`timeout_fallback`、`cost_cap`）。
- `by_category`：按 `category` 的 `{total, passed, failed}`。
- `tool_slice`（M1a tool 切片指标；无 tool 案例时仍存在且 `cases=0`）：
  - `cases` / `selection_cases` / `grounded_cases`；
  - `tool_selection_accuracy`：`tool_selection_correct=true` 的比例；
  - `groundedness_rate`：最终输出 `grounded=true` 的比例；
  - `model_groundedness_rate`：未被 grounding 拦截（`grounded=true` 且 `ungrounded_detected=false`）的比例；
  - `fallback_rate`：`fallback_used=true` 的比例；
  - `steps_avg` / `steps_max` / `max_steps`（固定 2）；
  - `tool_calls_total` / `tool_denied_total` / `tool_error_total` / `ungrounded_detected_count`。

顶层 JSON：`schema_version`、`currency: "RMB"`、`mode`（`offline`/`live`）、
`duration_ms`、`summary`、`results`。

## 6. 隔离、时钟与 fake 组件

- 运行开始用 `app.seed.seed_ch23` 在临时目录生成一个模板 SQLite；每个 case 复制到
  自己的 `TemporaryDirectory`（`/tmp` 下），case 结束删除。**不读写 `data/`**、
  不写仓库 `trace.jsonl`（API 案例的 `trace_path` 也指向临时目录）。
- 图案例使用固定 `now_fn` 时钟（`FIXED_NOW_MS`），图默认 `InMemorySaver`；
  `checkpoint_resume_sqlite_same_thread` 使用真实落盘的 `SqliteSaver`；
  API 案例使用 `create_app` + `TestClient`。
- 离线 fake 组件（`FakeTeacher` / `FakePlanner` / `ScriptedGrader` /
  `ScriptedProvider`）支持脚本化 verdict、异常注入、hint 泄漏/异常、trace 成本。
- LLM 边界案例走真实 `LLMGateway` / `LLMPlanner` / `LLMGrader` / `LLMTeacher`
  + 确定性 fake provider，因此保留真实解析/prompt/trace 代码路径。

## 7. Offline vs Live

- **offline**（默认）：无网络、确定性、可重复；覆盖图行为、判分、LLM 边界的
  fallback/retry/cost_cap。默认命令只跑 offline。
- **live**（`--live`）：先从 `.env` 加载配置（不覆盖 shell 已有变量），用
  `llm.build_llm_components(trace_sink=...)` 装配真实组件；缺少 `LLM_API_KEY` /
  `LLM_BASE_URL` / `LLM_MODEL` 等配置时以退出码 2 报错，不静默回退。
  仅运行 `mode: live` 的 4 条有界案例（预计 ~6 次 LLM 调用），输出同样的
  pass rate / cost_rmb / latency 指标。API key 不会打印；失败摘要和 trace 输出经
  脱敏。真实 provider 成本可能因缺用量而为 `null`，此时计入 `unknown_cases` /
  `unknown_calls`，不会因 cost 为空而单独硬失败。

## 8. 如何解读结果

- 先看 `failed` 与 `failure_classes`：`assertion` 通常是行为回归（期望与
  observation 不符），`scenario_error` 是 runner/环境异常，`llm_error` 是未捕获的
  模型边界异常。
- `checks_total` 必须 >0 且全部通过；`assertions_checked` 可确认没有“空跑 PASS”。
- 成本看 `cost_rmb.total` 与 `known_cases/unknown_cases`：若 `unknown_cases > 0`，
  说明有 `llm_call` 事件缺成本（常见于失败 trace 或未提供 usage 的 fake），
  `total` 只汇总已知部分，不能当作完整账单。
- `cost_rmb` 币种是 RMB；旧 trace/测试 fake 若仍写 `cost_usd` 会被兼容读取。
- `failure_class_coverage` 显示每类可靠性案例的通过情况；某类 `total=0`
  表示当前未覆盖。

## 9. 当前缺口 / 说明

- **M1a tool 切片已实现（有界版）**：`tools/readonly.py` 的只读
  `lookup_formula` + `execute_tool`（Trace → Allowlist → Schema → Timeout →
  Tool）+ `LLMTeacher.explain_stream` 的 `max_steps=2` 循环 + grounding/
  fallback 已接入；`evals/cases/tool_slice.yaml` 覆盖 6 条离线案例（含
  `failure_class: tool_denied` 的拒绝/超时案例）与 1 条 live 案例。
  `failure_class_coverage` 已覆盖 `tool_denied`（2 条）。
- **tool 切片范围限制**：目前仅作用于 `explain_stream`（M1a 需求），
  followup/hint/feedback 不做 tool calling；只有 `lookup_formula` 一个只读
  工具；`get_kp_context` / `get_example` / `get_visual` 等与 M2 完整
  `explain_agent` 子图未实现。live tool 案例依赖真实模型自行决定是否调用工具
  （不强制 tool_called=true），只断言有界步数、grounded 与无泄漏。
- **Graph eval 属于行为回归**：`evals/cases/*.yaml` 中的图行为案例验证状态机
  不变量（题干/路由/DB/mastery/thread），不代表 LLM 讲解质量；讲解质量类
  案例（`llm_quality` rubric（评分细则））尚未纳入。
- 未接入 LangSmith 同步；case source of truth 在本仓库
  `evals/cases/*.yaml`，结果 JSON 可按需导出。

### T41 讲解完整性回放

在仓库根目录运行 `.venv/bin/python -m unittest tests.test_explanation_integrity tests.test_api_bff.TurnFlowApiTest.test_failed_explain_and_followup_replace_same_entry_on_retry`。例题去重另运行 `node --test frontend/tests/solution.test.mjs`。

| 回放样本 | 离线检查 | 2026-12-24 结果 |
| --- | --- | --- |
| 物理教材 | 临时库读取可教目标的最长正文，替换块 ID，加入无关段落。对照离线展示和超时回退 | 原文和出处完整，无关段落未展示 |
| 金融数学试点 | 本地审核快照按试点清单导入临时库，执行相同的段落检查 | 原文和出处完整，未开放试点 |
| 讲解与追问 | 模拟空正文、流中断、长度限制、超时和未闭合设问。重试后重新读取课次 | 失败保留当前阶段，快照沿用原条目 ID |
| 例题 | 比较整组重复、单步重复、单位、不同解法和独有结论 | 只过滤相同内容 |

缺少本地审核快照时，两科对照用例会跳过。离线断言只验证数据、状态和可识别的文本特征。自然过渡、术语复用、事实与数值是否有依据、设问是否真正答完，仍需单独抽检两科真实模型输出。本次没有调用外部模型，未记录人工处理耗时。
