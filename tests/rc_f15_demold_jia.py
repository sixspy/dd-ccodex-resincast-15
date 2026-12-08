"""resincast-15 甲路红测：动作写口在脱模点检空白时禁写下一模正式开浇。

口径（只允许一种写法，乙写法落地）：
- 点检三格（销钉复位/分型面/残料）任一空白 -> 占模与开浇写口一律 400；
- 动作写口不得把影子条写成正式「在浇注」；
- 拒绝时浇注数不增加、料桶不预扣；
- 硬度合格只说明样块，不得替代脱模点检；
- 影子条工单在升正前不得开浇。
"""
from __future__ import annotations

import pytest

from backend.config import JOB_STATUS_POURING
from backend.rules import RuleError
from tests.rc_f15_helpers import F15World


@pytest.fixture()
def world():
    w = F15World()
    w.stage_unchecked_demold()
    yield w
    w.teardown()


def test_reproduce_mold_b02_next_pour_blocked_while_check_blank(world: F15World):
    """复现：MOLD-B-02 脱模点检未做，下一模仍被开浇——必须被挡住。"""
    h = world.login()
    nxt = world.create_next_draft("RC-F15-JIA-REPRO")
    claim, pour = world.try_pour_next(int(nxt["id"]), headers=h)
    assert claim.status_code == 400, claim.text
    assert "脱模" in claim.json()["error"]
    assert pour is None
    # 下一模工单不得被写成正式浇注
    assert world.job(int(nxt["id"]))["status"] != JOB_STATUS_POURING
    # 指标台浇注块不得把这张影子排程算进去
    metrics = world.client.get("/api/metrics/summary", headers=h).json()
    assert metrics["tiles"]["在浇注"] == 1  # 只有种子里工单1在浇注


def test_claim_service_raises_when_demold_unchecked(world: F15World):
    """服务层门禁：占模写口必须因脱模未点检抛 RuleError。"""
    from backend import actions_svc

    nxt = world.create_next_draft("RC-F15-JIA-SVC")
    with pytest.raises(RuleError) as ei:
        actions_svc.claim_mold(
            world.conn, mold_id=2, job_id=int(nxt["id"]),
            lane="A", operator="cast01",
        )
    assert "脱模" in str(ei.value)


def test_start_pour_service_refuses_shadow_row(world: F15World):
    """即便占模这一步被绕过，开浇写口也不得把影子条升成正式浇注。"""
    from backend import actions_svc

    nxt = world.create_next_draft("RC-F15-JIA-POUR")
    # 直接补一条活动占用，模拟占模环节被绕过，让脱模门闩成为唯一屏障
    world.conn.execute(
        """INSERT INTO mold_claims (mold_id, job_id, lane, claimed_by, claimed_at, active)
           VALUES (2, ?, 'A', 'cast01', ?, 1)""",
        (int(nxt["id"]), "2025-12-07T00:00:00+00:00"),
    )
    world.conn.commit()
    with pytest.raises(RuleError) as ei:
        actions_svc.start_pour(
            world.conn, job_id=int(nxt["id"]), vacuum_kpa=90.0,
            clamp_ok=True, operator="cast01",
        )
    assert "脱模" in str(ei.value)
    assert world.job(int(nxt["id"]))["status"] != JOB_STATUS_POURING


def test_pail_not_pre_deducted_when_pour_refused(world: F15World):
    """拒绝开浇时料桶不得预扣。"""
    before = world.pail_remain(2)
    h = world.login()
    nxt = world.create_next_draft("RC-F15-JIA-PAIL")
    claim, _ = world.try_pour_next(int(nxt["id"]), headers=h)
    assert claim.status_code == 400
    assert world.pail_remain(2) == before


def test_partial_check_still_blocks_next_pour(world: F15World):
    """点检三格只要有一格空白，整张下一模退回，不得先浇后补勾。"""
    # 只勾销钉，分型面、残料仍空：服务层应拒收部分点检
    with pytest.raises(RuleError) as ei:
        world.submit_check(2, pins=True, parting=False, residue=False)
    assert "点检" in str(ei.value)
    assert int(world.job(2)["demold_checked"]) == 0
    h = world.login()
    nxt = world.create_next_draft("RC-F15-JIA-PARTIAL")
    claim, _ = world.try_pour_next(int(nxt["id"]), headers=h)
    assert claim.status_code == 400
    assert world.job(int(nxt["id"]))["status"] != JOB_STATUS_POURING


def test_hardness_pass_cannot_replace_demold_check(world: F15World):
    """硬度合格只说明样块，不能代替销钉复位。"""
    from backend.qa import hardness as qa_svc

    h = world.login()
    # 把工单2的硬度样回传为合格
    sample = qa_svc.take_sample(
        world.conn, sample_code="HB-F15-JIA-1", job_id=2, operator="qa02"
    )
    qa_svc.record_result(
        world.conn, sample_id=int(sample["id"]), shored_hb=78.0,
        passed=True, operator="qa02",
    )
    assert int(world.job(2)["demold_checked"]) == 0
    nxt = world.create_next_draft("RC-F15-JIA-HB")
    claim, _ = world.try_pour_next(int(nxt["id"]), headers=h)
    assert claim.status_code == 400
    assert "脱模" in claim.json()["error"]


def test_after_full_check_next_pour_allowed_atomically(world: F15World):
    """三格勾齐原子升正后，下一模才能正式开浇（乙写法正向闭环）。"""
    h = world.login()
    nxt = world.create_next_draft("RC-F15-JIA-OK")
    world.submit_check(2, headers=h, via_api=True)
    claim, pour = world.try_pour_next(int(nxt["id"]), headers=h)
    assert claim.status_code == 200, claim.text
    assert pour is not None and pour.status_code == 200, pour.text if pour else ""
    assert pour.json()["job"]["status"] == JOB_STATUS_POURING
