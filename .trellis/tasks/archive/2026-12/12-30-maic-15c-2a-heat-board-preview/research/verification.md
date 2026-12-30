# MAIC-15C-2A 验证记录

日期：2026-12-30。范围：物理 heat 知识点动态板书首版；仅本地预览，不发布。

## 命令

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m scripts.openmaic_board_preview
node scripts/openmaic_runtime.mjs data/openmaic.local/maic15-board/preview.json data/openmaic.local/maic15-board
node scripts/openmaic_board_browser.mjs data/openmaic.local/maic15-board
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m unittest tests.test_openmaic_board
```

## 结果

- 预览：`data/openmaic.local/maic15-board/preview.json`，30 页（heat intro 后新增 1 页 `board`，20 个 action，其中 8 个白板动作）；源 `maic15-script` 未改动；所有场景通过 `native._validate_scene`。
- 运行时导入成功；干净观看地址（fresh import，直接打开第 2 页板书）：`http://127.0.0.1:3091/classroom/4b2bce73-f60c-46cc-92f0-61cdf25a192d?scene=UO7PikZdMU8gPUTjrmEeb`（见 `data/openmaic.local/maic15-board/fresh-url.json`）。
- 重要：OpenMAIC 运行时把 stage 白板元素与播放游标保存在共享运行态里，同一 course id 播放过后再次打开会直接看到画完的白板和恢复后的页面（看起来像“写死的页面”）。因此每次给人看之前要重新 `openmaic_runtime.mjs` 导入得到新的 course id（本目录的 `fresh-url.json` 是最后一次 fresh import）；板书动作开头已加 `wb_clear`，在同一课堂重播时会先清空再重画。
- 浏览器（1440×960，Chrome，fresh import，深链 `?scene=<boardScene>`）：
  - 初始：第 2 页、0 个公式、白板未打开、按钮 Play（`board-fresh-user.png`）。
  - 点击 Play 后时间线：~8.8s 白板打开（含标题）→ 16.7s 出现 `P=VI` → 19.8s 出现 `V=IR` → 23.2s 出现 `P=(IR)I=I2R` → 31.6s 出现橙线/恒阻条件/`Think first` 四选项 → 40.0s 讲完回到 Play 停在问题页；无页面错误；页面不含正确答案标记。
  - 录屏：`data/openmaic.local/maic15-board/video/board-demo.webm`。
  - 截图：`data/openmaic.local/maic15-board/board-fresh-initial.png`、`board-formula-1.png`、`board-formula-2.png`、`board-formula-3.png`、`board-question.png`、`board-end.png`。
- 单元测试：`tests.test_openmaic_board` 5 项通过；OpenMAIC 专项 `test_openmaic*.py` 112 项通过，全量 657 项通过。

## 交接

- 下一版：将板书末尾思考题接入 15C `cue_user`/等待/真实分支反馈；把同样模式推广到数学扇形（真实原图约束）与化学；修改 reading 整页为分段讲解页；接入 TTS。
