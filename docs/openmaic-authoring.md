# OpenMAIC 批量制作、审核与发布（MAIC-08）

> 实现日期：2026-12-28。依赖 [MAIC-03 场景契约](openmaic-scene-contract.md) 与 [MAIC-04 课堂网关](openmaic-classroom.md)。实现：`app/openmaic_authoring.py`；测试：`tests/test_openmaic_authoring.py`、`tests/test_openmaic_scenes.py`。

## 1. 教师 CLI

入口为 `python -m app.openmaic_authoring <db> <command>`，预算单位是整数微元（micro-CNY）。章节 JSON 是 `{chapter: [KPInput, ...]}`，每个 KPInput 继续遵守 MAIC-03 的 source/segment/schema 契约。

```bash
# 创建整书草稿 revision，并展开 chapter/KP/segment jobs
python -m app.openmaic_authoring authoring.sqlite submit <book> chapters.json <budget_micro_cny>

# 使用已配置的 authoring slot 领取、生成并输出 preview 摘要
python -m app.openmaic_authoring authoring.sqlite work <revision>

# 查看审核前 blockers、jobs、成本和导出 hash
python -m app.openmaic_authoring authoring.sqlite preview <revision>

# 教师审核（comment 必填；reject 记录驳回原因）
python -m app.openmaic_authoring authoring.sqlite approve <revision> <actor> "教材保真且互动可操作"
python -m app.openmaic_authoring authoring.sqlite reject <revision> <actor> "补充来源或修正 segment"

# 只对指定 job key 局部重生成，或默认重生成所有未完成片段
python -m app.openmaic_authoring authoring.sqlite regenerate <revision> <budget_micro_cny> [job_key ...]

# 原子切换发布指针，或恢复上一安全发布版本
python -m app.openmaic_authoring authoring.sqlite publish <revision>
python -m app.openmaic_authoring authoring.sqlite published <book>
python -m app.openmaic_authoring authoring.sqlite rollback <book>

# 仅 draft 可取消
python -m app.openmaic_authoring authoring.sqlite cancel <revision>
```

`work` 需要服务端配置 slot，环境变量为 `MAIC_AUTHORING_API_KEY`、`MAIC_AUTHORING_BASE_URL`、`MAIC_AUTHORING_MODEL`、`MAIC_AUTHORING_INPUT_RATE`、`MAIC_AUTHORING_OUTPUT_RATE`。配置缺失或费率非法会明确停止；不会猜测 provider/model，也不会向浏览器暴露 key。

## 2. 队列、版本与审核门

- `revision` 状态为 `draft → review → approved → published`，旧版本可进入 `rolled_back`；job 状态包括 queued/running/retryable/failed/cancelled/done。
- job 唯一键包含 revision 与 chapter/KP/segment scope；重复 submit 返回原 revision，不重复扣预算或覆盖审核版本。worker 使用 lease/heartbeat，租约过期可重领，重试次数有限且退避。
- 每次 provider 调用记录 slot、model、预估/实际 token、成本、耗时和稳定错误类别；密钥和完整敏感 prompt 不入事件/共享计划。usage 缺失、model 变化、预算超限或 reservation 超限会阻止继续。
- `preview` 重新执行 schema、来源、KP/segment 覆盖、动作序列、idempotency key、成本账本和 contract 检查；任何 blocker 都阻止 approve/publish。
- 审核必须提供 actor 与 comment。approve 只接受无 blocker 的 `review` revision；reject 保留候选和驳回意见。publish 只接受新 approved revision，事务内切换 `live(book)` 指针；rollback 只恢复上一 approved 且无 blocker 版本。
- 局部 regenerate 继承父 revision 中已完成且未选中的 segment，只替换目标 segment，形成新 revision；已审核的其他 segment 不被覆盖。

## 3. 验收证据（MAIC-08）

- 详细命令：`.venv/bin/python -m unittest -v tests.test_openmaic_authoring tests.test_openmaic_scenes`，9 项通过。
- 全 OpenMAIC 命令：`PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m unittest discover -s tests -p 'test_openmaic*.py'`，41 项通过。
- 已实测：两本课程隔离、重复提交幂等、租约恢复/取消、预算与 slot 限制、usage 缺失停机、provider 失败退避、审核 blocker、局部重生成保留其他 segment、原子发布指针与回退、MAIC-03 计划校验和失败回退。
- 未实测：真实 provider/API key、真实 LLM 生成质量、教师浏览器 UI、桌面/移动页面和生产多 worker 部署；本记录不将 fake provider 或本地 CLI 流程报告为真实外部服务通过。
