# DeepSeek V4.1 Flash 人民币计费、缓存 token、planner max_tokens 与 cost cap

## Goal

按官方价格实现 `deepseek-flash`/DeepSeek-V4.1-Flash-1214 **人民币（RMB/CNY）** 计费（cache hit/miss input、output、峰谷价），记录 `cost_rmb` 与缓存 token 到 trace；提高 planner `max_tokens` 并暴露 JSON 解析失败 trace；实现 `LLMGateway` 人民币 cost cap（`LLM_MAX_COST_RMB`）；补单元测试与真实调用验证。

## Requirements

- 新增 `llm/pricing.py`：人民币价格表（来源 https://api-docs.deepseek.com/quick_start/pricing/ ，retrieved 2026-12-21）：
  - Input cache hit：off-peak ¥0.02 / peak ¥0.04 per 1M tokens
  - Input cache miss：off-peak ¥1.00 / peak ¥2.00 per 1M tokens
  - Output：off-peak ¥4.00 / peak ¥8.00 per 1M tokens
  - Peak：UTC 周一至周五 01:00–04:00、06:00–10:00（北京时间 09:00–12:00、14:00–18:00）；其余 off-peak。不建模中国法定节假日。`LLM_PRICE_PERIOD=auto|peak|off_peak` 可覆盖。
  - 支持 `deepseek-flash` 及 `deepseek-v4.1-flash` / `deepseek-v4-flash` / snapshot 风格别名；未知模型返回 `None`。
  - 缓存字段缺省时全部 prompt tokens 按 cache miss 计费；提供 hit/miss 时按实际计费。
- `LLMUsage` 增加 `cache_hit_tokens` / `cache_miss_tokens`（默认 0）；`cost_usd` 全链路改名为 `cost_rmb`。
- `OpenAICompatibleProvider` 解析 DeepSeek usage 缓存字段（`prompt_cache_hit_tokens` / `prompt_cache_miss_tokens`，回退 `prompt_tokens_details.cached_tokens`），complete 与 stream 都计算 `cost_rmb`。
- `LLMGateway`：complete/stream trace 都记录 `cost_rmb` 与缓存 token；`complete_json` 解析失败写 `llm_parse_error` trace；支持 `max_cost_rmb` / `LLM_MAX_COST_RMB` 累计成本上限，超限前不调用 provider 并写 `cost_cap_exceeded` trace（`spent_rmb`/`cap_rmb`）。
- Planner：`max_tokens` 默认 4096，`LLM_PLAN_MAX_TOKENS` 可覆盖，最小 512，构造参数 `plan_max_tokens` 可显式指定。
- 文档 `docs/llm-setup.md` 更新价格表、字段、env 与 cost cap 行为。
- 测试：pricing/openai_compat/gateway/planner/api trace 全覆盖；真实调用验证 1–2 次。

## Acceptance Criteria

- [x] 定价/峰谷边界/缓存计费/别名/未知模型单元测试通过
- [x] complete 与 stream trace 均含 `cost_rmb`、`cache_hit_tokens`、`cache_miss_tokens`
- [x] `complete_json` 解析失败产生 `llm_parse_error` trace
- [x] cost cap 在 provider 调用前阻断并记录 `cost_cap_exceeded`（RMB 字段）
- [x] planner 默认 max_tokens=4096 且 env/构造参数生效
- [x] `test_llm`、`test_api_llm` 与全量测试通过
- [x] 真实 DeepSeek 调用验证 planner 非 `length` 截断、`cost_rmb` > 0、缓存字段记录

## Notes

- Keep `prd.md` focused on requirements, constraints, and acceptance criteria.
