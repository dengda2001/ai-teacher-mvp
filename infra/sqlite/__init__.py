"""SQLite repository adapters（T3a）。"""
from __future__ import annotations

from pathlib import Path

from .repos import SqliteStore, open_store

__all__ = ["SqliteStore", "open_store", "build_repos"]


def build_repos(db_path: str | Path = "data/ch23.sqlite"):
    """打开 SQLite 并返回 Repos；调用方持有 store 时可关闭连接。"""
    return open_store(db_path).repos
