from __future__ import annotations
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from app.db import db, tx_immediate
from app.services import contention, faults
from app.services.common import rows_to_list

router = APIRouter(tags=["业务写口"])


class WriteIn(BaseModel):
    board_id: int
    payload: str = Field(min_length=1, max_length=200)


@router.get("/写口")
def list_writes(board_id: int | None = None):
    with db() as conn:
        if board_id is None:
            rows = conn.execute("SELECT * FROM write_attempts ORDER BY id DESC LIMIT 120").fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM write_attempts WHERE board_id=? ORDER BY id DESC LIMIT 120",
                (board_id,),
            ).fetchall()
        return rows_to_list(rows)


@router.get("/可写格/{board_id}")
def writable_cell(board_id: int):
    """可写格旁读：任意时刻可重放，与试写裁决同条件。"""
    with db() as conn:
        try:
            return contention.writable_snapshot(conn, board_id)
        except contention.BoardNotFound:
            raise HTTPException(404, "板不存在")


@router.post("/写口/试写")
def try_write(body: WriteIn):
    with tx_immediate() as conn:
        try:
            outcome = contention.try_write(conn, body.board_id, body.payload)
        except contention.BoardNotFound:
            raise HTTPException(404, "板不存在")
        if faults.FAIL_AFTER_LOCK.get("write"):
            # 锁内、拒/成回执落库之后、提交之前抛错 → 整笔回滚
            raise RuntimeError("fault injection: write after lock")
        result = outcome
    if result["http"] != 200:
        raise HTTPException(result["http"], result["detail"])
    return result["attempt"]
