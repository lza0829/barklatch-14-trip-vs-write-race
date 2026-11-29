from __future__ import annotations
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from app.db import db, tx_immediate
from app.services import contention
from app.services.common import emit, now_iso, row_to_dict, rows_to_list

router = APIRouter(tags=["漏喂台账"])


class CloseIn(BaseModel):
    ledger_id: int
    note: str = "已补"


@router.get("/漏喂")
def list_miss(board_id: int | None = None, kind: str | None = None):
    with db() as conn:
        sql = "SELECT * FROM miss_ledgers WHERE 1=1"
        args: list = []
        if board_id is not None:
            sql += " AND board_id=?"
            args.append(board_id)
        if kind is not None:
            sql += " AND kind=?"
            args.append(kind)
        sql += " ORDER BY id DESC LIMIT 120"
        return rows_to_list(conn.execute(sql, args).fetchall())


@router.post("/漏喂/关闭")
def close_miss(body: CloseIn):
    with tx_immediate() as conn:
        row = conn.execute("SELECT * FROM miss_ledgers WHERE id=?", (body.ledger_id,)).fetchone()
        if not row:
            raise HTTPException(404, "台账不存在")
        if row["status"] != "待补":
            raise HTTPException(409, "台账已关闭")
        now = now_iso()
        conn.execute(
            "UPDATE miss_ledgers SET status='已补', closed_at=?, detail=? WHERE id=?",
            (now, f"{row['detail']} | {body.note}", body.ledger_id),
        )
        kind_label = "写成未扳缺口" if row["kind"] == contention.GAP_KIND_WRITE else "漏喂缺口"
        emit(conn, "缺口关闭", f"台账#{body.ledger_id}（{kind_label}）", str(body.ledger_id))
        relit = contention.close_write_gap_if_ready(conn, dict(row))
        if relit:
            emit(conn, "缺口关闭",
                 f"台账#{body.ledger_id} 关闭后该板已无待补写成未扳缺口", str(body.ledger_id))
        return row_to_dict(conn.execute(
            "SELECT * FROM miss_ledgers WHERE id=?", (body.ledger_id,)
        ).fetchone())
