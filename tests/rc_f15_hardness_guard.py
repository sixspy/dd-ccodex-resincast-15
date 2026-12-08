"""resincast-15 硬度侧专测：硬度合格只说明样块，不能代替脱模点检。

口径：脱模三格未勾齐时，即便硬度样全部合格、双戳齐全，
也不得盖脱模合格把工单推到「合格待出」。
"""
from __future__ import annotations

import pytest

from backend.rules import RuleError
from tests.rc_f15_helpers import F15World


@pytest.fixture()
def world():
    w = F15World()
    w.stage_unchecked_demold()
    yield w
    w.teardown()


def test_release_rejected_even_when_hardness_passes(world: F15World):
    """硬度全合格 + 双戳齐全，但脱模点检空白 -> 仍拒绝放行。"""
    from backend.config import JOB_STATUS_RELEASE
    from backend.qa import hardness as qa_svc

    conn = world.conn
    # 种子里工单2有一个待检样，先回传合格，再补一个样也合格
    qa_svc.record_result(
        conn, sample_id=1, shored_hb=80.0, passed=True, operator="qa02"
    )
    s2 = qa_svc.take_sample(
        conn, sample_code="HB-F15-QA-2", job_id=2, operator="qa02"
    )
    qa_svc.record_result(
        conn, sample_id=int(s2["id"]), shored_hb=82.0, passed=True,
        operator="qa02",
    )
    # 盖齐真空+硬度双戳
    qa_svc.stamp_release(
        conn, 2, vacuum=True, hardness=True, operator="qa02"
    )
    assert int(world.job(2)["demold_checked"]) == 0
    with pytest.raises(RuleError) as ei:
        qa_svc.try_mark_release(conn, 2, "qa02")
    assert "脱模" in str(ei.value)
    assert world.job(2)["status"] != JOB_STATUS_RELEASE


def test_release_allowed_after_real_demold_check(world: F15World):
    """真正勾齐脱模三格 + 硬度合格 + 双戳 -> 才放行。"""
    from backend.config import JOB_STATUS_RELEASE
    from backend.qa import hardness as qa_svc

    conn = world.conn
    qa_svc.record_result(
        conn, sample_id=1, shored_hb=80.0, passed=True, operator="qa02"
    )
    qa_svc.stamp_release(conn, 2, vacuum=True, hardness=True, operator="qa02")
    world.submit_check(2)
    out = qa_svc.try_mark_release(conn, 2, "qa02")
    assert out["status"] == JOB_STATUS_RELEASE
