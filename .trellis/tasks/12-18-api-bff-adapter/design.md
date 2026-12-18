# 设计 · API/BFF 适配层

## 技术选型

- **Web**: FastAPI + uvicorn（依赖经 `uv add` 加入 `pyproject.toml`/`uv.lock`）。
- **持久 checkpointer**: `langgraph.checkpoint.sqlite.SqliteSaver`（`langgraph-checkpoint-sqlite`），
  thread_id = `student_id:chapter_id:lesson_session_id`，新 lesson 新 thread；独立连接 +
  `busy_timeout=10000`，主库 WAL；支持进程重启 resume。
- **SQLite 并发**: 每个请求/worker 使用独立 `SqliteStore` 连接（`check_same_thread=False` +
  busy_timeout），避免后台 turn 与 state 轮询共用连接/事务冲突；开课用 `BEGIN IMMEDIATE` +
  `open_lock`，活跃唯一索引兜底。

## 模块

- `api/app.py`: FastAPI 路由、Cookie、Origin/Referer、SSE 帧/心跳、错误信封。
- `api/service.py`: `BffService`（auth、开课、state、turn dispatch/worker、幂等/恢复/快照辅助）与
  `_TurnExecution`（graph custom/updates 流捕获、stream header/timeline/prompt/snapshot 构建）。
- `api/view.py`: `SnapshotBuilder` + Prompt/Timeline/Snapshot/StreamHeader 映射与 ID 编码
  （`kp_*`/`iv_*`/`les_*`；prompt/entry/stream/turn 用 uuid）。
- `api/errors.py`: `ApiError` 与错误工厂（HTTP 信封 `{error, snapshot?}`）。
- `api/dev_components.py`: 无 LLM 环境的确定性 Teacher/Planner/Grader 兜底。
- `api/server.py`: `python -m api.server --port 8100 --db ...`，检测旧 schema 自动 seed，
  dev 入口为 demo 学生发放初始课时。
- `infra/sqlite/repos.py`: 新增 `SqliteBffRepo`（开课原子事务、幂等记录、turn_log、事件序号、
  进度视图读取）与 `SqliteStore.bff`；`SqliteStore` 设置 busy_timeout。
- `domain/repositories.py`: 新增 `BffRepo` Protocol 与 `Repos.bff` 可选字段（保持现有节点兼容）。

## Turn 生命周期

1. `dispatch_turn` 在 `state_lock` 内完成：lesson 404 → action_id 幂等（completed 回放 /
   running 409 / failed 已结算-恢复-版本推进判断）→ single-flight（active_turns/running row）→
   读当前快照校验 expected_version → 动作合法性（含 overdue/review continue 特例）→ P6 输入校验/
   resume 映射 → 写 `turn_idempotency(status=running)` → 启动 daemon 线程返回 `TurnHandle`。
2. worker 线程：构建 per-turn graph（RecordingGrader 捕获 detail）、`turn_started`、
   `graph.stream(..., stream_mode=["custom","updates"])`：
   - `custom`: `explain_chunk`/`followup_chunk` → `stream_started/delta`，从 `acc_state` 的
     `context_pack`/`explain_segments` 拼 segment/visual/equation 元数据。
   - `updates`: 合并 state；节点更新触发生成 explain/followup/example/practice/review 条目，
     关闭对应流（用最终 AIMessage 内容覆盖快照 timeline 文本）；捕获 `__interrupt__`。
   - 结束后从 checkpoint `get_state` 取最终 state/interrupt：有 interrupt → 构建 Prompt；
     无 interrupt → 构建 SummaryPrompt/Entry（memory structured 或重算 + 文本后处理）。
3. 成功提交：`commit_turn_success` 单事务（version+1 乐观校验、追加 turn_log timeline +
   prompt_snapshot(kind=6)、幂等置 completed + result_snapshot）→ 发 `prompt` + `turn_completed`。
4. 失败：关闭所有打开流（`stream_ended`）→ 幂等置 failed → 发 `error(turn_failed,retryable)` +
   `turn_completed(旧快照)`；版本不变。提交失败时额外在内存保留已构建内容，同 action_id 重试
   直接补提交（不重新判分，首次写入为准）。
5. 过期/完成崩溃窗口：检测到 session status ∈ {ended,expired} 且 summary prompt 未落 turn_log 时，
   从 `lesson_summary` memory + kp_progress 重建 SummaryPrompt/Entry；GET state 返回恢复视图，
   同 action_id 重试补提交 summary 并回放。

## 序号/版本

- `lesson_session.version`: open 显式置 1；成功非重放 turn +1；failed/replay 不变。
- `lesson_session.last_seq`: 仅 TurnEvent seq（含 replay/failed），原子
  `UPDATE ... RETURNING last_seq`；事件 seq 从 1 连续递增。
- `turn_log.seq`: 每 lesson 独立单调（`MAX(seq)+1` 于提交事务内分配），与事件 seq 空间分离。
- turn_log 触发器保证 append-only；`payload` 存完整条目字段 + 少量内部额外字段，读取时 strip。

## ID / 契约映射

- 外部 ID：`les_{id}`, `kp_{id}`, `iv_{item_version_id}`, segment id 来自 planner；
  prompt_id/entry_id/stream_id/turn_id 为 adapter 生成不透明串。
- 问题 prompt：review index+1 / deadline / actions submit+question；example 无 progress +
  submit/skip/question；practice hints 历史从 turn_log prompt_snapshot 聚合并按 attempt 过滤，
  attempt={current: answer_attempt, max:2}。
- Feedback：practice mastery 从 kp_progress；detail 从 RecordingGrader / turn_log 补；
  review 从 review_result（省略 mastery、attempt 1/1 写 timeline、无 retry/hint）。
- Snapshot：timeline 从 turn_log canonical；prompt 从最新 kind=6 快照；progress 9 个可教学 KP；
  deadlines lesson + review 门控；执行中返回最近 completed snapshot + in_progress_turn_id。
