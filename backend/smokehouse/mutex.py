"""抽湿机位占用牌。这里只读谁拿着牌，抢牌写入在空桩里。"""

from backend.smokehouse.db import all_rows
from backend.smokehouse.lookup import require_room


def describe(slot: dict) -> str:
    if slot["holder_run"]:
        until = slot["held_until"] or "未写归还点"
        return f"{slot['slot_code']}被房次{slot['holder_run']}占用，记到{until}"
    return f"{slot['slot_code']}空闲"


def slots_for_room(conn, room_code: str) -> list[dict]:
    require_room(conn, room_code)
    rows = all_rows(
        conn,
        """
        SELECT room_code, slot_code, holder_run, held_until
        FROM dehumidifier_slots
        WHERE room_code = ?
        ORDER BY slot_code
        """,
        (room_code,),
    )
    found = []
    for row in rows:
        item = dict(row)
        item["busy"] = item["holder_run"] is not None
        item["text"] = describe(item)
        found.append(item)
    return found


# --- 可售落账的互斥牌 -------------------------------------------------------
# 同一房次只许一路拿到牌再落账；两路并发时另一路拿不到牌。
# 牌的插入是单条 INSERT ... ON CONFLICT DO NOTHING，靠主键唯一性挡住第二路。

def claim_sale(conn, run_code: str, holder: str) -> bool:
    """抢可售互斥牌。抢到返回 True，已被占返回 False。"""
    from backend.smokehouse.clock import now_text

    cursor = conn.execute(
        "INSERT INTO sale_mutex (run_code, holder, claimed_at) VALUES (?, ?, ?) "
        "ON CONFLICT(run_code) DO NOTHING",
        (run_code, holder, now_text()),
    )
    return cursor.rowcount == 1


def sale_holder(conn, run_code: str) -> str | None:
    row = conn.execute(
        "SELECT holder FROM sale_mutex WHERE run_code = ?",
        (run_code,),
    ).fetchone()
    return None if row is None else row["holder"]
