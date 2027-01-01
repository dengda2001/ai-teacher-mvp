# MAIC-15C-4 验收记录

2027-01-01

- 组件/协议单测：`.venv/bin/python -m unittest -v tests.test_openmaic_svg tests.test_openmaic_visual_plan tests.test_openmaic_guided_board tests.test_openmaic_scenes`，19/19 通过。
- 浏览器验收：`node scripts/openmaic_svg_browser.mjs /private/tmp/maic15c4`，sector/pulse × 1440 light、1440 dark、390 light 六组均 OK；重播与恢复断言通过，截图在 `/private/tmp/maic15c4`。
- 真实候选：`scripts.openmaic_svg_preview` 从 physics_heat 候选生成 22 段 preview；`MAIC_FOCUS=1 node scripts/openmaic_runtime.mjs ... /private/tmp/maic15c4-final` 导入成功，课堂入口为 `http://127.0.0.1:3101/classroom/13021f54-79b5-4df1-a576-de49d4ba9cbe`。
- 边界：本记录证明组件协议、离线浏览器交互、真实候选编译与 runtime 导入；未宣称完整课堂宿主同步，六项宿主同步/跨层人工核查仍待后续任务。
