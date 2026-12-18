# 实施与验证记录

## 实现步骤

1. `uv add fastapi uvicorn langgraph-checkpoint-sqlite`（写入 `pyproject.toml`/`uv.lock`）；
   `pyproject.toml` packages 增加 `api*`（并补 `app*`/`infra*`）。
2. `infra/sqlite/repos.py` 增加 `SqliteBffRepo`：原子开课事务（BEGIN IMMEDIATE + active/余额
   重查 + session/credit_txn/event/kp_progress seed）、幂等记录 CRUD、turn_log 追加 + 版本提交、
   event seq 分配；`SqliteStore` 暴露 `.bff` 并设 busy_timeout。
3. `domain/repositories.py` 增加 `BffRepo` Protocol 与 `Repos.bff`（默认 None，兼容现有调用）。
4. 新建 `api/`：`errors.py`、`view.py`、`service.py`、`app.py`、`dev_components.py`、`server.py`。
5. 更新 `dev.sh` 后端为 `.venv/bin/python -m api.server --port 8100`（匹配 Vite `/api` 代理）。
6. 新增测试：`tests/test_api_bff.py`（30 测试）与 `tests/test_api_live.py`（3 测试：实时
   uvicorn 断连续跑/心跳/并发开课）。

## 验证命令与结果

```bash
.venv/bin/python -m unittest tests.test_api_bff tests.test_api_live -q
# Ran 33 tests ... OK

.venv/bin/python -m unittest $(all tests except test_web_smoke) -q
# Ran 262 tests ... OK
```

- 未运行 `tests.test_web_smoke`（旧 M0 demo，避免改动 `data/ch23*.sqlite` 状态）。
- 手动全章 API 驱动（Dev 组件，60 turns）到 chapter_complete summary 通过；
  重启 app 后从 SqliteSaver checkpoint resume 通过；进度/timeline 与 GET state 重建完全一致。
- `uv lock --check` 通过；`python -m api.server --help` 正常；`git diff --check` 无空白问题。

## 覆盖的测试点

- Auth/me/logout/401、bad cookie、Origin/Referer 403、trace。
- 开课：v1/version=1/seed/9 KP/current kp、扣费/事件、active 复用、过期 active 复用、
  insufficient_credit 402、chapter_complete、chapter_not_available（needs_review / 无可教学 KP）、
  未知章节、并发开课只扣一次。
- Turn：start explain 流+prompt+snapshot+turn_log/idempotency/append-only、fallback 文本覆盖、
  example skip/submit、practice hint/followup/submit/retry（P5 提示清空/attempt 递增）、
  needs_judge retry、P6 校验、question on continue、版本冲突/回放（旧 expected_version）。
- 复习：review question 1-based/deadline、截止前 continue 重停、submit→feedback review
  （无 mastery/无 retry）、反馈门追问 stage=feedback、下一题、最后一道 continue→explain、
  到期 continue、到期反馈门 question 保留/continue→review_timeout、追问到点双流。
- 时间盒：过期练习上 continue 结算 timeout summary、过期 start 结算、chapter_complete summary、
  结算崩溃窗口恢复。
- 失败/并发：error+turn_completed、同 action_id 重试、推进后回放、提交失败补提交不重判、
  running row 409、断连续跑+state in_progress+恢复、SSE ping。

## 遗留/说明

- `data/ch23.sqlite` 仍为旧 schema（user_version=1，无 turn_idempotency/turn_log）；API 自动
  seed/bootstrap 会重建；如手动使用请执行 `.venv/bin/python -m app.seed ch23`，再通过
  `python -m api.server` 启动（dev 入口会补 demo 初始课时）。
- 未启用 `rate_limited` 限流；多 API worker 跨进程锁留待 M1b。
- 非 summary 的提交失败恢复元数据在进程内存中（同进程重试可恢复）；summary 过期结算崩溃窗口
  通过 DB 状态/memory 恢复，可跨重启。
- 未改 `docs/`（frontend-api/types/fixtures/contracts）与 `data/`。
