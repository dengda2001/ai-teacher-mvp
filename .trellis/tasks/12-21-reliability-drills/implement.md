# T8 可靠性演练执行记录

## 交付文件

- `scripts/reliability_drills.py`：3 个演练 + CLI（`--only kill|timeout|cost_cap`、`--json-out`、exit 0 仅全部通过）。
- `tests/test_reliability_drills.py`：5 个测试（timeout、cost_cap、kill 真实子进程、CLI 成功/失败）。
- `docs/reliability.md`：运行方式、演练证明内容、2026-12-21 样例数字、局限性。

## 实现要点

1. **kill→resume**：临时 DB/trace 启动 `python -m api.server --components dev --dev-credits 10`；dev-login cookie → 开课 → `start` SSE 到 `continue` prompt → 记录 version/prompt/timeline → `proc.kill()` 并 wait 确认进程消失 → 同 DB 新端口重启 → 复用旧 cookie（不重新登录）读 state 断言 `lesson_id/version/prompt/timeline` 完全一致 → `continue` 续跑断言 `turn_completed`、version+1、timeline 增长。
2. **timeout→fallback**：`_TimeoutProvider` 每次 `complete/stream` 抛 `LLMError("timeout", retryable=True)`，`build_llm_components(max_retries=1, retry_delay_s=0)` 装配真实组件；经 TestClient API turn + checkpoint 检查（确定性 planner segments 覆盖 7/7 blocks、explain 模板）、真实 short_text grader（needs_judge）、`generate_hint`（fallback_hint）；断言 trace 8 条错误事件（4 个 purpose × 2 次尝试）。
3. **cost cap**：`_CostingProvider` 每次返回 `cost_rmb=0.004`；直接网关路径 cap 0.01 → 放行 3 次、第 4 次 `LLMError` 非重试、provider 停在 3、spent 0.012/remaining 0、trace `cost_cap_exceeded`（complete + blocked stream）；`LLM_MAX_COST_RMB=0.004` 经 `patch.dict` 验证并恢复；API 集成 cap 0.004：planner 成功花完预算后 explain/grader/hint 全部触顶并走确定性 fallback，无 `error` 事件/500。

## 验证结果（2026-12-21）

- `.venv/bin/python scripts/reliability_drills.py`：3/3 PASS。
  - kill：resume 成功 1/1，保留 version=2、timeline=1 条，恢复续跑 3153 ms，续跑 OK（v2→v3，timeline→2 条）；wall 6154.4 ms。
  - timeout：fallback 成功 4/4（planner+explain+grader+hint），0 unhandled errors，retries=1（每次 2 次尝试），wall 709.9 ms。
  - cost_cap：cap ¥0.0100，放行 3 次，spent ¥0.0120，第 4 次被拦截，fallback OK；wall 517.2 ms。
- `.venv/bin/python -m unittest -v tests.test_reliability_drills`：5 tests OK（7.8s）。
- `.venv/bin/python -m unittest discover -s tests -t .`：322 tests OK；`data/ch23_legacy.sqlite` 被测试改动后已 `git restore` 恢复。

## 边界/注意

- kill 发生在已提交 prompt/checkpoint 后；turn 执行中崩溃窗口未纳入本演练（API 测试覆盖断连/幂等恢复）。
- timeout 为 fake provider 模拟，非真实网络超时；retry_delay=0。
- cost cap 调用前检查可能最多超支一次调用成本（cap 0.01 → spent 0.012）；预算按 gateway 进程内累计，重启归零；未知成本不计。
