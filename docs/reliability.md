# T8 可靠性演练（reliability drills）

三类可靠性演练：**kill→resume（杀进程→恢复）**、**LLM timeout→fallback（模型超时→降级）**、**cost cap（人民币成本上限）**。实现位于 `scripts/reliability_drills.py`，测试位于 `tests/test_reliability_drills.py`。

## 3 个数字（2026-12-21 样例运行）

| 演练 | 结果数字 |
|---|---|
| kill（课中杀进程→恢复） | resume 成功 **1/1**；重启后完整保留 `version=2`、`timeline=1` 条；恢复续跑 **3153 ms**；续跑成功（version `2→3`，timeline `1→2` 条） |
| timeout（超时→降级） | fallback 成功 **4/4**（planner+explain+grader+hint）；**0** unhandled errors（未处理错误）；每次调用重试 1 次；wall **709.9 ms** |
| cost_cap（人民币成本上限） | cap **¥0.0100**；放行 **3** 次调用；spent **¥0.0120**；**第 4 次**被拦截；触顶后 fallback OK |

> 耗时随机器/负载变化；上表是 2026-12-21 本机一次样例运行（脚本输出的 `--json-out` 汇总为准）。

## 如何运行

```bash
# 运行全部 3 个演练（全部通过才退出 0）
.venv/bin/python scripts/reliability_drills.py

# 只跑其中一个
.venv/bin/python scripts/reliability_drills.py --only kill
.venv/bin/python scripts/reliability_drills.py --only timeout
.venv/bin/python scripts/reliability_drills.py --only cost_cap

# 写出机器可读汇总（含每个演练的指标与 trace 证据）
.venv/bin/python scripts/reliability_drills.py --json-out /tmp/reliability.json

# 测试
.venv/bin/python -m unittest -v tests.test_reliability_drills
```

- 不需要 API key、不访问网络；所有 DB（数据库）/trace（链路追踪）文件都建在临时目录并在结束时删除。
- 不修改 `data/` 或仓库根 `trace.jsonl`；dev server 子进程强制 `--components dev`。
- 脚本不会打印 `.env` 中的密钥（服务端只加载 `.env`，本演练不读取其值）。

## 演练 1：mid-lesson kill → resume（课中杀进程→恢复）

**做了什么**

1. 用临时 SQLite 启动真实 API 子进程：
   `python -m api.server --host 127.0.0.1 --port <free> --db <temp.sqlite> --dev-credits 10 --components dev --trace-path <temp>`。
2. `POST /api/auth/dev-login` 拿签名 cookie（`httpOnly`）；`POST /api/lessons` 开课（`version=1`）；发送 `start` turn 并消费 SSE（Server-Sent Events，服务器推送事件）直到 `turn_completed`，到达第一个 `continue` prompt（提示）。
3. 记录 `lesson_id`、`version`、prompt（`prompt_id`/`kind`/动作列表）、timeline（时间线）最后一条文本。
4. `proc.kill()`（POSIX 上即 SIGKILL）立即杀掉子进程并 `wait()` 确认进程已消失。
5. 用**同一个临时 DB**、新空闲端口重启子进程（默认 session secret 稳定；cookie 按 host 不按端口，因此直接复用旧 cookie，不重新登录）。
6. `GET /api/lessons/{id}/state`：断言 `lesson_id`、`version`、`prompt`、`timeline` 与杀进程前**完全一致**，`in_progress_turn_id=null`。
7. 发送合法续跑 action（`continue`）：断言 SSE 收到 `turn_completed`、无 `error` 事件、`version+1`、prompt 更新、timeline 增长。

**证明了什么**

- 已提交的 prompt/checkpoint（检查点）通过 SQLite（`SqliteSaver` per-lesson thread，每课独立线程）与 DB 快照/日志持久化，进程被 SIGKILL 后不丢。
- 会话 cookie 在重启后仍有效（默认 secret 稳定）。
- 新进程能从持久化的 interrupt（中断）状态真正续跑下一轮，而不是重新开课或从头上图。

**2026-12-21 样例运行**

- 结果数字：`resume 成功 1/1，保留 version=2、timeline=1 条，恢复续跑 3153 ms，续跑 OK（v2→v3，timeline→2 条）`
- 拆解：重启就绪 `2949.7 ms`、state 恢复读取 `17.8 ms`、续跑 turn `127.0 ms`、kill→续跑完成总恢复 `3153.5 ms`；整个演练 wall `6154.4 ms`（含首次启动子进程与首轮 turn）。

## 演练 2：LLM timeout → fallback（模型超时→降级）

**做了什么**

- 使用 fake（假）provider：`complete()` 和 `stream()` 都抛 `LLMError("timeout", retryable=True)`；通过 `build_llm_components(provider=..., max_retries=1, retry_delay_s=0, trace_sink=...)` 装配真实 `LLMGateway` / `LLMTeacher` / `LLMPlanner` / `LLMGrader`。
- 临时 seed（种子）数据库 + 初始课时，用 API `start` turn 走完整图：
  - planner（规划器）超时 → `explain_plan` 捕获异常 → 确定性 fallback segments（分段）：从 checkpoint 读出 `explain_segments`，断言 goal 为确定性文案且覆盖全部 7/7 blocks（内容块）；
  - explain（讲解）超时 → 确定性模板文本（「我们先梳理 … 的定义、关键公式和解题步骤…」），SSE 正常结束并产出 `continue` prompt，无 `error` 事件；
  - grader（判分器）对真实 `short_text`（短文本）练习题调用 → `needs_judge`（待人工判定）`verdict=2`，detail 含 `judge 失败：timeout`；
  - hint（提示）经 `generate_hint` 调用真实 `LLMTeacher.hint` → 超时后返回确定性 `fallback_hint`；
- 汇总 trace（链路追踪）：8 条 `llm_call` 错误事件（`explain_plan` 2、`explain` 2、`judge` 2、`hint` 2，均 `retryable=true`、`error=timeout`），无成功 LLM 调用；provider 总调用 `complete=6, stream=2`。

**证明了什么**

- 节点级降级兜底覆盖 planner/explain/grader/hint；LLM 全部超时也不会 500 或崩图，图仍推进到下一个 prompt。
- gateway 对 retryable（可重试）错误重试 1 次（共 2 次尝试）后向调用方抛 `LLMError`，由节点确定性降级。
- trace 中保留了失败证据且 `unhandled_errors=0`。

**2026-12-21 样例运行**

- 结果数字：`fallback 成功 4/4（planner+explain+grader+hint），0 unhandled errors，retries=1（每次 2 次尝试），wall 709.9 ms`
- 其他指标：checkpoint 中确定性 segments `4` 段、覆盖 `7/7` blocks；grader verdict `2`（needs_judge）。

## 演练 3：cost cap（人民币成本上限）

**做了什么**

1. **直接网关路径**：fake provider 每次返回 `LLMUsage.cost_rmb=0.004`，`LLMGateway(max_cost_rmb=0.01)` 连续 `complete()`：
   - 前 3 次放行（`spent` `0.012`，`remaining` 夹到 `0`）；
   - 第 4 次在调用 provider 前抛 `LLMError("LLM cost cap exceeded", retryable=False)`，provider 调用数停在 3；
   - trace 记录 `cost_cap_exceeded`（`spent_rmb=0.012`、`cap_rmb=0.01`、`mode/purpose/trace_id/provider`）；随后 `stream()` 同样被拦截且 provider 未被调用。
2. **环境变量路径**：用 `patch.dict` 临时设置 `LLM_MAX_COST_RMB=0.004`（不污染真实环境，结束后恢复）→ `build_llm_components(provider=...)` 生效：第一次 `Teacher.hint` 成功并花完预算，第二次抛不可重试错误且 provider 不再调用；`generate_hint` 随后返回确定性 `fallback_hint`。
3. **API 集成降级**：临时 DB 上以 `max_cost_rmb=0.004` 启动 API：planner 成功返回合法 JSON 分段（从 checkpoint 确认是 LLM 分段）并花完预算；随后 explain 的 stream 被 cap 拦截 → 确定性模板讲解，turn 正常完成（无 500、无 `error` 事件）；grader 被拦截返回 `needs_judge`（detail 含 `cost cap exceeded`）；hint 被拦截返回确定性提示；`cost_cap_exceeded` 事件用途依次为 `explain`、`judge`、`hint`。

**证明了什么**

- 成本上限按人民币累计、在每次 provider 调用前检查，触顶后 provider 调用数不再增长、错误不可重试。
- 环境变量配置路径有效，测试用 `patch.dict` 安全恢复。
- 触顶后教学链路仍通过确定性 fallback 完成（explain/hint/grader 不崩、不 500）。

**2026-12-21 样例运行**

- 结果数字：`cap ¥0.0100，放行 3 次，spent ¥0.0120，第 4 次被拦截，fallback OK`
- 其他指标：provider `complete=3, stream=0`；`remaining=0`；env 覆盖演练 cap `¥0.0040`（1 次 hint 成功、第 2 次被拦截）；API 集成 planner 成功后 explain/grader/hint 全部触顶降级，provider 总调用停在 `complete=1, stream=0`；本次演练 wall `517.2 ms`。

## 测试

`tests/test_reliability_drills.py` 包含 5 个测试：

- timeout 演练：断言 4/4 降级、0 未处理错误、重试 1 次、trace 计数、grader/hint/planner 证据；
- cost_cap 演练：断言 ¥0.0100 放行 3 次/第 4 次拦截、spent ¥0.0120、trace `cost_cap_exceeded`、env 路径恢复、API 降级；
- kill 演练：真实子进程 SIGKILL→同 DB 换端口重启→旧 cookie 复用→state 保留→续跑（单次约 6–8 秒）；
- CLI：`--only cost_cap --json-out` 只跑选中演练并写 JSON、退出码 0；
- CLI 失败路径：注入异常时退出码 1、JSON `ok=false` 并包含错误信息。

## 局限性与边界

- **kill 时机**：演练在 turn 已提交 prompt/checkpoint 后杀进程，不模拟「turn 执行到一半被 SIGKILL」的崩溃窗口；客户端中途断连由 `tests/test_api_live.py` 覆盖，未提交 turn 的幂等/恢复窗口由 `tests/test_api_bff.py` 覆盖。
- **timeout 是模拟的**：fake provider 直接抛 `LLMError("timeout", retryable=True)`，不是真实网络 timeout；`retry_delay_s=0`，不测量真实 DeepSeek 延迟/退避；真实 HTTP 层超时异常由 `tests/test_llm.py` 的 provider 测试覆盖。
- **cost cap 略可能超支**：限制是**调用前**检查，因此最多超出一个调用的成本（本演练 cap ¥0.01、实际花 ¥0.012，超出 ¥0.002）；`remaining_cost_rmb` 夹到 0；`cost_rmb` 未知（None）的调用不累计；累计值保存在进程内 gateway 实例中，重启后归零，不跨进程共享。
- **端口与 cookie**：kill 演练重启使用新的临时端口，依赖 cookie 按 host（`127.0.0.1`）而非端口匹配；若环境变量 `AIT_SESSION_SECRET` 本身在两次启动间变化，旧 cookie 会失效（演练沿用同一环境）。
- **计时**：所有 wall/恢复耗时依赖机器与并发负载，仅作参考量级；样例日期为 2026-12-21。
- **清理**：临时 DB/trace/子进程均在 `finally` 中清理；仓库跟踪文件不应出现改动（`data/`、`trace.jsonl` 不变）。
