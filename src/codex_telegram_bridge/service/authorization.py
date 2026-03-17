from __future__ import annotations

from typing import Any


def is_authorized_message(update: dict[str, Any], *, allowed_user_id: int | None) -> tuple[bool, str | None]:
    message = update.get("message")
    if not isinstance(message, dict):
        return False, None

    chat = message.get("chat")
    if not isinstance(chat, dict):
        return False, None
    if chat.get("type") != "private":
        return False, "当前只允许私聊使用。"

    from_user = message.get("from")
    if not isinstance(from_user, dict):
        return False, "缺少发送者信息。"

    user_id = from_user.get("id")
    if allowed_user_id is not None and user_id != allowed_user_id:
        return False, "未授权用户。"

    return True, None
