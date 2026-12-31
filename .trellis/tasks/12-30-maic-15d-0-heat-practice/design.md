# MAIC-15D-0 技术设计

## 热身题与原位插入

- `app/openmaic_warmup.py`：`WARMUP` 声明式数据（`schema=openmaic-warmup/1`、`version=heat-warmup-v1`、`kp_id=heat`、`before_role=practice`、单题 `single` 4 选项、每选项反馈 `correct/title/text`、来源锚点 `reading#cue165`）。
- `native_question()` 只输出原生 QuizQuestion 允许字段（`id/type/question/options/points`），不把 `answer/analysis/commentPrompt/feedback` 放进场景内容；反馈映射只由本地 rehearsal 客户端 fixture 持有。
- `insert_warmup(course, spec)`：在 heat `practice` 场景之前插入且仅插入 1 个 `quiz` 场景（`role=warmup`、`questions` 长度 1、4 选项），重排顺序号并更新 course_version/rehearsal_sha256；`evidence.action={type:"warmup_quiz", questionVersionId, version, anchors, formal_events:false}`；重复插入/找不到 practice 报错。
- `scripts/openmaic_warmup_preview.py`：从 15A 的 `maic15-script/preview.json`（不依赖 15C/15C-2）构建 `data/openmaic.local/maic15-warmup/preview.json`，源文档不变。

## 本地反馈与重试

- `WarmupSession(spec, owner=..., course_version=...)`：绑定校验（owner/course_version 不匹配抛 `PermissionError`）；`select()` 返回该选项的 `correct/title/text`，错误项给对应误解、正确项给原理；`retry()` 清空当前选择并计数；`formal_events` 固定 0，无网络/存储/正式事件。
- 原生题面通过 disposable 3101 runtime 的 `scripts/openmaic_inject_warmup.mjs` 补丁显示：`quiz-view.tsx` 新增 `WarmupQuiz` 分支，命中 `warmupQuiz` fixture（id/question/options 与 scene 内容完全一致）时渲染原生 `SingleChoiceQuestion`：选择即显示 `data-warmup-feedback=correct|incorrect` 反馈卡片与 `Try again`；不使用 `QuizSession.submit`/runtime 判分，不调用 `emitQuizReviewed`，无任何 formal/quiz 写请求；刷新后本地状态重置。
- `scripts/openmaic_bridge_runtime.sh` 在 `inject_quiz` 之后应用 `inject_warmup` 补丁。

## 边界

- 仅在隔离 3101 rehearsal runtime 的 disposable 副本上验证（与 15B/15D 其它 native quiz rehearsal 一致）；正式产品需把同等反馈映射放入我们的 BFF/前端层并保持版本/学生绑定。
- 仅 heat 的 1 道 single；multiple/short_answer/正式 Quiz 属于 15D-2；不改正式判题/LangGraph/共享课件。
