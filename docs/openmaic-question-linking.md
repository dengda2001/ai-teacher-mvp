# OpenMAIC 题集关联（MAIC-12）

MAIC-12 的发布对象是教师审核后的不可变题集版本。原题、原答案、原解析来自 New Book 权威 HTML；AI 只可提出知识点/章节关联，不能替换源内容。

## 发布流程

1. 教师审核 New Book source revision 与对应 lesson revision。
2. `Questions.draft(paths, actor="teacher", targets=...)` 提取题目、原始 span 哈希、阅读投影和关联候选。
3. exact 之外的 fuzzy、conflict、unlinked、可选控件记录必须进入教师 review；教师以 `resolutions` 明确链接后，`Questions.publish` 才能生成新 revision。
4. 发布版本按 teacher 隔离；source/question/lesson drift、stale revision 或不完整链接会拒绝发布并保留旧 live revision。

可选的 workbook 3D 探索按钮会记录为 `omitted_controls` 并要求复核；未支持的输入、选择、媒体或 iframe 控件直接阻断，不会静默丢失交互含义。

## 正式作答边界

`Questions.formal_submit` 只校验 live revision、题目/KP 链接、当前 prompt、lesson binding、gate 和版本，然后映射为现有 `/turn` 的 `submit` action。判题、verdict、mastery、retry 和 gate 仍由 LangGraph 持有；学生 projection 与教师共享题集隔离。

MAIC-13 负责 assignment scope 后才能调用该入口，并传入当前 assignment 的 `payload`、权威 `snapshot`、`binding` 与幂等 `action_id`。MAIC-12 不直接接受前端 verdict/mastery，也不替代 `/turn`。
