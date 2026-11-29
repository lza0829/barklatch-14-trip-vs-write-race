"""扳闩推进 × 业务写 争用裁决（同笔收口）。

不变量：
1. 扳闩、试写、恢复都在 tx_immediate() 内完成全部落库，失败整体回滚，不留半截。
2. 进入事务先抢板级锁行 board_locks，sqlite 写事务全局串行，叠发请求按拿锁顺序排队。
3. 争用裁决由板规 contention_policy 决定，路径上不弹选型：
   - trip_first（默认）：扳成则后到写整笔拒写，写态永不落成「写成」，争用桶不记双成。
   - write_first：闩开期间的写一律落成；扳闩把这些写挂成「写成未扳」未入账缺口，
     闩态戳 stamped=0，缺口关闭前不得补亮、不得恢复。
"""
from __future__ import annotations

import json

from app.services.common import emit, now_iso, row_to_dict
from app.services import faults

LATCH_OPEN = "开闩"
LATCH_TRIPPED = "已扳闩"

POLICY_TRIP_FIRST = "trip_first"
POLICY_WRITE_FIRST = "write_first"
POLICIES = (POLICY_TRIP_FIRST, POLICY_WRITE_FIRST)
POLICY_LABEL = {
    POLICY_TRIP_FIRST: "扳闩推进优先否决开写",
    POLICY_WRITE_FIRST: "开写落地留未入账缺口",
}

# 争用桶 outcome
OUT_TRIP_FIRST_REJECT = "扳先拒写"        # trip_first 臂：写被推进中的扳闩否决
OUT_WRITE_FIRST_GAP = "写成留缺口"        # write_first 臂：写落成、扳闩挂未入账缺口
OUT_LATCH_REJECT = "闩态拒写"             # 稳态已扳闩下的写（两臂一致）
OUT_WINDOW_REJECT = "窗内拒写"            # 复位窗禁写

GAP_KIND_WRITE = "写成未扳"
GAP_KIND_MISS = "漏喂"


class BoardNotFound(Exception):
    pass


def get_policy(conn) -> str:
    row = conn.execute("SELECT value FROM settings WHERE key='contention_policy'").fetchone()
    p = row["value"] if row else POLICY_TRIP_FIRST
    return p if p in POLICIES else POLICY_TRIP_FIRST


def acquire_board(conn, board_id: int):
    """抢板级锁行并回读板卡；调用方已在 BEGIN IMMEDIATE 内。"""
    b = conn.execute("SELECT * FROM boards WHERE id=?", (board_id,)).fetchone()
    if b is None:
        raise BoardNotFound(board_id)
    conn.execute(
        "INSERT INTO board_locks(board_id, updated_at) VALUES (?, ?) "
        "ON CONFLICT(board_id) DO NOTHING",
        (board_id, now_iso()),
    )
    conn.execute(
        "UPDATE board_locks SET updated_at=? WHERE board_id=?",
        (now_iso(), board_id),
    )
    return conn.execute("SELECT * FROM boards WHERE id=?", (board_id,)).fetchone()


def _open_window(conn, board_id: int):
    return conn.execute(
        "SELECT * FROM reset_windows WHERE board_id=? AND status='开窗' ORDER BY id DESC LIMIT 1",
        (board_id,),
    ).fetchone()


def _open_write_gap_count(conn, board_id: int) -> int:
    return conn.execute(
        "SELECT COUNT(*) AS c FROM miss_ledgers "
        "WHERE board_id=? AND kind=? AND status='待补'",
        (board_id, GAP_KIND_WRITE),
    ).fetchone()["c"]


def _bucket(conn, board_id, outcome, detail, latch_event_id=None,
            write_attempt_id=None, miss_id=None) -> None:
    conn.execute(
        "INSERT INTO contention_log(board_id, latch_event_id, write_attempt_id, miss_id, "
        "outcome, at, detail) VALUES (?,?,?,?,?,?,?)",
        (board_id, latch_event_id, write_attempt_id, miss_id, outcome, now_iso(), detail),
    )


def writable_snapshot(conn, board_id: int) -> dict:
    """可写格旁读：与试写裁决同条件，任何时刻可重放。"""
    b = conn.execute("SELECT * FROM boards WHERE id=?", (board_id,)).fetchone()
    if b is None:
        raise BoardNotFound(board_id)
    win = _open_window(conn, board_id)
    forbid = _setting(conn, "forbid_write_during_window", "1") == "1"
    stamp = conn.execute(
        "SELECT * FROM latch_events WHERE board_id=? ORDER BY id DESC LIMIT 1",
        (board_id,),
    ).fetchone()
    write_gaps = _open_write_gap_count(conn, board_id)
    feed_gaps = conn.execute(
        "SELECT COUNT(*) AS c FROM miss_ledgers "
        "WHERE board_id=? AND kind=? AND status='待补'",
        (board_id, GAP_KIND_MISS),
    ).fetchone()["c"]
    policy = get_policy(conn)

    writable, reason = True, "开闩放行"
    if b["latch_state"] == LATCH_TRIPPED:
        if win is not None and forbid:
            writable, reason = False, "复位窗内禁业务写"
        else:
            writable, reason = False, "已扳闩，禁止业务写"

    return {
        "board_id": board_id,
        "at": now_iso(),
        "policy": policy,
        "policy_label": POLICY_LABEL[policy],
        "latch_state": b["latch_state"],
        "writable": writable,
        "reason": reason,
        "闩态戳": {
            "latch_event_id": stamp["id"] if stamp else None,
            "action": stamp["action"] if stamp else LATCH_OPEN,
            # 开闩且尚无扳闩事件时，视为已亮（不存在未补亮缺口）
            "stamped": bool(stamp["stamped"]) if stamp else b["latch_state"] == LATCH_OPEN,
            "gap_count": stamp["gap_count"] if stamp else 0,
        },
        "open_window": row_to_dict(win),
        "open_write_gap_count": write_gaps,
        "open_feed_gap_count": feed_gaps,
    }


def try_write(conn, board_id: int, payload: str) -> dict:
    """调用方持有 tx_immediate 连接。返回 attempt 字典；拒写时带 http 状态。"""
    b = acquire_board(conn, board_id)
    policy = get_policy(conn)
    now = now_iso()
    win = _open_window(conn, board_id)
    forbid = _setting(conn, "forbid_write_during_window", "1") == "1"

    def _insert(result: str, note: str, outcome: str | None) -> dict:
        cur = conn.execute(
            "INSERT INTO write_attempts(board_id, payload, result, at, note, contention_outcome) "
            "VALUES (?,?,?,?,?,?)",
            (board_id, payload, result, now, note, outcome),
        )
        row = conn.execute(
            "SELECT * FROM write_attempts WHERE id=?", (cur.lastrowid,)
        ).fetchone()
        return row_to_dict(row)

    if win is not None and forbid:
        attempt = _insert("拒写", "复位窗内禁业务写", OUT_WINDOW_REJECT)
        _bucket(conn, board_id, OUT_WINDOW_REJECT,
                f"板#{board_id} 复位窗禁写，payload={payload}",
                write_attempt_id=attempt["id"])
        emit(conn, "拒写", f"板#{board_id} 复位窗禁写", str(attempt["id"]))
        return {"http": 409, "detail": "复位窗内禁业务写", "attempt": attempt}

    if b["latch_state"] == LATCH_TRIPPED:
        # 两臂在稳态已扳闩下都拒；trip_first 臂下叠发输家也走这里，记扳先拒写
        outcome = OUT_TRIP_FIRST_REJECT if policy == POLICY_TRIP_FIRST else OUT_LATCH_REJECT
        note = (
            "扳闩推进优先，业务写整笔否决"
            if policy == POLICY_TRIP_FIRST
            else "已扳闩且无放行窗口"
        )
        stamp = conn.execute(
            "SELECT id FROM latch_events WHERE board_id=? AND action='扳闩' "
            "ORDER BY id DESC LIMIT 1",
            (board_id,),
        ).fetchone()
        latch_event_id = stamp["id"] if stamp else None
        cur = conn.execute(
            "INSERT INTO write_attempts(board_id, payload, result, at, note, "
            "contention_outcome, latch_event_id) VALUES (?,?,?,?,?,?,?)",
            (board_id, payload, "拒写", now, note, outcome, latch_event_id),
        )
        attempt = row_to_dict(conn.execute(
            "SELECT * FROM write_attempts WHERE id=?", (cur.lastrowid,)
        ).fetchone())
        _bucket(conn, board_id, outcome,
                f"板#{board_id} {note}，payload={payload}",
                latch_event_id=latch_event_id, write_attempt_id=attempt["id"])
        emit(conn, "拒写", f"板#{board_id} {outcome}", str(attempt["id"]))
        return {"http": 409, "detail": note, "attempt": attempt}

    attempt = _insert("写成", "开闩放行", None)
    emit(conn, "业务写", f"板#{board_id} 写成", str(attempt["id"]))
    return {"http": 200, "detail": "写成", "attempt": attempt}


def _unbooked_writes(conn, board_id: int):
    """write_first 臂：扳闩时刻尚未被任何缺口挂账的写成记录。"""
    return conn.execute(
        "SELECT * FROM write_attempts w WHERE w.board_id=? AND w.result='写成' "
        "AND w.id NOT IN ("
        "  SELECT write_attempt_id FROM contention_log "
        "  WHERE board_id=? AND outcome=? AND write_attempt_id IS NOT NULL"
        ") ORDER BY w.id",
        (board_id, board_id, OUT_WRITE_FIRST_GAP),
    ).fetchall()


def _setting(conn, key: str, default: str) -> str:
    row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def trip_latch(conn, board_id: int, reason: str) -> dict:
    b = acquire_board(conn, board_id)
    if b["latch_state"] == LATCH_TRIPPED:
        return {"http": 409, "detail": "已经扳闩"}

    policy = get_policy(conn)
    now = now_iso()
    gen = b["feed_generation"]

    unbooked = _unbooked_writes(conn, board_id) if policy == POLICY_WRITE_FIRST else []
    gap_count = len(unbooked)
    stamped = 0 if gap_count else 1

    # 1) 闩态翻转
    conn.execute(
        "UPDATE boards SET latch_state=? WHERE id=?",
        (LATCH_TRIPPED, board_id),
    )
    # 2) 闩态戳（stamped=0 表示有写成未扳缺口，未补亮）
    ev = conn.execute(
        "INSERT INTO latch_events(board_id, action, generation, at, detail, stamped, gap_count) "
        "VALUES (?,?,?,?,?,?,?)",
        (board_id, "扳闩", gen, now, reason, stamped, gap_count),
    )
    latch_event_id = ev.lastrowid

    # 3) 复位窗（同笔开出，禁写；缺口未关前不得被误开为可写）
    win_sec = int(_setting(conn, "reset_window_sec", "20"))
    from datetime import datetime, timedelta, timezone
    closes = (
        datetime.now(timezone.utc) + timedelta(seconds=win_sec)
    ).replace(microsecond=0).isoformat()
    conn.execute(
        "INSERT INTO reset_windows(board_id, status, opened_at, closes_at, forbid_write) "
        "VALUES (?,?,?,?,1)",
        (board_id, "开窗", now, closes),
    )

    # 4) 漏喂旁读台账（原有行为，与写成未扳缺口分 kind，互不误挂）
    miss_auto = _setting(conn, "miss_auto_open", "1") == "1"
    feed_miss_id = None
    if miss_auto:
        cur = conn.execute(
            "INSERT INTO miss_ledgers(board_id, status, opened_at, detail, kind, latch_event_id) "
            "VALUES (?,?,?,?,?,?)",
            (board_id, "待补", now, f"扳闩触发漏喂缺口：{reason}", GAP_KIND_MISS, latch_event_id),
        )
        feed_miss_id = cur.lastrowid

    # 5) write_first 臂：挂写成未扳未入账缺口 + 争用桶逐笔留痕
    write_gap_id = None
    if policy == POLICY_WRITE_FIRST and gap_count:
        write_ids = [r["id"] for r in unbooked]
        cur = conn.execute(
            "INSERT INTO miss_ledgers(board_id, status, opened_at, detail, kind, "
            "latch_event_id, write_ids) VALUES (?,?,?,?,?,?,?)",
            (
                board_id, "待补", now,
                f"扳闩未入账缺口：{gap_count}笔写成未扳（{POLICY_LABEL[policy]}）",
                GAP_KIND_WRITE, latch_event_id, json.dumps(write_ids),
            ),
        )
        write_gap_id = cur.lastrowid
        for r in unbooked:
            conn.execute(
                "UPDATE write_attempts SET latch_event_id=?, contention_outcome=? WHERE id=?",
                (latch_event_id, OUT_WRITE_FIRST_GAP, r["id"]),
            )
            _bucket(conn, board_id, OUT_WRITE_FIRST_GAP,
                    f"板#{board_id} 写#{r['id']} 先落成，扳闩事件#{latch_event_id} 未入账",
                    latch_event_id=latch_event_id,
                    write_attempt_id=r["id"], miss_id=write_gap_id)

    if policy == POLICY_TRIP_FIRST:
        emit(conn, "扳闩",
             f"板#{board_id} {reason}，策略={POLICY_LABEL[policy]}，开复位窗{win_sec}s",
             str(latch_event_id))
    else:
        emit(conn, "扳闩",
             f"板#{board_id} {reason}，策略={POLICY_LABEL[policy]}，"
             f"未入账缺口{gap_count}笔，闩态戳{'未亮' if not stamped else '已亮'}",
             str(latch_event_id))

    # 测试故障注入点：锁内、全部写操作之后、提交之前抛错 → 整笔回滚
    if faults.FAIL_AFTER_LOCK.get("trip"):
        raise RuntimeError("fault injection: trip after lock")

    return {
        "http": 200,
        "latch_event_id": latch_event_id,
        "feed_miss_id": feed_miss_id,
        "write_gap_id": write_gap_id,
        "stamped": bool(stamped),
        "gap_count": gap_count,
        "policy": policy,
    }


def close_write_gap_if_ready(conn, ledger) -> bool:
    """关闭缺口后，若该板再无待补写成未扳缺口，则补亮对应闩态戳。返回是否补亮。"""
    if ledger["kind"] != GAP_KIND_WRITE:
        return False
    board_id = ledger["board_id"]
    remaining = _open_write_gap_count(conn, board_id)
    if remaining:
        return False
    latch_event_id = ledger["latch_event_id"]
    conn.execute(
        "UPDATE latch_events SET stamped=1 WHERE id=? AND stamped=0",
        (latch_event_id,),
    )
    emit(conn, "闩态戳补亮",
         f"板#{board_id} 扳闩事件#{latch_event_id} 缺口已关闭，闩态戳补亮已扳",
         str(latch_event_id))
    return True


def recover_latch(conn, board_id: int, reason: str) -> dict:
    b = acquire_board(conn, board_id)
    if b["latch_state"] != LATCH_TRIPPED:
        return {"http": 409, "detail": "当前未扳闩"}
    open_gaps = _open_write_gap_count(conn, board_id)
    if open_gaps:
        return {
            "http": 409,
            "detail": f"存在{open_gaps}个写成未扳未入账缺口，关闭前禁止恢复（闩态戳未补亮）",
            "open_write_gap_count": open_gaps,
        }
    now = now_iso()
    new_gen = b["feed_generation"] + 1
    conn.execute(
        "UPDATE boards SET latch_state=?, feed_generation=?, last_feed_at=? WHERE id=?",
        (LATCH_OPEN, new_gen, now, board_id),
    )
    conn.execute(
        "UPDATE reset_windows SET status='关窗', closes_at=? "
        "WHERE board_id=? AND status='开窗'",
        (now, board_id),
    )
    cur = conn.execute(
        "INSERT INTO latch_events(board_id, action, generation, at, detail, stamped, gap_count) "
        "VALUES (?,?,?,?,?,1,0)",
        (board_id, "恢复", new_gen, now, reason or "人工恢复"),
    )
    emit(conn, "恢复", f"板#{board_id} 世代→{new_gen}", str(cur.lastrowid))

    if faults.FAIL_AFTER_LOCK.get("recover"):
        raise RuntimeError("fault injection: recover after lock")

    return {"http": 200, "generation": new_gen, "latch_event_id": cur.lastrowid}
