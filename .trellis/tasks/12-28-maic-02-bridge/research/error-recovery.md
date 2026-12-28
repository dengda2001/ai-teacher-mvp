# 错误、拒绝与恢复样例（MAIC-02）

> 规则见 [docs/openmaic-bridge-contract.md](../../../../docs/openmaic-bridge-contract.md) 第 6–8 节；可执行样例见 `docs/openmaic-bridge-contract/fixtures/rejection-matrix.json` 与 `tests/test_openmaic_bridge_contract.py`。

## 1. 桥接拒绝矩阵（fixture 级，21 例）

`rejection-matrix.json` 对基础 valid fixture 做字段变更/上下文变更，并由测试中的参考解释器 `validate_bridge_message` 判定：

| 类别 | 代表用例 | 期望结果 |
| --- | --- | --- |
| 幂等回放 | `duplicate-command-replay` | `accept_duplicate`，`duplicate:true`，不再次应用 |
| 幂等冲突 | `command-id-conflict`（同 `message_id` 改 payload） | `bridge_command_conflict`（409 等价），保留原回执 |
| 协议版本 | `unsupported-schema-version` | `bridge_unsupported_version` |
| 跨身份/跨课 | `cross-tenant`、`cross-student-binding`、`cross-lesson` | `bridge_identity_mismatch` |
| 乱序/重复事件 | `stale-classroom-sequence`、`duplicate-event-id` | `bridge_stale_sequence` / 去重且无副作用 |
| 事件缺口 | `out-of-order-sequence-gap` | `bridge_out_of_order`（`retryable:true`，先对账） |
| 版本失配/过期 | `stale-scene-version`、`stale-course-version`、`stale-plan-version` | `bridge_version_mismatch`（不推进） |
| 绑定缺失 | `missing-binding-field`、`formal-submit-missing-correlation` | `bridge_binding_missing` |
| 必答 gate | `bypass-question-cannot-forward`、`gate-unlock-without-backend-permission`、`gate-unlock-missing-gate-id`、`gate-submit-without-backend-permission`、`gate-submit-missing-gate-id` | `bridge_gate_required` |
| 动作 gate | `formal-submit-not-in-prompt-actions` | `action_not_allowed` |
| Runtime 故障 | `runtime-unavailable` | `bridge_runtime_unavailable`（`retryable:true`，保留原版入口） |

## 2. 现有 API 真实错误/恢复样例

### 2.1 重复 `action_id` + 旧 `expected_version` → 回放（不是 409）

请求：`POST /api/lessons/les_1/turn`，body 与首次成功动作相同（如 `start` 或 `submit`）。

响应：HTTP 200 SSE，仅一条：

```json
{"type":"turn_completed","turn_id":"<原 turn_id>","seq":<新的会话单调序号>,"at_ms":1797550000000,"snapshot":{"lesson_id":"les_1","version":2,"prompt":{"kind":"continue","stage":"explain","actions":[{"id":"continue","label":"继续下一段","variant":"primary"},{"id":"rephrase","label":"换种讲法","variant":"secondary"},{"id":"skip","label":"跳过讲解，自己试","variant":"secondary"},{"id":"question","label":"问老师","variant":"ghost"}]}},"replayed":true}
```

- `snapshot.version` 不递增；`turn_id` 沿用原值；不出现 `turn_started`/`stream_*`/`prompt`/`error`。
- 对 `submit` 的回放不增加 `grader` 调用、不新增 `answer` 行（测试断言 `grader.calls == 1`、`answer COUNT == 1`）。

### 2.2 新 `action_id` + 过期 `expected_version` → 409

请求：`{type:"continue", action_id:"新UUID", expected_version:1}`（当前 `version=2`）。

响应：`409` JSON：

```json
{"error":{"code":"version_conflict","message":"页面不是最新状态，已为你刷新。","retryable":false},"snapshot":{"lesson_id":"les_1","version":2,"prompt":{"kind":"continue"}}}
```

处理：客户端用 `snapshot` 整体替换本地状态，丢弃待发动作，不重试该 `action_id`。

### 2.3 动作不在 `prompt.actions` → 400

`ContinuePrompt` 下发 `submit`（`actions=[continue,rephrase,skip,question]`）→ `400 {"error":{"code":"action_not_allowed","retryable":false}}`；状态/版本不变。同理，`start` 仅可在 `active && prompt==null && in_progress_turn_id==null` 时发送。

### 2.4 同课次有 turn 正在执行 → 409 `turn_in_progress`

- 同一 `action_id` 仍在 running：返回 `409 {code:"turn_in_progress", retryable:true, retry_after_ms:400}`；等待后用**同一 `action_id`** 重试，完成后得到回放。
- 另一 `action_id` 单飞冲突：同样 409；不得生成新的 `action_id` 绕过。
- `GET /state` 在 turn 执行中返回最近已提交快照 + `in_progress_turn_id != null`；轮询到 `null` 后以新快照对齐。

### 2.5 失败 turn 重试（现有套件覆盖）

- 失败 turn：SSE 出现 `error{code:"turn_failed", retryable:true}` 后仍有 `turn_completed`，`version/prompt/timeline` 不变；`turn_idempotency.status=2(failed)`。
- 同一 `action_id` 重试：
  - 版本/checkpoint 未推进 → 服务端重新执行，成功后 version+1，`turn_id` 沿用；
  - 版本已被其他动作推进或结算崩溃窗口 → 直接回放当前快照，不重复判题/写证据。
- 证据：`tests/test_api_bff.py::IdempotencyFailureApiTest`（`test_failed_turn_error_event_and_same_action_retry`、`test_failed_retry_after_version_advanced_replays`、`test_failed_commit_recovers_without_regrading`）与 `RecoverPracticeTest`。

### 2.6 断线/刷新恢复顺序

1. `GET /api/lessons/{id}/state` 对账（权威 `version/prompt/timeline/in_progress_turn_id`）。
2. 若 `in_progress_turn_id != null`：轮询等待至 `null`，期间禁用新动作。
3. 若动作结果未知：用原 `action_id`、原 `expected_version` 重发；completed → 回放；failed 未推进 → 重执行；已推进 → 回放当前快照。
4. 首轮 `start` 未完成：仅当 `active && prompt==null && in_progress_turn_id==null` 时复用原 `action_id` 重发，不得新建 `action_id`。
5. 对齐教学快照后再恢复课堂断点/浏览位置（独立存储），版本失配则 `revoke_binding` 并回退原版入口。

### 2.7 身份/鉴权拒绝（实测）

| 场景 | 响应 | 副作用 |
| --- | --- | --- |
| 未登录访问 `/state` | `401 unauthorized` | 无 |
| 第二学生访问第一学生 lesson（`/state` 或 `/turn`） | `404 lesson_not_found` | `turn_idempotency` 0 行、`lesson_session.version` 保持 1 |
| `Origin: https://evil.example` 的 POST | `403 forbidden` | 状态/版本不变 |

测试：`BridgeApiContractTest.test_cross_identity_unauth_and_origin_rejected`。
