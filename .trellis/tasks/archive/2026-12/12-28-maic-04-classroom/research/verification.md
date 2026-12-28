# MAIC-04 验证记录

## 命令与结果

```bash
# 定向课堂网关 + 桥接契约测试
.venv/bin/python -m unittest -v tests.test_openmaic_classroom tests.test_openmaic_bridge_contract
# Ran 7 tests in 1.823s — OK

# 后端全量单元测试（临时 DB，不访问网络，不读写 data/）
.venv/bin/python -m unittest discover -s tests
# Ran 557 tests in 68.630s — OK
```

> 2026-12-28 本机执行结果；全量中的 `ResourceWarning` 为既有测试提示。未修改前端文件，未运行前端 lint/build 或浏览器页面检查。

## 验收对照

| 验收标准（prd.md） | 证据 |
| --- | --- |
| 每项课堂能力有原版行为、桥接命令/事件、失败回退和证据 | `docs/openmaic-classroom.md` 第 2 节能力矩阵：原版行为引用 MAIC-01 `baseline.md`/`evidence/*.png`；桥接命令/事件与回退由 `ClassroomController` 与 `tests/test_openmaic_classroom.py` 覆盖 |
| 同阶段普通页可自由切换，必答锁仍由 LangGraph 判定且不可绕过 | 课堂测试：slide↔interactive 切换通过、未知场景拒绝、gate 锁定时 `page.switch_requested` 返回 `bridge_gate_required`；`derive_gate` 仅由后端快照派生，`gate.submitted` 不在本地解锁 |
| 追问、语音、白板、回放不会丢失或伪造教学进度；不依赖旧阅读定时器 | 课堂测试：所有事件后后端 `version/prompt/timeline` 不变、`answer=0`、`grader.calls=0`；语音 `audio_ended` 按 `request_id` 只触发一次；白板/浏览/断点独立存储；源码不含 `ReadingPace`/`time.sleep`/`setTimeout`/`threading`/`asyncio` |
| 课堂旁路追问不进入 `/turn question`；题前求助和必答理解检查分别走既有后端路径，并验证 `gate_id`/许可、正式 submit 与断点恢复 | 课堂测试：`question.bypass_asked` 返回 `route=bypass_recorded, call_turn=false, student_action=null`；`question.help_requested` 走 `backend_question`（讲解期）/`backend_hint`（练习 gate，真实 `/turn hint`）；旧 `gate_id` 拒绝、新 `gate_id` 路由 `backend_gate_submit` 且 gate 仍锁；`map_formal_submit` → 真实 `/turn submit` 判题/写 answer；重放不重判；`restore_breakpoint` 命令校验通过 |
| 真实断线/刷新/恢复后状态隔离且不重复写学习证据 | 课堂测试：状态 JSON round-trip 重建 + `GET /state` 对账；`in_progress` 返回 `wait`；pending action 复用原 `action_id`；断点版本失效不恢复旧断点；恢复后 `answer=0`/`grader.calls=0` |

## 边界与未验证项

- 本任务落地的是**纯内存课堂网关与自动测试**（`app/openmaic_bridge.py`、`app/openmaic_classroom.py`），未重写 OpenMAIC 界面、未启动浏览器/Runtime 做端到端页面联调；原版行为证据沿用 MAIC-01 基线。
- 真实 OpenMAIC Runtime + 本网关 + 现有前端页面之间的浏览器端到端联调、桌面/移动/触摸检查未在本任务执行，未标记为通过；需在集成环境由 MAIC-09/Luna 实跑补证据。
- 未修改 `api/service.py`、`api/view.py`、`api/app.py`、`frontend/src/api/contract.ts` 的现有行为；`gate_id` 仍为网关从后端 `prompt_id` 派生的契约字段，后端独立持久化/签发 gate_id 属于后续增强。
