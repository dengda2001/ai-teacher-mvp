# MAIC-15C-2B 通用互动板书组件（逐项浮现 + 激光跟随）

## 背景与目标

MAIC-15C-2A 已用原生白板（`wb_draw_latex` 整块浮现 + `wb_draw_line` 箭头）验证了“老师边讲边写公式、停下来提问”的课堂节拍，但固定版本 OpenMAIC 原生白板不能做“从左到右逐项浮现 + 激光跟随公式项”。为了后续所有教材复用、不按课程写定制代码，本任务实现一个**通用 interactive 组件 `guided-board`**，由声明式 JSON 驱动。

## 通用底座（不是按课程定制）

- Schema `openmaic-guided-board/1`：`title`、`intro`、`lines[]`（`type: latex|text`、`style`、`parts[]`）、`steps[]`（`speech` / `reveal` / `focus` 步骤，target 为 line id 或 `lineId:partIndex`）、可选 `source_refs` / `question`。
- `app/openmaic_guided_board.py` 只做 schema 校验、HTML 组件生成（嵌入声明式数据）、原生 action 编译（`speech`、`widget_reveal`、`widget_highlight`）与 plan 构建；**没有按课程分支**。
- `content/openmaic_boards/guided_board.template.html`：一次开发的自包含组件模板（CSS/JS/KaTeX hosted 资源）；所有课程共用。
- 内容数据（如 `content/openmaic_boards/physics_heat.heat.guided.json`）可由 LLM 从教材+15A 讲稿生成候选，经校验、教师后台编辑后发布。
- 原生白板 v1（`openmaic-board/1`）保留为简版/降级路径。

## 组件能力（交互契约）

- 公式/文本按 `parts` 从左到右逐项出现：每项 wipe/clip 动画 + 激光点从左扫到右；同一行内按 260ms 节拍依次出现。
- 支持 `widget_reveal` 指向整行（逐项出现）或单个 `part`；`widget_highlight` 聚焦某个 part/line（激光居中 + 高亮脉冲）；`widget_setState {progress:n}` 由原生控件映射设置进度并回放已显现项。
- 所有视觉元素使用静态 id（`line-*`、`part-*`、`board-progress`）供 OpenMAIC native targets 校验；`evidence` 含 `variables`（progress）与 constraints。
- 无答案泄漏：由 spec 作者控制哪些 part 何时出现；组件不推断对错。
- 可访问/响应式：浅色卡片+深色文字（适配深浅舞台）、移动端换行；KaTeX 加载失败时保留原始文本兜底。

## 验收

- [ ] 物理 heat guided board 预览：初始 0 个 part 可见；播放后 heading → `P = V I` → `V = I R` → `P = (I R) I = I²R` → 条件 → 思考题/选项按顺序出现；激光随当前 part 移动（sweep）；最终停在问题页；无 JS 错误；不含正确答案标记。
- [ ] 单元测试：schema 校验拒绝非法 schema/空 lines/重复 id/未知 target/非法 style；HTML 含全部 id/KaTeX 资源；actions 编译（reveal 整行/单 part、focus、speech）；native `_validate_scene` 通过；旧 `openmaic-board/1` 保持可用。
- [ ] 教师可编辑：换一份 spec（不同 KP/文本/公式）不改代码即可编译出课堂场景。

## 非目标

- 不改正式判题/LangGraph/答案契约；不替代正式 Quiz；不重写 OpenMAIC 上游白板渲染器；不针对某门课写 Python 分支。
