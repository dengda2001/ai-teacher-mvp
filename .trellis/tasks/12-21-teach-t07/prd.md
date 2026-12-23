# T07 保存待判答案

P2 · 前置任务 无 · [任务表与公共验收](../../../docs/teaching-backlog.md) · [设计](../12-21-teaching-quality/design.md)

## 目标与入口

nodes、repos、tests/test_grade.py、tests/test_decide.py。先复现末题 judge 超时，定义待判记录与唯一键。

## 验收

- [x] 首次成功、末题超时后可找到原提交，不计错、不放弃、不因故障要求重学。正常题仍按原规则推进。
- [x] 按任务表执行相关验证，记录复现条件、结果与未验证项。

## 2026-12-23 实现与验证

### 复现条件

- 单元（`tests/test_grade.py`、`tests/test_decide.py`、`tests/test_practice.py`）：`grade` 的 grader 连续抛 `TimeoutError`（`_grade_with_retry` 内重试 1 次）；随后 `decide` 在无剩余题 / retry 成功但 evidence 不足 / cycle 用尽等路径运行；`practice` 在本轮其余题已判分、待判题未判分时重新选题。
- 集成：临时 seeded SQLite + 真实教学图；KP `heat` 两题，第 1 题判 `correct`，末题 grader 抛错；`continue` 进入 `summary` 后新开一节再次驱动到 `practice_question`。
- 幂等：同一 `submission_id` 连续 `grade` 两次；真实 SQLite `commit_practice_answer` 对同一提交第二次写入不同 verdict。
- 待判记录定义为 `answer.source=0 (practice)` 且 `verdict IN (2 needs_judge, 4 error)`，唯一键沿用确定性 `submission_id`（+ 自然唯一键）；未改 schema。

### 结果

- 末题超时：保存 1 条待判 `answer`（`verdict=2`），原 `submitted` 与 `submission_id` 保留；`get_by_submission_id` / `list_pending` 可找回；grader 仅调用 2 次（含重试 1 次）；重复请求复用首次写入，不重复调用 grader、不新增记录、不覆盖首判。
- 进度与路由：末题超时后 `wrong_n=0`、待判不计 evidence；`continue` 进入 `summary` 时 `kp_progress` 保持 `status=1 (current)`、`cycle=0`、`strategy=0`，不 abandon、不 replan；新一节 `practice` 再次选中原待判题（未被永久消费）。retry 成功但 evidence 不足或 cycle 用尽时，遇到待判作答同样不 replan/abandon。
- 正常路径：首次答对、答错、partial、达标 pass、needs_judge 有剩余题下一题等原规则与既有断言保持一致。
- 验证命令：
  - `.venv/bin/python -m unittest discover -s tests` → `Ran 443 tests ... OK`
  - `.venv/bin/python -m app.eval` → `total=33 passed=33 failed=0 pass_rate=100.00%`，含 `needs_judge_not_evidence_retry_allowed`、`grader_error_not_evidence_no_abandon`。

### 未验证项

- T08 未实现：刷新后自动重判、成功重算证据、持续失败转待复核、按原提交重判的 API/UI 与费用/证据不重复未做端到端验证。
- 并发写/多进程恢复、真实 LLM judge 超时未实测（本次使用离线 fake grader 与临时 SQLite）。
- 未改前端，未做浏览器交互/移动端检查；T08 接入 `list_pending` 后的展示待验证。
