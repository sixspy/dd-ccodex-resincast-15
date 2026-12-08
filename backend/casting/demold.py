"""脱模点检三格、影子下一模条与「脱模未点检禁开下一模」门闩。

唯一口径（乙写法）：
- 未勾齐点检的排程只进影子下一模条（shadow_schedule=1），正式队列不含这套模；
- 三格（销钉复位/分型面/残料）同笔原子写入，任一空白整笔退回，不允许先浇后补勾；
- 勾齐且上一模已离固化房后，下一模原子升正（shadow_schedule=0）；
- 门闩在动作写口的写事务内执行（BEGIN IMMEDIATE），并发对打串行化，无双漏。
"""
from __future__ import annotations

import sqlite3
from typing import Any

from backend.config import JOB_STATUS_DEMOLD, JOB_STATUS_DRAFT
from backend.db import row_to_dict, utc_now
from backend.rules import RuleError

# 点检三格：(列名, 中文名)
CHECK_FIELDS: tuple[tuple[str, str], ...] = (
    ("pins_reset", "销钉复位"),
    ("parting_face_clean", "分型面清洁"),
    ("residue_cleared", "残料清除"),
)


def get_check(conn: sqlite3.Connection, job_id: int) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM demold_checks WHERE job_id = ?", (job_id,)
    ).fetchone()
    return row_to_dict(row)


def is_demold_check_complete(conn: sqlite3.Connection, job_id: int) -> bool:
    """三格是否已同笔勾齐。只认真实点检，不认硬度合格，不认须知口诀。"""
    row = get_check(conn, job_id)
    if not row:
        return False
    return all(int(row[col]) == 1 for col, _ in CHECK_FIELDS)


def prev_job_of_mold(conn: sqlite3.Connection, mold_id: int) -> dict[str, Any] | None:
    mold = conn.execute(
        "SELECT last_job_id FROM molds WHERE id = ?", (mold_id,)
    ).fetchone()
    if not mold or not mold["last_job_id"]:
        return None
    row = conn.execute(
        "SELECT * FROM casting_jobs WHERE id = ?", (mold["last_job_id"],)
    ).fetchone()
    return row_to_dict(row) if row else None


def _bay_lamp_on(conn: sqlite3.Connection, job_id: int) -> bool:
    """上一模的房位灯是否还亮（仍占着某间固化房）。"""
    row = conn.execute(
        """
        SELECT b.id FROM cure_bays b
        WHERE b.current_job_id = ? AND b.status <> '空闲'
        """,
        (job_id,),
    ).fetchone()
    return row is not None


def gate_reason_for_next(conn: sqlite3.Connection, mold_id: int) -> str | None:
    """返回门闩拦截原因；放行返回 None。须在 BEGIN IMMEDIATE 事务内调用。"""
    prev = prev_job_of_mold(conn, mold_id)
    if not prev:
        return None
    # 只有上一模还停在待脱模段才受脱模点检门闩约束
    if prev["status"] != JOB_STATUS_DEMOLD:
        return None
    if not is_demold_check_complete(conn, int(prev["id"])):
        return "脱模未点检禁开下一模：销钉/分型面/残料三格未勾齐"
    if _bay_lamp_on(conn, int(prev["id"])):
        return "上一模尚未离固化房，房位灯仍亮，新工单只能停影子条"
    return None


def assert_next_mold_gate_open(conn: sqlite3.Connection, mold_id: int) -> None:
    reason = gate_reason_for_next(conn, mold_id)
    if reason:
        raise RuleError(reason)


def submit_demold_check(
    conn: sqlite3.Connection,
    job_id: int,
    *,
    pins_reset: bool,
    parting_face_clean: bool,
    residue_cleared: bool,
    operator: str,
) -> dict[str, Any]:
    """三格同笔原子提交。任一空白整笔退回，绝不部分落库。"""
    values = {
        "pins_reset": bool(pins_reset),
        "parting_face_clean": bool(parting_face_clean),
        "residue_cleared": bool(residue_cleared),
    }
    blank = [label for col, label in CHECK_FIELDS if not values[col]]
    if blank:
        raise RuleError(
            "脱模点检三格不得留白：" + "、".join(blank) + " 未勾选，整笔退回班长"
        )
    job = conn.execute(
        "SELECT * FROM casting_jobs WHERE id = ?", (job_id,)
    ).fetchone()
    if not job:
        raise RuleError("工单不存在")
    if job["status"] != JOB_STATUS_DEMOLD:
        raise RuleError("仅待脱模工单可做点检")

    conn.execute("BEGIN IMMEDIATE")
    try:
        now = utc_now()
        existing = get_check(conn, job_id)
        if existing:
            conn.execute(
                """
                UPDATE demold_checks
                SET pins_reset = 1, parting_face_clean = 1, residue_cleared = 1,
                    checked_at = ?, operator = ?
                WHERE job_id = ?
                """,
                (now, operator, job_id),
            )
        else:
            conn.execute(
                """
                INSERT INTO demold_checks
                (job_id, pins_reset, parting_face_clean, residue_cleared, checked_at, operator)
                VALUES (?, 1, 1, 1, ?, ?)
                """,
                (job_id, now, operator),
            )
        conn.execute(
            "UPDATE casting_jobs SET demold_checked = 1, updated_at = ?, operator = ? WHERE id = ?",
            (now, operator, job_id),
        )
        # 勾齐后仅当整套门闩（点检+房位灯）都打开，才把影子下一模原子升正
        promoted = _promote_shadow_for_mold(conn, int(job["mold_id"]), now, operator)
        from backend.casting import jobs as job_svc

        job_svc.append_timeline(
            conn, job_id,
            "脱模点检",
            "销钉/分型面/残料三格勾齐"
            + (f"，影子下一模 {promoted} 张原子升正" if promoted else ""),
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    from backend.casting import jobs as job_svc

    return job_svc.get_job(conn, job_id)


def _promote_shadow_for_mold(
    conn: sqlite3.Connection, mold_id: int, now: str, operator: str
) -> int:
    """门闩全开时把同模具影子下一模原子升正；房位灯未灭则维持影子。返回升正张数。"""
    if gate_reason_for_next(conn, mold_id) is not None:
        return 0
    cur = conn.execute(
        """
        SELECT id FROM casting_jobs
        WHERE mold_id = ? AND status = ? AND shadow_schedule = 1
        ORDER BY id ASC
        """,
        (mold_id, JOB_STATUS_DRAFT),
    ).fetchall()
    for row in cur:
        conn.execute(
            "UPDATE casting_jobs SET shadow_schedule = 0, updated_at = ?, operator = ? WHERE id = ?",
            (now, operator, row["id"]),
        )
    return len(cur)


def mark_next_shadow_if_blocked(conn: sqlite3.Connection, job_id: int) -> None:
    """建档/排程时：若同模具上一模门闩未开，新工单落影子条。"""
    job = conn.execute(
        "SELECT mold_id, status, shadow_schedule FROM casting_jobs WHERE id = ?",
        (job_id,),
    ).fetchone()
    if not job or job["status"] != JOB_STATUS_DRAFT:
        return
    blocked = gate_reason_for_next(conn, int(job["mold_id"])) is not None
    conn.execute(
        "UPDATE casting_jobs SET shadow_schedule = ? WHERE id = ?",
        (1 if blocked else 0, job_id),
    )


def decorate_row(conn: sqlite3.Connection, row: dict[str, Any]) -> dict[str, Any]:
    """给工单行补 shadow_schedule / can_pour / 点检三格视图字段。"""
    job_id = int(row["id"])
    shadow = int(row.get("shadow_schedule") or 0)
    row["shadow_schedule"] = shadow
    check = get_check(conn, job_id)
    row["demod_check"] = {
        "pins_reset": bool(int(check["pins_reset"])) if check else False,
        "parting_face_clean": bool(int(check["parting_face_clean"])) if check else False,
        "residue_cleared": bool(int(check["residue_cleared"])) if check else False,
        "complete": is_demold_check_complete(conn, job_id),
    }
    # 可开浇：待开浇工单且不在影子条，且同模具门闩已开
    if row.get("status") == JOB_STATUS_DRAFT:
        row["can_pour"] = shadow == 0 and gate_reason_for_next(
            conn, int(row["mold_id"])
        ) is None
    else:
        row["can_pour"] = False
    return row
