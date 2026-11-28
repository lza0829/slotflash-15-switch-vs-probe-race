from __future__ import annotations

import threading

from app.db import db
from app.services import contention

BOARD = 1


def _boot_epoch(conn) -> int:
    return conn.execute(
        "SELECT epoch FROM boot_chain WHERE board_id=?", (BOARD,)
    ).fetchone()["epoch"]


def _run_concurrently(fns):
    barrier = threading.Barrier(len(fns))
    out = [None] * len(fns)
    errs: list[BaseException] = []

    def wrap(i, fn):
        try:
            barrier.wait(timeout=10)
            out[i] = fn()
        except BaseException as exc:  # noqa: BLE001
            errs.append(exc)

    ts = [threading.Thread(target=wrap, args=(i, fn)) for i, fn in enumerate(fns)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(timeout=25)
    assert not errs, errs
    return out


def test_真并发_切槽与打红同号对撞(client):
    """两个独立 sqlite 连接同时抢一笔：BEGIN IMMEDIATE 串行化，后到者按臂收口。"""
    with db() as conn:
        epoch = _boot_epoch(conn)

    def do_cut():
        with db(immediate=True) as conn:
            return contention.settle_cut(conn, BOARD, "B", epoch)

    def do_red():
        with db(immediate=True) as conn:
            return contention.settle_red(conn, BOARD, "红", epoch)

    cut_res, red_res = _run_concurrently([do_cut, do_red])

    # 谁先拿锁不定，但终态必须收敛：切槽落成，红不双成。
    assert cut_res["回执"]["结果"] == "落成"
    assert red_res["回执"]["结果"] in ("落成", "挂缺口")

    data = client.get("/api/校验").json()
    buckets = [b for b in data["切红碰撞桶"] if b["board_id"] == BOARD]
    assert len(buckets) == 1
    assert buckets[0]["double_success"] == 0

    # 终态里打红回执已按臂定案为挂缺口（若它先落成，切槽后压改判）
    red_final = [
        r
        for r in data["收口回执"]
        if r["board_id"] == BOARD and r["回执"] == "打红"
    ]
    assert red_final[0]["结果"] == "挂缺口"

    receipts = {r["receipt_id"]: r for r in data["收口回执"]}
    ids = [i for i in (buckets[0]["cut_receipt_id"], buckets[0]["red_receipt_id"]) if i]
    landed = [i for i in ids if receipts[i]["结果"] == "落成"]
    assert len(landed) == 1  # 恰好切槽一笔落成

    boot = [r for r in data["启动链投影"] if r["board_id"] == BOARD][0]
    assert boot["color"] == "绿" and boot["切成未红"] is True
    assert boot["fail_streak"] == 0


def test_真并发_两笔打红各自记账不丢更新(client):
    with db() as conn:
        epoch = _boot_epoch(conn)

    def do_red():
        with db(immediate=True) as conn:
            return contention.settle_red(conn, BOARD, "红", epoch)

    _run_concurrently([do_red, do_red])

    data = client.get("/api/校验").json()
    boot = [r for r in data["启动链投影"] if r["board_id"] == BOARD][0]
    assert boot["color"] == "红"
    assert boot["fail_streak"] == 2

    reds = [r for r in data["收口回执"] if r["board_id"] == BOARD and r["回执"] == "打红"]
    assert len(reds) == 2
    assert sorted(r["fail_streak_after"] for r in reds) == [1, 2]


def test_桶与两路回执互证_每桶只有一胜(client):
    with db() as conn:
        epoch = _boot_epoch(conn)

    def do_cut():
        with db(immediate=True) as conn:
            return contention.settle_cut(conn, BOARD, "B", epoch)

    def do_red():
        with db(immediate=True) as conn:
            return contention.settle_red(conn, BOARD, "红", epoch)

    _run_concurrently([do_cut, do_red])

    data = client.get("/api/校验").json()
    by_id = {r["receipt_id"]: r for r in data["收口回执"]}
    for b in data["切红碰撞桶"]:
        assert b["winner"] == "切槽" and b["loser"] == "打红"
        assert b["double_success"] == 0
        ids = [i for i in (b["cut_receipt_id"], b["red_receipt_id"]) if i]
        assert len(ids) >= 1
        assert sum(1 for i in ids if by_id[i]["结果"] == "落成") <= 1
        for i in ids:
            assert by_id[i]["clash_id"] == b["bucket_id"]

    # 读侧重放与盘面一致
    replay = [x for x in data["读侧重放"] if x["board_id"] == BOARD][0]
    slots = {s["slot_key"]: s for s in data["闪槽投影"] if s["board_id"] == BOARD}
    boot = [r for r in data["启动链投影"] if r["board_id"] == BOARD][0]
    assert replay["replay_active_slot"] == replay["active_slot_now"]
    assert replay["replay_role"] == slots[replay["replay_active_slot"]]["role"]
    assert replay["replay_color"] == slots[replay["replay_active_slot"]]["boot_color"]
    assert replay["replay_color"] == boot["color"]
    assert replay["replay_fail_streak"] == boot["fail_streak"]
    assert sum(1 for s in slots.values() if s["role"] == "现运行") == 1
