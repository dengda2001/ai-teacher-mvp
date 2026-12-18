"""API/BFF 适配层（M1a）。

按 docs/frontend-api.md 与 docs/frontend-contract/types.ts 输出规范化视图模型；
图状态、checkpoint、幂等与 timeline 持久化由本包编排。
"""
from __future__ import annotations

__all__ = ["create_app"]


def create_app(*args, **kwargs):
    from .app import create_app as _create_app

    return _create_app(*args, **kwargs)
