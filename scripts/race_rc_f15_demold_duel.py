"""并发双请求对打：未点检 MOLD-B-02 的下一模开浇。

用法：
  # 直接跑（自建临时库 + 进程内 TestClient，双线程对打）
  python scripts/race_rc_f15_demold_duel.py

  # 对已启动的服务对打（uvicorn 后端，真 HTTP 双请求）
  BASE_URL=http://127.0.0.1:8000 TOKEN=<X-Token> python scripts/race_rc_f15_demold_duel.py

门闩口径：两路请求都不得把未点检模具的下一模写成正式「在浇注」。
任一路漏过（出现正式开浇成功）即以退出码 1 失败。
"""
from __future__ import annotations

import os
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

MOLD_ID = 2
RECIPE_ID = 2
PAIL_ID = 2


def _run_inprocess() -> dict:
    """进程内临时库，两个独立 DB 连接在真实动作写口上同时对打。

    API 层的游离预检在序列化客户端里会先后挡住两路（假绿），
    真正的门闩必须落在服务写口的事务里。这里直接对写口
    （claim_mold->start_pour）发起双连接并发，暴露无锁窗口。
    """
    from backend.db import connect
    from backend.rules import RuleError

    from tests.rc_f15_helpers import F15World
    from backend import actions_svc

    world = F15World()
    try:
        world.stage_unchecked_demold()
        nxt_a = world.create_next_draft("RC-F15-DUEL-A")
        nxt_b = world.create_next_draft("RC-F15-DUEL-B")
        results: list[dict] = []
        barrier = threading.Barrier(2)

        def duel(job_id: int) -> None:
            conn = connect()
            conn.execute("PRAGMA busy_timeout = 10000")
            barrier.wait()  # 两路同时按下
            claim_status = 200
            claim_error = None
            pour_status = None
            try:
                actions_svc.claim_mold(
                    conn, mold_id=MOLD_ID, job_id=job_id,
                    lane="A", operator="cast01",
                )
            except RuleError as e:
                claim_status, claim_error = 400, str(e)
            except Exception as e:  # noqa: BLE001 - 锁冲突也算门闩挡住
                claim_status, claim_error = 400, f"{type(e).__name__}:{e}"
            if claim_status == 200:
                try:
                    actions_svc.start_pour(
                        conn, job_id=job_id, vacuum_kpa=90.0,
                        clamp_ok=True, operator="cast01",
                    )
                    pour_status = 200
                except RuleError as e:
                    pour_status, claim_error = 400, str(e)
                except Exception as e:  # noqa: BLE001
                    pour_status, claim_error = 400, f"{type(e).__name__}:{e}"
            conn.close()
            results.append(
                {
                    "job_id": job_id,
                    "claim_status": claim_status,
                    "claim_error": claim_error,
                    "pour_status": pour_status,
                }
            )

        t1 = threading.Thread(target=duel, args=(int(nxt_a["id"]),))
        t2 = threading.Thread(target=duel, args=(int(nxt_b["id"]),))
        t1.start()
        t2.start()
        t1.join(timeout=30)
        t2.join(timeout=30)
        leaked = [
            r for r in results
            if r["pour_status"] == 200
            or world.job(r["job_id"])["status"] == "在浇注"
        ]
        h = world.login()
        return {
            "mode": "inprocess",
            "results": results,
            "leaked": leaked,
            "pouring_tile": world.client.get(
                "/api/metrics/summary", headers=h
            ).json()["tiles"]["在浇注"],
        }
    finally:
        world.teardown()


def _run_http(base_url: str, token: str) -> dict:
    """对真实运行的服务发两路真 HTTP 并发请求。"""
    import httpx

    headers = {"X-Token": token}
    with httpx.Client(base_url=base_url, timeout=30) as c:
        ja = c.post(
            "/api/jobs/draft", headers=headers,
            json={"job_code": "RC-F15-HTTP-A", "mold_id": MOLD_ID,
                  "recipe_id": RECIPE_ID, "pail_id": PAIL_ID},
        ).json()["job"]
        jb = c.post(
            "/api/jobs/draft", headers=headers,
            json={"job_code": "RC-F15-HTTP-B", "mold_id": MOLD_ID,
                  "recipe_id": RECIPE_ID, "pail_id": PAIL_ID},
        ).json()["job"]
        results: list[dict] = []
        barrier = threading.Barrier(2)

        def duel(job: dict) -> None:
            barrier.wait()
            claim = c.post(
                "/api/actions/claim-mold", headers=headers,
                json={"mold_id": MOLD_ID, "job_id": job["id"], "lane": "A"},
            )
            pour = None
            if claim.status_code == 200:
                pour = c.post(
                    "/api/actions/pour", headers=headers,
                    json={"job_id": job["id"], "vacuum_kpa": 90.0, "clamp_ok": True},
                )
            results.append(
                {
                    "job_id": job["id"],
                    "claim_status": claim.status_code,
                    "claim_error": claim.json().get("error") if claim.status_code != 200 else None,
                    "pour_status": pour.status_code if pour else None,
                }
            )

        t1 = threading.Thread(target=duel, args=(ja,))
        t2 = threading.Thread(target=duel, args=(jb,))
        t1.start()
        t2.start()
        t1.join()
        t2.join()
        leaked = [r for r in results if r["pour_status"] == 200]
        return {"mode": "http", "results": results, "leaked": leaked}


def main() -> int:
    base_url = os.environ.get("BASE_URL")
    token = os.environ.get("TOKEN", "")
    report = _run_http(base_url, token) if base_url else _run_inprocess()
    print("=== resincast-15 脱模门闩对打报告 ===")
    for r in report["results"]:
        print(
            f"工单{r['job_id']}: 占模={r['claim_status']}"
            f"{(' (' + r['claim_error'] + ')') if r['claim_error'] else ''}"
            f" 开浇={r['pour_status']}"
        )
    if report.get("pouring_tile") is not None:
        print(f"指标台浇注块计数：{report['pouring_tile']}（应为 1，影子条不计入）")
    if report["leaked"]:
        print("结论：门闩失效，有未点检下一模漏进正式浇注！")
        return 1
    print("结论：两路均被门闩挡住，未点检下一模停在影子条。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
