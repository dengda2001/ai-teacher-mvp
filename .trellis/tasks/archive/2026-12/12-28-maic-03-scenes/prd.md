# OpenMAIC 场景生成与按段播放

## Goal

在固定 OpenMAIC `de331b9` 原生运行时的前提下，把 LangGraph 教学 KP/segment 转为可审核的原生课堂场景；OpenMAIC 负责所有展示、讲解动作和互动 UI，双课可复用，不能硬编码 Demo ID。

## Requirements

- 依赖 maic-02 bridge；T43 固定版本后再实现。输入必须包含教材原图/来源、教学意图、可验证关系及预测→操作→反馈链；仅互动段要求可操作变量与约束，普通讲义不强行增加滑块。
- 按 KP 生成教案、按 segment 播放；支持 slide、interactive 与四类 widget action：`widget_highlight`、`widget_setState`、`widget_annotation`、`widget_reveal`。不要求每段强制高亮。
- 遵循原生样式与时序：有目标的重点先动作后讲、短 laser、长讲解用 spotlight；沿用 5s 自动清除及换页清理，不把固定 Demo ID 或固定 5s 当定位算法。
- 生成后检查动作目标是否存在、教材来源、教学覆盖、可验证关系和互动变量范围；自动检查通过即可用，复杂图/公式仅标建议复核，不设置一律人工前置。
- 保留原版课堂作对照；失败、目标缺失、关系不可验证或 widget 非法时停止该 segment，不生成“看似通过”的课程。

## Acceptance Criteria

- [x] T43 固定版本后，物理与数学输入均能按同一契约生成 KP/segment，输出不含课程专属 Demo ID。
- [x] 每个 segment 有来源、意图、操作变量、约束、验证关系、预测/操作/反馈证据；目标缺失检查可阻断生成。
- [x] slide 动作符合先动作后讲、短 laser、5s 清除；interactive 只使用四类 widget，隐藏目标先 reveal 后 highlight/annotation。
- [x] 生成/播放/切页/暂停恢复自动检查通过；桌面/移动验证交由 maic-09，未验证项不得标为通过。
- [x] 失败可定位到 KP/segment 并回退到上一版本；原版对照不被修改。
