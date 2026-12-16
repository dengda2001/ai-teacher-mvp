# LLM 接入（OpenAI 兼容）

`llm/` 只依赖 OpenAI 兼容的 `chat/completions` 协议，不绑定厂家。DeepSeek 是当前先接入的配置示例。

## 环境变量

按优先级读取（**base URL 和 model 必填，不默认绑定厂家**）：

```text
LLM_API_KEY     → OPENAI_API_KEY
LLM_BASE_URL    → OPENAI_BASE_URL
LLM_MODEL       → OPENAI_MODEL
LLM_EXPLAIN_MAX_TOKENS   # 可选，explain 默认 4096；推理型模型需要更大预算
LLM_FEEDBACK_MAX_TOKENS  # 可选，feedback 默认 1024；避免 reasoning 占满正文预算
```

### DeepSeek

```bash
export LLM_API_KEY=sk-...
export LLM_BASE_URL=https://api.deepseek.com
export LLM_MODEL=deepseek-chat
```

### OpenAI

```bash
export LLM_API_KEY=sk-...
export LLM_BASE_URL=https://api.openai.com/v1
export LLM_MODEL=gpt-4o-mini
```

其他兼容 OpenAI `/chat/completions` 的服务同理：改 `LLM_BASE_URL` + `LLM_MODEL` 即可。

## 代码装配

```python
from llm import build_llm_components
from runtime.teaching.graph import GraphDeps, build_graph

components = build_llm_components()
graph = build_graph(
    GraphDeps(
        repos=repos,
        ctx=ctx,
        teacher=components.teacher,
        grader=components.grader,
        planner=components.planner,
    )
)
```

- `LLMTeacher`：explain / followup / feedback，读取 `prompts/`
- `LLMPlanner`：把 KP 拆成 1–4 段
- `LLMGrader`：numeric 规则判分 + short_text LLM judge
- `LLMGateway`：Observe（trace/token）→ Reliability（重试一次/fallback）→ Provider
- 流式：`gateway.stream()` 逐段 yield；`explain_kp` / `followup_agent` 转 `explain_chunk` / `followup_chunk`

## 注意

- 代码不会自动读取 `.env`；请用 shell export 或加载环境后再启动。
- 客户端/日志不要打印 `LLM_API_KEY`。
- 真实学生数据前需要脱敏/DPIA；trace 不要存原始学生隐私。
- 模型不可用/超时时：explain 走模板 fallback，planner 走确定性分组，grader 返回 `needs_judge`。
- 推理型模型（如返回 `reasoning_content` 的模型）会先消耗 token 做推理；若 `finish_reason=length` 且正文为空，provider 会显式报错而不是静默返回空串。可提高 `LLM_EXPLAIN_MAX_TOKENS`（如 4096/8192），或改用非推理模型（如 `deepseek-chat`）。
