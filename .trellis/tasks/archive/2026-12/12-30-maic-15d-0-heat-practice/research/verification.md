# MAIC-15D-0 验证记录

日期：2026-12-30。范围：heat practice 前置 1 道原生 single 概念热身（本地反馈/重试/无正式事件）。

## 命令与结果

```text
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m scripts.openmaic_warmup_preview
MAIC_FOCUS=1 node scripts/openmaic_inject_warmup.mjs
MAIC_FOCUS=1 node scripts/openmaic_runtime.mjs data/openmaic.local/maic15-warmup/preview.json data/openmaic.local/maic15-warmup
MAIC_FOCUS=1 node scripts/openmaic_warmup_browser.mjs data/openmaic.local/maic15-warmup
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m unittest tests.test_openmaic_warmup
```

- 预览：`data/openmaic.local/maic15-warmup/preview.json`，30 页；heat 顺序 intro(1)→simulation(2)→reading(3)→**warmup(4, quiz/single)**→practice(5)→filament…；恰好 1 道 warmup，4 个选项，无 `answer/analysis/commentPrompt` 场景字段；来源锚点 `reading#cue165`（For a resistor, P = VI = I²R = V²/R…）。
- 浏览器（3101 隔离 runtime，Chrome 1440×900）：
  - 进入第 4 页显示原生 Quiz 题面与 4 个选项、无提交按钮、无反馈；
  - 选 B（加倍）→ `incorrect` 反馈：“This treats power as directly proportional… In P = I²R the current is squared… 2 × 2 = 4 times…”；
  - 选 C（四倍）→ `correct` 反馈：“With resistance fixed, P = I²R… four times as large”；
  - 选 A（不变）→ “cannot stay the same”；选 D（八倍）→ “need a cube law…”；
  - 点击 `Try again` → 反馈清空、retries 计数 1；刷新后反馈/重试状态重置为 0；
  - 网络监控：热身选择/重试/刷新无任何非 GET 请求（interactionWrites=[]）；只可能由原生课堂翻页产生 `/api/v1/courses/<id>/progress`，payload 仅 `{sceneId, actionIndex}`（原生播放游标，不是教学进度/成绩/掌握度/解锁）；无 quiz/formal/grade/answer_submitted 写入；页面无 JS 错误。
  - 截图：`data/openmaic.local/maic15-warmup/warmup-initial.png`、`warmup-wrong-b.png`、`warmup-correct-c.png`、`warmup-retry.png`、`warmup-after-reload.png`；结果 `warmup-check.json`。
- 单元测试：`tests.test_openmaic_warmup` 5 项通过；OpenMAIC 专项 130 项通过；全量 675 项通过。

## 边界

- 目前是 disposable 3101 rehearsal 补丁；未改正式前端/BFF/LangGraph；未生成 `multiple` 或正式 Quiz（15D-2）；未修改已有 15A/guided-board 预览。
