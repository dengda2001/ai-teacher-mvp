# MAIC-15C-2D guided-board 候选生成与教师审核版本库

## 目标

把 `openmaic-guided-board/1` 变成可规模生产的通用管线：任意教材知识点只要有 15A 讲稿与来源引文，就能生成一版可校验的板书 spec 候选；教师可编辑 JSON、提交版本、审核、回滚；不针对 physics/heat 或任何课程写分支。

## 范围

- `prompts/openmaic/guided_board/system.md`：把 `{course, kp, teacher_script, source_quotes}` 转成 `openmaic-guided-board/1` JSON 的教学规则（公式分片、逐项显示、问题收尾、不泄答案、来源引用、英文/课程语言、单教师口吻）。
- `app/openmaic_guided_spec.py`：
  - 上下文构建：从任意 preview course 的指定 `kp` 取 teacher_script（question/understand/takeaway/speech_units/source_refs）与 intro 文案；
  - 生成：LLM 调用（默认 deepseek-flash）带缓存、逐次 ledger、独立预算上限、最多 2 次带校验错误的反馈重试；失败返回 fallback 错误不抛异常；
  - 校验：调用 `openmaic_guided_board.validate_spec` + 目标 KP 匹配、来源引用 ⊆ 提供引文、lines/parts/steps 数量边界、至少一句带问号的提问、不能带答案标记/扩展 question 字段；
  - 教师版本库 `GuidedBoardStore`（SQLite）：submit 仅接受通过校验的 spec → revision=checksum，append-only；approve 记录 reviewer（非空）；latest_approved 取最近批准版本；篡改/未知 revision 拒绝；可回滚到旧 revision。
- `scripts/openmaic_guided_spec.py`：CLI `generate` / `validate` / `submit` / `approve` / `latest`，可对任意 preview 课程与 KP 使用。
- 既有 heat spec/组件不改；不要求重新生成 heat。

## 验收

- [ ] 任意 KP 上下文可构建；mock LLM 下合法候选生成成功、缓存复用、校验失败重试带反馈、预算拦截、配置缺失报错。
- [ ] 校验拒绝：错误 schema、kp 不匹配、未提供的 source_refs、line/part/step 过少或过多、无提问、question 出现 answer/correct 字段。
- [ ] 版本库：submit/approve/latest/回滚/重复提交幂等；篡改记录或未知 revision 拒绝；web/API 不在此任务范围。
- [ ] CLI 可运行（dry/validate；生成需显式环境变量）；所有测试通过。

## 非目标

- 不做教师后台 UI；不接正式发布/学生分发（16/17 后续）；不生成/修改 heat 内容；不改组件渲染；不调用真实网络作为单测。
