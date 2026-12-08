"""空桩统一回包。调用方看得出哪一刀、读到了什么、有没有落库。"""


def pack(cut: int, title: str, text: str, observation: dict, preview: dict | None = None) -> dict:
    body = {
        "status": "pending",
        "cut": cut,
        "title": title,
        "wrote": False,
        "observation": {"text": text, **observation},
    }
    if preview is not None:
        body["preview"] = preview
    return body


def settle(
    cut: int,
    title: str,
    text: str,
    observation: dict,
    *,
    wrote: bool,
    preview: dict | None = None,
) -> dict:
    """切口已接通时的回包。wrote 如实反映这一笔有没有落库。"""
    body = {
        "status": "settled" if wrote else "held",
        "cut": cut,
        "title": title,
        "wrote": wrote,
        "observation": {"text": text, **observation},
    }
    if preview is not None:
        body["preview"] = preview
    return body
