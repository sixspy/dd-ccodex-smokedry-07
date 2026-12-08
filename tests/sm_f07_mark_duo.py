"""smokedry-07 争用：互斥牌——两路同时标可售，只许落成一笔。

契约：
- 同一房次被两路并发请求标可售时，互斥牌只放行一路；落账单恰好一笔，
  房次册 sale_marked 只翻一次。
- 另一路回包 200 但 wrote=False，理由要指向互斥牌或已落账，
  不得出现「两笔都落成」。

当前 trial_sale 是空桩、影子匣/互斥牌都没有落写入口，以下断言应为红灯。
"""

import asyncio

import httpx

from backend.smokehouse.db import connect


def _postings(run_code: str):
    conn = connect()
    try:
        try:
            rows = conn.execute(
                "SELECT route FROM sale_postings WHERE run_code = ? ORDER BY id",
                (run_code,),
            ).fetchall()
        except Exception:
            return None
        return [row["route"] for row in rows]
    finally:
        conn.close()


def _sale_marked(run_code: str) -> int:
    conn = connect()
    try:
        row = conn.execute(
            "SELECT sale_marked FROM kiln_runs WHERE run_code = ?",
            (run_code,),
        ).fetchone()
        return int(row[0])
    finally:
        conn.close()


async def _two_marks(client: httpx.AsyncClient, run_code: str):
    return await asyncio.gather(
        client.post(
            "/api/smoke/contention/trial-sale-mark",
            json={"run_code": run_code},
        ),
        client.post(
            "/api/smoke/contention/trial-sale-mark",
            json={"run_code": run_code},
        ),
    )


def test_duo_requests_only_one_posting(authed):
    client, headers = authed
    from backend.smokehouse.app import create_app

    async def run():
        transport = httpx.ASGITransport(app=create_app())
        async with httpx.AsyncClient(transport=transport, base_url="http://test", headers=headers) as async_client:
            return await _two_marks(async_client, "R-2401")

    responses = asyncio.run(run())
    assert [r.status_code for r in responses] == [200, 200], [r.text for r in responses]

    payloads = [r.json() for r in responses]
    wrote_count = sum(1 for item in payloads if item["wrote"] is True)
    assert wrote_count == 1, "互斥牌只该放行一路，不能两笔都落成"

    refused = next(item for item in payloads if item["wrote"] is False)
    text = refused["observation"]["text"]
    assert (
        ("互斥" in text)
        or ("已落账" in text)
        or ("已有可售" in text)
        or ("已有" in text and "落账" in text)
    ), text

    assert _postings("R-2401") == ["整笔"], "落账单必须恰好一笔"
    assert _sale_marked("R-2401") == 1


def test_duo_does_not_double_count(authed):
    client, headers = authed
    run_code = "R-2398"
    assert _sale_marked(run_code) == 0

    from backend.smokehouse.app import create_app

    async def run():
        transport = httpx.ASGITransport(app=create_app())
        async with httpx.AsyncClient(transport=transport, base_url="http://test", headers=headers) as async_client:
            return await _two_marks(async_client, run_code)

    responses = asyncio.run(run())
    assert [r.status_code for r in responses] == [200, 200]

    payloads = [r.json() for r in responses]
    assert sum(1 for item in payloads if item["wrote"] is True) == 1
    assert _postings(run_code) in (["整笔"], ["影子升正"]), "只能有一条落账路线"
    assert _sale_marked(run_code) == 1


def test_duo_on_trial_batch_never_posts(authed):
    """两路同时标试熏批：两路都不许落可售，意向只收成一张。"""
    client, headers = authed
    run_code = "R-2402"
    assert _sale_marked(run_code) == 0

    from backend.smokehouse.app import create_app

    async def run():
        transport = httpx.ASGITransport(app=create_app())
        async with httpx.AsyncClient(transport=transport, base_url="http://test", headers=headers) as async_client:
            return await _two_marks(async_client, run_code)

    responses = asyncio.run(run())
    assert [r.status_code for r in responses] == [200, 200], [r.text for r in responses]

    payloads = [r.json() for r in responses]
    assert sum(1 for item in payloads if item["wrote"] is True) == 0, "试熏批两路都不许落可售"
    assert _sale_marked(run_code) == 0
    assert _postings(run_code) == [], "试熏批不该有落账单"

    conn = connect()
    try:
        rows = conn.execute(
            "SELECT state FROM sale_intents WHERE run_code = ?",
            (run_code,),
        ).fetchall()
    finally:
        conn.close()
    assert [row["state"] for row in rows] == ["待升正"], "并发两路只该收成一张待升正意向"
