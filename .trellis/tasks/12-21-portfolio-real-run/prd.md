# T9 作品集收口与真实全章/浏览器联调

## Goal

用真实 LLM 跑通完整 ch23 九个 KP 到 chapter_complete summary，真实前后端浏览器 E2E 冒烟；更新 README 架构/启动/数字，产出 docs/report.md 一页报告与 docs/demo-script.md 3 分钟录屏脚本。

## Requirements

- 真实 LLM 全章运行：临时 DB/trace + 空闲端口，`--components llm --dev-credits 10`；驱动 start 到 summary；记录完成状态、turns、耗时、LLM 调用/ tokens/缓存/成本/延迟/错误降级/KP 覆盖/结束原因/parse_error/tool 事件/planner finish_reason 分布；清理临时文件，不改 tracked data/trace。
- 真实浏览器 E2E：临时 API + 临时 Vite 代理（空闲端口，不动 8100/5173），Playwright 走 开发登录→开始学习→真实流式讲解→继续→例题跳过→numeric 练习→提示/问老师→提交→反馈；0 page/console error（忽略初始 /api/me 401）；截图存 docs/portfolio-assets/；清理临时配置与服务。
- 文档：更新 README（当前 M1a 准确架构/启动/数字/局限/文档索引，移除旧 M0 过期描述）；新建 docs/report.md（一页报告）；新建 docs/demo-script.md（3 分钟脚本，注明未生成实际录屏）。
- 仅编辑自己拥有的文件：README.md、docs/report.md、docs/demo-script.md、docs/portfolio-assets/**、本任务目录；不改 + 不提交兄弟任务文件；发现代码 bug 只报告不改代码。

## Acceptance Criteria

- [x] 真实 LLM 全章运行完整成功（chapter_complete=true、9/9 KP passed、status ended）并记录数字。
- [x] 真实浏览器 E2E 通过（含流式讲解、例题、numeric、提示、追问、反馈），保存截图。
- [x] README 更新为 M1a 当前状态并包含已验证数字（含 tool 切片并行状态说明）。
- [x] docs/report.md 与 docs/demo-script.md 已创建。
- [x] 临时文件/服务/临时 Vite 配置全部清理；任务 json 置 completed + notes + completedAt。

## Notes

- 2026-12-21：全章运行与浏览器 E2E 均通过；tool 切片任务 `12-21-explain-tool-slice` 在并行进行中，基线数字不含该切片。详见 task.json notes。
