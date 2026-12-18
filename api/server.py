"""可运行入口：python -m api.server --port 8100（或 uvicorn api.app:create_app --factory）。"""
from __future__ import annotations

import argparse
import os
import sqlite3
import time

import uvicorn

from .app import create_app


def _ensure_dev_credits(db_path: str, *, student_id: int = 2, credits: int = 10) -> bool:
    """开发入口兜底：demo 学生从未有过课时流水时发一笔初始课时（幂等）。"""
    if credits <= 0:
        return False
    conn = sqlite3.connect(db_path)
    try:
        count = int(
            conn.execute(
                "SELECT COUNT(*) FROM credit_txn WHERE student_id=?",
                (student_id,),
            ).fetchone()[0]
        )
        if count > 0:
            return False
        now = int(time.time() * 1000)
        conn.execute(
            "INSERT INTO credit_txn(tenant_id,student_id,delta,reason,amount_cents,"
            "method,note,created_at) VALUES (1,?,?,1,0,1,'dev server seed',?)",
            (student_id, int(credits), now),
        )
        conn.commit()
        return True
    finally:
        conn.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="AI Teacher M1a API/BFF server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=int(os.environ.get("BE_PORT", "8100")))
    parser.add_argument("--db", default=os.environ.get("AIT_DB_PATH", "data/ch23.sqlite"))
    parser.add_argument("--no-auto-seed", action="store_true")
    parser.add_argument(
        "--dev-credits",
        type=int,
        default=int(os.environ.get("AIT_DEV_CREDITS", "10")),
        help="demo 学生无任何课时流水时发放的初始课时（0 关闭）",
    )
    args = parser.parse_args(argv)
    app = create_app(args.db, auto_seed=not args.no_auto_seed)
    if not args.no_auto_seed:
        _ensure_dev_credits(args.db, credits=args.dev_credits)
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
