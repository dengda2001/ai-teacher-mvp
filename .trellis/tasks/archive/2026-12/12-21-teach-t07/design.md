# T07 保存待判答案 · 设计

2026-12-23 · 前置：[诊断](../../../../docs/teaching-diagnosis.md)、[任务表](../../../../docs/teaching-backlog.md)

## 结论

待判答案复用现有 `answer` 表，不新增表/列（避免触发旧库重建）：

- **待判记录**：`answer` 中 `source = 0 (practice)` 且 `verdict IN (2 needs_judge, 4 error)` 的行。它不计 evidence、不计错、不进入 weak/abandoned；原提交文本在 `submitted`，题版本/周期/尝试/策略/课次/时间/trace 均在行内。
- **唯一键**：沿用确定性 `submission_id = sha256(f"{thread_id}:{item_version_id}:{cycle}:{attempt_no}:{source}")`（`answer.submission_id UNIQUE`），并继续受自然键 `UNIQUE(student_id, lesson_session_id, item_version_id, cycle, attempt_no, source)` 约束。
- **幂等保存**：`grade` 先按 `submission_id` 查已存行；存在则直接返回已存 verdict/score（不重复调用 grader、不覆盖首次写入、不新增记录）。`commit_practice_answer` 同样按 `submission_id` 与自然键幂等。
- **后续找回（T08 接口）**：`SqliteAnswerRepo.get_by_submission_id(submission_id)` 与 `list_pending(student_id, kp_id/lesson_session_id/cycle/source)` 返回待判行及元数据；T08 用原 `submission_id` 更新同一行并重算投影。本期不实现重判 API/UI。

## 死路修复

问题：`practice` 选题与 `_remaining_practice_versions` 把所有 practice 行（含待判）都视为已作答；末题待判后进总结，下节课可能又选到已答过的旧题，待判题被永久消费；若学生 retry 成功（attempt 2 不计 evidence）或后续答错，`decide` 在无剩余题时会 `replan`（cycle+1）或 `abandon`，故障可能间接导致重学/放弃。

- `decide`：当前 cycle 存在待判 practice 行时，不 `go_replan`、不 `go_abandoned`；无剩余题则转 `summary` 保持 KP `current`。`needs_judge/error` 分支保持既有“有剩余下一题、否则 summary 保持 current”。已满足阈值时仍正常 `finish_kp(passed)`（过关规则不变）。
- `practice` 选题：待判行不视为已消费。优先级：本轮从未作答的题 → 本轮待判题（未被判分消费）→ 兜底首题；跨 cycle 的“从未作答”偏好保持原规则（待判仍算尝试过，不抢占新题）。同一 lesson 内 `_remaining_practice_versions` 仍排除全部已提交练习，避免失败循环；之后可通过反馈门 retry、下节课选题或 T08 原提交重判找回。
- 正常题路径不变：首次答对/答错/partial 的 evidence、threshold、pass、replan、abandon 规则保持。

## 边界

- 不改 schema / seed 版本，不动 `data/ch23_legacy.sqlite`。
- 不改 `api/service.py`、`api/view.py`、`frontend/`（T08 范围）。
- 反馈提示文案与前端协议不变。
