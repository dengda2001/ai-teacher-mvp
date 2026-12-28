# MAIC-02 验证记录

## 命令与结果

```bash
# 定向契约测试（fixture 信封/拒绝矩阵 + 现有 API 权威链）
.venv/bin/python -m unittest -v tests.test_openmaic_bridge_contract
# Ran 5 tests in 1.001s — OK

# 后端全量单元测试（临时 DB，不访问网络，不读写 data/）
.venv/bin/python -m unittest discover -s tests
# Ran 550 tests in 64.750s — OK
```

> 2026-12-28 本机执行结果；全量测试中的 `ResourceWarning` 为既有测试未关闭连接/HTTPError 的既有提示，不影响结果（本次全量通过）。未运行前端 lint/build：本任务未修改前端文件。

## 验收对照

| 验收标准（prd.md） | 证据 |
| --- | --- |
| 契约能回答每个命令的来源、目标、版本、权限、幂等和回执 | `docs/openmaic-bridge-contract.md` 第 2–4 节；`fixtures/command-*.json`（5 类命令）与 `fixtures/receipt-duplicate.json`；`ContractFixtureTest.test_valid_command_and_event_fixtures`、`test_receipt_and_submit_mapping_fixtures` |
| 乱序、重复、过期和跨课事件均有拒绝/失效规则 | 第 6、8 节；`fixtures/rejection-matrix.json` 21 例；`ContractFixtureTest.test_rejection_matrix`；`BridgeApiContractTest.test_cross_identity_unauth_and_origin_rejected` |
| 断线恢复不重复扣费、判题或写学习证据；权威状态可重建 | 第 7 节；`BridgeApiContractTest.test_full_flow_gate_version_replay_and_state_reconciliation`（重复开课不扣费、重复 submit 回放不重判/不新增 answer、GET /state 与终帧快照一致）；`docs/frontend-api.md` §2.3/§6.6 与既有 `IdempotencyFailureApiTest`/`RecoverPracticeTest` |

## implement.md 清单对照

- [x] 盘点 `/api/lessons`、`/turn` SSE、`/state` 的现有请求/响应和权威字段 → `research/field-contract.md` §1。
- [x] 对齐 `frontend/src/api/contract.ts` 的 `action_id`、`expected_version` 与后端 `actions` gate → 契约第 4.3、6.1、8 节；测试中的 gate/version 断言。
- [x] 写出 lesson→KP/segment→version→scene/action 映射与版本失效规则 → 契约第 2 节 BR-V1..V6。
- [x] 定义播放、互动、追问、语音、白板、回放、判题门槛相关双向命令/事件、鉴权和幂等字段 → 契约第 3–6 节；对应 13 类事件 fixture。
- [x] 写出一次完整流示例 → `research/flow-example.md` 与 `BridgeApiContractTest` 真实链（start → continue×2 → skip → hint → submit → replay/state 对账）。
- [x] 为重复、乱序、过期、断线、恢复和跨身份事件设计可执行验证及证据 → `test_openmaic_bridge_contract.py` + `rejection-matrix.json` + `research/error-recovery.md`。
- [x] 与 01 对齐 Runtime 能力；未验证 SDK 不进入契约硬依赖 → 契约第 9 节（`copyCourse` 501、speech MISSING_PROVIDER、未验证项标注）。

## 停止条件检查

未出现无法确定教学权威、版本绑定或恢复幂等的情况；未出现跨用户/跨课程事件污染；未修改 LangGraph 教学决策。
