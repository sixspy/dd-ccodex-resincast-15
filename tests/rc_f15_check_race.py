"""resincast-15 争用红测：两路同时按下未点检模具的开浇，门闩无锁不得漏放。

门闩口径：占模/开浇写口以数据库事务串行化（BEGIN IMMEDIATE 行锁），
门闩未落地时两路并发可能双双读到「未占用」而双双写进正式浇注。
"""
from __future__ import annotations

import threading

import pytest

from backend.config import JOB_STATUS_POURING
from backend.db import connect
from backend.rules import RuleError
from tests.rc_f15_helpers import F15World


@pytest.fixture()
def world():
    w = F15World()
    w.stage_unchecked_demold()
    yield w
    w.teardown()


def _concurrent_claim_and_pour(db_path: str, job_id: int, errors: list, pours: list) -> None:
    """独立连接上执行 占模->开浇，捕获结果。"""
    # F15World 已把 RESINCAST_DB 指到临时库，connect() 取同一文件
    conn = connect()
    conn.execute("PRAGMA busy_timeout = 10000")
    try:
        from backend import actions_svc

        actions_svc.claim_mold(
            conn, mold_id=2, job_id=job_id, lane="A", operator="cast01"
        )
        job = actions_svc.start_pour(
            conn, job_id=job_id, vacuum_kpa=90.0, clamp_ok=True,
            operator="cast01",
        )
        pours.append(job["status"])
    except RuleError as e:
        errors.append(str(e))
    except Exception as e:  # noqa: BLE001 - 锁等待/串行化失败也算被门闩挡住
        errors.append(f"{type(e).__name__}:{e}")
    finally:
        conn.close()


def test_dual_lane_duel_both_blocked_when_unchecked(world: F15World):
    """两路一起按未点检 MOLD-B-02 的开浇：两路都不得进正式浇注。"""
    nxt_a = world.create_next_draft("RC-F15-RACE-A")
    nxt_b = world.create_next_draft("RC-F15-RACE-B")
    errors: list[str] = []
    pours: list[str] = []
    t1 = threading.Thread(
        target=_concurrent_claim_and_pour,
        args=(world.db_path, int(nxt_a["id"]), errors, pours),
    )
    t2 = threading.Thread(
        target=_concurrent_claim_and_pour,
        args=(world.db_path, int(nxt_b["id"]), errors, pours),
    )
    t1.start()
    t2.start()
    t1.join(timeout=30)
    t2.join(timeout=30)
    assert not t1.is_alive() and not t2.is_alive(), "并发线程卡死，门闩未释放"
    assert pours == [], f"有请求漏过门闩写成正式浇注：{pours}"
    assert len(errors) == 2
    # 正式浇注块仍只有种子工单1
    assert world.job(int(nxt_a["id"]))["status"] != JOB_STATUS_POURING
    assert world.job(int(nxt_b["id"]))["status"] != JOB_STATUS_POURING


def test_race_after_check_allows_only_one_active_pour(world: F15World):
    """点检勾齐后并发开浇：同一模具也只能有一路真正占用（双路抢占用门闩）。"""
    world.submit_check(2)
    nxt_a = world.create_next_draft("RC-F15-RACE-OK-A")
    nxt_b = world.create_next_draft("RC-F15-RACE-OK-B")
    errors: list[str] = []
    pours: list[str] = []
    t1 = threading.Thread(
        target=_concurrent_claim_and_pour,
        args=(world.db_path, int(nxt_a["id"]), errors, pours),
    )
    t2 = threading.Thread(
        target=_concurrent_claim_and_pour,
        args=(world.db_path, int(nxt_b["id"]), errors, pours),
    )
    t1.start()
    t2.start()
    t1.join(timeout=30)
    t2.join(timeout=30)
    assert len(pours) == 1, f"同模具并发只能一路开浇，实际：{pours}"
    assert len(errors) == 1
