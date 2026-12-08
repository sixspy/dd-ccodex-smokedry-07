"""库页：可售成品的台账。每一行从库页通读回试销切口、房次册、影子匣和互斥牌。

库页只读。可售落账走 contention/trial_sale 的写入口，库页把它的状态摊开：
试熏批可售旗为空、影子匣里押着待升正意向、互斥牌和落账单各一处。
"""

from backend.smokehouse.contention import trial_sale
from backend.smokehouse.db import all_rows, one
from backend.smokehouse.lookup import list_run_rows
from backend.smokehouse.shadow import INTENT_HELD


def _flavor_side(conn, run_code: str) -> dict:
    """出库分侧栏仍归风味抽检。"""
    rows = all_rows(
        conn,
        "SELECT returned_at, outbound_score FROM flavor_draws WHERE run_code = ?",
        (run_code,),
    )
    return {
        "count": len(rows),
        "pending_return": sum(1 for row in rows if row["returned_at"] is None),
        "outbound_open": sum(1 for row in rows if row["outbound_score"] is None),
    }


def _trail(conn, run: dict) -> dict:
    posting = one(
        conn,
        "SELECT route, operator, posted_at FROM sale_postings WHERE run_code = ?",
        (run["run_code"],),
    )
    intent = one(
        conn,
        "SELECT state, reason FROM sale_intents WHERE run_code = ?",
        (run["run_code"],),
    )
    holder = one(
        conn,
        "SELECT holder FROM sale_mutex WHERE run_code = ?",
        (run["run_code"],),
    )
    sellable = bool(run["sale_marked"]) and not run["trial_only"]
    if run["trial_only"]:
        state = "试熏批已挡下，可售旗保持为空"
    elif posting is not None:
        state = f"可售已按{posting['route']}落一笔"
    elif run["sale_marked"]:
        state = "库页已有可售戳，台账无落账单"
    else:
        state = "待标可售"
    return {
        "register": {
            "trial_only": run["trial_only"],
            "sale_marked": run["sale_marked"],
            "sellable": sellable,
        },
        "shadow_box": None if intent is None else dict(intent),
        "mutex_holder": None if holder is None else holder["holder"],
        "posting": None if posting is None else dict(posting),
        "state_text": state,
    }


def _counts(items: list[dict]) -> dict:
    return {
        "runs": len(items),
        "trial": sum(1 for item in items if item["register"]["trial_only"]),
        "sellable": sum(1 for item in items if item["register"]["sellable"]),
        "held_intent": sum(
            1
            for item in items
            if item["shadow_box"] is not None and item["shadow_box"]["state"] == INTENT_HELD
        ),
        "posted": sum(1 for item in items if item["posting"] is not None),
    }


def library(conn) -> dict:
    items = []
    for run in list_run_rows(conn):
        trail = _trail(conn, run)
        items.append(
            {
                "run_code": run["run_code"],
                "batch_label": run["batch_label"],
                "species": run["species"],
                "phase": run["phase"],
                "room_code": run["room_code"],
                "room_name": run["room_name"],
                "trial_only": run["trial_only"],
                "sale_marked": run["sale_marked"],
                "sellable": trail["register"]["sellable"],
                "state_text": trail["state_text"],
                "register": trail["register"],
                "shadow_box": trail["shadow_box"],
                "mutex_holder": trail["mutex_holder"],
                "posting": trail["posting"],
                "flavor": _flavor_side(conn, run["run_code"]),
            }
        )
    items.sort(key=lambda item: (item["sellable"], item["trial_only"], item["run_code"]))
    return {
        "cut": {
            "no": trial_sale.CUT_NO,
            "title": trial_sale.TITLE,
            "path": trial_sale.PATH,
        },
        "items": items,
        "counts": _counts(items),
    }
