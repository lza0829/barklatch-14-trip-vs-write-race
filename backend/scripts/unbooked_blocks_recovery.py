#!/usr/bin/env python3
"""写成未扳 → 再点恢复被未入账挡住 的断言脚本。

覆盖：
1. write_first 臂下先写后扳，落成写挂「写成未扳」未入账缺口，闩态戳不亮；
2. 缺口未关时点恢复 → 409 被挡，复位窗不被误关；
3. 关缺口 → 闩态戳补亮 → 恢复放行；
4. 对照 trip_first 臂：同场景无缺口、戳亮、恢复不被挡（两臂结论可区分）。

用法：python scripts/unbooked_blocks_recovery.py
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402


def main() -> int:
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    os.environ.setdefault("BARKLATCH_DB", tmp.name)

    from app.main import app
    failures = 0

    def check(name, cond, detail=""):
        nonlocal failures
        print(f"[{'PASS' if cond else 'FAIL'}] {name} {detail}")
        if not cond:
            failures += 1

    with TestClient(app, raise_server_exceptions=False) as client:
        bid = client.get("/api/板卡").json()[0]["id"]
        client.post("/api/板规", json={"key": "forbid_write_during_window", "value": "0"})

        # ---------- write_first：未入账挡住恢复 ----------
        print("===== write_first 臂 =====")
        client.post("/api/板规", json={"key": "contention_policy", "value": "write_first"})
        r = client.post("/api/写口/试写", json={"board_id": bid, "payload": "cfg=1"})
        check("先写落成", r.status_code == 200 and r.json()["result"] == "写成")
        r = client.post("/api/闩/扳闩", json={"board_id": bid})
        check("扳闩成功且戳不亮", r.status_code == 200 and r.json()["stamped"] is False)
        check("扳闩返回缺口计数=1", r.json()["gap_count"] == 1)

        gaps = [g for g in client.get(
            f"/api/漏喂?board_id={bid}&kind=写成未扳").json() if g["status"] == "待补"]
        check("未入账缺口可查", len(gaps) == 1 and gaps[0]["kind"] == "写成未扳")

        r = client.post("/api/闩/恢复", json={"board_id": bid})
        check("缺口未关恢复被挡 409", r.status_code == 409)
        check("挡因写明未入账", "未入账缺口" in r.json()["detail"], r.json().get("detail", ""))

        snap = client.get(f"/api/可写格/{bid}").json()
        check("挡住期间戳仍不亮", snap["闩态戳"]["stamped"] is False)
        check("挡住期间复位窗仍开窗", snap["open_window"]["status"] == "开窗")
        check("挡住期间可写格不可写", snap["writable"] is False)

        client.post("/api/漏喂/关闭", json={"ledger_id": gaps[0]["id"]})
        snap2 = client.get(f"/api/可写格/{bid}").json()
        check("缺口关闭后戳补亮", snap2["闩态戳"]["stamped"] is True)
        r = client.post("/api/闩/恢复", json={"board_id": bid})
        check("补亮后恢复放行", r.status_code == 200 and r.json()["latch_state"] == "开闩")

        # ---------- trip_first 对照：不被挡，结论可区分 ----------
        print("\n===== trip_first 臂对照 =====")
        bid2 = client.post("/api/板卡", json={"name": "对照板"}).json()["id"]
        client.post("/api/板规", json={"key": "contention_policy", "value": "trip_first"})
        r = client.post("/api/闩/扳闩", json={"board_id": bid2})
        check("trip_first 扳闩戳直接亮", r.json()["stamped"] is True and r.json()["gap_count"] == 0)
        check("trip_first 无写成未扳缺口",
              [g for g in client.get(
                  f"/api/漏喂?board_id={bid2}&kind=写成未扳").json()
               if g["status"] == "待补"] == [])
        r = client.post("/api/闩/恢复", json={"board_id": bid2})
        check("trip_first 恢复不被挡", r.status_code == 200)

        summary = client.get("/api/争用桶/汇总").json()
        check("全程无双成记账", summary["double_booked_count"] == 0, str(summary))

    print(f"\n结论：{'全部通过' if failures == 0 else f'{failures} 项失败'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
