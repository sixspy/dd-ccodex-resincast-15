"""resincast-15 乙路红测：工单页影子排程不得误标可开浇 + 两处假绿。

口径（乙写法，唯一写法）：
- 未勾点检的排程只进影子下一模条，正式队列栏不含这套模；
- 勾齐之后原子升正，升正前影子条 can_pour 必须为假；
- 固化房位服务里上一模尚未离房（房位灯还亮）时，新工单只能停在影子条；
- 须知页里的脱模口诀只是口播，不能当成已经勾过；
- 指标台浇注块不得把影子排程算进去。
"""
from __future__ import annotations

import pytest

from tests.rc_f15_helpers import F15World


@pytest.fixture()
def world():
    w = F15World()
    w.stage_unchecked_demold()
    yield w
    w.teardown()


def test_shadow_row_present_but_not_pourable(world: F15World):
    """未点检排程只进影子条，且影子条不得标成可开浇。"""
    h = world.login()
    nxt = world.create_next_draft("RC-F15-YI-SHADOW")
    r = world.client.get("/api/jobs", headers=h)
    assert r.status_code == 200
    items = r.json()["items"]
    row = next(j for j in items if j["id"] == int(nxt["id"]))
    assert row["shadow_schedule"] == 1
    assert row["can_pour"] is False
    # 正式队列（可开浇视图）不得包含这套模
    formal = world.client.get("/api/jobs?queue=formal", headers=h).json()["items"]
    assert all(j["id"] != int(nxt["id"]) for j in formal)
    # 正式队列里凡是待开浇的工单都必须可浇；在制工单 can_pour 为假如常
    from backend.config import JOB_STATUS_DRAFT

    assert all(
        j["can_pour"] is True for j in formal if j["status"] == JOB_STATUS_DRAFT
    )
    assert all(int(j["shadow_schedule"]) == 0 for j in formal)


def test_shadow_row_excluded_from_pouring_metrics(world: F15World):
    """指标台浇注块不得把影子排程算进去。"""
    h = world.login()
    world.create_next_draft("RC-F15-YI-METRIC")
    buckets = world.client.get("/api/metrics/summary", headers=h).json()
    # 影子条仍是待开浇注草稿，不得计入浇注块，也不得虚增 draft 之外的桶
    assert buckets["tiles"]["在浇注"] == 1


def test_bay_lamp_still_on_keeps_next_job_shadow(world: F15World):
    """假绿一：上一模尚未离固化房（房位灯还亮），新工单只能停影子条。"""
    from backend.casting import demold as demold_svc
    from backend import actions_svc
    from backend.rules import RuleError

    world.occupy_bay_with_prev_job(bay_id=2)
    nxt = world.create_next_draft("RC-F15-YI-BAY")
    # 三格点检先勾齐，排除点检门闩干扰，单独验证房位灯门闩
    demold_svc.submit_demold_check(
        world.conn, 2, pins_reset=True, parting_face_clean=True,
        residue_cleared=True, operator="cast01",
    )
    with pytest.raises(RuleError) as ei:
        actions_svc.claim_mold(
            world.conn, mold_id=2, job_id=int(nxt["id"]),
            lane="A", operator="cast01",
        )
    assert "房位" in str(ei.value)
    row = world.job(int(nxt["id"]))
    assert row["shadow_schedule"] == 1
    assert row["can_pour"] is False


def test_handbook_mnemonic_is_not_a_check(world: F15World):
    """假绿三：须知里的脱模口诀不能当成已经勾过。"""
    h = world.login()
    book = world.client.get("/api/handbook", headers=h).json()["sections"]
    demold_sections = [s for s in book if "脱模" in s["title"] + s["body"]]
    assert demold_sections, "须知页应包含脱模口播段落"
    # 口播段落必须显式声明：口诀不等于点检勾选
    assert any("口诀不等于点检" in s["body"] for s in demold_sections)
    # 工单2点检旗仍为 0，且下一模依旧被挡
    assert int(world.job(2)["demold_checked"]) == 0
    nxt = world.create_next_draft("RC-F15-YI-BOOK")
    claim, _ = world.try_pour_next(int(nxt["id"]), headers=h)
    assert claim.status_code == 400


def test_promotion_atomic_after_check_complete(world: F15World):
    """勾齐三格后原子升正：正式队列才出现该模且可开浇。"""
    h = world.login()
    nxt = world.create_next_draft("RC-F15-YI-PROMOTE")
    world.submit_check(2, headers=h, via_api=True)
    row = world.job(int(nxt["id"]))
    assert row["shadow_schedule"] == 0
    assert row["can_pour"] is True
    formal = world.client.get("/api/jobs?queue=formal", headers=h).json()["items"]
    assert any(j["id"] == int(nxt["id"]) for j in formal)
