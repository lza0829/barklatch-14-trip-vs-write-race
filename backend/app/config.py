from __future__ import annotations
import os
from pathlib import Path

PROJECT_NAME = "喂狗闩"


def _db_path() -> Path:
    p = Path(os.environ.get("BARKLATCH_DB", Path(__file__).resolve().parents[2] / "data" / "barklatch.db"))
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


# 兼容历史引用；运行时一律走 get_db_path()
DB_PATH = _db_path()


def get_db_path() -> Path:
    return _db_path()
