# 执行计划：教学桥接契约

## 实现落点

- 后端落点：`api/service.py`、`api/view.py`、`api/app.py` 的 lesson/turn/state 适配与事件校验；不得另造一套教学权威。
- 前端契约落点：`frontend/src/api/contract.ts`、`frontend/src/api/client.ts`、`frontend/src/api/sse.ts`；复用 `action_id`、`expected_version` 和后端 `actions` gate。
- 课堂状态落点：`frontend/src/state/useLessonController.ts` 与桥接适配器；浏览位置、讲解断点、教学进度分开映射。
- 设计证据落点：任务 `research/` 写字段契约、一次完整流示例和错误/恢复样例。

- [ ] 盘点 `/api/lessons`、`/turn` SSE、`/state` 的现有请求/响应和权威字段。
- [ ] 对齐 `frontend/src/api/contract.ts` 的 `action_id`、`expected_version` 与后端 `actions` gate，覆盖 `start`、主动 `skip/continue/submit` 等动作限制。
- [ ] 写出 lesson→KP/segment→version→scene/action 映射与版本失效规则。
- [ ] 定义播放、互动、追问、语音、白板、回放、判题门槛相关的双向命令/事件、鉴权和幂等字段。
- [ ] 写出一次完整流示例：lesson/state → 后端 actions → `action_id`/`expected_version` 命令 → `/turn` SSE → `/state` 对账；覆盖 `start`、`continue` 或 `skip`、`submit` 中至少一条真实动作链。
- [ ] 为重复、乱序、过期、断线、恢复和跨身份事件设计可执行验证及证据；首次启动/重连不得重复记账、判题或写证据。
- [ ] 与 01 对齐 Runtime 能力；未验证 SDK 不进入契约硬依赖。

停止条件：无法确定教学权威、版本绑定或恢复幂等；出现跨用户/跨课程事件污染；或需要修改 LangGraph 教学决策才能掩盖桥接缺陷。
