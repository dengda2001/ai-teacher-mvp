# MAIC-15C-2 技术设计

## 边界

15C-2 是 15C 与 15D 之间的呈现层任务。输入是已审核的 New Book 教案、原图锚点、15A 讲稿和 15C 的真实等待/分支事件；输出是版本化、可回放、可降级的 OpenMAIC 原生动作计划与人工证据。它不拥有教学路径、正式题目、判题、掌握度或发布。

## 数据流

```text
New Book 教案 + 原图/来源指纹
        ↓ 适用段判定与锚点映射
15A 讲稿 + 15C wait/branch 状态
        ↓ reviewed scene/action plan
OpenMAIC 原生动作执行（whiteboard/widget/laser/spotlight）
        ↓ playback + bridge events（幂等、版本化）
字幕/未来 TTS、回放、断线恢复、人工录屏证据
```

动作计划每项包含 `lessonVersionId`、`sceneId`、`anchorId`、来源指纹、`actionId`、序号、展示条件、字幕/未来 TTS 文本、暂停/恢复原因、降级动作和审核状态。原图和原教案是只读输入；任何分段公式或自定义 widget 都必须引用来源锚点。

## 原生动作策略

先验证固定 OpenMAIC 版本的 `wb_open`、`wb_draw_latex`、`wb_draw_text`、`wb_draw_shape`、`wb_draw_line`、`wb_draw_chart`、`wb_draw_table`、`wb_delete`、`wb_clear`、`wb_close`、`widget_reveal`、`laser`、`spotlight`，并以官方演示和源码为证据。原生动作可表达时不新增平行渲染器；公式若不能逐项从左至右跟笔，则拆为受审核的行/项动作或使用原生互动组件补足，不声称整块公式具备未验证的笔画动画。

重点源码核对：`lib/action/engine.ts` 的执行/幂等/失败清理，`lib/playback/engine.ts` 的播放/暂停/变速/完成/重放，`components/slide-renderer/Editor/LaserOverlay.tsx` 的指针定位与主题可读性，以及本仓 `app/openmaic_scenes.py` 的场景生成约束。29 页基线 `wb_* = 0` 作为差异与验收前置记录。

## 状态与恢复

播放状态只记录课堂呈现；教学状态仍由 LangGraph/15C 权威接口提供。动作事件使用版本、顺序和 `interactionId` 幂等，旧/乱序事件停留并报告。真实等待保存同一 `waitState` 和 resume token；刷新/断线恢复到最近已确认锚点，不重新执行已确认动作，不生成第二次提交。原生执行失败回退到原图+字幕并保留证据。

## 交付顺序

1. 官方演示/源码能力核对与 29 页基线差异记录。
2. 物理公式/滑块反馈的原生动作时序与人工验收。
3. 数学真实扇形课原图的同步推导与人工验收。
4. 桌面明暗、暂停/变速/插话、刷新/断线/重放和降级证据。
5. 将来源映射、时序、字幕、失败回退和教师意见交给 15D/16。
