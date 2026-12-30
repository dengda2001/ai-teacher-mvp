# MAIC-15C-2B 验证记录

日期：2026-12-30。范围：通用 guided-board interactive 组件 + 物理 heat 正式接入样例。

## 交付物

- `content/openmaic_boards/guided_board.template.html`：通用组件模板（KaTeX hosted 资源、逐项 wipe、激光扫描/跟随、focus 高亮、progress 控制）。
- `app/openmaic_guided_board.py`：`openmaic-guided-board/1` schema 校验、静态 HTML 渲染、action 编译（speech / widget_reveal / widget_highlight）、plan 构建与插入；无按课程分支。
- `content/openmaic_boards/physics_heat.heat.guided.json`：heat 的声明式板书 spec（20 parts、7 lines、15 steps、四选项思考题、source_refs/question 元数据）。
- `scripts/openmaic_guided_board_preview.py`：通用预览构建（`--source --spec --out --course`）。
- `scripts/openmaic_guided_board_browser.mjs`：真实浏览器验收（逐项时间线、激光位置、KaTeX、截图）。
- `tests/test_openmaic_guided_board.py`：6 项测试（schema 拒绝项、HTML/targets/KaTeX、action 顺序与 native 校验、任意 KP spec 无课程代码编译、源文档不变、非法 target/字段）。
- `scripts/openmaic_runtime.mjs`：仅放宽 hosted interactive library 被 runtime 内联时的 HTML 比对（非 hosted 场景仍严格相等）。

## 命令与结果

```text
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m scripts.openmaic_guided_board_preview
node scripts/openmaic_runtime.mjs data/openmaic.local/maic15-guided-board/preview.json data/openmaic.local/maic15-guided-board
node scripts/openmaic_guided_board_browser.mjs data/openmaic.local/maic15-guided-board
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m unittest tests.test_openmaic_guided_board
```

- 预览：`data/openmaic.local/maic15-guided-board/preview.json`，30 页（heat intro 后插入 guided-board 页，15 个 action：speech + widget_reveal + widget_highlight）。
- 浏览器（1440×900，fresh import，深链第 2 页）：
  - 初始 20 个 part 全部不可见、激光隐藏、KaTeX 已渲染 13 个公式片段；
  - 播放时间线：~3.0s 第 1 个 part → ~3.3–4.1s P=VI 逐项到第 5 个 → ~6.8–7.9s V=IR 到第 9 个 → ~9.4–10.4s 代入式到第 14 个 → ~16.4–21.2s 条件/思考题/四个选项到 20 个；激光 left 位置随 part 变化（至少 8 个不同位置）；~27.4s 讲完停在 `Play`（思考题页）；无 JS 错误；页面不含正确答案标记。
  - 截图：`data/openmaic.local/maic15-guided-board/guided-initial.png`、`guided-heading.png`、`guided-power.png`、`guided-ohm.png`、`guided-sub.png`、`guided-question.png`、`guided-end.png`、`guided-fresh-initial.png`、`guided-fresh-user.png`。
  - 录屏：`data/openmaic.local/maic15-guided-board/video/guided-board-demo.webm`。
  - 干净观看地址（fresh import，初始 0 revealed / Play；见 `data/openmaic.local/maic15-guided-board/fresh-url.json`）：
    `http://127.0.0.1:3091/classroom/5fd7addf-8c12-4fb1-b2eb-98237a9f207b?scene=LUNvKsBCiezdiETJjb-Qt`
- 测试：`test_openmaic_guided_board` 6 项通过；OpenMAIC 专项 119 项通过；全量 664 项通过。
- 运行时注意：OpenMAIC 本地 runtime 持久化白板/舞台运行态；播放后同一 course id 再开会直接看到最终画面，给用户观看前需重新导入得到新 course id。

## 边界

- 仅 heat 样例接入；数学/化学只需新增 spec JSON（不新增 Python/JS 分支），但真实原图/锚点与人工验收仍属 15C-2 主线。
- 未接 TTS（当前靠字幕阅读时间推进）；思考题仍是板书呈现 + 口述停顿，点击选项/分支反馈仍接 15C 与 15D-0。
- 不修改正式判题/证据/LangGraph。
