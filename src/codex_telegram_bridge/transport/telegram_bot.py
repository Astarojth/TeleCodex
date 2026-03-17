from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any
from urllib import error, request


class TelegramApiError(RuntimeError):
    """Raised when Telegram Bot API responds with an error."""


@dataclass(frozen=True)
class TelegramMessageRef:
    chat_id: str
    message_id: int


class TelegramBotClient:
    def __init__(self, *, token: str, api_base: str = "https://api.telegram.org") -> None:
        self.token = token
        self.api_base = api_base.rstrip("/")

    def get_me(self) -> dict[str, Any]:
        result = self._request("getMe", {}).get("result")
        if not isinstance(result, dict):
            raise TelegramApiError("Telegram getMe returned an unexpected payload.")
        return result

    def get_updates(
        self,
        *,
        offset: int | None = None,
        timeout: int = 20,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        payload: dict[str, Any] = {
            "timeout": timeout,
            "limit": limit,
            "allowed_updates": ["message"],
        }
        if offset is not None:
            payload["offset"] = offset
        response = self._request("getUpdates", payload)
        result = response.get("result")
        if not isinstance(result, list):
            raise TelegramApiError("Telegram getUpdates returned an unexpected payload.")
        return [item for item in result if isinstance(item, dict)]

    def send_message(self, chat_id: str, text: str) -> TelegramMessageRef:
        payload = {
            "chat_id": chat_id,
            "text": text,
            "disable_web_page_preview": True,
        }
        result = self._request("sendMessage", payload).get("result")
        if not isinstance(result, dict):
            raise TelegramApiError("Telegram sendMessage returned an unexpected payload.")
        return TelegramMessageRef(chat_id=str(result["chat"]["id"]), message_id=int(result["message_id"]))

    def edit_message_text(self, *, chat_id: str, message_id: int, text: str) -> None:
        payload = {
            "chat_id": chat_id,
            "message_id": message_id,
            "text": text,
            "disable_web_page_preview": True,
        }
        self._request("editMessageText", payload)

    def _request(self, method: str, payload: dict[str, Any]) -> dict[str, Any]:
        data = json.dumps(payload).encode("utf-8")
        req = request.Request(
            f"{self.api_base}/bot{self.token}/{method}",
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with request.urlopen(req, timeout=payload.get("timeout", 20) + 10) as response:
                body = response.read().decode("utf-8")
        except error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise TelegramApiError(f"Telegram API HTTP {exc.code}: {detail}") from exc
        except error.URLError as exc:
            raise TelegramApiError(f"Telegram API network error: {exc}") from exc

        decoded = json.loads(body)
        if not isinstance(decoded, dict):
            raise TelegramApiError("Telegram API returned a non-object response.")
        if not decoded.get("ok"):
            raise TelegramApiError(str(decoded))
        return decoded
