# T07 保存待判答案 · 实施

## 范围

- `runtime/teaching/nodes.py`
  - 待判判定 helper（`Verdict.NEEDS_JUDGE` / `Verdict.ERROR`）。
  - `grade`：按 `submission_id` 幂等复用已存答案，不重复调 grader、不新建记录；`last_verdict` 带 `submission_id`，保留原 `submitted`。
  - `decide`：当前 cycle 有待判作答时禁止 replan / abandon，转 `summary` 保持 current。
  - `practice`：待判题不视为已消费；优先本轮未作答题，其次待判题。
- `infra/sqlite/repos.py`
  - `SqliteAnswerRepo.get_by_submission_id` / `list_pending`。
  - `SqliteStepRepo.commit_practice_answer` 返回已存行信息，保证首次写入为准。
- `domain/repositories.py`：补充 AnswerRepo 协议方法。
- `docs/contracts.md`：补充待判记录、唯一键、幂等与死路规则。
- `tests/test_grade.py`、`tests/test_decide.py`、`tests/test_practice.py`：首次成功不变、末题超时保存/找回/幂等、不误判/不放弃/不重学、待判题可再次选中。

## 步骤

1. 写复现用例：末题 grader 超时两次 → pending 记录 + 原提交可查、evidence/wrong 为 0；decide 保持 current 不 replan/abandon；重复提交不重复判分/入库。
2. 实现 repos accessors 与 grade 幂等。
3. 实现 decide/practice 的待判规则。
4. 更新 contract 与任务验证记录。
5. 验证：`.venv/bin/python -m unittest discover -s tests`、`.venv/bin/python -m app.eval`。

## 验证记录

见 `prd.md` 的「2026-12-23 实现与验证」。
