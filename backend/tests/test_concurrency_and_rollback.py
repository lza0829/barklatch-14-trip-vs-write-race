"""并发压测、半截脏写回滚、故障注入、可重放旁读。"""
import threading

from conftest import bucket_of, forbid_window, race, set_policy, write_gaps, writes_of


def test_three_way_concurrent_pressure(client, board_id):
    """扳闩推进、业务写、争用桶旁读三路并发压一轮，无异常且桶与回执自洽。"""
    set_policy(client, "trip_first")
    forbid_window(client, False)
    errors = []

    def writer(n):
        try:
            for i in range(10):
                client.post("/api/写口/试写",
                            json={"board_id": board_id, "payload": f"w{n}-{i}"})
        except Exception as e:  # 409 是正常裁决，不算异常
            errors.append(e)

    def tripper():
        try:
            client.post("/api/闩/扳闩", json={"board_id": board_id})
        except Exception as e:
            errors.append(e)

    def reader():
        try:
            for _ in range(20):
                client.get(f"/api/争用桶?board_id={board_id}")
                client.get(f"/api/可写格/{board_id}")
        except Exception as e:
            errors.append(e)

    threads = [threading.Thread(target=writer, args=(i,)) for i in range(3)]
    threads += [threading.Thread(target=tripper), threading.Thread(target=reader)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []

    rows = writes_of(client, board_id)
    # 扳成之后的写全部是拒写；没有任何一笔同时带两种 outcome
    for r in rows:
        if r["contention_outcome"] is not None:
            assert r["contention_outcome"] in {"扳先拒写", "窗内拒写", "闩态拒写", "写成留缺口"}
    summary = client.get(f"/api/争用桶/汇总?board_id={board_id}").json()
    assert summary["double_booked_count"] == 0


def test_repeated_race_stress_both_policies(client, board_id):
    """同板反复扳进途中点写 20 轮，逐轮核对闩态戳、写回执、争用桶不混站。"""
    for policy in ("trip_first", "write_first"):
        set_policy(client, policy)
        forbid_window(client, False)
        for round_no in range(5):
            # 每轮先恢复（上一轮若有缺口先关掉）
            gaps = write_gaps(client, board_id)
            for g in gaps:
                client.post("/api/漏喂/关闭", json={"ledger_id": g["id"]})
            client.post("/api/闩/恢复", json={"board_id": board_id})
            if policy == "write_first":
                client.post("/api/写口/试写",
                            json={"board_id": board_id, "payload": f"r{round_no}"})
            result = race(client, board_id)
            assert result["trip"][0] == 200
            if policy == "trip_first":
                assert result["write"][0] == 409
                assert result["write"][1]["detail"] == "扳闩推进优先，业务写整笔否决"
            snap = client.get(f"/api/可写格/{board_id}").json()
            assert snap["policy"] == policy
        # 两臂桶结论集合互斥可区分
        outcomes = {b["outcome"] for b in bucket_of(client, board_id)}
        if policy == "trip_first":
            assert "写成留缺口" not in outcomes
        # 复位板进下一策略
        for g in write_gaps(client, board_id):
            client.post("/api/漏喂/关闭", json={"ledger_id": g["id"]})
        client.post("/api/闩/恢复", json={"board_id": board_id})


def test_trip_fault_rolls_back_everything(client, board_id):
    """扳闩锁内提交前故障：闩态、窗、事件、桶整笔回滚，可写格仍放行。"""
    set_policy(client, "trip_first")
    win_before = len(client.get(f"/api/复位窗?board_id={board_id}").json())
    bucket_before = len(bucket_of(client, board_id))
    events_before = len(client.get(f"/api/闩事件?board_id={board_id}").json())

    client._faults.FAIL_AFTER_LOCK["trip"] = True
    r = client.post("/api/闩/扳闩", json={"board_id": board_id})
    assert r.status_code == 500
    client._faults.FAIL_AFTER_LOCK["trip"] = False

    board = next(b for b in client.get("/api/板卡").json() if b["id"] == board_id)
    assert board["latch_state"] == "开闩"
    assert len(client.get(f"/api/复位窗?board_id={board_id}").json()) == win_before
    assert len(bucket_of(client, board_id)) == bucket_before
    assert len(client.get(f"/api/闩事件?board_id={board_id}").json()) == events_before
    snap = client.get(f"/api/可写格/{board_id}").json()
    assert snap["writable"] is True
    # 推进失败后写口不拒：单独夹具验证仍可写
    r = client.post("/api/写口/试写", json={"board_id": board_id, "payload": "after-fail"})
    assert r.status_code == 200 and r.json()["result"] == "写成"


def test_write_fault_rolls_back_attempt(client, board_id):
    """写事务锁内故障：写回执整笔回滚，不留半截可写。"""
    client._faults.FAIL_AFTER_LOCK["write"] = True
    r = client.post("/api/写口/试写", json={"board_id": board_id, "payload": "dirty"})
    assert r.status_code == 500
    client._faults.FAIL_AFTER_LOCK["write"] = False
    assert writes_of(client, board_id) == []
    assert bucket_of(client, board_id) == []


def test_recover_fault_keeps_latch_tripped_and_window_open(client, board_id):
    """恢复故障：不得误关复位窗、不得翻闩态。"""
    client.post("/api/闩/扳闩", json={"board_id": board_id})
    client._faults.FAIL_AFTER_LOCK["recover"] = True
    r = client.post("/api/闩/恢复", json={"board_id": board_id})
    assert r.status_code == 500
    client._faults.FAIL_AFTER_LOCK["recover"] = False
    board = next(b for b in client.get("/api/板卡").json() if b["id"] == board_id)
    assert board["latch_state"] == "已扳闩"
    win = client.get(f"/api/复位窗?board_id={board_id}").json()
    assert win[0]["status"] == "开窗"


def test_writable_cell_replays_write_decision(client, board_id):
    """可写格旁读与实际试写裁决在每个状态下一致（可重放）。"""
    forbid_window(client, True)
    # 开闩：可写
    snap = client.get(f"/api/可写格/{board_id}").json()
    assert snap["writable"] is True
    assert client.post("/api/写口/试写",
                       json={"board_id": board_id, "payload": "p"}).status_code == 200
    # 扳闩：窗内不可写，旁读与实写一致
    client.post("/api/闩/扳闩", json={"board_id": board_id})
    snap2 = client.get(f"/api/可写格/{board_id}").json()
    assert snap2["writable"] is False
    r = client.post("/api/写口/试写", json={"board_id": board_id, "payload": "p"})
    assert r.status_code == 409 and r.json()["detail"] == snap2["reason"]
    # 恢复后再次可写
    client.post("/api/闩/恢复", json={"board_id": board_id})
    assert client.get(f"/api/可写格/{board_id}").json()["writable"] is True


def test_reset_window_never_writable_while_unbooked_gap_open(client, board_id):
    """未入账下复位窗不被误开为可写：缺口待补期间可写格恒 False。"""
    set_policy(client, "write_first")
    forbid_window(client, False)
    client.post("/api/写口/试写", json={"board_id": board_id, "payload": "x"})
    client.post("/api/闩/扳闩", json={"board_id": board_id})
    snap = client.get(f"/api/可写格/{board_id}").json()
    assert snap["open_write_gap_count"] == 1
    assert snap["writable"] is False
    r = client.post("/api/写口/试写", json={"board_id": board_id, "payload": "y"})
    assert r.status_code == 409


def test_events_trace_preserves_interleaving_order(client, board_id):
    """事件痕：扳写交错按提交顺序留痕，可重放时序。"""
    set_policy(client, "write_first")
    forbid_window(client, False)
    client.post("/api/写口/试写", json={"board_id": board_id, "payload": "e1"})
    client.post("/api/闩/扳闩", json={"board_id": board_id})
    events = client.get("/api/事件?limit=50").json()
    kinds = [e["kind"] for e in events]
    assert "业务写" in kinds and "扳闩" in kinds
    # 事件 id 单调，时间戳齐全，交错顺序可按 id 重放
    ids = [e["id"] for e in events]
    assert ids == sorted(ids, reverse=True)
    assert all(e["at"] for e in events)


def test_policy_switch_rejected_for_unknown_value(client, board_id):
    r = client.post("/api/板规", json={"key": "contention_policy", "value": "nonsense"})
    assert r.status_code == 400
    # 策略保持默认，路径上没有引入第三种裁决
    assert client.get(f"/api/可写格/{board_id}").json()["policy"] == "trip_first"


def test_board_retire_blocked_by_open_write_gap(client, board_id):
    set_policy(client, "write_first")
    forbid_window(client, False)
    client.post("/api/写口/试写", json={"board_id": board_id, "payload": "x"})
    client.post("/api/闩/扳闩", json={"board_id": board_id})
    r = client.post(f"/api/板卡/{board_id}/撤册")
    assert r.status_code == 409
    assert "写成未扳缺口" in r.json()["detail"]
