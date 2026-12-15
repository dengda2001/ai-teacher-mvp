"""兼容旧入口：完整图定义在 `runtime/teaching/graph.py`。"""
from __future__ import annotations

from .graph import GraphDeps, build_graph

__all__ = ["GraphDeps", "build_graph"]
