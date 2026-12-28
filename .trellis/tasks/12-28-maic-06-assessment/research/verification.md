# MAIC-06 验证记录

## 命令与结果

```bash
# 定向评估测试
.venv/bin/python -m unittest -v tests.test_openmaic_assessment
# Ran 5 tests in 2.157s — OK

# 后端全量单元测试（临时 DB，不访问网络，不读写 data/）
.venv/bin/python -m unittest discover -s tests
# Ran 570 tests in 92.056s — OK
```

> 2026-12-28 本机执行结果；全量中的 `ResourceWarning` 为既有测试提示。未改前端、未运行浏览器页面检查。

## 验收对照

| 验收标准（prd.md） | 证据 |
| --- | --- |
| OpenMAIC 完整呈现输入、提示和反馈；LangGraph 唯一写入 verdict、mastery、route | `feedback_presentation` 仅从后端快照取字段；`build_submission_audit` 只读取提交前后真实快照；`test_four_fixed_hints_feedback_audit_and_followup_no_new_evidence`、`test_example_isolation_and_independent_practice_evidence` 走真实 `/turn`；`app/openmaic_assessment.py` 不写 DB/不本地判分 |
| 题目类别、提示级别、帮助程度和换题证据可审计 | fixture `question-isolation.json`、`hint-levels.json`；`test_hint_levels_question_isolation_and_presentation_events`、`test_evidence_policy_flags_help_retry_and_pending_review`；审计记录含 `source_kind/hint_level/hint_label/help_level/attempt_current/independent_evidence/requires_new_question_verification` |
| `cue_user/skip/结束QA/页面完成` 不解除必答；回同题保留草稿和提示级别；反馈后可讲错因但不产生新判题证据 | `presentation_event_effect` 对 `cue_user/skip/discussion_confirm/end_qa/page_complete/bypass_question/feedback_followup` 全部 `unlocks_gate=false`；四级提示与提示后同题 `question_id` 不变、`hint.level` 保留；反馈后真实 `/turn question` 只新增 `followup` timeline，verdict/mastery/answer/grader 不变 |
| `action_id + expected_version` 负责幂等；`attemptId` 仅业务关联。重复提交、刷新、断线、超时均不重复证据或扣费，无法判断可恢复复核 | 测试断言重复 submit 回放 `replayed:true`、grader/answer 不增；`map_formal_submit` 同 `action_id` 不同 `attemptId` 生成相同 action 且 action 不含 `attemptId`；`needs_judge` 生成 pending_review 记录（保留答案/gate、不计错不放行），`/regrade` 由后端恢复 verdict/mastery，answer 仍 1 行；刷新/断线/乱序幂等见 `tests/test_openmaic_bridge_contract.py`、`tests/test_openmaic_classroom.py` 与既有 `IdempotencyFailureApiTest`/`RecoverPracticeTest` |

## 边界与未验证项

- 未改 `runtime/teaching/nodes.py`、`runtime/teaching/hints.py`、`api/*` 的既有判题/提示行为；本任务新增纯审计/策略/映射模块与测试，提示上限由网关 `next_hint_request` 拦截。
- 真实 OpenMAIC 页面上的题目输入/提示/反馈渲染、桌面/移动/触摸与 Luna 页面检查未执行，未标为通过。
- 实际 LLM 判分/教师复核页面不属本次确定性测试；pending_review 的 `/regrade` 恢复使用现有临时 DB API 测试验证。
