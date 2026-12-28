# MAIC-07 设计

LangGraph 根据 MAIC-06 正式 verdict、KP、确认错因和策略选择补救。共享键为教材版本、KP、错因、策略、生成版本，不含学生隐私；命中返回不可变教案版本，未命中建立异步 job，课堂先白板答疑并允许回主线。

补救状态绑定 `{studentId, lessonSessionId, courseVersion, kpId, remediationAttemptId}`。job 结果提交前验证绑定仍有效；迟到或已结束结果只入共享候选库，不改变当前路线。回看只改变浏览位置，不写首次掌握证据。

生成失败/超时 → 白板答疑、原课堂继续或复习入口；已理解 → 不插播。验证命中、未命中、跨学生、断线、重复 job、回主线、回看和预算恢复。
