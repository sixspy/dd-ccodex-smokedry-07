"""错挂来源和已经搁置的影子记录。选择整杆回退还是影子隔离不在这里落写。"""

from backend.smokehouse.db import all_rows
from backend.smokehouse.lookup import hangs_for, require_run


def mismatches(conn, run_code: str) -> tuple[dict, list[dict]]:
    run = require_run(conn, run_code)
    found = []
    for hang in hangs_for(conn, run_code):
        if hang["origin_room"] == run["room_code"]:
            continue
        found.append(
            {
                "rod_no": hang["rod_no"],
                "blank_lot": hang["blank_lot"],
                "origin_room": hang["origin_room"],
                "hung_room": run["room_code"],
                "species": hang["species"],
                "wet_kg": hang["wet_kg"],
            }
        )
    return run, found


def list_isolates(conn, run_code: str | None = None) -> list[dict]:
    if run_code:
        require_run(conn, run_code)
        rows = all_rows(
            conn,
            """
            SELECT run_code, rod_no, blank_lot, reason, created_at
            FROM shadow_isolates
            WHERE run_code = ?
            ORDER BY created_at
            """,
            (run_code,),
        )
    else:
        rows = all_rows(
            conn,
            """
            SELECT run_code, rod_no, blank_lot, reason, created_at
            FROM shadow_isolates
            ORDER BY created_at
            """,
        )
    found = []
    for row in rows:
        found.append(dict(row))
    return found


def isolate_count(conn, run_code: str) -> int:
    row = conn.execute(
        "SELECT COUNT(*) AS c FROM shadow_isolates WHERE run_code = ?",
        (run_code,),
    ).fetchone()
    return int(row["c"])


def wet_on_mismatches(conn, run_code: str) -> float:
    _run, found = mismatches(conn, run_code)
    return round(sum(float(item["wet_kg"] or 0) for item in found), 3)


# --- 可售意向的影子匣 -------------------------------------------------------
# 试熏未解除前，可售意向先收在这里，房次册的 sale_marked 仍空。
# 升正由 trial_sale 在解除试熏后原子完成，一张意向只升一次。

INTENT_HELD = "待升正"
INTENT_PROMOTED = "已升正"


def intent_for(conn, run_code: str) -> dict | None:
    row = conn.execute(
        "SELECT run_code, state, reason, created_at, updated_at FROM sale_intents WHERE run_code = ?",
        (run_code,),
    ).fetchone()
    return None if row is None else dict(row)


def hold_intent(conn, run_code: str, reason: str) -> dict:
    """收一张待升正意向。已有意向则原样返回，不重复收。

    两路并发都来收时，靠主键的唯一性收成同一张意向，不抛约束错误。
    """
    from backend.smokehouse.clock import now_text

    moment = now_text()
    conn.execute(
        """
        INSERT INTO sale_intents (run_code, state, reason, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(run_code) DO NOTHING
        """,
        (run_code, INTENT_HELD, reason, moment, moment),
    )
    found = intent_for(conn, run_code)
    if found is None:
        raise RuntimeError(f"影子匣没能收下房次{run_code}的可售意向")
    return found


def promote_intent(conn, run_code: str) -> bool:
    """把待升正意向翻成已升正。没持有待升正意向时不写，返回 False。"""
    from backend.smokehouse.clock import now_text

    cursor = conn.execute(
        "UPDATE sale_intents SET state = ?, updated_at = ? "
        "WHERE run_code = ? AND state = ?",
        (INTENT_PROMOTED, now_text(), run_code, INTENT_HELD),
    )
    return cursor.rowcount == 1
