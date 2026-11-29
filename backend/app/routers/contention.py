from __future__ import annotations
from fastapi import APIRouter
from app.db import db
from app.services.common import rows_to_list

router = APIRouter(tags=["争用桶"])


@router.get("/争用桶")
def list_contention(board_id: int | None = None, outcome: str | None = None):
    """扳写争用裁决留痕。outcome 区分两臂结论，不记双成。"""
    with db() as conn:
        sql = "SELECT * FROM contention_log WHERE 1=1"
        args: list = []
        if board_id is not None:
            sql += " AND board_id=?"
            args.append(board_id)
        if outcome is not None:
            sql += " AND outcome=?"
            args.append(outcome)
        sql += " ORDER BY id DESC LIMIT 200"
        return rows_to_list(conn.execute(sql, args).fetchall())


@router.get("/争用桶/汇总")
def contention_summary(board_id: int | None = None):
    with db() as conn:
        where = ""
        args: list = []
        if board_id is not None:
            where = "WHERE board_id=?"
            args.append(board_id)
        rows = conn.execute(
            f"SELECT outcome, COUNT(*) AS c FROM contention_log {where} GROUP BY outcome",
            args,
        ).fetchall()
        summary = {r["outcome"]: r["c"] for r in rows}
        # 双成自检：一笔写 attempt 最多带一个 contention_outcome，多态即双记账
        double = conn.execute(
            """
            SELECT COUNT(*) AS c FROM (
              SELECT w.id
              FROM write_attempts w
              WHERE w.contention_outcome IS NOT NULL
                AND (? IS NULL OR w.board_id=?)
              GROUP BY w.id
              HAVING COUNT(DISTINCT w.contention_outcome) > 1
            )
            """,
            (board_id, board_id),
        ).fetchone()["c"]
        return {
            "by_outcome": summary,
            "double_booked_count": double,
        }
