# MAIC-15C-2 验证记录

日期：2026-12-31。任务保持 `in_progress`；本页记录本轮物理板书、数学扇形原图与原生选择流程的可复现验收，不宣称教师人工验收已完成。

## 复现入口与阶段提交

```text
MAIC_FOCUS=1 node scripts/openmaic_inject_teaching.mjs
.venv/bin/python -m scripts.openmaic_local board --directory /private/tmp/maic-board31c
.venv/bin/python -m scripts.openmaic_local assignments --directory /private/tmp/maic-board31c
MAIC_FOCUS=1 node scripts/openmaic_runtime.mjs \
  /private/tmp/maic-board31c/preview.json /private/tmp/maic-board31c
MAIC_THEME=dark MAIC_MATH_ONLY=1 MAIC_NATIVE=1 MAIC_FOCUS=1 MAIC_TEACHING=1 \
  node scripts/openmaic_assignment_browser.mjs /private/tmp/maic-board31c
```

- `board`、`assignments`、runtime 均成功；physics_heat 与 maths_circles 均导入 3101。
- 31c 数学验收退出码 0，日志：`/private/tmp/maic-board31c/math.log`；截图：`sector-arc-{0,1,2}.png`、`sector-area-{0,1,2}.png`、`sector-turn-{0,1,2}.png`。
- 本轮入口为现有 `OpenMaicLesson` 原生课堂入口；`App.tsx` 的 ReadingPace 修复已落盘（`nativeOpen` 占用时 Dock 不遮挡原生课堂）。
- 阶段提交：15D-0 `b4f822b`；数学独立模块 `2149661`；物理板书/原生选择流程 `3d55d23`。当前 15C-2 仍为 `in_progress`。

## 物理通过路径

31b/31c runtime 的物理课堂通过原生播放与选择流程：`P=VI` → `V=IR` → `P=(IR)I=I²R`，板书动作与 breakpoint 请求均返回 200；预测题显示 A/B/C/D（same、2、4、8 times），选择 B 后保留错误态并标出 C 为正确项，反馈/继续实验流程可见。物理证据保留在 `/private/tmp/maic-board31b/teaching-*.png` 与 `browser2.log`；31c 的 math-only 复验也通过。

## 数学结果与原生选择交互约定

31c 使用 New Book 扇形原图，截图中的 OP/OQ/弧 PQ、`s = θ/360°`、`s = θ/360° × 2πr` 与 `A = θ/360°` 按阶段逐步揭示；指示点/高亮跟随当前项。截图检查未见公式被截断、低对比、遮挡或越出白板；顶部控制、底部播放条和字幕区均可见。

原生选择交互约定：选择题由课堂原生 `quiz`/`SingleChoiceQuestion` 呈现，选项只在预测阶段出现；提交后保留选择、正确项和错误态，随后通过 `continue experiment` 回到课堂。该流程不把板书动画当作正式掌握度或成绩证据；正式判题/掌握度仍归 LangGraph/15D 契约。

## 截图可读性与遮挡

- `sector-arc-0/1.png`、`sector-area-1.png`、`sector-turn-1.png`：深色桌面背景与白色课堂卡片对比充分，原图和公式清楚；橙色指示点位于当前目标附近，没有遮住公式主体。
- `teaching-board-sub.png`：三行公式与底部字幕均完整可读，无明显重叠。
- `teaching-prediction.png`：预测 modal 按设计覆盖课堂板面；题干、四选项和确认按钮未被裁剪，底部“跳过可选实验”可见。
- `teaching-review.png`：错误/正确选项、继续实验按钮和底部提示均可见；modal 遮挡属于交互态预期，不是布局溢出。

## 既有缺口与人工待验

- 浏览器自动化只证明本机 rehearsal 的请求、状态和截图契约，不能替代教师观看双科真实课堂；仍需人工判断“解释原因而非朗读”、原图/知识路径不变、无提前泄题、暂停/插话/断线恢复自然。
- 31b 首次数学流程曾因后台 ReadingPace 等待超时；修复后 31c dark/math-only 通过，仍需保留该历史失败作为回归背景，不将其删除。
- 8100 的 `/api/lessons/les_1/openmaic` 与 `/api/my-courses` 在独立检查中返回 404；31c 验收使用隔离 3101 runtime 的对应桥接接口，二者不能混称为生产 API。
- 移动端、正式三课验收、正式成绩/掌握度契约与教师人工签字仍待后续任务；15D-0 是独立技术例外，不代表 15D 主线已通过。

## 2027-01-01 数学新版隔离复验

入口目录：`/private/tmp/maic-jan1-test`。`board`、`assignments`、3101 runtime 均成功；浏览器命令使用 `MAIC_THEME=dark MAIC_MATH_ONLY=1 MAIC_NATIVE=1 MAIC_FOCUS=1 MAIC_TEACHING=1`，日志为 `math.log`，退出码 0。OpenMAIC 专项测试：137 项通过。

本轮包含修复提交 `231a803`：修复数学 8 页旧模板朗读问题。截图核查结论如下：

- `sector-arc-0.png`、`sector-arc-1.png`（前两页）：原图与文字清楚，公式可读；未发现教学主体溢出或遮挡。第一页左下角出现短暂 `Compiling...` 开发提示，仅覆盖侧栏头像区域，不覆盖课堂卡片或公式。
- `sector-arc-2.png`（第三页）：`s = θ/360° × 2πr` 与原图指示点均清晰，渐进揭示证据成立，字幕未压住板书。
- 第 4–10 页：本轮只验证了代码约束/场景生成契约，未逐页进行浏览器截图验收；不能把代码通过写成逐页视觉通过。

仍待验：其余静态要点、全教材通用化覆盖、移动端与人工教师体验；正式成绩/掌握度边界也仍由后续任务验收。任务继续保持 `in_progress`。
