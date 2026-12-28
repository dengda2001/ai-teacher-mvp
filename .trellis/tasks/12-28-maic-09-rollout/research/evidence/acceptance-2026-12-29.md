# MAIC-09 脱敏验收证据摘要

日期：2026-12-29（本机 Asia/Shanghai）

## 结果

| 检查 | 结果 |
| --- | --- |
| 脱敏 fixture 入口 | 4/4：physics_heat、maths_circles × desktop、mobile |
| 真实 Runtime 联调 | 4/4：physics_heat、maths_circles × desktop、mobile |
| OpenMAIC test discovery | 45 tests，OK |
| frontend build | 成功 |
| frontend lint | 完成；5 条既有 React warning，无 lint error |

真实联调覆盖播放/暂停/恢复、插话讨论、刷新恢复、互动控件变更及桥接事件；四个组合均输出 `passed: true`。Fixture 运行仅验证本地 HTTP 拦截入口和状态事件，不等同于生产跨域链路。

## 边界与未验证项

- 这是离线/本机验收阶段完成，不是正式发布通过。
- 审核使用本地模拟审核（`local-simulation` / offline rehearsal），不是人工审核或生产审核。
- 未使用真实 provider/API key；未进行真机触摸、生产多 worker、跨域认证/CORS、真实 BFF→LangGraph→OpenMAIC 链路、灰度观测或生产回退。
- 没有生产放量；课程仍是 `preview`，不得将本证据用于正式发布结论。
- 任务保持 `in_progress`，外部验收项保留未验证状态。

## 脱敏与清理

证据只保留课程 ID、viewport、事件类型和 pass/fail 摘要；不包含 token、key、学生数据、真实账号或生产 URL。仅本轮启动的隔离 BFF/Runtime 可在收尾时停止；既有 8100/5173 进程不触碰。
