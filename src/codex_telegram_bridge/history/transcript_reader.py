from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from codex_telegram_bridge.models import ThreadMessage, ThreadPreview, ThreadRecord


def _parse_timestamp(raw_value: str | None) -> datetime | None:
    if not raw_value:
        return None
    normalized = raw_value.replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(normalized)
    except ValueError:
        return None


def _extract_text_from_response_content(content: list[object]) -> str | None:
    parts: list[str] = []
    for item in content:
        if not isinstance(item, dict):
            continue
        text = item.get("text")
        if isinstance(text, str) and text.strip():
            parts.append(text.strip())
    return "\n".join(parts) if parts else None


class TranscriptReader:
    def read_messages(self, transcript_path: Path) -> list[ThreadMessage]:
        messages: list[ThreadMessage] = []
        if not transcript_path.exists():
            return messages

        with transcript_path.open("r", encoding="utf-8") as handle:
            for raw_line in handle:
                raw_line = raw_line.strip()
                if not raw_line:
                    continue
                try:
                    event = json.loads(raw_line)
                except json.JSONDecodeError:
                    continue

                event_type = event.get("type")
                timestamp = _parse_timestamp(event.get("timestamp"))
                payload = event.get("payload")
                if not isinstance(payload, dict):
                    continue

                if event_type == "event_msg":
                    msg_type = payload.get("type")
                    if msg_type == "user_message":
                        message = payload.get("message")
                        if isinstance(message, str) and message.strip():
                            self._append_message(
                                messages,
                                ThreadMessage(
                                    role="user",
                                    text=message.strip(),
                                    timestamp=timestamp,
                                    raw_type=msg_type,
                                )
                            )
                    elif msg_type == "agent_message":
                        message = payload.get("message")
                        if isinstance(message, str) and message.strip():
                            self._append_message(
                                messages,
                                ThreadMessage(
                                    role="assistant",
                                    text=message.strip(),
                                    timestamp=timestamp,
                                    raw_type=msg_type,
                                )
                            )
                    continue

                if event_type == "response_item" and payload.get("type") == "message":
                    role = payload.get("role")
                    if role not in {"user", "assistant"}:
                        continue
                    content = payload.get("content")
                    if not isinstance(content, list):
                        continue
                    text = _extract_text_from_response_content(content)
                    if text:
                        self._append_message(
                            messages,
                            ThreadMessage(
                                role="assistant" if role == "assistant" else "user",
                                text=text,
                                timestamp=timestamp,
                                raw_type="response_item.message",
                            )
                        )
        return messages

    def build_preview(self, thread: ThreadRecord) -> ThreadPreview:
        messages = self.read_messages(thread.rollout_path)
        last_user = next((message.text for message in reversed(messages) if message.role == "user"), None)
        last_agent = next(
            (message.text for message in reversed(messages) if message.role == "assistant"),
            None,
        )
        return ThreadPreview(
            thread=thread,
            last_user_message=last_user,
            last_agent_message=last_agent,
            message_count=len(messages),
        )

    @staticmethod
    def _append_message(messages: list[ThreadMessage], message: ThreadMessage) -> None:
        if messages and messages[-1].role == message.role and messages[-1].text == message.text:
            return
        messages.append(message)
