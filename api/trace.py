"""LLM trace JSONL 写入与读取（线程安全、脱敏、带时间戳）。"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from pathlib import Path
from typing import Any, Mapping

from .config import REPO_ROOT, redact_secrets

logger = logging.getLogger("ait.trace")

_WRITE_LOCK = threading.Lock()


def resolve_trace_path(
    trace_path: str | Path | None = None,
    env: Mapping[str, str] | None = None,
) -> Path:
    """确定 trace 文件路径：显式参数 > AIT_TRACE_PATH > 仓库根 trace.jsonl。"""
    if trace_path is not None and str(trace_path).strip():
        return Path(trace_path)
    environ = os.environ if env is None else env
    env_path = str(environ.get("AIT_TRACE_PATH") or "").strip()
    if env_path:
        return Path(env_path)
    return REPO_ROOT / "trace.jsonl"


class JsonlTraceSink:
    """可传给 LLMGateway(trace_sink=...) 的 JSONL 追加写入器。

    - 每条事件追加 `ts`（epoch 秒）；llm_call 统一补 `cost_rmb`（人民币，未知为 null）。
    - 写入前替换 API key 等敏感值，不记录 prompt 原文（只保留 gateway 的 prompt_hash）。
    - 用进程内锁串行化追加；I/O 失败只告警，不影响教学 turn。
    """

    def __init__(
        self,
        path: str | Path,
        *,
        env: Mapping[str, str] | None = None,
    ) -> None:
        self.path = Path(path)
        self._env = env

    def _record(self, event: Mapping[str, Any]) -> dict[str, Any]:
        record = dict(event)
        record.setdefault("ts", time.time())
        if record.get("type") == "llm_call":
            record.setdefault("cost_rmb", None)
        cleaned = redact_secrets(record, self._env)
        return cleaned if isinstance(cleaned, dict) else record

    def __call__(self, event: dict[str, Any]) -> None:
        record = self._record(event)
        line = (
            json.dumps(record, ensure_ascii=False, separators=(",", ":"), default=str)
            + "\n"
        )
        try:
            with _WRITE_LOCK:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with open(self.path, "a", encoding="utf-8") as fh:
                    fh.write(line)
        except OSError as exc:
            logger.warning("写入 trace 失败（%s）：%s", self.path, type(exc).__name__)


def read_trace_events(path: str | Path, limit: int = 50) -> list[dict[str, Any]]:
    """读取 trace JSONL 最后 limit 条合法对象，保持文件顺序。"""
    if limit <= 0:
        return []
    trace_file = Path(path)
    try:
        with _WRITE_LOCK:
            if not trace_file.exists():
                return []
            lines = trace_file.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out: list[dict[str, Any]] = []
    for line in lines[-limit:]:
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            out.append(value)
    return out
