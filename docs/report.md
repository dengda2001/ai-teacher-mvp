# M1a 报告 · 单章教学工作流运行时

> 2026-12-21 · 分支 `feat/m1a-data-llm` · 范围：Irish Leaving Cert Physics ch23

## 问题

- 学生需要 1:1 讲解与练习反馈，老师无法按人头规模化；通用 AI 家教不围绕教材知识点，也不给老师可见性。
- 题目/讲义生产成本高，LLM 现场出题有幻觉且不可复现；需要可审计、可测量的教学闭环。
- M1a 目标：在一个章节（ch23）上验证「确定性控制面 + 真实 LLM 内容生成 + 外部状态 + eval/可靠性」这套学习内核是否跑得通、成本可控、可恢复。

## 建成了什么

- **单章教学图**（LangGraph，固定图 + 确定性路由）：`begin → prepare → (review / explain_plan) → explain_kp → worked_example → practice → grade → decide → finish_kp / next_kp → summary`；支持复习逐题 + 反馈门、例题先藏解答、练习多字段 numeric + short_text、分级 hint + 泄漏守卫、随时追问并回原阶段、40 分钟时间盒/过期结算、最小记忆（`strategy_effect` + `lesson_summary`）。
- **真实 LLM 边界**：OpenAI 兼容 provider；网关负责重试一次、超时/错误 fallback、trace（purpose/tokens/cache/latency/cost_rmb/解析错误）、人民币峰谷计价与调用前成本上限；prompt 统一在 `prompts/`。
- **FastAPI BFF**：HttpOnly Cookie dev 登录、开课纯 JSON、turn 单请求 SSE（流式增量 + 终帧快照）、`action_id` 幂等/回放、`expected_version` 乐观锁、`turn_idempotency`/`turn_log` 持久化、per-lesson SqliteSaver checkpoint。
- **React 学生端**：时间线 + 固定交互区、9 节点大纲与掌握度、流式讲解/图示/公式、多字段输入、提示、问老师、复习反馈门、倒计时/过期结算、总结完成态；`VITE_API_MODE=mock` 可离线演示。
- **数据**：SQLite 19 表 + 1 视图（`user_version=2`）；ch23 seed 含 9 个可教学知识点、14 道练习（9 numeric / 5 short_text）、8 例题、59 讲义块、7 公式、4 图示；schema/seed 自动升级。
- **质量与可靠性**：YAML eval harness（33 离线 + 4 live，含 6 条 explain tool 切片 case）、三类可靠性演练（kill→resume、timeout→fallback、cost cap）、真实 LLM 全章运行与真实浏览器 E2E。
- **Explain tool 切片**：只读 `lookup_formula` + `max_steps=2`（最多 1 次工具调用）+ grounding 守卫 + 确定性 fallback；`LLM_EXPLAIN_TOOLS=0` 可关闭；prompt 位于 `prompts/explain/tools.md`。

## 架构一图

```text
React（Vite/TS）── JSON + POST SSE ──▶ FastAPI BFF（auth/视图/幂等/版本/turn log）
                                             │ Command(resume) / stream
                                             ▼
                                  LangGraph 教学图（确定性控制）
                                     │         │          │
                                 LLM Gateway  规则判分   SQLite repos
                                 + OpenAI 兼容 + LLM judge  + checkpoint
```

## 验证数字（2026-12-21）

| 验证 | 结果 |
|---|---|
| 离线 eval | **33/33 PASS**；断言 418/418；2030.4 ms；¥0.0033（27 次 simulated 调用，4 案例含 unknown cost） |
| Tool 切片 eval | 离线 6/6 PASS：selection 100% / 最终 groundedness 100% / model_groundedness 83.33% / fallback rate 66.67% / steps max 2/2；live 1/1 PASS（流式调用 `lookup_formula` 1 次、steps 2/2、grounding_checked=true；模型输出被保守守卫判 ungrounded，流式路径保留已流出文本不回撤，仅 trace 标记） |
| Live eval（deepseek-flash） | **4/4 PASS**（含 tool 切片 live case）；6 次调用；**¥0.012973**；tokens 9,749 / 2,029 / 11,778；avg 2,589.3 ms，max 4,584.7 ms |
| 可靠性演练 | kill→resume **1/1**（恢复续跑 3153 ms）；timeout→fallback **4/4**（709.9 ms，0 unhandled）；cost cap **¥0.01 → 3 次放行 / ¥0.0120 / 第 4 次拦截**，fallback OK |
| 真实 LLM 全章 | **完整成功**：9/9 KP passed、`chapter_complete=true`、`status=ended`、`ended_reason=completed`；14/14 练习 correct；63 turns；236.35 s；解释文本 23,541 字符 |
| 真实 LLM 调用/成本 | **54 次**（explain_plan 9 / explain 26 / feedback 14 / judge 5）；54/54 `finish_reason=stop`；0 error / fallback / parse_error；tokens 58,170 prompt + 44,020 completion = 102,190；cache hit 25,216 / miss 32,954；**¥0.20953832**（off-peak）；延迟 avg 4,288 ms / p95 10,934 ms / max 15,167 ms |
| 浏览器 E2E | 真实 API 通过：登录→开课→3 段流式讲解→例题跳过→numeric 练习（R=4.0/P=36/W=8640）→提示（0.84 s，无泄漏）→追问（1.32 s，回原题）→提交→「答对了」；0 pageerror/console error（仅初始 `/api/me` 401）；7 次 LLM 调用 ¥0.02356052 |

截图见 `docs/portfolio-assets/`（`real-llm-lesson.png` 等 5 张）。全章 54 次调用为 tool 切片落地前的基线（0 tool 事件）；浏览器 E2E 的 trace 已包含 `explain_tool_plan`。

## 成本

DeepSeek V4.1 Flash 人民币价格（每 1M tokens，off-peak / peak）：cache hit ¥0.02/¥0.04，cache miss ¥1.00/¥2.00，output ¥4.00/¥8.00；peak 为 UTC 周一至周五 01:00–04:00、06:00–10:00（未建模中国法定节假日）。全章 54 次调用按 off-peak 计 **¥0.21**（若同用量按 peak 为 ¥0.42）；单次浏览器 E2E ¥0.024。成本上限为调用前检查（可能略超一个调用），累计在进程内，重启归零且不跨 worker 共享；触顶后教学链路走确定性 fallback。

## 局限

- Explain tool 切片已实现并验收（离线 6/6 + live 1/1；OpenAI 兼容 provider 第 1 步即真流式，无工具时边生成边出 token；流式路径遇到 ungrounded 只记录不撤回，非流式/空输出仍走确定性 fallback）；真实模型输出被保守 grounding 守卫判 ungrounded（换写公式容易触发），工具只在 `explain_stream` 生效，未覆盖 followup/hint/feedback，未做 plain-vs-tool A/B。
- M1a 无试听（恒扣 1 课时）；无 admin/cash UI 与课时管理 CLI；无多 worker 跨进程锁。
- 仅 ch23、单租户、dev 登录；无真实 auth/DPIA；仅 numeric/short_text；无内容生成/审核流水线；无整章重学、前置 DAG、analytics。
- LLM 讲解质量无 rubric eval（graph eval 只验状态机/契约行为）；未接 LangSmith；`hint` 仅练习可用；峰谷未建模节假日。
- 真实人类节奏下 40 分钟覆盖约 3–5 KP，到点 timeout 结算后下一节续学。

## 下一步

- **M1b**：admin/cash 课时 UI 与 CLI、试听、multi_part、staging、跨进程锁、节假日计价日历、复习/例题提示。
- **M2**：内容流水线（生成 → 校验 → 评估 → 管理员审核）；完整 explain_agent（有界多步 tool-calling）；管理员带班/学情、题库检索与质量；真实学生数据 consent/DPIA gate。
- **M3+**：真实认证/多租户、Physics 多章、留存/转化/学习增益度量。
