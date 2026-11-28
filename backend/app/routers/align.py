from __future__ import annotations
from fastapi import APIRouter
from app.db import db
from app.services import contention

router = APIRouter(tags=["校验屏"])


@router.get("/校验")
def align_snapshot():
    with db() as conn:
        slots = conn.execute(
            """
            SELECT s.board_id, b.name AS board_name, s.slot_key, s.role, s.write_state,
                   s.boot_color, b.active_slot
            FROM slots s JOIN boards b ON b.id=s.board_id
            ORDER BY s.board_id, s.slot_key
            """
        ).fetchall()
        boots = conn.execute(
            """
            SELECT board_id, color, fail_streak, pending_slot, epoch, last_actor
            FROM boot_chain ORDER BY board_id
            """
        ).fetchall()
        orders = conn.execute(
            "SELECT id, board_id, target_slot, status FROM flash_orders ORDER BY id DESC LIMIT 20"
        ).fetchall()
        policy = conn.execute("SELECT mode, hold_sec FROM rollback_policy WHERE id=1").fetchone()
        buckets = conn.execute(
            "SELECT * FROM clash_bucket ORDER BY id DESC LIMIT 50"
        ).fetchall()
        receipts = conn.execute(
            "SELECT * FROM settle_receipts ORDER BY id DESC LIMIT 50"
        ).fetchall()
        gaps = conn.execute(
            "SELECT * FROM cut_red_gaps ORDER BY id DESC LIMIT 50"
        ).fetchall()

        boot_rows = []
        for r in boots:
            item = dict(r)
            gap = contention.open_gap(conn, r["board_id"])
            item["缺口"] = contention.gap_payload(gap) if gap else None
            item["切成未红"] = bool(gap) and r["color"] != "红"
            boot_rows.append(item)
        # 每块板的读侧重放：以最后一笔收口回执为准，复算最终角色 + 启动色。
        # 没有回执的历史板（种子态）直接取当前投影，保证旁读永不出现空色。
        replay = []
        for b in conn.execute("SELECT id, name, active_slot FROM boards ORDER BY id").fetchall():
            last = conn.execute(
                "SELECT * FROM settle_receipts WHERE board_id=? ORDER BY id DESC LIMIT 1",
                (b["id"],),
            ).fetchone()
            boot = conn.execute(
                "SELECT color, fail_streak FROM boot_chain WHERE board_id=?", (b["id"],)
            ).fetchone()
            active = conn.execute(
                "SELECT role, boot_color FROM slots WHERE board_id=? AND slot_key=?",
                (b["id"], b["active_slot"]),
            ).fetchone()
            replay.append(
                {
                    "board_id": b["id"],
                    "board_name": b["name"],
                    "active_slot_now": b["active_slot"],
                    "replay_active_slot": (
                        (last["active_slot_after"] if last else None) or b["active_slot"]
                    ),
                    "replay_role": (last["role_after"] if last else None)
                    or (active["role"] if active else None),
                    "replay_color": (last["boot_color_after"] if last else None)
                    or (boot["color"] if boot else None),
                    "replay_fail_streak": (
                        last["fail_streak_after"]
                        if last and last["fail_streak_after"] is not None
                        else (boot["fail_streak"] if boot else None)
                    ),
                    "from_receipt": last["id"] if last else None,
                }
            )

        return {
            "臂": contention.ARM,
            "闪槽投影": [dict(r) for r in slots],
            "启动链投影": boot_rows,
            "写闪近单": [dict(r) for r in orders],
            "回退拨": dict(policy) if policy else {},
            "切红碰撞桶": [contention.bucket_payload(r) for r in buckets],
            "收口回执": [contention.receipt_payload(r) for r in receipts],
            "切成未红缺口": [contention.gap_payload(r) for r in gaps],
            "读侧重放": replay,
        }
