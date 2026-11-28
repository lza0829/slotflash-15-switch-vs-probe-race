from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.db import db
from app.services import contention

router = APIRouter(tags=["启动链"])


class BootBody(BaseModel):
    board_id: int
    target_slot: str = Field(pattern="^[AB]$")
    # 读侧看到的收口序号；切槽与打红同板对撞时靠它认出「我这笔是迟到的」。
    base_epoch: int | None = None


class BootColorBody(BaseModel):
    color: str = Field(pattern="^(绿|黄|红|灰)$")
    base_epoch: int | None = None


class GapCloseBody(BaseModel):
    note: str | None = None


@router.get("/启动链")
def list_boot():
    with db() as conn:
        rows = conn.execute(
            """
            SELECT c.board_id, b.name AS board_name, b.active_slot, c.pending_slot,
                   c.color, c.fail_streak, c.epoch, c.last_actor, c.updated_at
            FROM boot_chain c
            JOIN boards b ON b.id = c.board_id
            ORDER BY c.board_id
            """
        ).fetchall()
        result = []
        for r in rows:
            item = dict(r)
            gap = conn.execute(
                "SELECT * FROM cut_red_gaps WHERE board_id=? ORDER BY id DESC LIMIT 1",
                (r["board_id"],),
            ).fetchone()
            item["缺口"] = contention.gap_payload(gap) if gap else None
            item["缺口未关"] = bool(gap) and gap["status"] == "未关"
            # 切成未红：切槽已落、启动色不是红，且有未关缺口 —— 启动链页必须露出。
            item["切成未红"] = item["缺口未关"] and r["color"] != "红"
            result.append(item)
        return result


@router.get("/启动链/{board_id}/回执")
def list_receipts(board_id: int, limit: int = Query(default=20, ge=1, le=200)):
    with db() as conn:
        rows = conn.execute(
            "SELECT * FROM settle_receipts WHERE board_id=? ORDER BY id DESC LIMIT ?",
            (board_id, limit),
        ).fetchall()
        return [contention.receipt_payload(r) for r in rows]


@router.post("/启动链/切槽")
def switch_slot(body: BootBody):
    with db(immediate=True) as conn:
        try:
            return contention.settle_cut(
                conn, body.board_id, body.target_slot, body.base_epoch
            )
        except ValueError as exc:
            raise HTTPException(400, str(exc))


@router.post("/启动链/{board_id}/探针色")
def set_boot_color(board_id: int, body: BootColorBody):
    """打红（color=红）与普通探针色走同一条收口。

    fail_streak 一律服务端算：客户端不再传、也不再做 +1，杜绝丢失更新。
    """
    with db(immediate=True) as conn:
        try:
            return contention.settle_red(conn, board_id, body.color, body.base_epoch)
        except ValueError as exc:
            raise HTTPException(404, str(exc))


@router.post("/启动链/{board_id}/缺口关闭")
def close_gap(board_id: int, body: GapCloseBody):
    with db(immediate=True) as conn:
        try:
            return contention.close_gap(conn, board_id, body.note)
        except LookupError as exc:
            raise HTTPException(404, str(exc))


@router.post("/启动链/{board_id}/回滚半截")
def rollback_half(board_id: int):
    with db(immediate=True) as conn:
        try:
            return contention.rollback_half(conn, board_id)
        except ValueError as exc:
            raise HTTPException(400, str(exc))
