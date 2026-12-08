"""resincast-15 共享夹具：独立临时库 + 脱模点检现场搭建。

主链路「脱模未点检禁开下一模」（乙写法：影子下一模条，勾齐原子升正）。
每个测试文件使用各自的临时数据库，互不污染。
"""
from __future__ import annotations

import os
import tempfile
from typing import Any

from fastapi.testclient import TestClient

from backend.db import bootstrap
from backend.main import app
from backend.config import (
    JOB_STATUS_DEMOLD,
    JOB_STATUS_DRAFT,
    JOB_STATUS_POURING,
)


class F15World:
    """一个隔离的临时数据库现场。"""

    def __init__(self) -> None:
        tmp = tempfile.NamedTemporaryFile(suffix="-rcf15.db", delete=False)
        tmp.close()
        self.db_path = tmp.name
        self._old_env = os.environ.get("RESINCAST_DB")
        os.environ["RESINCAST_DB"] = self.db_path
        # main.py 在导入时即持有 _conn，强制重绑到临时库
        import backend.main as main_mod

        self._main_mod = main_mod
        main_mod._conn = None
        self.conn = bootstrap()
        main_mod._conn = self.conn
        self.client = TestClient(app)

    def login(self, user: str = "cast01", password: str = "cast01") -> dict[str, str]:
        r = self.client.post(
            "/api/login", json={"username": user, "password": password}
        )
        assert r.status_code == 200, r.text
        return {"X-Token": r.json()["token"]}

    def teardown(self) -> None:
        self.conn.close()
        if self._old_env is None:
            os.environ.pop("RESINCAST_DB", None)
        else:
            os.environ["RESINCAST_DB"] = self._old_env
        try:
            os.unlink(self.db_path)
        except OSError:
            pass
        self._main_mod._conn = None

    # ---- 现场搭建 -------------------------------------------------

    def job(self, job_id: int) -> dict[str, Any]:
        from backend.casting import jobs as job_svc

        return job_svc.get_job(self.conn, job_id)

    def stage_unchecked_demold(self) -> dict[str, int]:
        """MOLD-B-02 上一模（工单2）推进到待脱模，点检三格全空白。

        返回模具/工单/房位/料桶的 id 字典。
        """
        from backend import actions_svc

        conn = self.conn
        job2 = self.job(2)
        assert int(job2["mold_id"]) == 2
        # 若种子里工单2还不在待脱模，就走完浇注->固化->脱模全链路
        if job2["status"] != JOB_STATUS_DEMOLD:
            actions_svc.claim_mold(
                conn, mold_id=2, job_id=2, lane="A", operator="cast01"
            )
            if job2["status"] == JOB_STATUS_DRAFT:
                actions_svc.start_pour(
                    conn, job_id=2, vacuum_kpa=90.0, clamp_ok=True,
                    operator="cast01",
                )
            if self.job(2)["status"] == JOB_STATUS_POURING:
                actions_svc.record_pour_weight(
                    conn, job_id=2, pour_weight_g=1200.0,
                    return_weight_g=60.0, operator="cast01",
                )
                actions_svc.enter_curing(
                    conn, job_id=2, bay_id=2, operator="cast01"
                )
                actions_svc.enter_demold(conn, job_id=2, operator="cast01")
        cur = self.job(2)
        assert cur["status"] == JOB_STATUS_DEMOLD
        assert int(cur["demold_checked"]) == 0
        # 脱模钳还搭在模架上：MOLD-B-02 仍记为上一模占用，last_job_id 指向工单2。
        # 上一模进入待脱模时其 mold_claim 已释放，因此下一模面对的唯一门闩
        # 就是脱模点检，而不是「双路抢占用」。
        conn.execute(
            "UPDATE mold_claims SET active = 0, released_at = ? WHERE job_id = 2",
            (cur["updated_at"],),
        )
        conn.execute(
            "UPDATE molds SET status = '占用', last_job_id = 2 WHERE id = 2"
        )
        conn.commit()
        # 房位已在 enter_demold 时释放，按测试需要可重新占用
        return {"mold_id": 2, "prev_job_id": 2, "bay_id": 2, "pail_id": 2}

    def occupy_bay_with_prev_job(self, bay_id: int = 2) -> None:
        """让上一模重新占住固化房位（房位灯还亮）。"""
        conn = self.conn
        conn.execute(
            "UPDATE cure_bays SET status = '固化中', current_job_id = ? WHERE id = ?",
            (2, bay_id),
        )
        conn.commit()

    def create_next_draft(self, job_code: str = "RC-F15-NEXT-01") -> dict[str, Any]:
        """给 MOLD-B-02 挂下一模工单（影子条来源）。"""
        from backend.casting import jobs as job_svc

        return job_svc.create_draft_job(
            self.conn,
            job_code=job_code,
            mold_id=2,
            recipe_id=2,
            pail_id=2,
            is_trial=False,
            operator="cast01",
            note="下一模",
        )

    def submit_check(
        self,
        job_id: int,
        *,
        pins: bool = True,
        parting: bool = True,
        residue: bool = True,
        headers: dict[str, str] | None = None,
        via_api: bool = False,
    ):
        """勾齐脱模点检三格（默认三格全勾）。"""
        if via_api:
            h = headers or self.login()
            return self.client.post(
                f"/api/actions/demold-check/{job_id}",
                headers=h,
                json={
                    "pins_reset": pins,
                    "parting_face_clean": parting,
                    "residue_cleared": residue,
                },
            )
        from backend.casting import demold as demold_svc

        return demold_svc.submit_demold_check(
            self.conn,
            job_id,
            pins_reset=pins,
            parting_face_clean=parting,
            residue_cleared=residue,
            operator="cast01",
        )

    def pail_remain(self, pail_id: int = 2) -> float:
        from backend.inventory import pails as pail_svc

        return float(pail_svc.get_pail(self.conn, pail_id)["remain_kg"])

    def try_pour_next(self, next_job_id: int, headers: dict[str, str] | None = None):
        """对下一模走 占模->开浇 写口，返回 (claim_resp, pour_resp)。"""
        h = headers or self.login()
        claim = self.client.post(
            "/api/actions/claim-mold",
            headers=h,
            json={"mold_id": 2, "job_id": next_job_id, "lane": "A"},
        )
        pour = None
        if claim.status_code == 200:
            pour = self.client.post(
                "/api/actions/pour",
                headers=h,
                json={
                    "job_id": next_job_id,
                    "vacuum_kpa": 90.0,
                    "clamp_ok": True,
                },
            )
        return claim, pour
