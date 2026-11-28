from __future__ import annotations

import threading

import pytest


BOARD = 1  # edge-01：种子为 A 现运行 / B 空闲


def boot_row(client, board_id=BOARD):
    rows = client.get("/api/启动链").json()
    return next(r for r in rows if r["board_id"] == board_id)


def slot_rows(client, board_id=BOARD):
    return [r for r in client.get("/api/闪槽").json() if r["board_id"] == board_id]


def running_slots(client, board_id=BOARD):
    return [r for r in slot_rows(client, board_id) if r["role"] == "现运行"]


def align(client):
    return client.get("/api/校验").json()


def red(client, board_id=BOARD, base_epoch=None):
    body = {"color": "红"}
    if base_epoch is not None:
        body["base_epoch"] = base_epoch
    return client.post(f"/api/启动链/{board_id}/探针色", json=body)


def cut(client, target, board_id=BOARD, base_epoch=None):
    body = {"board_id": board_id, "target_slot": target}
    if base_epoch is not None:
        body["base_epoch"] = base_epoch
    return client.post("/api/启动链/切槽", json=body)


# ---------------------------------------------------------------- 基线不争用


def test_单切槽落成后角色灯与启动色同笔(client):
    r = cut(client, "B").json()
    assert r["臂"] == "切槽压住打红"
    assert r["回执"]["结果"] == "落成"
    assert r["盘面"]["role"] == "现运行"
    assert r["盘面"]["boot_color"] == "绿"
    assert r["盘面"]["boot_chain_color"] == "绿"

    rows = {s["slot_key"]: s for s in slot_rows(client)}
    assert rows["B"]["role"] == "现运行" and rows["B"]["boot_color"] == "绿"
    assert rows["A"]["role"] == "空闲"
    assert rows["A"]["boot_color"] != "绿"  # 不允许绿灯空闲
    assert boot_row(client)["active_slot"] == "B"
    assert boot_row(client)["fail_streak"] == 0


def test_单打红落成由服务端记连败(client):
    before = boot_row(client)["fail_streak"]
    r = red(client).json()
    assert r["回执"]["结果"] == "落成"
    assert r["盘面"]["boot_chain_color"] == "红"
    assert r["盘面"]["fail_streak"] == before + 1
    assert running_slots(client) == []  # 现运行槽已降空闲
    rows = {s["slot_key"]: s for s in slot_rows(client)}
    assert rows["A"]["role"] == "空闲" and rows["A"]["boot_color"] == "红"


def test_客户端不再能传连败数(client):
    """打红回执里的连败必须由服务端算，旧字段被 pydantic 忽略或拒绝。"""
    before = boot_row(client)["fail_streak"]
    resp = client.post(
        "/api/启动链/1/探针色", json={"color": "红", "fail_streak": 99}
    )
    assert resp.status_code == 200
    assert boot_row(client)["fail_streak"] == before + 1


def test_非红探针灯色写穿到现运行槽(client):
    """角色灯与启动色必须是同一个值，否则读侧重放会拿到两个色。"""
    r = client.post("/api/启动链/2/探针色", json={"color": "黄"}).json()
    assert r["盘面"]["boot_chain_color"] == "黄"
    rows = {s["slot_key"]: s for s in slot_rows(client, 2)}
    assert rows["B"]["role"] == "现运行" and rows["B"]["boot_color"] == "黄"

    data = align(client)
    replay = next(x for x in data["读侧重放"] if x["board_id"] == 2)
    boot = next(x for x in data["启动链投影"] if x["board_id"] == 2)
    assert replay["replay_color"] == rows["B"]["boot_color"] == boot["color"] == "黄"


def test_种子态无回执也能重放(client):
    data = align(client)
    for r in data["读侧重放"]:
        assert r["replay_role"] and r["replay_color"]
        boot = next(x for x in data["启动链投影"] if x["board_id"] == r["board_id"])
        assert r["replay_color"] == boot["color"]


# ---------------------------------------------------------------- 先切后红


def test_先切后红_切槽压住打红挂缺口不降级(client):
    e = boot_row(client)["epoch"]
    cut(client, "B", base_epoch=e)
    r = red(client, base_epoch=e).json()

    assert r["回执"]["结果"] == "挂缺口"
    assert r["盘面"]["role"] == "现运行"  # 禁止装作已降空闲
    assert r["盘面"]["active_slot"] == "B"
    assert r["盘面"]["boot_color"] == "绿"  # 切成未红
    assert r["盘面"]["fail_streak"] == 0  # 没有涨连败
    assert r["对撞"]["winner"] == "切槽" and r["对撞"]["loser"] == "打红"
    assert r["对撞"]["first_seen"] == "切槽"
    assert r["对撞"]["double_success"] == 0
    assert r["缺口"]["kind"] == "切成未红" and r["缺口"]["status"] == "未关"

    boot = boot_row(client)
    assert boot["切成未红"] is True
    assert boot["缺口"]["un_degraded_count"] >= 1

    has_both = {
        (x["回执"], x["结果"]) for x in align(client)["收口回执"] if x["board_id"] == BOARD
    }
    assert ("切槽", "落成") in has_both
    assert ("打红", "挂缺口") in has_both
    assert ("打红", "落成") not in has_both  # 不得双成


# ---------------------------------------------------------------- 先红后切


def test_先红后切_打红回执改判挂缺口角色归切槽新槽(client):
    e = boot_row(client)["epoch"]
    red(client, base_epoch=e)
    r = cut(client, "B", base_epoch=e).json()

    assert r["回执"]["结果"] == "落成"
    assert r["盘面"]["role"] == "现运行"
    assert r["盘面"]["active_slot"] == "B"
    assert r["盘面"]["boot_color"] == "绿"
    assert r["盘面"]["fail_streak"] == 0
    assert r["对撞"]["first_seen"] == "打红"
    assert r["对撞"]["winner"] == "切槽" and r["对撞"]["double_success"] == 0

    receipts = [x for x in align(client)["收口回执"] if x["board_id"] == BOARD]
    red_receipt = next(x for x in receipts if x["回执"] == "打红")
    assert red_receipt["结果"] == "挂缺口"
    assert red_receipt["初判"] == "落成"  # 可核：它曾经落成，被切槽压回
    assert red_receipt["clash_id"] == r["对撞"]["bucket_id"]
    # 改判后回执里的落定状态必须按臂写实，否则两路回执与盘面对不上
    assert red_receipt["role_after"] == "现运行"
    assert red_receipt["color_after"] == "绿"
    assert red_receipt["fail_streak_after"] == 0
    assert red_receipt["active_slot_after"] == "B"

    rows = {s["slot_key"]: s for s in slot_rows(client)}
    assert rows["B"]["role"] == "现运行" and rows["B"]["boot_color"] == "绿"
    assert rows["A"]["role"] == "空闲"
    assert rows["A"]["boot_color"] == "灰"  # 被降级的旧槽不得留红灯，与「未降级」口径对齐
    assert not (rows["A"]["role"] == "现运行" and rows["A"]["boot_color"] == "红")


@pytest.mark.parametrize("cut_first", [True, False])
def test_两臂不得混站_同一对撞只记一条且胜方恒切槽(client, cut_first):
    e = boot_row(client)["epoch"]
    if cut_first:
        cut(client, "B", base_epoch=e)
        red(client, base_epoch=e)
    else:
        red(client, base_epoch=e)
        cut(client, "B", base_epoch=e)

    data = align(client)
    buckets = [b for b in data["切红碰撞桶"] if b["board_id"] == BOARD]
    assert len(buckets) == 1
    assert buckets[0]["winner"] == "切槽"
    assert buckets[0]["loser"] == "打红"
    assert buckets[0]["double_success"] == 0

    boot = boot_row(client)
    assert boot["color"] == "绿" and boot["切成未红"] is True
    assert [r["slot_key"] for r in running_slots(client)] == ["B"]


# ---------------------------------------------------------------- 双人并发落色


def _race(new_client, actions):
    barrier = threading.Barrier(len(actions))
    results = [None] * len(actions)
    errors: list[BaseException] = []

    def run(i, fn):
        try:
            c = new_client()
            barrier.wait(timeout=10)
            results[i] = fn(c).json()
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=run, args=(i, fn)) for i, fn in enumerate(actions)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=20)
    assert not errors, errors
    return results


def test_双人并发_切槽与打红同时落色只按一臂收口(client, new_client):
    e = boot_row(client)["epoch"]
    _race(new_client, [lambda c: cut(c, "B", base_epoch=e), lambda c: red(c, base_epoch=e)])

    tips = [r for r in align(client)["收口回执"] if r["board_id"] == BOARD]
    cut_r = next(r for r in tips if r["回执"] == "切槽")
    red_r = next(r for r in tips if r["回执"] == "打红")
    assert cut_r["结果"] == "落成"
    assert red_r["结果"] == "挂缺口"  # 打红吃切与切槽吃红不许混站

    rows = {s["slot_key"]: s for s in slot_rows(client)}
    assert rows["B"]["role"] == "现运行" and rows["B"]["boot_color"] == "绿"
    assert rows["A"]["role"] == "空闲"
    assert len(running_slots(client)) == 1
    boot = boot_row(client)
    assert boot["color"] == "绿" and boot["切成未红"] is True

    buckets = align(client)["切红碰撞桶"]
    assert len(buckets) == 1 and buckets[0]["double_success"] == 0


def test_双人并发_两路打红不产生半截角色(client, new_client):
    e = boot_row(client)["epoch"]
    _race(new_client, [lambda c: red(c, base_epoch=e), lambda c: red(c, base_epoch=e)])

    rows = {s["slot_key"]: s for s in slot_rows(client)}
    # 要么两个槽都空闲，要么恰一个现运行；不允许两个现运行/绿灯空闲并存
    assert len(running_slots(client)) in (0, 1)
    for s in rows.values():
        assert not (s["role"] == "空闲" and s["boot_color"] == "绿")
    boot = boot_row(client)
    assert boot["color"] == "红"
    assert boot["fail_streak"] == 2  # 两次红各记一次，没有丢更新


# ---------------------------------------------------------------- 半截脏角色回滚


def test_半截脏角色回滚_按回执复算(client, raw_db):
    cut(client, "B")
    conn = raw_db()
    # 人为做半截：角色改了、灯色没跟着落，出现绿灯空闲 + 两个现运行
    conn.execute("UPDATE slots SET role='现运行', boot_color='绿' WHERE board_id=1 AND slot_key='A'")
    conn.execute("UPDATE slots SET role='空闲', boot_color='灰' WHERE board_id=1 AND slot_key='B'")
    conn.execute("UPDATE boot_chain SET color='灰', fail_streak=7 WHERE board_id=1")
    conn.commit()
    conn.close()

    assert len(running_slots(client)) == 1  # A 现运行 / B 空闲：脏

    r = client.post("/api/启动链/1/回滚半截").json()
    assert r["盘面"]["active_slot"] == "B"
    assert r["盘面"]["role"] == "现运行"
    assert r["盘面"]["boot_color"] == "绿"
    assert r["盘面"]["fail_streak"] == 0

    rows = {s["slot_key"]: s for s in slot_rows(client)}
    assert rows["B"]["role"] == "现运行" and rows["B"]["boot_color"] == "绿"
    assert rows["A"]["role"] == "空闲" and rows["A"]["boot_color"] != "绿"
    assert align(client)["读侧重放"][0]["replay_active_slot"] == "B"


# ---------------------------------------------------------------- 打红失败后切槽续成


def test_打红失败后切槽仍续成(client, raw_db):
    conn = raw_db()
    conn.execute("UPDATE slots SET role='现运行' WHERE board_id=1")  # 两个槽都现运行
    conn.commit()
    conn.close()

    r = red(client).json()
    assert r["回执"]["结果"] == "失败"
    assert r["回执"]["detail"].startswith("角色脏")
    assert boot_row(client)["color"] != "红"  # 盘面不动

    c = cut(client, "B").json()
    assert c["回执"]["结果"] == "落成"
    assert c["盘面"]["active_slot"] == "B"
    assert len(running_slots(client)) == 1
    rows = {s["slot_key"]: s for s in slot_rows(client)}
    assert rows["B"]["role"] == "现运行" and rows["A"]["role"] == "空闲"


# ---------------------------------------------------------------- 缺口关闭与连败


def test_缺口关闭不清连败_也不补记被压掉的红(client):
    e = boot_row(client)["epoch"]
    cut(client, "B", base_epoch=e)
    red(client, base_epoch=e)  # 被压，挂缺口，连败仍 0
    assert boot_row(client)["fail_streak"] == 0

    r = client.post("/api/启动链/1/缺口关闭", json={"note": "人工确认"}).json()
    assert r["缺口"]["status"] == "已关"
    assert r["盘面"]["fail_streak"] == 0  # 关闭缺口不得清零或补记
    assert boot_row(client)["切成未红"] is False

    # 缺口关掉后，下一次打红从 0 起算 → 1
    assert red(client).json()["盘面"]["fail_streak"] == 1


def test_打红落成可关闭未关缺口(client):
    e = boot_row(client)["epoch"]
    cut(client, "B", base_epoch=e)
    red(client, base_epoch=e)
    assert boot_row(client)["切成未红"] is True

    r = red(client).json()  # 新一轮、非迟到的红：正常落成
    assert r["回执"]["结果"] == "落成"
    assert r["盘面"]["fail_streak"] == 1
    assert boot_row(client)["切成未红"] is False


# ---------------------------------------------------------------- 读侧重放


def test_读侧最终角色与启动色可重放(client):
    e = boot_row(client)["epoch"]
    red(client, base_epoch=e)
    cut(client, "B", base_epoch=e)

    data = align(client)
    replay = next(x for x in data["读侧重放"] if x["board_id"] == BOARD)
    rows = {s["slot_key"]: s for s in slot_rows(client)}
    boot = boot_row(client)

    assert replay["replay_active_slot"] == boot["active_slot"] == "B"
    assert replay["replay_role"] == rows["B"]["role"] == "现运行"
    assert replay["replay_color"] == rows["B"]["boot_color"] == boot["color"] == "绿"
    assert replay["replay_fail_streak"] == boot["fail_streak"] == 0
    assert data["臂"] == "切槽压住打红"
