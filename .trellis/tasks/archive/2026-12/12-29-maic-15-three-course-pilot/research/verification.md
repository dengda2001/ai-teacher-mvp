# MAIC15 三课完整试制验收（脱敏）

日期：2026-12-29。该任务只验证本地试制和原生导入，不审核、不发布、不分配学生。原始资料在 New Book 本地持久库中只读读取；输出数据库、报告、缓存、尝试 ledger、zip 与截图均位于 `data/openmaic.local/maic15/`，该目录被 `*.local` 忽略，未提交。

## 复跑命令

```text
.venv/bin/python -m scripts.openmaic_pilot offline
.venv/bin/python -m scripts.openmaic_pilot generate
node scripts/openmaic_runtime.mjs data/openmaic.local/maic15/preview.json data/openmaic.local/maic15
node scripts/openmaic_chapter_desktop.mjs data/openmaic.local/maic15
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m unittest discover -s tests -p 'test_openmaic*.py'
```

离线预览统计：`physics_heat=21`、`maths_circles=25`、`chem_equilibrium=16`，合计全章场景 62。真实生成引导 26 条（物理 10、数学 10、化学 6），`local_only=4`（化学 2、数学 2），累计峰值成本上界 `0.044444 CNY`；HTTP 临时 500/无效响应尝试均计入 ledger，未超过脚本预算。生成缓存复用后第三次重试完成。

OpenMAIC 专项 discover：78 tests，全部通过。原生导入三课成功；导入后的课程包与恢复快照均通过 runtime 校验。

## 桌面核查

桌面脚本最终结果：`physics_heat desktop OK`、`maths_circles desktop OK`、`chem_equilibrium desktop OK`。截图相对路径：

- `data/openmaic.local/maic15/physics_heat-desktop-reading.png`
- `data/openmaic.local/maic15/maths_circles-desktop-reading.png`
- `data/openmaic.local/maic15/chem_equilibrium-desktop-reading.png`

人工查看三张 reading 截图：桌面三栏/课堂底栏均可见，阅读区、AI 引导卡和右侧控制区无明显遮挡或溢出；化学图形区域存在源教材图形/控件未映射的空白风险，按下述遗漏边界保留为未通过的内容完整性结论，不宣称图形已复现。

## 保留的遗漏与发布门槛

- 控件/图形遗漏已由 `preview-report.json` 的 `unsupported`/`unmapped` 记录：包括 chemistry 的输入、按钮、视频/选择器/文本框，physics 的灯丝 SVG，以及 maths 的 canvas、SVG、range 和大量交互控件。
- 题目与答案仅做可见性/映射统计，未做正式题目校验、评分或答案正确性审核。
- 所有课程状态仍为 `preview`/`unreviewed`；没有调用 approve、publish 或学生分配。
- 这是本地持久库上的试制，不是生产发布，也不改变 MAIC14 源库或原始教材。

## 代码与证据边界

本任务提交仅包含 `scripts/openmaic_pilot.py`、`scripts/openmaic_runtime.mjs`、`scripts/openmaic_chapter_desktop.mjs`、`tests/test_openmaic_pilot.py` 和本任务文档；不提交密钥、`.env`、本地数据库、报告原文、缓存、zip、截图或源教材。3091 runtime 在本轮收尾时停止。
