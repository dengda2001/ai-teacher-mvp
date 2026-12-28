# 执行计划：原生课堂入口与播放

## 实现落点

- 课堂入口/壳复用现有前端 lesson 入口与 OpenMAIC Runtime adapter；不重写 OpenMAIC 播放界面。
- 播放与状态接入落到 `frontend/src/state/useLessonController.ts`、`frontend/src/api/contract.ts`/SSE adapter，以及独立的 OpenMAIC classroom bridge；Python 权威仍在 `api/service.py`/`api/view.py`。
- 互动/追问/白板/回放事件映射到桥接层；教学 gate、正式判题和进度只由后端 actions/state 决定。

- [x] 依赖 02/03 的契约与标准场景，核对原生入口、版本和权限。
- [x] 逐项验证播放、互动实验、课内聊天追问、语音位置、白板、回放和同阶段普通页自由切换。
- [x] 以真实课堂流实现并记录 OpenMAIC 命令/事件映射；不平行驱动旧 `ReadingPace`/阅读定时器，避免双重推进。
- [x] 验证必答锁由 LangGraph 权威状态控制，OpenMAIC 不能本地绕过；确认正式判题不被播放状态替代。
- [x] 验证刷新、断线、追问恢复和回放时浏览位置/讲解断点/教学进度分离且幂等。
- [x] 检查无旧阅读定时驱动、无界面重写；记录原版回退和停止条件。

停止条件：必答可绕过、跨课串状态、恢复重复写证据、桥接版本失配，或任一关键交互只能依赖未验证 SDK。

## 完成记录（2026-12-28）

- 模块：`app/openmaic_bridge.py`（桥接消息校验参考实现，复用 MAIC-02 契约/测试）、`app/openmaic_classroom.py`（`ClassroomController`、`derive_gate`、`map_formal_submit`）。
- 契约/能力矩阵：`docs/openmaic-classroom.md`；规范：`.trellis/spec/backend/openmaic-classroom.md`；测试与证据：`tests/test_openmaic_classroom.py`、`research/verification.md`。
- 测试：定向课堂+桥接 7 项通过；全量 unittest 557 项通过。
- 边界：未重写 OpenMAIC 界面、未以旧阅读定时器驱动；浏览器/Runtime 端到端页面与桌面/移动/触摸验收未执行，留待集成环境/Maic-09 实跑，未宣称通过。
