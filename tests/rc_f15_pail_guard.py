"""resincast-15 假绿二专测：料桶库存服务不得因未放行排程预扣。

口径：
- 脱模点检空白时，下一模被挡在影子条，料桶余量必须分文不动；
- 只有正式浇注记重才同笔扣减；
- 影子条工单即使被强行调记重，也必须被拒绝，不触发扣减。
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


def test_pail_untouched_while_next_mold_shadow(world: F15World):
    """建影子排程 + 尝试开浇被挡，料桶余量不得变化。"""
    before = world.pail_remain(2)
    h = world.login()
    nxt = world.create_next_draft("RC-F15-PAIL-SHADOW")
    claim, _ = world.try_pour_next(int(nxt["id"]), headers=h)
    assert claim.status_code == 400
    assert world.pail_remain(2) == before
    # 扣减事件不得留下任何痕迹
    n_events = world.conn.execute(
        "SELECT COUNT(*) FROM pour_events WHERE event_type = '料桶扣减'"
    ).fetchone()[0]
    assert n_events == 0


def test_force_weight_on_shadow_rejected_without_deduction(world: F15World):
    """绕过页面直接对影子工单记重：拒绝且不扣桶。"""
    from backend import actions_svc

    nxt = world.create_next_draft("RC-F15-PAIL-FORCE")
    before = world.pail_remain(2)
    with pytest.raises(RuleError):
        actions_svc.record_pour_weight(
            world.conn, job_id=int(nxt["id"]), pour_weight_g=500.0,
            return_weight_g=20.0, operator="cast01",
        )
    assert world.pail_remain(2) == before


def test_pail_deducted_only_after_formal_pour(world: F15World):
    """正向：升正后正式浇注记重，料桶才按实扣减。"""
    from backend import actions_svc

    world.occupy_bay_with_prev_job(2)
    world.submit_check(2)
    from backend.cure import bays as bay_svc

    bay_svc.release_bay(world.conn, 2, "cast01")
    world.submit_check(2)
    h = world.login()
    nxt = world.create_next_draft("RC-F15-PAIL-OK")
    before = world.pail_remain(2)
    claim, pour = world.try_pour_next(int(nxt["id"]), headers=h)
    assert claim.status_code == 200 and pour.status_code == 200
    actions_svc.record_pour_weight(
        world.conn, job_id=int(nxt["id"]), pour_weight_g=1500.0,
        return_weight_g=70.0, operator="cast01",
    )
    assert round(before - world.pail_remain(2), 3) == 1.5
