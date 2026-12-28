# 执行计划：教学桥接契约

## 实现落点

- 后端落点：`api/service.py`、`api/view.py`、`api/app.py` 的 lesson/turn/state 适配与事件校验；不得另造一套教学权威。
- 前端契约落点：`frontend/src/api/contract.ts`、`frontend/src/api/client.ts`、`frontend/src/api/sse.ts`；复用 `action_id`、`expected_version` 和后端 `actions` gate。
- 课堂状态落点：`frontend/src/state/useLessonController.ts` 与桥接适配器；浏览位置、讲解断点、教学进度分开映射。
- 设计证据落点：任务 `research/` 写字段契约、一次完整流示例和错误/恢复样例。

- [x] 盘点 `/api/lessons`、`/turn` SSE、`/state` 的现有请求/响应和权威字段。
- [x] 对齐 `frontend/src/api/contract.ts` 的 `action_id`、`expected_version` 与后端 `actions` gate，覆盖 `start`、主动 `skip/continue/submit` 等动作限制。
- [x] 写出 lesson→KP/segment→version→scene/action 映射与版本失效规则。
- [x] 定义播放、互动、追问、语音、白板、回放、判题门槛相关的双向命令/事件、鉴权和幂等字段。
- [x] 写出一次完整流示例：lesson/state → 后端 actions → `action_id`/`expected_version` 命令 → `/turn` SSE → `/state` 对账；覆盖 `start`、`continue` 或 `skip`、`submit` 中至少一条真实动作链。
- [x] 为重复、乱序、过期、断线、恢复和跨身份事件设计可执行验证及证据；首次启动/重连不得重复记账、判题或写证据。
- [x] 与 01 对齐 Runtime 能力；未验证 SDK 不进入契约硬依赖。

停止条件：无法确定教学权威、版本绑定或恢复幂等；出现跨用户/跨课程事件污染；或需要修改 LangGraph 教学决策才能掩盖桥接缺陷。

## 完成记录（2026-12-28）

- 主契约：`docs/openmaic-bridge-contract.md`；机器可读样例：`docs/openmaic-bridge-contract/fixtures/`（5 类命令、13 类事件、回执、正式提交映射、21 例拒绝矩阵）。
- 字段盘点/完整流示例/错误恢复样例：`research/field-contract.md`、`research/flow-example.md`、`research/error-recovery.md`。
- 可执行验证：`tests/test_openmaic_bridge_contract.py`；证据记录：`research/verification.md`。
- 测试命令：`.venv/bin/python -m unittest -v tests.test_openmaic_bridge_contract`（5 tests OK）；`.venv/bin/python -m unittest discover -s tests`（550 tests OK）。
- 本轮未修改现有后端/前端实现代码；`gate_id` 与桥接错误码为契约拟议字段，待 MAIC-04/06 落地校验。
