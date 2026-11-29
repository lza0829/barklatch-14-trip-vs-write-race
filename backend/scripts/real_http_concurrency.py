#!/usr/bin/env python3
"""真实 HTTP 多连接并发压测（区别于 TestClient 同 portal）。

三路并发：扳闩推进 / 业务写 / 争用桶旁读，各用独立连接，重复多轮；
逐轮断言：无半截双可写、桶不记双成、两臂 outcome 可区分、可写格与回执自洽。
"""
from __future__ import annotations

import json
import sys
import threading
import urllib.parse
import urllib.request
import urllib.error

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:12399"


def req(path, body=None):
    enc = urllib.parse.quote(path, safe="/?=&")
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(BASE + enc, data=data, method="POST" if body is not None else "GET",
                               headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(r, timeout=30) as resp:
            return resp.status, json.loads(resp.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode() or "{}")


def set_setting(k, v):
    code, body = req("/api/板规", {"key": k, "value": v})
    assert code == 200, body


def main():
    failures = 0

    def check(name, cond, detail=""):
        nonlocal failures
        print(f"[{'PASS' if cond else 'FAIL'}] {name} {detail}")
        if not cond:
            failures += 1

    bid = req("/api/板卡")[1][0]["id"]

    for policy in ("trip_first", "write_first"):
        print(f"\n===== 真实连接并发压测：{policy} =====")
        # 每轮开始确保开闩
        gaps = [g for g in req(f"/api/漏喂?board_id={bid}&kind=写成未扳")[1] if g["status"] == "待补"]
        for g in gaps:
            req("/api/漏喂/关闭", {"ledger_id": g["id"]})
        req("/api/闩/恢复", {"board_id": bid})
        set_setting("contention_policy", policy)
        set_setting("forbid_write_during_window", "0")

        errors = []
        barrier = threading.Barrier(6)

        def tripper():
            try:
                barrier.wait()
                req("/api/闩/扳闩", {"board_id": bid, "reason": "真实并发"})
            except Exception as e:
                errors.append(("trip", str(e)))

        def writer(n):
            try:
                barrier.wait()
                for i in range(8):
                    req("/api/写口/试写", {"board_id": bid, "payload": f"c{n}-{i}"})
            except Exception as e:
                errors.append((f"w{n}", str(e)))

        def reader(n):
            try:
                barrier.wait()
                for _ in range(15):
                    req(f"/api/争用桶?board_id={bid}")
                    req(f"/api/可写格/{bid}")
            except Exception as e:
                errors.append((f"r{n}", str(e)))

        threads = [threading.Thread(target=tripper)]
        threads += [threading.Thread(target=writer, args=(i,)) for i in range(3)]
        threads += [threading.Thread(target=reader, args=(i,)) for i in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        check("并发无连接级异常", errors == [], str(errors[:3]))

        writes = req(f"/api/写口?board_id={bid}")[1]
        bucket = req(f"/api/争用桶?board_id={bid}")[1]
        summary = req(f"/api/争用桶/汇总?board_id={bid}")[1]
        snap = req(f"/api/可写格/{bid}")[1]

        check("双成记账=0", summary["double_booked_count"] == 0, json.dumps(summary))
        check("扳进途中可写格不可写", snap["writable"] is False, snap["reason"])
        check("复位窗仍开窗且禁写", snap["open_window"]["status"] == "开窗")

        if policy == "trip_first":
            check("trip_first 无写成留缺口",
                  all(b["outcome"] != "写成留缺口" for b in bucket))
            # 争用桶里被扳闩否决的每一笔，对应写回执必须是拒写（桶→回执交叉验证）
            reject_ids = {b["write_attempt_id"] for b in bucket
                          if b["outcome"] in ("扳先拒写", "窗内拒写", "闩态拒写")
                          and b["write_attempt_id"] is not None}
            by_id = {w["id"]: w for w in writes}
            check("被否决写回执全部为拒写",
                  bool(reject_ids)
                  and all(by_id[i]["result"] == "拒写" for i in reject_ids if i in by_id),
                  f"{len(reject_ids)} 笔")
            check("闩态戳已亮", snap["闩态戳"]["stamped"] is True)
        else:
            check("write_first 桶含写成留缺口",
                  any(b["outcome"] == "写成留缺口" for b in bucket))
            check("存在写成回执", any(w["result"] == "写成" for w in writes))
            check("闩态戳未亮", snap["闩态戳"]["stamped"] is False)
            check("缺口待补", snap["open_write_gap_count"] >= 1)
            # 关缺口→补亮→恢复
            for g in [g for g in req(f"/api/漏喂?board_id={bid}&kind=写成未扳")[1]
                      if g["status"] == "待补"]:
                req("/api/漏喂/关闭", {"ledger_id": g["id"]})
            snap2 = req(f"/api/可写格/{bid}")[1]
            check("缺口全关后戳补亮", snap2["闩态戳"]["stamped"] is True)
            code, _ = req("/api/闩/恢复", {"board_id": bid})
            check("补亮后恢复成功", code == 200)

        # trip_first 直接恢复
        if policy == "trip_first":
            code, _ = req("/api/闩/恢复", {"board_id": bid})
            check("trip_first 恢复成功", code == 200)

    print(f"\n结论：{'全部通过' if failures == 0 else f'{failures} 项失败'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
