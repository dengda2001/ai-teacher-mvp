# BFF 接入真实 LLM 组件与 trace/成本

## Goal

BFF 加载 .env 并按配置装配真实 LLMTeacher/LLMGrader/LLMPlanner（Dev 组件仅显式回退）；接入 LLM trace/cost/latency 到 trace 文件与 /api/trace；补组件选择/env 单元测试；用真实 provider 跑一次受控完整流程冒烟（开课→流式讲解→例题→练习判分→追问/提示→summary）。

## Requirements

- `.env` 自动加载（仓库根，不覆盖已有环境变量，忽略空行/注释，去成对引号，不打印值）；shell 环境优先。
- 显式组件选择：`AIT_COMPONENTS=auto|llm|dev`（默认 auto；auto 配置完整则真实 LLM，否则回退 Dev 并告警；llm 缺配置/装配失败即报错不回退；dev 强制 Dev）；`AIT_DEV_COMPONENTS=1` 别名；保留 `create_app(teacher=, grader=, planner=)` 注入兼容；`api.server --components/--trace-path`。
- LLM 就绪检查同时接受 `LLM_*` 与 `OPENAI_*` 回退。
- 真实组件通过 `llm.build_llm_components(trace_sink=<sink>)` 装配；trace JSONL 线程安全追加并加 `ts`，脱敏不记录 key/prompt 原文；路径优先级 `create_app(trace_path=)` > `AIT_TRACE_PATH` > 仓库根 `trace.jsonl`，与 `/api/trace` 同源。
- 测试覆盖 .env 解析/不覆盖、组件模式（auto/llm/dev、OPENAI_* 回退、失败与脱敏）、trace sink 写入/并发读序、fake provider 经 create_app + /api/trace 的端到端验证。
- 受控真实 provider 冒烟（临时 DB/trace、有界 ≤8 次 LLM 调用），记录达到的流程、tokens/latency/cost 与观察。
- 更新 `docs/llm-setup.md`、`README.md` 启动/组件说明；不提交 key/trace 产物。

## Acceptance Criteria

- [x] 新增 `api/config.py`、`api/trace.py`、`api/llm_setup.py` 并接入 `api/app.py`/`api/server.py`/`api/service.py`
- [x] 组件选择与 .env 加载单元测试及 fake provider trace 集成测试通过
- [x] 全量单测套件通过（不残留 tracked DB/trace 改动）
- [x] 真实 provider 有界冒烟执行并记录结果（外网/密钥不可用时如实记录错误类）
- [x] 文档更新

## Notes

- 真实冒烟与详细结果见 `implement.md`。
