<!-- TRELLIS:START -->
# Trellis Instructions

These instructions are for AI assistants working in this project.

This project is managed by Trellis. The working knowledge you need lives under `.trellis/`:

- `.trellis/workflow.md` — development phases, when to create tasks, skill routing
- `.trellis/spec/` — package- and layer-scoped coding guidelines (read before writing code in a given layer)
- `.trellis/workspace/` — per-developer journals and session traces
- `.trellis/tasks/` — active and archived tasks (PRDs, research, jsonl context)

If a Trellis command is available on your platform (e.g. `/trellis:finish-work`, `/trellis:continue`), prefer it over manual steps. Not every platform exposes every command.

If you're using Codex or another agent-capable tool, additional project-scoped helpers may live in:
- `.agents/skills/` — reusable Trellis skills
- `.codex/agents/` — optional custom subagents

Managed by Trellis. Edits outside this block are preserved; edits inside may be overwritten by a future `trellis update`.

<!-- TRELLIS:END -->

## Personal context

- dd's personal wiki index: `/Users/dd/wiki/INDEX.md`. Read it on demand when a task needs career, learning, or personal constraints.
- The wiki is private. Do not copy family, finance, performance, health, or other sensitive details into this repository, commits, external services, or generated docs; keep this pointer only.

## 开发与测试分工

- 功能实现按批次进行，开发子代理使用 GPT-6.3 Astra low，同时最多两个；GPT-6.3 Astra 只负责思考、代码、失败分析与修复。
- 所有任务管理、执行跟进、简单文档、任务整理、非代码操作、Git 操作、收尾和 Trellis finish 均使用 GPT-5.6 Luna medium。
- 测试范围、用例设计、测试代码编写和失败分析由开发方（GPT-6.3 Astra）负责；测试环节仅将已确定的测试命令执行与结果回报交给 GPT-5.6 Luna medium。
- 前端样式检查由 GPT-5.6 Luna medium 负责，包括桌面端与移动端截图、布局、换行和遮挡检查；开发方（GPT-6.3 Astra）负责样式设计与修复。
