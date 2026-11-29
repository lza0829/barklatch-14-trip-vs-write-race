"""臂一：扳闩推进优先否决开写（trip_first，默认策略）。"""
from conftest import bucket_of, feed_gaps, forbid_window, race, set_policy, write_gaps, writes_of


def test_default_policy_is_trip_first(client, board_id):
    snap = client.get(f"/api/可写格/{board_id}").json()
    assert snap["policy"] == "trip_first"
    assert snap["writable"] is True
    assert snap["闩态戳"]["stamped"] is True


def test_trip_first_concurrent_write_fully_rejected_no_success(client, board_id):
    set_policy(client, "trip_first")
    forbid_window(client, False)  # 关掉窗内禁写，让闩态否决路径显形
    result = race(client, board_id)

    assert result["trip"][0] == 200
    write_code, write_body = result["write"]
    assert write_code == 409
    assert write_body["detail"] == "扳闩推进优先，业务写整笔否决"

    # 写态不得落成写成：该板无任何写成记录
    rows = writes_of(client, board_id)
    assert all(r["result"] == "拒写" for r in rows)
    assert all(r["contention_outcome"] == "扳先拒写" for r in rows)

    # 争用桶只记一笔记名否决，不记双成，不挂写成缺口
    bucket = bucket_of(client, board_id)
    assert len(bucket) == 1
    assert bucket[0]["outcome"] == "扳先拒写"
    assert write_gaps(client, board_id) == []
    summary = client.get(f"/api/争用桶/汇总?board_id={board_id}").json()
    assert summary["double_booked_count"] == 0
    assert summary["by_outcome"].get("写成留缺口", 0) == 0

    # 闩态戳已亮、缺口数 0
    snap = client.get(f"/api/可写格/{board_id}").json()
    assert snap["闩态戳"]["stamped"] is True
    assert snap["闩态戳"]["gap_count"] == 0
    assert snap["writable"] is False


def test_trip_first_window_forbid_path_records_window_reject(client, board_id):
    set_policy(client, "trip_first")
    # 默认窗内禁写
    r = client.post("/api/闩/扳闩", json={"board_id": board_id})
    assert r.status_code == 200
    r = client.post("/api/写口/试写", json={"board_id": board_id, "payload": "x"})
    assert r.status_code == 409
    bucket = bucket_of(client, board_id)
    assert bucket[0]["outcome"] == "窗内拒写"
    assert writes_of(client, board_id)[0]["result"] == "拒写"


def test_trip_first_recover_succeeds_without_write_gap(client, board_id):
    set_policy(client, "trip_first")
    forbid_window(client, False)
    race(client, board_id)
    r = client.post("/api/闩/恢复", json={"board_id": board_id})
    assert r.status_code == 200
    assert r.json()["latch_state"] == "开闩"
    # 恢复后世代+1，可写格重新放行
    snap = client.get(f"/api/可写格/{board_id}").json()
    assert snap["writable"] is True


def test_trip_first_feed_gap_separate_from_write_path(client, board_id):
    """漏喂旁读不得被写成缺口误挂：trip_first 下只有漏喂台账，无写成未扳。"""
    set_policy(client, "trip_first")
    client.post("/api/闩/扳闩", json={"board_id": board_id})
    assert len(feed_gaps(client, board_id)) == 1
    assert write_gaps(client, board_id) == []


def test_trip_first_sequential_trip_then_write(client, board_id):
    """先扳后写（非并发）：写被拒，桶记名。"""
    set_policy(client, "trip_first")
    forbid_window(client, False)
    assert client.post("/api/闩/扳闩", json={"board_id": board_id}).status_code == 200
    r = client.post("/api/写口/试写", json={"board_id": board_id, "payload": "p"})
    assert r.status_code == 409
    bucket = bucket_of(client, board_id)
    assert [b["outcome"] for b in bucket] == ["扳先拒写"]
