#!/usr/bin/env python3
"""扳写抢锁半截脚本（联调夹具）。

对同一块板并发：扳闩推进 × 业务写 × 争用桶旁读，三路压一轮；
再拨故障注入开关，让扳/写/恢复在板级锁内、落库后、提交前抛错，
断言整笔回滚、不留半截脏可写、复位窗不被误关。

用法（自带临时库，跑完即弃）：
  python scripts/race_latch_write.py
也可指定库：
  BARKLATCH_DB=/tmp/race.db python scripts/race_latch_write.py

联调查看顺序：先争用桶与写回执，再闩态戳与可写格，最后核复位窗。
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402


def main() -> int:
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    os.environ.setdefault("BARKLATCH_DB", tmp.name)

    from app.main import app
    from app.services import faults

    failures = 0

    def check(name: str, cond: bool, detail=""):
        nonlocal failures
        print(f"[{'PASS' if cond else 'FAIL'}] {name} {detail}")
        if not cond:
            failures += 1

    with TestClient(app, raise_server_exceptions=False) as client:
        bid = client.get("/api/板卡").json()[0]["id"]

        for policy in ("trip_first", "write_first"):
            print(f"\n===== 策略 {policy}：扳/写/桶 三路并发 =====")
            client.post("/api/板规", json={"key": "contention_policy", "value": policy})
            client.post("/api/板规",
                        json={"key": "forbid_write_during_window", "value": "0"})

            if policy == "write_first":
                r = client.post("/api/写口/试写",
                                json={"board_id": bid, "payload": "before-race"})
                check("write_first 先到写落成",
                      r.status_code == 200 and r.json()["result"] == "写成")

            race_out: list = []

            def do_trip():
                r = client.post("/api/闩/扳闩",
                                json={"board_id": bid, "reason": "抢锁夹具"})
                race_out.append(("trip", r.status_code, r.json()))

            def do_write():
                time.sleep(0.02)
                r = client.post("/api/写口/试写",
                                json={"board_id": bid, "payload": "race"})
                race_out.append(("write", r.status_code, r.json()))

            def do_read():
                for _ in range(10):
                    client.get(f"/api/争用桶?board_id={bid}")
                    client.get(f"/api/可写格/{bid}")

            threads = [threading.Thread(target=do_trip),
                       threading.Thread(target=do_write),
                       threading.Thread(target=do_read)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()

            trip_code = next(c for n, c, _ in race_out if n == "trip")
            write_code, write_body = next((c, b) for n, c, b in race_out if n == "write")
            check("扳闩整笔成功", trip_code == 200)
            check("叠发写被裁决 409", write_code == 409, str(write_body.get("detail", "")))

            # 1) 争用桶与写回执
            bucket = client.get(f"/api/争用桶?board_id={bid}").json()
            writes = client.get(f"/api/写口?board_id={bid}").json()
            summary = client.get(f"/api/争用桶/汇总?board_id={bid}").json()
            check("争用桶不记双成", summary["double_booked_count"] == 0, json.dumps(summary))
            if policy == "trip_first":
                check("无写成留缺口",
                      all(b["outcome"] != "写成留缺口" for b in bucket))
                check("叠发写回执非写成", all(r["result"] != "写成" for r in writes))
                check("否决记名", any(b["outcome"] in ("扳先拒写", "窗内拒写") for b in bucket))
            else:
                check("桶含写成留缺口",
                      any(b["outcome"] == "写成留缺口" for b in bucket))
                check("先到写保持写成且带缺口标",
                      any(r["result"] == "写成"
                          and r["contention_outcome"] == "写成留缺口" for r in writes))

            # 2) 闩态戳与可写格
            snap = client.get(f"/api/可写格/{bid}").json()
            check("扳进途中可写格=不可写", snap["writable"] is False, snap["reason"])
            if policy == "trip_first":
                check("闩态戳已亮", snap["闩态戳"]["stamped"] is True)
            else:
                check("缺口未关戳不亮", snap["闩态戳"]["stamped"] is False)
                check("缺口计数=1", snap["open_write_gap_count"] == 1)

            # 3) 复位窗没被误开为可写
            win = client.get(f"/api/复位窗?board_id={bid}").json()[0]
            check("复位窗保持开窗、禁写位=1",
                  win["status"] == "开窗" and win["forbid_write"] == 1)

            for g in client.get(f"/api/漏喂?board_id={bid}&kind=写成未扳").json():
                if g["status"] == "待补":
                    client.post("/api/漏喂/关闭", json={"ledger_id": g["id"]})
            check("收口后恢复开闩",
                  client.post("/api/闩/恢复", json={"board_id": bid}).status_code == 200)

        # ---- 半截故障注入：锁内提交前失败，整笔回滚 ----
        print("\n===== 半截故障注入 =====")
        client.post("/api/板规", json={"key": "contention_policy", "value": "trip_first"})
        # 记基线：本次失败扳闩不得新增任何窗/桶/闩事件
        win_before = len(client.get(f"/api/复位窗?board_id={bid}").json())
        bucket_before = len(client.get(f"/api/争用桶?board_id={bid}").json())
        events_before = len(client.get(f"/api/闩事件?board_id={bid}").json())

        faults.FAIL_AFTER_LOCK["trip"] = True
        r = client.post("/api/闩/扳闩", json={"board_id": bid})
        faults.FAIL_AFTER_LOCK["trip"] = False
        check("扳闩半截返 500", r.status_code == 500)
        board = next(b for b in client.get("/api/板卡").json() if b["id"] == bid)
        check("回滚后闩态仍开闩", board["latch_state"] == "开闩")
        check("半截扳闩未新增复位窗",
              len(client.get(f"/api/复位窗?board_id={bid}").json()) == win_before)
        check("半截扳闩未新增争用桶痕",
              len(client.get(f"/api/争用桶?board_id={bid}").json()) == bucket_before)
        check("半截扳闩未新增闩事件",
              len(client.get(f"/api/闩事件?board_id={bid}").json()) == events_before)
        snap = client.get(f"/api/可写格/{bid}").json()
        check("回滚后可写格仍放行（推进失败写口不拒）", snap["writable"] is True)
        r = client.post("/api/写口/试写", json={"board_id": bid, "payload": "after-fail"})
        check("推进失败后写仍可落", r.status_code == 200 and r.json()["result"] == "写成")

        faults.FAIL_AFTER_LOCK["write"] = True
        r = client.post("/api/写口/试写", json={"board_id": bid, "payload": "dirty"})
        faults.FAIL_AFTER_LOCK["write"] = False
        check("写半截返 500", r.status_code == 500)
        check("写半截无回执残留",
              all(w["payload"] != "dirty" for w in client.get("/api/写口").json()))

        client.post("/api/闩/扳闩", json={"board_id": bid})
        faults.FAIL_AFTER_LOCK["recover"] = True
        r = client.post("/api/闩/恢复", json={"board_id": bid})
        faults.FAIL_AFTER_LOCK["recover"] = False
        check("恢复半截返 500", r.status_code == 500)
        board = next(b for b in client.get("/api/板卡").json() if b["id"] == bid)
        check("恢复半截闩态仍已扳", board["latch_state"] == "已扳闩")
        win = client.get(f"/api/复位窗?board_id={bid}").json()[0]
        check("恢复半截复位窗未误关", win["status"] == "开窗")

    print(f"\n结论：{'全部通过' if failures == 0 else f'{failures} 项失败'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
