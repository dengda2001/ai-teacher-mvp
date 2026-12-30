# MAIC-15A 技术设计

## 边界

15A 只定义由原文锚点生成真人教师讲稿的输入、输出和审听证据；不实现学生分支、原生 Quiz 或正式判题。原题、原图和旧预览保持不可变，对新生成内容使用独立版本。

## 契约

- 输入绑定 `courseVersionId`、`lessonId`、`segmentId`、`sourceAnchorId`、上下文和误区；不得包含学生身份、回答或隐私。
- 输出同时保存 `sourceQuote`、`teacherScript`、`visualIntent`、`expectedUnderstanding`、`nextQuestion`、`generatorVersion` 和校验状态；每句解释可回指来源或标为待复核。
- 生成失败、事实无法核查或锚点缺失时保留上一 `validated` 版本并记录原因，不覆盖原稿。

## 兼容与停止

只在 MAIC15A 隔离试点中接入，不改旧 Demo、发布版本或 LangGraph 判定。来源指纹、口吻和事实边界无法验证时停止在候选稿阶段。
