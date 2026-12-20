"""DeepSeek V4.1 Flash（deepseek-flash）人民币（RMB/CNY）计费。"""
from __future__ import annotations

import os
import re
from datetime import datetime, timezone
from typing import Mapping

PRICING_SOURCE_URL = "https://api-docs.deepseek.com/quick_start/pricing/"
PRICING_RETRIEVED_AT = "2026-12-21"
PRICING_CURRENCY = "CNY"  # 人民币（RMB）

# 官方价格：人民币（CNY/RMB）/ 1M tokens。
# 来源：https://api-docs.deepseek.com/quick_start/pricing/ （retrieved 2026-12-21）
PRICE_TABLE_RMB_PER_1M: dict[str, dict[str, dict[str, float]]] = {
    "deepseek-flash": {
        "off_peak": {
            "cache_hit_input": 0.02,
            "cache_miss_input": 1.0,
            "output": 4.0,
        },
        "peak": {
            "cache_hit_input": 0.04,
            "cache_miss_input": 2.0,
            "output": 8.0,
        },
    },
}

CANONICAL_DEEPSEEK_FLASH = "deepseek-flash"

# 显式模型别名 + snapshot 风格名称（如 deepseek-v4.1-flash-1214）。
_MODEL_ALIASES: dict[str, str] = {
    "deepseek-flash": CANONICAL_DEEPSEEK_FLASH,
    "deepseek-v4.1-flash": CANONICAL_DEEPSEEK_FLASH,
    "deepseek-v4-flash": CANONICAL_DEEPSEEK_FLASH,
    "deepseek-v4.1-flash-1214": CANONICAL_DEEPSEEK_FLASH,
    "deepseek-v4-flash-1214": CANONICAL_DEEPSEEK_FLASH,
}
_FLASH_SNAPSHOT_RE = re.compile(r"^deepseek-(?:v4(?:\.1)?-)?flash(?:-\d{4,8})?$")

# Peak：UTC 周一至周五 01:00–04:00 与 06:00–10:00
# （北京时间 09:00–12:00 与 14:00–18:00）。不建模中国法定节假日。
_PEAK_UTC_HOUR_RANGES = ((1, 4), (6, 10))
_OFF_PEAK = "off_peak"
_PEAK = "peak"


def canonical_model(model: str | None) -> str | None:
    """把模型名/别名归一化为价格表中的规范名；未知返回 None。"""
    if not model:
        return None
    name = str(model).strip().lower()
    if not name:
        return None
    if "/" in name:
        name = name.rsplit("/", 1)[-1]
    if name in _MODEL_ALIASES:
        return _MODEL_ALIASES[name]
    if _FLASH_SNAPSHOT_RE.match(name):
        return CANONICAL_DEEPSEEK_FLASH
    return None


def _env_period(env: Mapping[str, str] | None) -> str | None:
    environ = os.environ if env is None else env
    raw = str(environ.get("LLM_PRICE_PERIOD") or "").strip().lower().replace("-", "_")
    if raw == "peak":
        return _PEAK
    if raw in ("off_peak", "offpeak"):
        return _OFF_PEAK
    return None


def _as_utc(at_utc: datetime | None) -> datetime:
    if at_utc is None:
        return datetime.now(timezone.utc)
    if at_utc.tzinfo is None:
        return at_utc.replace(tzinfo=timezone.utc)
    return at_utc.astimezone(timezone.utc)


def price_period(
    at_utc: datetime | None = None,
    *,
    env: Mapping[str, str] | None = None,
) -> str:
    """返回 `peak` 或 `off_peak`；`LLM_PRICE_PERIOD` 可强制覆盖（默认 auto）。"""
    override = _env_period(env)
    if override is not None:
        return override
    dt = _as_utc(at_utc)
    if dt.weekday() >= 5:
        return _OFF_PEAK
    for start_hour, end_hour in _PEAK_UTC_HOUR_RANGES:
        if start_hour <= dt.hour < end_hour:
            return _PEAK
    return _OFF_PEAK


def is_peak(
    at_utc: datetime | None = None,
    *,
    env: Mapping[str, str] | None = None,
) -> bool:
    return price_period(at_utc, env=env) == _PEAK


def _non_negative_int(value: object) -> int:
    try:
        number = int(value or 0)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0
    return max(0, number)


def _input_split(
    prompt_tokens: int,
    cache_hit_tokens: int | None,
    cache_miss_tokens: int | None,
) -> tuple[int, int]:
    """把 prompt tokens 拆成 (cache_hit, cache_miss)，字段缺省时按 miss 计。"""
    hit = None if cache_hit_tokens is None else _non_negative_int(cache_hit_tokens)
    miss = None if cache_miss_tokens is None else _non_negative_int(cache_miss_tokens)
    if hit is None and miss is None:
        return 0, prompt_tokens
    if hit is None:
        assert miss is not None
        miss = min(miss, prompt_tokens)
        return prompt_tokens - miss, miss
    if miss is None:
        hit = min(hit, prompt_tokens)
        return hit, prompt_tokens - hit
    if hit + miss < prompt_tokens:
        miss = prompt_tokens - hit
    elif hit + miss > prompt_tokens:
        hit = min(hit, prompt_tokens)
        miss = prompt_tokens - hit
    return hit, miss


def compute_cost_rmb(
    model: str | None,
    prompt_tokens: int,
    completion_tokens: int,
    cache_hit_tokens: int | None = None,
    cache_miss_tokens: int | None = None,
    at_utc: datetime | None = None,
    *,
    env: Mapping[str, str] | None = None,
) -> float | None:
    """按 DeepSeek 人民币价格计算一次调用成本（单位 RMB）；未知模型返回 None。"""
    canonical = canonical_model(model)
    if canonical is None:
        return None
    prices = PRICE_TABLE_RMB_PER_1M[canonical][price_period(at_utc, env=env)]
    prompt = _non_negative_int(prompt_tokens)
    completion = _non_negative_int(completion_tokens)
    hit, miss = _input_split(prompt, cache_hit_tokens, cache_miss_tokens)
    cost = (
        hit * prices["cache_hit_input"]
        + miss * prices["cache_miss_input"]
        + completion * prices["output"]
    ) / 1_000_000.0
    return round(cost, 12)
