# MAIC-15D-2 正式 Quiz 与多空判题链路

## Goal

交付原生 Quiz 与自定义多空正式练习契约；本地/runtime 拦截后仅经 BFF 的 formal.answer_submitted 进入 LangGraph 唯一判分，保留教材原题和多空语义。

## Requirements

- 标准题使用 OpenMAIC 原生 Quiz 支持 `single`、`multiple`、`short_answer`；多空题使用自定义题面/输入，支持 `text|numeric|unit|expression`。普通聊天、cue_user、播放器或支架事件不得冒充提交。
- 教材原题是正式题目的唯一来源；开放题保持开放题语义。衍生题即使绑定来源锚点并完成审核，也只能用于教学/练习支架，不得进入正式题库或正式提交。
- 正式提交先经本地/runtime 拦截和版本/身份/答案结构校验，但本地、runtime、原生控件和任何 AI 均不得判分；再以唯一 `formal.answer_submitted` 经 BFF 到 LangGraph。LangGraph 独占正式判分、verdict、证据、掌握度、补救、路由、必答锁和进度。
- 多空使用稳定 `blankId`、`order`、`inputType` 与 `answers[]`；缺空、重复/乱序 blank、未知版本、跨学生或过期尝试必须拒绝。重复事件幂等，不产生第二次正式尝试。

## Acceptance Criteria

- [ ] 标准题的三类原生 Quiz 与自定义多空输入均可提交或被正确拒绝，且有未知版本、缺空、跨学生、乱序和重复事件证据。
- [ ] 网络与服务端证据证明本地/runtime/原生/AI 均不判分，正式提交只有 BFF→LangGraph 一条判题路径，OpenMAIC 不产生正式 verdict。
- [ ] 原题、开放题语义、多空答案契约和衍生题“仅教学、不进正式流程”的锚点审核记录完整；答案/草稿/尝试按学生、课程、版本隔离。
