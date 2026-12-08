"""smokedry-07 并发双请求：两路同时去标同一房次的可售。

用法：
    python mark_sm_f07_sale.py --base http://127.0.0.1:14111 --run R-2401
    python mark_sm_f07_sale.py --base http://127.0.0.1:14117 --run R-2402

脚本先登录取会话牌，再用 barrier 卡住两路请求，尽量让它们同一时刻打进来。
之后读回库页，核对：
- 落账单恰好一笔，房次册 sale_marked 只翻一次；
- 试熏批（R-2402）的可售旗保持为空，意向只留在影子匣。
"""

import argparse
import asyncio
import json
import sys

try:
    from asyncio import Barrier
except ImportError:  # Python 3.10 及以前没有 Barrier
    Barrier = None

import httpx

DEFAULT_USER = "smoke01"
DEFAULT_PASS = "smoke01"


async def _enter(client: httpx.AsyncClient) -> str:
    response = await client.post(
        "/api/smoke/session/enter",
        json={"username": DEFAULT_USER, "password": DEFAULT_PASS},
    )
    response.raise_for_status()
    return response.json()["token"]


async def _strike(client: httpx.AsyncClient, headers: dict, run_code: str):
    async def one(tag: int):
        if Barrier is not None:
            await barrier.wait()
        response = await client.post(
            "/api/smoke/contention/trial-sale-mark",
            json={"run_code": run_code},
            headers=headers,
        )
        return tag, response.status_code, response.text

    barrier = Barrier(2) if Barrier is not None else None
    return await asyncio.gather(one(1), one(2))


def _payloads(results) -> list[dict]:
    out = []
    for tag, status, text in results:
        try:
            out.append({"tag": tag, "status": status, "body": json.loads(text)})
        except ValueError:
            out.append({"tag": tag, "status": status, "body": {"raw": text}})
    return out


async def main() -> int:
    parser = argparse.ArgumentParser(description="smokedry-07 并发双请求标可售")
    parser.add_argument("--base", default="http://127.0.0.1:14111")
    parser.add_argument("--run", default="R-2401")
    args = parser.parse_args()

    async with httpx.AsyncClient(base_url=args.base, timeout=15.0) as client:
        token = await _enter(client)
        headers = {"Authorization": f"Bearer {token}"}
        results = await _strike(client, headers, args.run)
        payloads = _payloads(results)
        page = await client.get("/api/smoke/library", headers=headers)
        page.raise_for_status()
        library = page.json()

    item = next((row for row in library["items"] if row["run_code"] == args.run), None)
    print("== 两路回包 ==")
    for item_resp in payloads:
        body = item_resp["body"]
        obs = body.get("observation", {})
        print(
            f"  路{item_resp['tag']}  HTTP {item_resp['status']}  "
            f"wrote={body.get('wrote')}  reason={obs.get('reason')}  text={obs.get('text')}"
        )

    wrote_count = sum(1 for item_resp in payloads if item_resp["body"].get("wrote") is True)
    print("== 库页回读 ==")
    if item is None:
        print(f"  库页没有房次 {args.run}")
        return 2
    print(json.dumps(item, ensure_ascii=False, indent=2))

    failures = []
    bad = [item_resp for item_resp in payloads if item_resp["status"] != 200]
    if bad:
        failures.append(f"有请求没走成 200：{[item_resp['status'] for item_resp in bad]}")

    trial = bool(item["register"]["trial_only"])
    if trial:
        # 试熏批：整笔撤销，可售旗保持空，意向只留在影子匣。
        if wrote_count != 0:
            failures.append(f"试熏批不许落可售，实落 {wrote_count} 笔")
        if item["sale_marked"] is not False:
            failures.append("试熏批的可售旗应为空")
        if item["shadow_box"] is None or item["shadow_box"]["state"] != "待升正":
            failures.append("试熏批的可售意向应只留在影子匣（待升正）")
        if item["posting"] is not None:
            failures.append("试熏批不该有落账单")
    else:
        if wrote_count != 1:
            failures.append(f"落成笔数应为 1，实为 {wrote_count}")
        if item["posting"] is None:
            failures.append("库页看不到落账单")
        if item["sale_marked"] != 1:
            failures.append("房次册 sale_marked 没翻成 1")

    if failures:
        print("== 判红 ==")
        for line in failures:
            print(f"  - {line}")
        return 1
    print("== 判绿：互斥牌只放一路，落账单一笔 ==" if not trial else "== 判绿：试熏批整笔撤销，意向只留影子匣 ==")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
