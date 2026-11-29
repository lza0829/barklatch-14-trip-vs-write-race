from __future__ import annotations
from fastapi import APIRouter, HTTPException
from app.db import db
from app.services import contention
from app.services.common import row_to_dict, rows_to_list

router = APIRouter(tags=["对读屏"])


def _board_extra(conn, board_id: int) -> dict:
    snap = contention.writable_snapshot(conn, board_id)
    bucket = rows_to_list(conn.execute(
        "SELECT * FROM contention_log WHERE board_id=? ORDER BY id DESC LIMIT 10",
        (board_id,),
    ).fetchall())
    snap["争用桶近痕"] = bucket
    return snap


@router.get("/对读")
def align_snapshot():
    with db() as conn:
        boards = rows_to_list(conn.execute("SELECT * FROM boards ORDER BY id").fetchall())
        open_windows = rows_to_list(
            conn.execute("SELECT * FROM reset_windows WHERE status='开窗' ORDER BY id").fetchall()
        )
        open_miss = rows_to_list(
            conn.execute(
                "SELECT * FROM miss_ledgers WHERE status='待补' ORDER BY id"
            ).fetchall()
        )
        write_gaps = rows_to_list(
            conn.execute(
                "SELECT * FROM miss_ledgers WHERE status='待补' AND kind=? ORDER BY id",
                (contention.GAP_KIND_WRITE,),
            ).fetchall()
        )
        bucket = rows_to_list(
            conn.execute("SELECT * FROM contention_log ORDER BY id DESC LIMIT 20").fetchall()
        )
        cells = [_board_extra(conn, b["id"]) for b in boards]
        recent_feeds = rows_to_list(
            conn.execute("SELECT * FROM feed_ticks ORDER BY id DESC LIMIT 12").fetchall()
        )
        recent_writes = rows_to_list(
            conn.execute("SELECT * FROM write_attempts ORDER BY id DESC LIMIT 12").fetchall()
        )
        return {
            "板卡投影": boards,
            "可写格": cells,
            "开窗投影": open_windows,
            "待补漏喂": open_miss,
            "写成未扳缺口": write_gaps,
            "争用桶近痕": bucket,
            "近节拍": recent_feeds,
            "近写口": recent_writes,
        }


@router.get("/对读/板/{board_id}")
def align_board(board_id: int):
    with db() as conn:
        board = conn.execute("SELECT * FROM boards WHERE id=?", (board_id,)).fetchone()
        if board is None:
            raise HTTPException(404, "板不存在")
        win = row_to_dict(
            conn.execute(
                "SELECT * FROM reset_windows WHERE board_id=? ORDER BY id DESC LIMIT 1",
                (board_id,),
            ).fetchone()
        )
        miss = rows_to_list(
            conn.execute(
                "SELECT * FROM miss_ledgers WHERE board_id=? ORDER BY id DESC LIMIT 5",
                (board_id,),
            ).fetchall()
        )
        last_feed = row_to_dict(
            conn.execute(
                "SELECT * FROM feed_ticks WHERE board_id=? ORDER BY id DESC LIMIT 1",
                (board_id,),
            ).fetchone()
        )
        return {
            "板": row_to_dict(board),
            "可写格": contention.writable_snapshot(conn, board_id),
            "最近复位窗": win,
            "最近台账": miss,
            "最近节拍": last_feed,
        }
