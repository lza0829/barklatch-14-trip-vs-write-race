"""臂二：开写可落地并留扳闩未入账缺口（write_first）。"""
from conftest import bucket_of, feed_gaps, forbid_window, race, set_policy, write_gaps, writes_of


def _trip_with_prior_write(client, board_id, payload="early-write"):
    r = client.post("/api/写口/试写", json={"board_id": board_id, "payload": payload})
    assert r.status_code == 200 and r.json()["result"] == "写成"
    return r.json()


def test_write_first_trip_books_unbooked_gap_and_dims_stamp(client, board_id):
    set_policy(client, "write_first")
    forbid_window(client, False)
    early = _trip_with_prior_write(client, board_id)

    r = client.post("/api/闩/扳闩", json={"board_id": board_id})
    assert r.status_code == 200
    body = r.json()
    assert body["stamped"] is False
    assert body["gap_count"] == 1
    assert body["write_gap_id"] is not None

    # 板卡册/闩态戳露出写成未扳，戳不补亮
    snap = client.get(f"/api/可写格/{board_id}").json()
    assert snap["闩态戳"]["stamped"] is False
    assert snap["open_write_gap_count"] == 1

    gaps = write_gaps(client, board_id)
    assert len(gaps) == 1
    import json
    assert json.loads(gaps[0]["write_ids"]) == [early["id"]]
    assert gaps[0]["latch_event_id"] == body["latch"]["id"]

    # 争用桶逐笔记「写成留缺口」，与臂一结论可区分
    bucket = bucket_of(client, board_id)
    outcomes = {b["outcome"] for b in bucket}
    assert outcomes == {"写成留缺口"}
    assert bucket[0]["miss_id"] == gaps[0]["id"]

    # 写回执落成写成，带 outcome，不被改判拒写
    rows = writes_of(client, board_id)
    early_row = next(r for r in rows if r["id"] == early["id"])
    assert early_row["result"] == "写成"
    assert early_row["contention_outcome"] == "写成留缺口"


def test_write_first_recover_blocked_until_gap_closed(client, board_id):
    """写成未扳后再点恢复：被未入账挡住；关闭后才放行，且戳补亮。"""
    set_policy(client, "write_first")
    forbid_window(client, False)
    _trip_with_prior_write(client, board_id)
    client.post("/api/闩/扳闩", json={"board_id": board_id})

    blocked = client.post("/api/闩/恢复", json={"board_id": board_id})
    assert blocked.status_code == 409
    assert "未入账缺口" in blocked.json()["detail"]
    # 挡住期间闩态保持已扳闩，复位窗仍开（未被误关）
    snap = client.get(f"/api/可写格/{board_id}").json()
    assert snap["latch_state"] == "已扳闩"
    assert snap["open_window"]["status"] == "开窗"

    gap_id = write_gaps(client, board_id)[0]["id"]
    assert client.post("/api/漏喂/关闭", json={"ledger_id": gap_id}).status_code == 200

    # 缺口关闭后戳补亮
    snap2 = client.get(f"/api/可写格/{board_id}").json()
    assert snap2["闩态戳"]["stamped"] is True
    assert snap2["open_write_gap_count"] == 0

    rec = client.post("/api/闩/恢复", json={"board_id": board_id})
    assert rec.status_code == 200
    assert rec.json()["latch_state"] == "开闩"


def test_write_first_stamp_not_relit_while_other_gap_open(client, board_id):
    """多个缺口时，关一个不得补亮；全关才补亮。"""
    set_policy(client, "write_first")
    forbid_window(client, False)
    # 第一个扳闩周期
    _trip_with_prior_write(client, board_id, "w1")
    client.post("/api/闩/扳闩", json={"board_id": board_id})
    gap1 = write_gaps(client, board_id)[0]["id"]
    client.post("/api/漏喂/关闭", json={"ledger_id": gap1})
    client.post("/api/闩/恢复", json={"board_id": board_id})
    # 第二个周期，产生两笔写
    _trip_with_prior_write(client, board_id, "w2")
    _trip_with_prior_write(client, board_id, "w3")
    client.post("/api/闩/扳闩", json={"board_id": board_id})
    gaps = write_gaps(client, board_id)
    assert len(gaps) == 1  # 同一扳闩事件合并为一个缺口，挂两笔
    import json
    assert len(json.loads(gaps[0]["write_ids"])) == 2
    # 仅有的缺口关闭后才补亮
    client.post("/api/漏喂/关闭", json={"ledger_id": gaps[0]["id"]})
    stamp = client.get(f"/api/可写格/{board_id}").json()["闩态戳"]
    assert stamp["stamped"] is True


def test_write_first_concurrent_loser_rejected_but_earlier_writes_booked(client, board_id):
    """叠发：先到写已落库并挂缺口；后到写（扳后拿锁）被闩态拒，两结论并存可区分。"""
    set_policy(client, "write_first")
    forbid_window(client, False)
    _trip_with_prior_write(client, board_id, "before")
    result = race(client, board_id)
    assert result["trip"][0] == 200
    assert result["write"][0] == 409

    bucket = bucket_of(client, board_id)
    outcomes = sorted(b["outcome"] for b in bucket)
    assert "写成留缺口" in outcomes
    assert "闩态拒写" in outcomes
    # 双成自检仍为 0：拒写那笔没有被记成
    summary = client.get(f"/api/争用桶/汇总?board_id={board_id}").json()
    assert summary["double_booked_count"] == 0


def test_write_first_feed_gap_not_misattributed(client, board_id):
    """漏喂台账与写成未扳缺口分账，漏喂旁读不被误挂。"""
    set_policy(client, "write_first")
    forbid_window(client, False)
    _trip_with_prior_write(client, board_id)
    client.post("/api/闩/扳闩", json={"board_id": board_id})
    feeds = feed_gaps(client, board_id)
    writes = write_gaps(client, board_id)
    assert len(feeds) == 1 and feeds[0]["kind"] == "漏喂"
    assert len(writes) == 1 and writes[0]["kind"] == "写成未扳"


def test_write_first_no_prior_write_stamp_stays_lit(client, board_id):
    """write_first 臂但扳闩前无写：无缺口，戳直接亮，可正常恢复。"""
    set_policy(client, "write_first")
    forbid_window(client, False)
    r = client.post("/api/闩/扳闩", json={"board_id": board_id})
    assert r.json()["stamped"] is True
    assert r.json()["gap_count"] == 0
    assert write_gaps(client, board_id) == []
    assert client.post("/api/闩/恢复", json={"board_id": board_id}).status_code == 200
