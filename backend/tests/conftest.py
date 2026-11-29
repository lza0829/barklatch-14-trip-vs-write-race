from __future__ import annotations
import os
import tempfile
import threading

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(monkeypatch):
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    for suffix in ("", "-wal", "-shm"):
        try:
            os.unlink(tmp.name + suffix)
        except OSError:
            pass
    monkeypatch.setenv("BARKLATCH_DB", tmp.name)
    from app.main import app
    from app.services import faults
    faults.FAIL_AFTER_LOCK.update(trip=False, write=False, recover=False)
    # raise_server_exceptions=False：故障注入的 500 走真实 HTTP 响应，便于断言整笔回滚
    with TestClient(app, raise_server_exceptions=False) as c:
        c._faults = faults
        yield c
    for suffix in ("", "-wal", "-shm"):
        try:
            os.unlink(tmp.name + suffix)
        except OSError:
            pass


@pytest.fixture()
def board_id(client) -> int:
    return client.get("/api/板卡").json()[0]["id"]


def set_policy(client, policy: str):
    r = client.post("/api/板规", json={"key": "contention_policy", "value": policy})
    assert r.status_code == 200, r.text


def forbid_window(client, forbid: bool):
    r = client.post(
        "/api/板规",
        json={"key": "forbid_write_during_window", "value": "1" if forbid else "0"},
    )
    assert r.status_code == 200, r.text


def race(client, bid: int, write_delay: float = 0.02):
    """扳写抢锁：并发发起扳闩与试写，返回两路 (状态码, json)。"""
    out: list = []

    def do_trip():
        r = client.post("/api/闩/扳闩", json={"board_id": bid})
        out.append(("trip", r.status_code, r.json()))

    def do_write():
        if write_delay:
            threading.Event().wait(write_delay)
        r = client.post("/api/写口/试写", json={"board_id": bid, "payload": "race-payload"})
        out.append(("write", r.status_code, r.json()))

    t1 = threading.Thread(target=do_trip)
    t2 = threading.Thread(target=do_write)
    t1.start()
    t2.start()
    t1.join()
    t2.join()
    return {name: (code, body) for name, code, body in out}


def writes_of(client, bid: int):
    return client.get(f"/api/写口?board_id={bid}").json()


def bucket_of(client, bid: int):
    return client.get(f"/api/争用桶?board_id={bid}").json()


def write_gaps(client, bid: int):
    return [
        g for g in client.get(f"/api/漏喂?board_id={bid}&kind=写成未扳").json()
        if g["status"] == "待补"
    ]


def feed_gaps(client, bid: int):
    return client.get(f"/api/漏喂?board_id={bid}&kind=漏喂").json()
