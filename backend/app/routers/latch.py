from __future__ import annotations
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from app.db import db, tx_immediate
from app.services import contention
from app.services.common import row_to_dict, rows_to_list

router = APIRouter(tags=["复位闩"])


class TripIn(BaseModel):
    board_id: int
    reason: str = "超时未喂"


@router.get("/闩事件")
def list_latch_events(board_id: int | None = None):
    with db() as conn:
        if board_id is None:
            rows = conn.execute("SELECT * FROM latch_events ORDER BY id DESC LIMIT 120").fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM latch_events WHERE board_id=? ORDER BY id DESC LIMIT 120",
                (board_id,),
            ).fetchall()
        return rows_to_list(rows)


@router.post("/闩/扳闩")
def trip_latch(body: TripIn):
    with tx_immediate() as conn:
        try:
            result = contention.trip_latch(conn, body.board_id, body.reason)
        except contention.BoardNotFound:
            raise HTTPException(404, "板不存在")
        if result["http"] != 200:
            detail = result["detail"]
            raise HTTPException(result["http"], detail)
        latch = row_to_dict(
            conn.execute(
                "SELECT * FROM latch_events WHERE id=?", (result["latch_event_id"],)
            ).fetchone()
        )
        board = row_to_dict(
            conn.execute("SELECT * FROM boards WHERE id=?", (body.board_id,)).fetchone()
        )
        snapshot = contention.writable_snapshot(conn, body.board_id)
    return {
        "latch": latch,
        "board": board,
        "stamped": result["stamped"],
        "gap_count": result["gap_count"],
        "write_gap_id": result["write_gap_id"],
        "policy": result["policy"],
        "可写格": snapshot,
    }


@router.post("/闩/恢复")
def recover_latch(body: TripIn):
    with tx_immediate() as conn:
        try:
            result = contention.recover_latch(conn, body.board_id, body.reason)
        except contention.BoardNotFound:
            raise HTTPException(404, "板不存在")
        if result["http"] != 200:
            raise HTTPException(result["http"], result.get("detail", "恢复被拒"))
        board = row_to_dict(
            conn.execute("SELECT * FROM boards WHERE id=?", (body.board_id,)).fetchone()
        )
        snapshot = contention.writable_snapshot(conn, body.board_id)
    return {**board, "可写格": snapshot}
