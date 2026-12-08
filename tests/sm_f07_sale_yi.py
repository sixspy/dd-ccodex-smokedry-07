"""smokedry-07 乙路：可售意向先收进影子匣，试熏解除后再原子升正。

契约：
- 试熏未解除：意向只留在影子匣（state=待升正），房次册 sale_marked 仍为 0，
  对账的可售成品数不得把意向算进去。
- 试熏解除（房次册 trial_only 落回 0）之后再点一次：意向原子升正，
  sale_marked=1、意向 state=已升正、落账单只有一笔。
- 可售落账是单选：同一条房次不得既走整笔又走影子升正，也不得出现两笔落账。

当前 trial_sale 是空桩、影子匣没有 sale_intents 表，以下断言应为红灯。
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
    """对账口径：房次册里真正落了可售戳且不是试熏的房次。"""
    conn = connect()
    try:
        row = conn.execute(
            "SELECT COUNT(*) FROM kiln_runs WHERE sale_marked = 1 AND trial_only = 0"
        ).fetchone()
        return int(row[0])
    finally:
        conn.close()


def _intents(run_code: str):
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


def _postings(run_code: str):
    conn = connect()
    try:
        try:
            rows = conn.execute(
                "SELECT route FROM sale_postings WHERE run_code = ? ORDER BY id",
                (run_code,),
            ).fetchall()
        except sqlite3.OperationalError:
            return None
        return [row["route"] for row in rows]
    finally:
        conn.close()


def _clear_trial(run_code: str) -> None:
    """把试熏旗解除，代表当班确已过试熏关；只动这一面旗。"""
    conn = connect()
    try:
        conn.execute(
            "UPDATE kiln_runs SET trial_only = 0 WHERE run_code = ?",
            (run_code,),
        )
        conn.commit()
    finally:
        conn.close()


def test_intent_held_in_shadow_while_still_trial(authed):
    client, headers = authed
    assert _run_row("R-2402")["trial_only"] == 1
    assert _run_row("R-2402")["sale_marked"] == 0
    baseline = _sellable_count()

    response = client.post(
        "/api/smoke/contention/trial-sale-mark",
        json={"run_code": "R-2402"},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["wrote"] is False, "试熏未解除前不许落可售"
    assert payload["observation"].get("route") == "影子升正"
    assert payload["observation"].get("intent_state") == "待升正"

    assert _run_row("R-2402")["sale_marked"] == 0, "升正前可售标记仍空"
    assert _sellable_count() == baseline, "试熏意向不得被对账收成可售成品数"

    intents = _intents("R-2402")
    assert intents == ["待升正"]
    assert _postings("R-2402") == [], "意向阶段不该有落账单"


def test_promotion_is_atomic_after_trial_cleared(authed):
    client, headers = authed
    first = client.post(
        "/api/smoke/contention/trial-sale-mark",
        json={"run_code": "R-2402"},
        headers=headers,
    )
    assert first.status_code == 200, first.text
    assert first.json()["wrote"] is False

    _clear_trial("R-2402")

    second = client.post(
        "/api/smoke/contention/trial-sale-mark",
        json={"run_code": "R-2402"},
        headers=headers,
    )
    assert second.status_code == 200, second.text
    payload = second.json()
    assert payload["wrote"] is True, "试熏解除后应原子升正"
    assert payload["observation"].get("sale_marked") is True
    assert payload["observation"].get("intent_state") == "已升正"

    row = _run_row("R-2402")
    assert row["sale_marked"] == 1
    assert row["trial_only"] == 0

    assert _intents("R-2402") == ["已升正"], "只该有一条升正记录，不得留第二张待升正"
    assert _postings("R-2402") == ["影子升正"], "落账单只能有一笔，且标影子升正"


def test_single_choice_accounting_no_mixing(authed):
    client, headers = authed
    before = _sellable_count()

    whole = client.post(
        "/api/smoke/contention/trial-sale-mark",
        json={"run_code": "R-2401"},
        headers=headers,
    )
    assert whole.status_code == 200, whole.text
    assert whole.json()["wrote"] is True
    assert whole.json()["observation"].get("route") == "整笔"

    again = client.post(
        "/api/smoke/contention/trial-sale-mark",
        json={"run_code": "R-2401"},
        headers=headers,
    )
    assert again.status_code == 200, again.text
    assert again.json()["wrote"] is False, "已落账的房次不能再走另一条路径"
    assert again.json()["observation"].get("reason") in ("已落账", "已有可售戳")

    assert _postings("R-2401") == ["整笔"], "单选口径：同一房次只能有一笔落账"
    assert _sellable_count() == before + 1, "对账只该多一件可售成品，不能两边混算"


def test_library_page_reads_back_all_four_surfaces(authed):
    """库页通读：试销切口、房次册、影子匣、互斥牌四处都能从库页读回来。"""
    client, headers = authed
    page = client.get("/api/smoke/library", headers=headers)
    assert page.status_code == 200, page.text
    body = page.json()
    assert body["cut"]["no"] == 7
    assert body["cut"]["path"] == "/api/smoke/contention/trial-sale-mark"

    items = {item["run_code"]: item for item in body["items"]}
    fish = items["R-2402"]
    assert fish["register"]["trial_only"] is True
    assert fish["register"]["sale_marked"] is False
    assert fish["sellable"] is False
    assert "试熏" in fish["state_text"]
    assert fish["shadow_box"] is None

    # 点一次：试熏批的可售意向进影子匣，库页同一条能读回来。
    client.post(
        "/api/smoke/contention/trial-sale-mark",
        json={"run_code": "R-2402"},
        headers=headers,
    )
    fish = next(
        item
        for item in client.get("/api/smoke/library", headers=headers).json()["items"]
        if item["run_code"] == "R-2402"
    )
    assert fish["register"]["sale_marked"] is False
    assert fish["shadow_box"]["state"] == "待升正"
    assert fish["mutex_holder"] is None
    assert fish["posting"] is None
    assert fish["flavor"]["count"] >= 1, "出库分侧栏仍归风味抽检"

    baseline = next(
        item
        for item in client.get("/api/smoke/library", headers=headers).json()["items"]
        if item["run_code"] == "R-2400"
    )

    # 非试熏落一笔后：库页看得到互斥牌持有人和落账路线。
    client.post(
        "/api/smoke/contention/trial-sale-mark",
        json={"run_code": "R-2401"},
        headers=headers,
    )
    body = client.get("/api/smoke/library", headers=headers).json()
    pork = next(item for item in body["items"] if item["run_code"] == "R-2401")
    assert pork["register"]["sellable"] is True
    assert pork["posting"]["route"] == "整笔"
    assert pork["mutex_holder"] is not None
    assert body["counts"]["sellable"] == 2, "种子 R-2400 已是一件可售成品，落一笔后应为两件"
    assert body["counts"]["held_intent"] == 1
    assert baseline["register"]["sellable"] is True


def test_library_is_fifth_page_before_flavor_and_login_gated(authed, client):
    """五页先开库页，再接风味抽检、房次曲线台、挂杆热力；登录之前一律挡住。"""
    _, headers = authed
    page = client.get("/js/shell.js", headers=headers)
    assert page.status_code == 200
    text = page.text
    order = [
        text.index('{ id: "library", label: "库页" }'),
        text.index('{ id: "flavor", label: "风味抽检" }'),
        text.index('{ id: "curve", label: "房次曲线台" }'),
        text.index('{ id: "rods", label: "挂杆热力" }'),
    ]
    assert order == sorted(order), "页面顺序应为库页 → 风味抽检 → 房次曲线台 → 挂杆热力"
    assert "library_page.js" in text, "库页组件应当被 shell 载入"

    # 库页读取要先登录。
    anonymous = client.get("/api/smoke/library")
    assert anonymous.status_code == 401
