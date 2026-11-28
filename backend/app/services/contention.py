"""切槽 / 打红 争用收口。

全局只贯彻一臂：**切槽压住打红**。

规则（写死在库约束与这里，不在对撞瞬间再选型）：
- 切槽与打红都带 base_epoch（读侧看到的收口序号）。落定后 epoch 自增，
  所以同一 base_epoch 的两笔请求，后到的那笔必然看见序号已变。
- 序号已变时：
  - 后到的是打红、且上一笔是切槽 → 打红被压，回执记「挂缺口」，角色不降、连败不涨、
    灯色维持未红；同时在 切红碰撞桶 记一条（胜=切槽，负=打红，双成恒 0），
    并挂一条「切成未红」缺口。
  - 后到的是切槽 → 切槽照落，已落成的打红回执改判「挂缺口」（初判保留落成），
    碰撞桶同样记一条。角色最终回到切槽的新槽，灯色 绿（未红）。
- 缺口由切槽落成、打红正常落成或人工「缺口关闭」收掉；关闭缺口不清零、也不补记
  被压掉的那次红，连败只随切槽成功（归零）或打红落成（+1）变化。
"""

from __future__ import annotations

import sqlite3

from app.services.common import now_iso

ARM = "切槽压住打红"
WINNER = "切槽"
LOSER = "打红"
GAP_KIND = "切成未红"


# ---------- 读侧小工具 ----------


def slot_rows(conn: sqlite3.Connection, board_id: int) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM slots WHERE board_id=? ORDER BY slot_key", (board_id,)
    ).fetchall()


def count_running(conn: sqlite3.Connection, board_id: int) -> int:
    return conn.execute(
        "SELECT COUNT(*) AS c FROM slots WHERE board_id=? AND role='现运行'", (board_id,)
    ).fetchone()["c"]


def active_slot_row(conn: sqlite3.Connection, board_id: int) -> sqlite3.Row | None:
    return conn.execute(
        """
        SELECT s.* FROM slots s JOIN boards b
          ON b.id = s.board_id AND b.active_slot = s.slot_key
        WHERE s.board_id=?
        """,
        (board_id,),
    ).fetchone()


def open_gap(conn: sqlite3.Connection, board_id: int) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM cut_red_gaps WHERE board_id=? AND status='未关' ORDER BY id DESC LIMIT 1",
        (board_id,),
    ).fetchone()


def latest_receipt(
    conn: sqlite3.Connection, board_id: int, kind: str, result: str | None = None
) -> sqlite3.Row | None:
    sql = "SELECT * FROM settle_receipts WHERE board_id=? AND kind=?"
    args: list[object] = [board_id, kind]
    if result is not None:
        sql += " AND result=?"
        args.append(result)
    sql += " ORDER BY id DESC LIMIT 1"
    return conn.execute(sql, args).fetchone()


def receipt_payload(row: sqlite3.Row) -> dict:
    return {
        "receipt_id": row["id"],
        "board_id": row["board_id"],
        "回执": row["kind"],
        "结果": row["result"],
        "初判": row["initial_result"],
        "target_slot": row["target_slot"],
        "role_after": row["role_after"],
        "color_after": row["boot_color_after"],
        "fail_streak_after": row["fail_streak_after"],
        "active_slot_after": row["active_slot_after"],
        "clash_id": row["clash_id"],
        "detail": row["detail"],
        "at": row["at"],
    }


def bucket_payload(row: sqlite3.Row) -> dict:
    return {
        "bucket_id": row["id"],
        "board_id": row["board_id"],
        "winner": row["winner"],
        "loser": row["loser"],
        "first_seen": row["first_seen"],
        "cut_receipt_id": row["cut_receipt_id"],
        "red_receipt_id": row["red_receipt_id"],
        "double_success": row["double_success"],
        "detail": row["detail"],
        "at": row["at"],
    }


def gap_payload(row: sqlite3.Row) -> dict:
    return {
        "gap_id": row["id"],
        "board_id": row["board_id"],
        "clash_id": row["clash_id"],
        "kind": row["kind"],
        "status": row["status"],
        "un_degraded_count": row["un_degraded_count"],
        "fail_streak_at_open": row["fail_streak_at_open"],
        "opened_at": row["opened_at"],
        "closed_at": row["closed_at"],
        "note": row["note"],
    }


# ---------- 写侧小工具 ----------


def _insert_receipt(
    conn: sqlite3.Connection,
    *,
    board_id: int,
    kind: str,
    result: str,
    target_slot: str | None,
    role_after: str | None,
    color_after: str | None,
    fail_streak_after: int | None,
    active_slot_after: str | None,
    clash_id: int | None,
    detail: str,
    ts: str,
) -> int:
    cur = conn.execute(
        """
        INSERT INTO settle_receipts(
          board_id, kind, result, initial_result, target_slot, role_after,
          boot_color_after, fail_streak_after, active_slot_after, clash_id, detail, at
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (
            board_id,
            kind,
            result,
            result,
            target_slot,
            role_after,
            color_after,
            fail_streak_after,
            active_slot_after,
            clash_id,
            detail,
            ts,
        ),
    )
    return int(cur.lastrowid)


def _insert_bucket(
    conn: sqlite3.Connection,
    *,
    board_id: int,
    first_seen: str,
    cut_receipt_id: int | None,
    red_receipt_id: int | None,
    detail: str,
    ts: str,
) -> int:
    cur = conn.execute(
        """
        INSERT INTO clash_bucket(
          board_id, winner, loser, first_seen, cut_receipt_id, red_receipt_id,
          double_success, detail, at
        ) VALUES (?,?,?,?,?,?,0,?,?)
        """,
        (board_id, WINNER, LOSER, first_seen, cut_receipt_id, red_receipt_id, detail, ts),
    )
    return int(cur.lastrowid)


def _open_gap(
    conn: sqlite3.Connection, *, board_id: int, clash_id: int, fail_streak: int, ts: str
) -> int:
    cur = conn.execute(
        """
        INSERT INTO cut_red_gaps(
          board_id, clash_id, kind, status, un_degraded_count,
          fail_streak_at_open, opened_at, note
        ) VALUES (?,?,?,'未关',1,?,?,?)
        """,
        (board_id, clash_id, GAP_KIND, fail_streak, ts, "切槽压住打红，打红未降级"),
    )
    return int(cur.lastrowid)


def _close_open_gaps(conn: sqlite3.Connection, board_id: int, ts: str, note: str) -> None:
    conn.execute(
        """
        UPDATE cut_red_gaps SET status='已关', closed_at=?, note=?
        WHERE board_id=? AND status='未关'
        """,
        (ts, note, board_id),
    )


def _event(conn: sqlite3.Connection, kind: str, ref: str, detail: str, ts: str) -> None:
    conn.execute(
        "INSERT INTO events(kind, ref, detail, at) VALUES (?,?,?,?)",
        (kind, ref, detail, ts),
    )


def _state_after(conn: sqlite3.Connection, board_id: int) -> dict:
    bc = conn.execute("SELECT * FROM boot_chain WHERE board_id=?", (board_id,)).fetchone()
    active = active_slot_row(conn, board_id)
    return {
        "active_slot": active["slot_key"] if active else None,
        "role": active["role"] if active else None,
        "boot_color": active["boot_color"] if active else None,
        "pending_slot": bc["pending_slot"] if bc else None,
        "boot_chain_color": bc["color"] if bc else None,
        "fail_streak": bc["fail_streak"] if bc else None,
        "epoch": bc["epoch"] if bc else None,
        "last_actor": bc["last_actor"] if bc else None,
    }


# ---------- 切槽 ----------


def settle_cut(
    conn: sqlite3.Connection, board_id: int, target_slot: str, base_epoch: int | None
) -> dict:
    board = conn.execute("SELECT * FROM boards WHERE id=?", (board_id,)).fetchone()
    slot = conn.execute(
        "SELECT * FROM slots WHERE board_id=? AND slot_key=?", (board_id, target_slot)
    ).fetchone()
    if not board or not slot:
        raise ValueError("板卡或槽位不存在")
    bc = conn.execute("SELECT * FROM boot_chain WHERE board_id=?", (board_id,)).fetchone()
    if not bc:
        raise ValueError("启动链不存在")

    ts = now_iso()
    pre_streak = bc["fail_streak"]
    stale = base_epoch is not None and base_epoch != bc["epoch"]
    clash_id: int | None = None
    bucket: sqlite3.Row | None = None

    # 切槽压住打红：先关掉旧缺口（新槽接管启动链），再落状态。
    _close_open_gaps(conn, board_id, ts, "切槽续成关闭")

    # 切槽落定即重置启动链：被降级的旧槽灯一律归灰。若留着上一轮的红灯，
    # 旁读会看到「打红回执=挂缺口（未降级）」与「旧槽灯=红」互相矛盾；
    # 也不允许出现绿灯空闲。
    conn.execute(
        "UPDATE slots SET role='空闲', boot_color='灰' WHERE board_id=? AND slot_key!=?",
        (board_id, target_slot),
    )
    conn.execute(
        "UPDATE slots SET role='现运行', boot_color='绿' WHERE id=?", (slot["id"],)
    )
    conn.execute(
        "UPDATE boards SET active_slot=? WHERE id=?", (target_slot, board_id)
    )
    conn.execute(
        """
        UPDATE boot_chain SET pending_slot=NULL, color='绿', fail_streak=0,
               epoch=epoch+1, last_actor='切槽', updated_at=?
        WHERE board_id=?
        """,
        (ts, board_id),
    )

    cut_id = _insert_receipt(
        conn,
        board_id=board_id,
        kind="切槽",
        result="落成",
        target_slot=target_slot,
        role_after="现运行",
        color_after="绿",
        fail_streak_after=0,
        active_slot_after=target_slot,
        clash_id=None,
        detail=f"切到 {target_slot}",
        ts=ts,
    )

    # 上一笔是打红且序号已变：切槽吃掉这次打红，把它的回执改判「挂缺口」。
    # last_actor=='打红' 只可能由「打红落成」写入，所以「最近一笔仍判落成的打红」就是那一笔；
    # 已改判为挂缺口的旧红不再复判，避免重复翻账。
    if stale and bc["last_actor"] == "打红":
        red = latest_receipt(conn, board_id, "打红", result="落成")
        if red is not None:
            bucket_id = _insert_bucket(
                conn,
                board_id=board_id,
                first_seen="打红",
                cut_receipt_id=cut_id,
                red_receipt_id=red["id"],
                detail="打红先落、切槽后压：打红降空闲不成立，角色归切槽新槽",
                ts=ts,
            )
            clash_id = bucket_id
            # 改判后，回执的「落定后状态」必须按臂写实：角色仍是现运行、灯色仍是绿（未红）、
            # 连败没涨。禁止留着红/已降空闲，否则两路回执与盘面对不上。
            conn.execute(
                """
                UPDATE settle_receipts
                   SET result='挂缺口', initial_result='落成', clash_id=?,
                       role_after='现运行', boot_color_after='绿',
                       fail_streak_after=0, active_slot_after=?,
                       detail=detail || '；切槽后压改判挂缺口（未降空闲、未涨连败）'
                 WHERE id=?
                """,
                (bucket_id, target_slot, red["id"]),
            )
            conn.execute(
                "UPDATE settle_receipts SET clash_id=? WHERE id=?", (bucket_id, cut_id)
            )
            _open_gap(
                conn,
                board_id=board_id,
                clash_id=bucket_id,
                fail_streak=pre_streak,
                ts=ts,
            )
            _event(
                conn,
                "切红对撞",
                f"board-{board_id}",
                f"切槽吃红：打红回执#{red['id']} 改判挂缺口",
                ts,
            )
            bucket = conn.execute(
                "SELECT * FROM clash_bucket WHERE id=?", (bucket_id,)
            ).fetchone()

    _event(conn, "切槽", f"board-{board_id}", f"切到 {target_slot}", ts)

    receipt = conn.execute(
        "SELECT * FROM settle_receipts WHERE id=?", (cut_id,)
    ).fetchone()
    gap = open_gap(conn, board_id)
    return {
        "回执": receipt_payload(receipt),
        "对撞": bucket_payload(bucket) if bucket else None,
        "缺口": gap_payload(gap) if gap else None,
        "盘面": _state_after(conn, board_id),
        "臂": ARM,
    }


# ---------- 打红 ----------


def settle_red(
    conn: sqlite3.Connection, board_id: int, color: str, base_epoch: int | None
) -> dict:
    bc = conn.execute("SELECT * FROM boot_chain WHERE board_id=?", (board_id,)).fetchone()
    if not bc:
        raise ValueError("启动链不存在")
    ts = now_iso()
    active = active_slot_row(conn, board_id)

    # 非红探针：只落灯色，不参与切红争用。灯色写穿到现运行槽，
    # 让「角色灯」与「启动色」始终是同一个值——否则读侧重放会拿到两个不同的色。
    if color != "红":
        conn.execute(
            """
            UPDATE boot_chain SET color=?, epoch=epoch+1, last_actor='探针', updated_at=?
            WHERE board_id=?
            """,
            (color, ts, board_id),
        )
        if active is not None:
            conn.execute(
                "UPDATE slots SET boot_color=? WHERE id=?", (color, active["id"])
            )
        rid = _insert_receipt(
            conn,
            board_id=board_id,
            kind="探针",
            result="落成",
            target_slot=active["slot_key"] if active else None,
            role_after=active["role"] if active else None,
            color_after=color,
            fail_streak_after=bc["fail_streak"],
            active_slot_after=active["slot_key"] if active else None,
            clash_id=None,
            detail=f"探针色 {color}",
            ts=ts,
        )
        return {
            "回执": receipt_payload(
                conn.execute("SELECT * FROM settle_receipts WHERE id=?", (rid,)).fetchone()
            ),
            "对撞": None,
            "缺口": None,
            "盘面": _state_after(conn, board_id),
            "臂": ARM,
        }

    running = count_running(conn, board_id)
    # 角色脏（两个槽同时现运行）时打红说不清降谁，回执记失败，盘面不动。
    if running > 1:
        rid = _insert_receipt(
            conn,
            board_id=board_id,
            kind="打红",
            result="失败",
            target_slot=active["slot_key"] if active else None,
            role_after=active["role"] if active else None,
            color_after=bc["color"],
            fail_streak_after=bc["fail_streak"],
            active_slot_after=active["slot_key"] if active else None,
            clash_id=None,
            detail=f"角色脏：{running} 个现运行槽，打红不落",
            ts=ts,
        )
        _event(conn, "打红失败", f"board-{board_id}", f"脏角色 {running} 个现运行", ts)
        gap = open_gap(conn, board_id)
        return {
            "回执": receipt_payload(
                conn.execute("SELECT * FROM settle_receipts WHERE id=?", (rid,)).fetchone()
            ),
            "对撞": None,
            "缺口": gap_payload(gap) if gap else None,
            "盘面": _state_after(conn, board_id),
            "臂": ARM,
        }

    stale = base_epoch is not None and base_epoch != bc["epoch"]

    # 切槽刚过、打红迟到：切槽压住打红，打红挂缺口，不降级、不涨连败、灯色维持未红。
    if stale and bc["last_actor"] == "切槽":
        cut = latest_receipt(conn, board_id, "切槽", result="落成")
        gap = open_gap(conn, board_id)
        if gap is not None:
            clash_id = gap["clash_id"]
            conn.execute(
                "UPDATE cut_red_gaps SET un_degraded_count=un_degraded_count+1 WHERE id=?",
                (gap["id"],),
            )
        else:
            clash_id = _insert_bucket(
                conn,
                board_id=board_id,
                first_seen="切槽",
                cut_receipt_id=cut["id"] if cut else None,
                red_receipt_id=None,
                detail="切槽先落、打红迟到：打红挂未降级缺口",
                ts=ts,
            )
            _open_gap(
                conn,
                board_id=board_id,
                clash_id=clash_id,
                fail_streak=bc["fail_streak"],
                ts=ts,
            )
        # 切槽回执回填对撞编号，桶与两路回执互证，任一侧旁读都能指认同一桶。
        if cut is not None and cut["clash_id"] is None:
            conn.execute(
                "UPDATE settle_receipts SET clash_id=? WHERE id=?", (clash_id, cut["id"])
            )

        rid = _insert_receipt(
            conn,
            board_id=board_id,
            kind="打红",
            result="挂缺口",
            target_slot=active["slot_key"] if active else None,
            role_after=active["role"] if active else None,
            color_after=bc["color"],
            fail_streak_after=bc["fail_streak"],
            active_slot_after=active["slot_key"] if active else None,
            clash_id=clash_id,
            detail="切槽压住打红：未降空闲、未涨连败，缺口待核",
            ts=ts,
        )
        conn.execute(
            "UPDATE clash_bucket SET red_receipt_id=? WHERE id=?", (rid, clash_id)
        )
        bucket_row = conn.execute(
            "SELECT * FROM clash_bucket WHERE id=?", (clash_id,)
        ).fetchone()
        _event(
            conn,
            "切成未红",
            f"board-{board_id}",
            f"打红#{rid} 被切槽压住，挂缺口",
            ts,
        )
        gap = conn.execute(
            "SELECT * FROM cut_red_gaps WHERE clash_id=? ORDER BY id DESC LIMIT 1",
            (clash_id,),
        ).fetchone()
        return {
            "回执": receipt_payload(
                conn.execute("SELECT * FROM settle_receipts WHERE id=?", (rid,)).fetchone()
            ),
            "对撞": bucket_payload(bucket_row),
            "缺口": gap_payload(gap) if gap else None,
            "盘面": _state_after(conn, board_id),
            "臂": ARM,
        }

    # 打红正常落成：灯红、连败 +1（服务端算）、现运行槽降空闲。
    new_streak = bc["fail_streak"] + 1
    conn.execute(
        "UPDATE slots SET role='空闲', boot_color='红' WHERE board_id=? AND role='现运行'",
        (board_id,),
    )
    conn.execute(
        """
        UPDATE boot_chain SET color='红', fail_streak=?, epoch=epoch+1,
               last_actor='打红', updated_at=?
        WHERE board_id=?
        """,
        (new_streak, ts, board_id),
    )
    _close_open_gaps(conn, board_id, ts, "打红落成关闭")
    rid = _insert_receipt(
        conn,
        board_id=board_id,
        kind="打红",
        result="落成",
        target_slot=active["slot_key"] if active else None,
        role_after="空闲",
        color_after="红",
        fail_streak_after=new_streak,
        active_slot_after=active["slot_key"] if active else None,
        clash_id=None,
        detail=f"打红落成，连败 {new_streak}，现运行槽降空闲",
        ts=ts,
    )
    _event(conn, "打红", f"board-{board_id}", f"打红落成，连败 {new_streak}", ts)
    return {
        "回执": receipt_payload(
            conn.execute("SELECT * FROM settle_receipts WHERE id=?", (rid,)).fetchone()
        ),
        "对撞": None,
        "缺口": None,
        "盘面": _state_after(conn, board_id),
        "臂": ARM,
    }


# ---------- 缺口关闭 / 半截回滚 ----------


def close_gap(conn: sqlite3.Connection, board_id: int, note: str | None) -> dict:
    gap = open_gap(conn, board_id)
    if gap is None:
        raise LookupError("没有未关的切成未红缺口")
    ts = now_iso()
    conn.execute(
        "UPDATE cut_red_gaps SET status='已关', closed_at=?, note=? WHERE id=?",
        (ts, note or "人工确认关闭", gap["id"]),
    )
    _event(conn, "缺口关闭", f"board-{board_id}", note or "人工确认关闭", ts)
    closed = conn.execute(
        "SELECT * FROM cut_red_gaps WHERE id=?", (gap["id"],)
    ).fetchone()
    return {
        "缺口": gap_payload(closed),
        "盘面": _state_after(conn, board_id),
        "臂": ARM,
    }


def rollback_half(conn: sqlite3.Connection, board_id: int) -> dict:
    """半截脏角色回滚：以最后一笔收口回执为准复算角色与灯色。"""
    board = conn.execute("SELECT * FROM boards WHERE id=?", (board_id,)).fetchone()
    if not board:
        raise ValueError("板卡不存在")
    last = conn.execute(
        "SELECT * FROM settle_receipts WHERE board_id=? ORDER BY id DESC LIMIT 1",
        (board_id,),
    ).fetchone()
    bc = conn.execute("SELECT * FROM boot_chain WHERE board_id=?", (board_id,)).fetchone()
    if not bc:
        raise ValueError("启动链不存在")

    if last is not None:
        active_slot = last["active_slot_after"] or board["active_slot"]
        active_role = last["role_after"] or "现运行"
        active_color = last["boot_color_after"] or bc["color"]
        streak = last["fail_streak_after"] if last["fail_streak_after"] is not None else bc["fail_streak"]
    else:
        active_slot = board["active_slot"]
        active_role = "现运行"
        active_color = bc["color"]
        streak = bc["fail_streak"]

    ts = now_iso()
    for row in slot_rows(conn, board_id):
        if row["slot_key"] == active_slot:
            conn.execute(
                "UPDATE slots SET role=?, boot_color=? WHERE id=?",
                (active_role, active_color, row["id"]),
            )
        else:
            next_color = "灰" if row["boot_color"] == "绿" else row["boot_color"]
            conn.execute(
                "UPDATE slots SET role='空闲', boot_color=? WHERE id=?",
                (next_color, row["id"]),
            )
    conn.execute(
        "UPDATE boards SET active_slot=? WHERE id=?", (active_slot, board_id)
    )
    conn.execute(
        "UPDATE boot_chain SET color=?, fail_streak=?, updated_at=? WHERE board_id=?",
        (active_color, streak, ts, board_id),
    )
    _event(
        conn,
        "回滚半截",
        f"board-{board_id}",
        f"按回执#{last['id'] if last else '无'} 复算：{active_slot}/{active_role}/{active_color}",
        ts,
    )
    return {
        "盘面": _state_after(conn, board_id),
        "依据回执": receipt_payload(last) if last else None,
        "臂": ARM,
    }
