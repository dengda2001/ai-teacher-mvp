"""运行时配置：.env 加载、组件模式选择、LLM 配置检查与敏感值脱敏。

只依赖标准库；不打印任何配置值（尤其是 API key）。
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Mapping

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ENV_PATH = REPO_ROOT / ".env"

ENV_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
SECRET_KEY_RE = re.compile(r"(?i)\bsk-[A-Za-z0-9_-]{6,}")
SECRET_ENV_NAMES = ("LLM_API_KEY", "OPENAI_API_KEY", "AIT_REPORT_TOKEN")

VALID_COMPONENT_MODES = ("auto", "llm", "dev")
_TRUTHY = {"1", "true", "yes", "on"}


class ComponentConfigError(RuntimeError):
    """组件选择/装配失败（需要显式报错退出，不静默回退）。"""


def parse_env_text(text: str) -> dict[str, str]:
    """解析 .env 文本；忽略空行/注释，支持可选的 export 前缀与引号。"""
    values: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].lstrip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if not key or not ENV_KEY_RE.match(key):
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        values[key] = value
    return values


def load_env_file(
    path: str | Path | None = None,
    *,
    environ: Mapping[str, str] | None = None,
) -> list[str]:
    """读取 .env 并写入环境变量；不覆盖已有环境变量，不记录值。

    返回实际写入的环境变量名列表（仅用于调试/测试，不含值）。
    """
    env_path = Path(path) if path is not None else Path(DEFAULT_ENV_PATH)
    target = os.environ if environ is None else environ
    try:
        text = env_path.read_text(encoding="utf-8")
    except OSError:
        return []
    loaded: list[str] = []
    for key, value in parse_env_text(text).items():
        if key in target:
            continue
        try:
            target[key] = value  # type: ignore[index]
        except TypeError:
            # 只读 Mapping 作为 environ 传入时跳过写入
            continue
        loaded.append(key)
    return loaded


def component_mode(
    *,
    override: str | None = None,
    env: Mapping[str, str] | None = None,
) -> str:
    """解析组件模式：显式 override > AIT_COMPONENTS > AIT_DEV_COMPONENTS > auto。"""
    environ = os.environ if env is None else env
    raw = override if override is not None else environ.get("AIT_COMPONENTS", "")
    mode = str(raw or "").strip().lower()
    if mode:
        if mode not in VALID_COMPONENT_MODES:
            raise ComponentConfigError(
                f"未知的组件模式 {mode!r}：请使用 AIT_COMPONENTS=auto|llm|dev"
            )
        return mode
    dev_flag = str(environ.get("AIT_DEV_COMPONENTS", "") or "").strip().lower()
    if dev_flag in _TRUTHY:
        return "dev"
    return "auto"


def llm_config_status(env: Mapping[str, str] | None = None) -> tuple[bool, list[str]]:
    """检查真实 LLM 配置是否完整；返回 (ready, 缺失项标签)。

    与 llm/openai_compat.py 一致：优先 LLM_*，回退 OPENAI_*。
    """
    environ = os.environ if env is None else env
    groups = (
        ("LLM_API_KEY/OPENAI_API_KEY", ("LLM_API_KEY", "OPENAI_API_KEY")),
        ("LLM_BASE_URL/OPENAI_BASE_URL", ("LLM_BASE_URL", "OPENAI_BASE_URL")),
        ("LLM_MODEL/OPENAI_MODEL", ("LLM_MODEL", "OPENAI_MODEL")),
    )
    missing: list[str] = []
    for label, names in groups:
        if not any(str(environ.get(name) or "").strip() for name in names):
            missing.append(label)
    return (not missing), missing


def llm_model_name(env: Mapping[str, str] | None = None) -> str | None:
    environ = os.environ if env is None else env
    for name in ("LLM_MODEL", "OPENAI_MODEL"):
        value = str(environ.get(name) or "").strip()
        if value:
            return value
    return None


def redact_secrets(value: Any, env: Mapping[str, str] | None = None) -> Any:
    """递归替换字符串中的 API key（用于日志/trace/错误消息）。"""
    environ = os.environ if env is None else env
    secrets = [
        str(environ.get(name) or "")
        for name in SECRET_ENV_NAMES
    ]
    secrets = [secret for secret in secrets if len(secret) >= 4]

    def _clean(text: str) -> str:
        out = text
        for secret in secrets:
            if secret in out:
                out = out.replace(secret, "[redacted]")
        out = SECRET_KEY_RE.sub("[redacted]", out)
        return out

    if isinstance(value, str):
        return _clean(value)
    if isinstance(value, dict):
        return {key: redact_secrets(item, environ) for key, item in value.items()}
    if isinstance(value, list):
        return [redact_secrets(item, environ) for item in value]
    if isinstance(value, tuple):
        return tuple(redact_secrets(item, environ) for item in value)
    return value
