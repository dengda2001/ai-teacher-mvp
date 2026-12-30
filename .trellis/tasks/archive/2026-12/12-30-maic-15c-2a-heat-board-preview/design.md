# MAIC-15C-2A 技术设计

## 通用底座（openmaic-board/1）

- 板书内容不再写在 Python 里：`content/openmaic_boards/<course>.<kp>.json` 是可编辑的声明式 spec（`schema`、`kp_id`、`after_role`、`title`、`body`、`actions[]`、可选 `source_refs`/`question`）。
- `app/openmaic_board.py` 只做通用 schema 校验与编译器：解析 `title`/`body` 引用为 slide elementId，校验原生动作字段与顺序，生成 slide plan；支持任意 KP/课程，没有按课程分支。
- `scripts/openmaic_board_preview.py --source --spec --out --course` 接受任意 spec 与试点预览，生成新预览；后续可由 LLM 从教材+15A 讲稿生成 spec 候选，经校验与教师后台编辑后发布。
- 逐项/从左到右公式浮现与激光跟随：固定版本 OpenMAIC 原生白板只能整块 `wb_draw_latex` 浮现、`laser` 只作用于 slide 元素；若要做逐项/跟笔效果，需增加一个**通用**的自定义 interactive 组件（由 spec 的 token/fragment 列表与 pointer 字段驱动，非按课程特制），原生白板保留为简版回退。

## 数据结构

- `app/openmaic_board.py`：`HEAT_BOARD` 模板（按教学顺序排列的 action 列表，slide 目标用 `title`/`body` 语义引用）；`render_actions()` 解析成 OpenMAIC 原生 action；`build_board_plan()` 从 heat intro plan 复制元数据并生成新 slide 场景；`insert_board()` 在 heat intro 之后插入并防重复。
- 动作顺序：welcome speech → spotlight title → speech → laser body → speech → wb_open → 白板标题 → 三条公式（每条前有讲解 speech）→ wb_draw_line 橙线强调 → 条件说明 → 板书思考题 → 最后 speech 请学生选择并说明理由。
- 白板坐标基于 1000×562.5 画布：标题 y=34，三条公式 y=92/186/280，橙线 y=362，条件 y=380，思考题 y=442。
- 场景类型为 `slide`，沿用 native `_validate_scene`；新增 `role="board"`；`evidence.action.targets` 为 slide 的 title/body 元素 id；不改变原 plan 列表顺序之外的数据。

## 原生能力限制

- 原生 `wb_draw_latex` 是整块公式淡入/缩放浮现，不是逐笔手写；`laser`/`spotlight` 只作用于 slide 元素，白板内强调用 `wb_draw_line`（橙色箭头线）。
- slide 没有逐元素入场动画，所以渐进呈现由白板动作承担。
- 无 TTS 时字幕按阅读时间推进；最后一句 speech 完成后 slide 场景自然结束，播放器回到 Play 状态并停留问题页。

## 边界与回退

- 仅为试点预览，不发布、不分配给正式学生，不写正式证据；旧 `maic15-script` 预览保持原样。
- 生成过程不调用 LLM、不访问网络；源文档由 `build()` 深拷贝，失败不改原文件。
- 若原生白板动作不可用，回退到原 intro + reading 页（即旧 `maic15-script` 预览），本脚本独立输出，不影响旧链路。
- 原生课堂舞台的白板状态与播放游标是运行态共享持久化的：同一 course id 播放过后，新打开的浏览器会直接看到已画完的白板。预览观看前需重新导入得到新的 course id（`fresh-url.json` 记录最后一份干净地址）；动作序列开头加 `wb_clear` 以便同课堂重播时先清空再重画。
