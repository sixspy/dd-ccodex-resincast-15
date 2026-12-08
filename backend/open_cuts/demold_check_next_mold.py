"""开切空桩：脱模未点检禁开下一模（resincast-15 主链路已落地）。

门闩真正实现在 backend/casting/demold.py 与 backend/actions_svc.py 的
BEGIN IMMEDIATE 写事务内；本处理器把同一口径接到开切注册表，供统一巡检。
"""
from __future__ import annotations

import sqlite3

from backend.casting import demold as demold_svc
from backend.open_cuts import register


@register("demold_check_next_mold")
def enforce_stub(ctx: dict) -> None:
    """对给定模具校验脱模门闩；ctx 含 conn 与 mold_id 时执行真实门禁。"""
    conn: sqlite3.Connection | None = ctx.get("conn")
    mold_id = ctx.get("mold_id")
    if conn is None or mold_id is None:
        return None
    demold_svc.assert_next_mold_gate_open(conn, int(mold_id))
    return None


def describe() -> str:
    return "脱模未点检禁开下一模"
