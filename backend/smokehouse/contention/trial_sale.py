"""可售落账：试熏批不许被库页标成可售成品。

落账口径（单选，两边不混用）：
- 试熏批：整笔撤销，房次册 sale_marked 保持 0；可售意向只收进影子匣（待升正）。
- 非试熏：互斥牌、落账单和 sale_marked 压在同一事务里整笔落成，路线记「整笔」。
- 试熏已解除且影子匣里有待升正意向：原子升正，路线记「影子升正」。
同一房次只许一笔落账；互斥牌挡并发，落账单的唯一约束挡重放。
"""

from backend.smokehouse.lookup import require_run
from backend.smokehouse.mutex import claim_sale
from backend.smokehouse.pending import settle
from backend.smokehouse.shadow import hold_intent, intent_for, promote_intent

CUT_NO = 7
TITLE = "试熏批被库页标成可售成品"
PATH = "/api/smoke/contention/trial-sale-mark"

ROUTE_WHOLE = "整笔"
ROUTE_SHADOW = "影子升正"


def _posting(conn, run_code: str) -> dict | None:
    row = conn.execute(
        "SELECT route, operator, posted_at FROM sale_postings WHERE run_code = ?",
        (run_code,),
    ).fetchone()
    return None if row is None else dict(row)


def _insert_posting(conn, run_code: str, route: str, operator: str) -> bool:
    from backend.smokehouse.clock import now_text

    cursor = conn.execute(
        "INSERT INTO sale_postings (run_code, route, operator, posted_at) VALUES (?, ?, ?, ?) "
        "ON CONFLICT(run_code) DO NOTHING",
        (run_code, route, operator, now_text()),
    )
    return cursor.rowcount == 1


def _mark_sale(conn, run_code: str) -> None:
    conn.execute("UPDATE kiln_runs SET sale_marked = 1 WHERE run_code = ?", (run_code,))


def mark_trial_sale(conn, run_code: str, *, operator: str) -> dict:
    run = require_run(conn, run_code)
    posting = _posting(conn, run_code)

    if posting is not None:
        text = f"房次{run_code}已有可售落账（{posting['route']}），不再写第二笔"
        return settle(
            CUT_NO,
            TITLE,
            text,
            {
                "operator": operator,
                "route": posting["route"],
                "reason": "已落账",
                "sale_marked": run["sale_marked"],
                "intent_state": (intent_for(conn, run_code) or {}).get("state"),
                "trial_only": run["trial_only"],
                "batch_label": run["batch_label"],
            },
            wrote=False,
            preview={"run_code": run_code, "sale_marked": run["sale_marked"], "applied": False},
        )

    if run["trial_only"]:
        held = hold_intent(conn, run_code, f"试熏批{run['batch_label']}，可售意向先押在影子匣")
        text = (
            f"房次{run_code}是试熏批{run['batch_label']}，这一笔可售整笔撤销；"
            f"意向收进影子匣，状态{held['state']}，房次册可售保持为空"
        )
        return settle(
            CUT_NO,
            TITLE,
            text,
            {
                "operator": operator,
                "route": ROUTE_SHADOW,
                "refused": True,
                "reason": "试熏未解除",
                "sale_marked": run["sale_marked"],
                "intent_state": held["state"],
                "trial_only": True,
                "batch_label": run["batch_label"],
            },
            wrote=False,
            preview={"run_code": run_code, "sale_marked": False, "applied": False},
        )

    if not claim_sale(conn, run_code, operator):
        text = f"房次{run_code}的可售互斥牌已被另一路拿住，这一笔落不进去"
        return settle(
            CUT_NO,
            TITLE,
            text,
            {
                "operator": operator,
                "reason": "互斥牌被占",
                "sale_marked": run["sale_marked"],
                "intent_state": (intent_for(conn, run_code) or {}).get("state"),
                "trial_only": run["trial_only"],
                "batch_label": run["batch_label"],
            },
            wrote=False,
            preview={"run_code": run_code, "sale_marked": run["sale_marked"], "applied": False},
        )

    intent = intent_for(conn, run_code)
    if intent is not None and intent["state"] == "待升正":
        if not promote_intent(conn, run_code):
            text = f"房次{run_code}影子匣里的意向升正不成，这一笔不落"
            return settle(
                CUT_NO,
                TITLE,
                text,
                {
                    "operator": operator,
                    "reason": "升正失败",
                    "sale_marked": run["sale_marked"],
                    "intent_state": intent["state"],
                    "trial_only": run["trial_only"],
                    "batch_label": run["batch_label"],
                },
                wrote=False,
                preview={"run_code": run_code, "sale_marked": run["sale_marked"], "applied": False},
            )
        _mark_sale(conn, run_code)
        _insert_posting(conn, run_code, ROUTE_SHADOW, operator)
        text = f"房次{run_code}试熏已解除，影子匣意向原子升正，可售成品落一笔"
        return settle(
            CUT_NO,
            TITLE,
            text,
            {
                "operator": operator,
                "route": ROUTE_SHADOW,
                "reason": "试熏已解除",
                "sale_marked": True,
                "intent_state": "已升正",
                "trial_only": run["trial_only"],
                "batch_label": run["batch_label"],
            },
            wrote=True,
            preview={"run_code": run_code, "sale_marked": True, "applied": True},
        )

    _mark_sale(conn, run_code)
    _insert_posting(conn, run_code, ROUTE_WHOLE, operator)
    text = f"房次{run_code}不是试熏，可售戳和互斥牌同一笔落成"
    return settle(
        CUT_NO,
        TITLE,
        text,
        {
            "operator": operator,
            "route": ROUTE_WHOLE,
            "reason": "非试熏",
            "sale_marked": True,
            "intent_state": None,
            "trial_only": run["trial_only"],
            "batch_label": run["batch_label"],
        },
        wrote=True,
        preview={"run_code": run_code, "sale_marked": True, "applied": True},
    )
