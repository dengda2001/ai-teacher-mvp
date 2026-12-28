# OpenMAIC 补救与回看（MAIC-07）

> 实现日期：2026-12-28。依赖 [MAIC-06 正式判题与提示](openmaic-assessment.md)、[MAIC-04 课堂网关](openmaic-classroom.md) 与现有 LangGraph/BFF 快照；实现：`app/openmaic_remediation.py`；测试：`tests/test_openmaic_remediation.py`。

## 1. 权威边界

- LangGraph/BFF 仍是 verdict、mastery、复习进度、时间预算和正式证据的唯一权威。补救模块只读取拥有者快照/检查点，管理补救教案候选、课堂白板路径和回看位置；不生成新题、不判题、不写教学证据。
- 补救绑定 `{tenant_id, student_id, lesson_id, plan_version_id, course_id, course_version}`，并以教材版本、KP、确认错因、策略、生成版本组成共享教案键。共享教案只含通用步骤，不含学生答案、反馈、诊断文本或其他隐私。
- 每次补救尝试另以课次/版本隔离；提交、重连和后台 worker 都重新校验课堂 binding、当前 prompt、KP、状态、剩余时间和学习状态。

## 2. 命中、未命中与回退

`Remediation.begin(before, action_id, confirmed_cause)` 仅接受当前正式 practice/review feedback 的 `incorrect` 或 `partial`，且课堂 active、没有进行中回合、未超时、目标未通过、策略和错因在白名单内。错误、未决复核、正确结果、已理解 KP 或过期课次都回主线。

- 命中共享 `remediation_plan`：返回不可变 `plan_version` 与步骤，课堂走 `lesson`；命中不会新增判题、掌握或扣费。
- 未命中：事务内以 `(scope, snapshot.version)` 幂等创建 attempt，课堂先返回白板 `instruction`，后台异步生成候选；生成成功后下一次 `resume()` 返回共享教案。
- 生成失败、超时、executor 不可用或迟到：标记失败，保留白板/原课堂/复习入口；不会改变教学快照或污染其他课次。
- `return_mainline()` 关闭当前尝试并清除回看位置；重复调用安全，后续恢复回主线。

## 3. 隔离、幂等与迟到结果

- attempt 由 `scope + snapshot.version` 主键约束，`scope + attempt` 唯一约束保证重复 begin/retry 不重复排队；不同教材 generation、学生、课程版本或 tenant 不共享候选。
- worker 提交结果前按 token/status/expiry 原子更新；已关闭、已结束、已通过、已换 KP、已换 prompt、已过期或其他学生的迟到结果只留在共享候选库，不能改变当前 route。
- 共享缓存只保存 `PlanKey` 和通用步骤；测试证明学生答案、私有反馈、lesson id 等不会写入共享计划。
- 断线恢复重新读取 BFF 快照与 review 时间预算；恢复不重置预算，不重复正式证据。课堂回看只改变 `browse_position`，要求目标场景属于已学习 KP，不写首次掌握证据。

## 4. 验收证据（MAIC-07）

- 定向命令：`PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m unittest discover -s tests -p 'test_openmaic*.py'`，共 37 项通过；其中 `test_openmaic_remediation.py` 的 7 项用例覆盖命中/重连、失败超时/重复重试、迟到返回与缓存隔离、跨学生/结束/过期/已理解/换题保护、已学习回看、损坏 attempt/断点回退与 review 预算恢复。
- 后端实测使用真实 FastAPI 测试应用、临时 SQLite、Fake grader 与确定性 worker；验证没有新增 `answer`/timeline/progress、没有重置时间预算，且错误回退保持原课堂/白板路径。
- 未联调：真实 OpenMAIC 浏览器页面、桌面/移动/触摸回看 UI、真实异步队列/生成服务和教师页面；本记录不把页面或外部生成服务报告为通过。
