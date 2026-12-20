# Implementation Plan

1. `llm/pricing.py`：RMB/CNY 价格表、别名归一化、`price_period`/`is_peak`、`compute_cost_rmb`。
2. `llm/types.py`：`LLMUsage.cost_rmb` + `cache_hit_tokens`/`cache_miss_tokens` 默认值。
3. `llm/openai_compat.py`：`_usage` 解析缓存字段与计算 `cost_rmb`；complete/stream 按响应模型优先计算。
4. `llm/gateway.py`：complete/stream trace 补 `cost_rmb`/缓存字段；`llm_parse_error`；`max_cost_rmb` 累计成本与 `cost_cap_exceeded`；`spent_cost_rmb`/`remaining_cost_rmb`。
5. `llm/factory.py`：装配读取 `LLM_MAX_COST_RMB` / 显式 `max_cost_rmb`。
6. `llm/planner.py`：`plan_max_tokens`，默认 4096，`LLM_PLAN_MAX_TOKENS`，最小 512。
7. `api/trace.py`：`llm_call` 默认 `cost_rmb: null`。
8. `docs/llm-setup.md`：RMB 价格表/来源/峰谷规则/缓存字段/`LLM_PLAN_MAX_TOKENS`/`LLM_MAX_COST_RMB`/parse error trace。
9. `tests/test_llm.py`、`tests/test_api_llm.py`：全量单元测试。
10. 验证：`test_llm` + `test_api_llm` + full discover；使用 `.env` 真实 DeepSeek 调用 1–2 次验证 planner（临时 DB/trace，不污染仓库）。

## Verification

```bash
.venv/bin/python -m unittest tests.test_llm tests.test_api_llm -q
.venv/bin/python -m unittest discover -s tests -q
```

## Results

- `tests.test_llm tests.test_api_llm`: 57 tests OK
- full `unittest discover -s tests`: 304 tests OK
- real DeepSeek planner call (deepseek-flash, off_peak): finish_reason=stop, completion_tokens=663, cost_rmb=0.00337636, cache hit/miss=768/709
- temp files cleaned; `data/ch23_legacy.sqlite` restored after full suite
