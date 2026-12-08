"""smokedry-07 甲路：试熏旗和可售旗压进同笔，试熏未解除则整笔撤销。

钉下的契约（先红后改）：
- 种子房次 R-2402 是试熏批：trial_only=1，sale_marked=0。
- 对试熏批点「试熏标可售」：整笔撤销，房次册 sale_marked 保持 0；
  试熏旗不动；可售意向只能留在影子匣，state 为「待升正」。
- 对非试熏房次（R-2401）：同一笔写可售，sale_marked 一次落成；重复点不写第二笔。
- 可售落账是单选：试熏批不得同时出现可售戳，也不得被对账收成可售成品数。
- 对照风味抽检：试熏批的样与出库风分不得因这次点戳被改写。

当前 trial_sale 是空桩，以下断言应为红灯。
"""

import sqlite3

from backend.smokehouse.db import connect


def _run_row(run_code: str) -> dict:
    conn = connect()
    try:
        row = conn.execute(
            "SELECT run_code, trial_only, sale_marked FROM kiln_runs WHERE run_code = ?",
            (run_code,),
        ).fetchone()
        return dict(row)
    finally:
        conn.close()


def _sellable_count() -> int:
    """对账口径：只有已落可售戳且不是试熏的房次才算可售成品数。"""
    conn = connect()
    try:
        row = conn.execute(
            "SELECT COUNT(*) FROM kiln_runs WHERE sale_marked = 1 AND trial_only = 0"
        ).fetchone()
        return int(row[0])
    finally:
        conn.close()


def _sale_intents(run_code: str):
    """影子匣 sale_intents 的 state；表还没建时返回 None。"""
    conn = connect()
    try:
        try:
            rows = conn.execute(
                "SELECT state FROM sale_intents WHERE run_code = ? ORDER BY id",
                (run_code,),
            ).fetchall()
        except sqlite3.OperationalError:
            return None
        return [row["state"] for row in rows]
    finally:
        conn.close()


def test_fixture_room_run_is_trial_and_unsold(authed):
    client, headers = authed
    detail = client.get("/api/smoke/kiln-runs/R-2402", headers=headers)
    assert detail.status_code == 200, detail.text
    body = detail.json()
    assert body["trial_only"] is True
    assert body["sale_marked"] is False
    assert "试熏批" in body["kiln_note"]
    assert "已标可售" not in body["kiln_note"]

    row = _run_row("R-2402")
    assert row["trial_only"] == 1
    assert row["sale_marked"] == 0


def test_trial_batch_refused_and_register_stays_zero(authed):
    client, headers = authed
    before = _run_row("R-2402")
    baseline = _sellable_count()

    response = client.post(
        "/api/smoke/contention/trial-sale-mark",
        json={"run_code": "R-2402"},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    observation = payload["observation"]

    assert payload["wrote"] is False, "试熏批这一笔必须整笔撤销"
    assert observation.get("refused") is True, "试熏批要明说拒绝落可售"
    assert observation.get("sale_marked") is False
    assert observation.get("intent_state") == "待升正", "可售意向只能先收进影子匣"

    assert _run_row("R-2402") == before, "试熏旗和可售旗都不许在这一笔试探中被改动"
    assert _sellable_count() == baseline, "试熏批不得被对账收成可售成品数"

    intents = _sale_intents("R-2402")
    assert intents is not None, "影子匣 sale_intents 尚未建表"
    assert intents == ["待升正"], "试熏批只该留一张待升正的意向，不该有可售戳"


def test_trial_refusal_leaves_flavor_and_outbound_alone(authed):
    client, headers = authed
    flavor_before = client.get("/api/smoke/kiln-runs/R-2402/flavor-draws", headers=headers).json()

    response = client.post(
        "/api/smoke/contention/trial-sale-mark",
        json={"run_code": "R-2402"},
        headers=headers,
    )
    assert response.status_code == 200, response.text

    flavor_after = client.get("/api/smoke/kiln-runs/R-2402/flavor-draws", headers=headers).json()
    assert flavor_after["count"] == flavor_before["count"]
    for before, after in zip(flavor_before["draws"], flavor_after["draws"]):
        assert after["verdict"] == before["verdict"]
        assert after["outbound_score"] is None
        assert before["outbound_score"] is None
        assert after["lines"] == before["lines"], "出库分侧栏仍归风味抽检，不许被可售戳改写"


def test_non_trial_whole_entry_writes_sale_once(authed):
    client, headers = authed
    assert _run_row("R-2401")["trial_only"] == 0
    assert _run_row("R-2401")["sale_marked"] == 0

    first = client.post(
        "/api/smoke/contention/trial-sale-mark",
        json={"run_code": "R-2401"},
        headers=headers,
    )
    assert first.status_code == 200, first.text
    payload = first.json()
    assert payload["wrote"] is True, "非试熏房次应当整笔落成可售戳"
    assert payload["observation"].get("sale_marked") is True

    row = _run_row("R-2401")
    assert row["sale_marked"] == 1
    assert row["trial_only"] == 0, "落可售不许顺手改试熏旗"

    second = client.post(
        "/api/smoke/contention/trial-sale-mark",
        json={"run_code": "R-2401"},
        headers=headers,
    )
    assert second.status_code == 200, second.text
    assert second.json()["wrote"] is False, "已有可售戳不许再写第二笔"
    assert _run_row("R-2401")["sale_marked"] == 1


def test_mark_requires_login(client):
    response = client.post(
        "/api/smoke/contention/trial-sale-mark",
        json={"run_code": "R-2402"},
    )
    assert response.status_code == 401
