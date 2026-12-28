# MAIC-09 双课发布与灰度报告（当前验收批次）

## 状态

当前结论：离线/本机验收阶段完成（fixture 4/4、真实 Runtime 联调 4/4、OpenMAIC discover 45 项通过）；尚未灰度、尚未正式发布。不得把本报告标记为正式发布或跨域闭环通过。

## 后端验收

- `python -m unittest -v tests.test_openmaic_rollout`：3 项通过。
  - `test_binding_and_sequence`
  - `test_dual_course_rehearsal`
  - `test_required_gate_only_backend_can_unlock`
- `PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m unittest discover -s tests -p 'test_openmaic*.py'`：最终 45 项通过。
- 脱敏预览：`/private/tmp/maic09.json`，contract `0.35.0`；`physics_heat` 与 `maths_circles` 均为 `preview-1` / `status=preview`，分别含 2 和 10 个 validated plans。预览来源只记录仓库内教材路径与 SHA，不含 key、学生数据或外部账户。

## 页面证据

- 本机 OpenMAIC runtime 使用隔离 `/tmp/maic01`、单 owner `teacher01`、localhost:3091；health 返回 `0.35.0 user service`。
- physics/maths desktop 与 mobile 均执行播放→暂停→恢复→暂停；修正触摸坐标后，mobile 两课均通过 slider/widget 检查，四个 widget action 均出现：`HIGHLIGHT_ELEMENT SET_WIDGET_STATE ANNOTATE_ELEMENT REVEAL_ELEMENT`。
- physics desktop 通过 interactive 变化：`2 → 2.5`、`80.0 → 125.0`；physics mobile：`2 → 4`、`80.0 → 320.0`；maths mobile：`6 → 8.5`、`6.28 → 8.90`。页面截图和脱敏 JSONL 见本目录 `evidence/`。
- 早期脚本失败为选择器/持久化进度/触摸坐标误报，已由修正脚本重跑；失败记录保留但不计最终通过。
- 融合入口 `scripts/openmaic_student_browser.mjs` 已按指定命令重新执行，physics/maths × desktop/mobile 共 4/4 通过；这是 fixture HTTP 拦截验证，不是真实发布或跨域闭环证据。
- 真实隔离 BFF 使用 18109 端口（不触碰既有 8100），`scripts/openmaic_live_browser.mjs` 的 physics/maths × desktop/mobile 共 4/4 通过；证据摘要见 `research/evidence/acceptance-2026-12-29.md`。

## 预览与正式差异

| 项目 | 当前预览 | 正式发布要求 |
| --- | --- | --- |
| revision/status | `preview-1`, `preview` | authoring revision 必须 `approved`，再原子切换 `published` 指针 |
| 课程/题目 | 两门 preview 课程与 validated scene plans | 两门真实课程完成输入→审核→发布→课堂→回传→回看/恢复→导出/回退闭环 |
| 页面 | localhost、脚本化桌面/移动截图 | Luna 可复核的真实桌面/移动/触摸、换行、遮挡、跨场景与恢复记录 |
| 服务边界 | 本机单 owner、无真实 provider key | 生产 slot/key、跨域认证、真实 BFF/LangGraph/课堂事件链路验证 |
| 灰度 | 未开始 | 仅 approved 版本，先内部双课，再按 course/tenant cohort 放量；触发 blocker 立即停扩并回退 |

## 未验证与停止项

- 未验证真实 provider/API key、真实 LLM 生成质量、真机触摸、生产多 worker、跨域认证/CORS、BFF→LangGraph→OpenMAIC 的真实跨域闭环。
- 早期 fixture 失败截图仍保存在 `evidence/fixture-physics_heat-1440-failure.png`，仅作为历史失败记录，不计入本批次结果。
- 未执行灰度发布、生产观测窗口或真实版本回退；不将 preview 课程、localhost 页面或 fixture 结果当成正式发布证据。
- speech provider 未配置；不以 `MISSING_PROVIDER` 之外的本地结果宣称语音可用。
