# MAIC-15C-6 验收记录

2027-01-01

## 验收准备记录（当日早先）

- 已恢复隔离的上一版预览服务：`.venv/bin/python -m scripts.openmaic_local serve --directory /private/tmp/maic31-revised --port 18109`，当前由 PID 34061 监听 `127.0.0.1:18109`。
- 同时保留既有 `5173`（PID 3592）与 `3101`（PID 17469）服务，未停止或修改任何进程。
- 该目录是 `board` 模式（无 15C-6 同步分段），仅作旧预览保留。

## 本轮实现与修复

- 讲稿同步：`app/openmaic_svg.py` 按 OpenMAIC `timing.ts` 的阅读时长生成 `captions` 与 `timeline`（`speech_index`/`duration_ms`），并把时间线纳入 `planVersion` 与 metadata。
- 绘图同步模板：`content/openmaic_boards/visual_plan.template.html` 增加字幕区与变速显示、时间线绘制、`clock`/`interrupt`/`disconnect`/`restore` 指令、会话与序号幂等校验、失败暂停并保留静态字幕前缀；被宿主接管后禁用组件自身的变速/暂停/重播，避免与原生播放器双时钟。
- 双科同步分段：`scripts/openmaic_board_assignment.py` 的 `add_visual()` 在物理 `heat` 与数学 `circles` 的原路径中插入非计分、共源 `*:visual:sync` 绘图分段，不替换原生板书或学习页。修复了数学圆弧 `circle_bounds` 越界（圆心 `(350,300)`、半径 `250`）。
- 宿主桥接：`scripts/openmaic_inject_teaching.mjs` 为一次性 3101 播放器的 `InteractiveIframeHost` 增加 `visual_init`/`hold`/`release`/速度订阅与 `VISUAL_SYNC` 回传补丁；已对 `/private/tmp/maic15b-native` 执行 `MAIC_FOCUS=1 node scripts/openmaic_inject_teaching.mjs`（哈希校验通过）。
- 前端：`OpenMaicTeaching.tsx` 处理 `visual_report`（版本/交互/会话校验，`fallback` 进入失败态）并在 `ready` 时按最近断点下发 `visual_init` 进度与暂停态；`OpenMaicLesson.tsx` 补 `board` 类型。
- 演练网关：`scripts/openmaic_local.py` 新增 `sync` 准备模式，`RehearsalGateway.source_segments` 仅在共源视觉分段存在时把它还原为原锚点集合，Gateway 本身保持原集合（+1）可见。

## 自动化结果

- Python 专项：`.venv/bin/python -m unittest -v tests.test_openmaic_svg tests.test_openmaic_visual_sync`，8/8 通过（时间线/字幕载荷、共源插入顺序、非计分、网关映射与篡改拒绝）。
- Python 全量：`.venv/bin/python -m unittest discover -s tests`，697 tests OK；OpenMAIC 专项 `tests/test_openmaic*.py` 152 tests OK。
- 前端类型与 lint：`frontend` 下 `tsc -b` 退出码 0；`oxlint` 两个改动组件无输出。
- 离线协议浏览器：`node scripts/openmaic_svg_browser.mjs /private/tmp/maic15c6`，sector/pulse × 1440 light、1440 dark、390 light 六组均 OK。覆盖字幕与 `speech_index`、`clock` 时钟、插话停在当前 fraction、断线后 `restore` 重放、重复序号忽略、乱序报 `sequence` 并暂停、变速后 `data-rate` 同步、`fallback` 报告含 `planVersion`/`interactionId`/`sessionId`/`reason` 且字幕出现“同步暂停 ·”可读前缀；截图在 `/private/tmp/maic15c6`。

## 真实双科课堂演练（隔离 3101 + 本地 5173）

```text
.venv/bin/python -m scripts.openmaic_local sync --directory /private/tmp/maic15c6-sync
.venv/bin/python -m scripts.openmaic_local assignments --directory /private/tmp/maic15c6-sync
MAIC_FOCUS=1 node scripts/openmaic_runtime.mjs \
  /private/tmp/maic15c6-sync/preview.json /private/tmp/maic15c6-sync
MAIC_THEME=dark MAIC_NATIVE=1 MAIC_FOCUS=1 MAIC_TEACHING=1 \
  node scripts/openmaic_assignment_browser.mjs /private/tmp/maic15c6-sync
```

- 退出码 0；日志 `/private/tmp/maic15c6-sync/all.log`，视觉同步明细 `visual-physics_heat.jsonl` / `visual-maths_circles.jsonl`，截图 `visual-*-{step-1,pause,interrupt,restore,step-3}.png` 与既有 `teaching-*.png` / `sector-*.png`。
- 两科均为 4/11 个原生场景（原路径 + 插入绘图）：`physics_heat visual sync OK { expected: 2, confirmed: [ 1, 3 ], actions: 6 }`、`maths_circles visual sync OK { expected: 2, confirmed: [ 1, 3 ], actions: 6 }`。
- 视觉场景核对：原生播放器驱动 `draw/show` 顺序与模板步骤一致（每科 6 个动作），字幕与 AI 教师气泡逐句一致；暂停后画面/字幕/进度 700ms 不变；学生“插话”先暂停再进入 `interrupt`，继续后回到同一锚点；切换播放器变速控件 1→1.25→1.5→2→1 时组件 `data-rate` 跟随，组件自身变速/暂停/重播在宿主会话中禁用；刷新后点击“恢复互动课堂”回到最近断点（`restore progress=2`，`confirmed` 不重复，恢复后只补未确认的第 3 步）；课堂事件仅 `playback.*` 与 `interaction.branch`（`pause`/`resume`/`interrupt`/`refresh`），无 `formal.answer_submitted`/`gate.submitted`/`interaction.cue_user`，`authoring.sqlite bridge_log` 全部 `ok`。
- 原生后续仍通过：物理 `Teaching rehearsal passed`（原板书预测单选/继续实验/滑块/插话/比较流程），数学 `Sector source and eight ordered reveals OK`（原扇形原图 8 步揭示与两页静态要点），分配与撤销 `Teacher assignment, student classroom mapping and revocation OK`。

## 边界与未验证项

- 未配置真实 TTS/ASR 密钥；真实语音时钟未联调，`clock` 协议仅在离线浏览器演练中验证，按字幕节奏的课堂播放已实测。
- `visual_report` 的 `fallback` → 前端 `fail()`（显示“重新连接”并保持课堂暂停）未在真实课堂中触发故障注入，仅验证了模板上报、离线协议断言与处理代码路径。
- 真实课堂视觉场景只跑了桌面 1440×960 深色播放器主题；移动端只做了离线 390 视口。播放器深色主题（class/本地存储）不会传入组件 iframe 的 `prefers-color-scheme`，截图中组件仍按系统浅色渲染，主题联动未实现/未验证。
- 组件字幕与播放器底部 AI 教师气泡会同时显示同一句讲稿；尚未决定是否在真实语音接入后隐藏其一。
- 教师人工审核、跨学科未见 KP 盲测与冷生成缓存对照仍属 MAIC-15C-7，不在本轮宣称范围。
