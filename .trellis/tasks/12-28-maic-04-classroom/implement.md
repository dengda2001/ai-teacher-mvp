# 执行计划：原生课堂入口与播放

## 实现落点

- 课堂入口/壳复用现有前端 lesson 入口与 OpenMAIC Runtime adapter；不重写 OpenMAIC 播放界面。
- 播放与状态接入落到 `frontend/src/state/useLessonController.ts`、`frontend/src/api/contract.ts`/SSE adapter，以及独立的 OpenMAIC classroom bridge；Python 权威仍在 `api/service.py`/`api/view.py`。
- 互动/追问/白板/回放事件映射到桥接层；教学 gate、正式判题和进度只由后端 actions/state 决定。

- [ ] 依赖 02/03 的契约与标准场景，核对原生入口、版本和权限。
- [ ] 逐项验证播放、互动实验、课内聊天追问、语音位置、白板、回放和同阶段普通页自由切换。
- [ ] 以真实课堂流实现并记录 OpenMAIC 命令/事件映射；不平行驱动旧 `ReadingPace`/阅读定时器，避免双重推进。
- [ ] 验证必答锁由 LangGraph 权威状态控制，OpenMAIC 不能本地绕过；确认正式判题不被播放状态替代。
- [ ] 验证刷新、断线、追问恢复和回放时浏览位置/讲解断点/教学进度分离且幂等。
- [ ] 检查无旧阅读定时驱动、无界面重写；记录原版回退和停止条件。

停止条件：必答可绕过、跨课串状态、恢复重复写证据、桥接版本失配，或任一关键交互只能依赖未验证 SDK。
