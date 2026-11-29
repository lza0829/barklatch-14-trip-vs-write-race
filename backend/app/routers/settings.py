from __future__ import annotations
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from app.db import db
from app.services import contention
from app.services.common import emit, rows_to_list

router = APIRouter(tags=["板规"])


class SettingIn(BaseModel):
    key: str
    value: str


@router.get("/板规")
def list_settings():
    with db() as conn:
        return rows_to_list(conn.execute("SELECT * FROM settings ORDER BY key").fetchall())


@router.post("/板规")
def upsert_setting(body: SettingIn):
    with db() as conn:
        value = body.value
        if body.key == "contention_policy" and value not in contention.POLICIES:
            raise HTTPException(
                400,
                f"争用策略只允许 {contention.POLICIES}（{contention.POLICY_LABEL}）",
            )
        conn.execute(
            "INSERT INTO settings(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (body.key, value),
        )
        emit(conn, "板规", f"{body.key}={value}")
        return {"key": body.key, "value": value}


@router.get("/事件")
def list_events(limit: int = 60):
    with db() as conn:
        return rows_to_list(
            conn.execute("SELECT * FROM events ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        )
