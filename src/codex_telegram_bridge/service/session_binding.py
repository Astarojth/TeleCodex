from __future__ import annotations

from codex_telegram_bridge.history.codex_state import CodexStateStore
from codex_telegram_bridge.models import ChatBinding, ThreadRecord
from codex_telegram_bridge.store.bridge_state import BridgeStateStore


class SessionBindingService:
    def __init__(self, bridge_state: BridgeStateStore, codex_state: CodexStateStore) -> None:
        self.bridge_state = bridge_state
        self.codex_state = codex_state

    def get_binding(self, chat_id: str) -> ChatBinding | None:
        return self.bridge_state.get_binding(chat_id)

    def clear_binding(self, chat_id: str) -> None:
        self.bridge_state.clear_binding(chat_id)

    def bind_chat_to_thread(self, chat_id: str, thread: ThreadRecord, *, bound_at: str) -> None:
        self.bridge_state.set_binding(
            chat_id=chat_id,
            codex_session_id=thread.id,
            workspace_path=str(thread.cwd),
            binding_state="bound",
            bound_at=bound_at,
        )

    def resolve_thread_reference(self, token: str) -> ThreadRecord | None:
        token = token.strip()
        if not token:
            return None
        if token.isdigit():
            index = int(token)
            if index < 1:
                return None
            threads = self.codex_state.list_threads(limit=20, archived=False)
            if index > len(threads):
                return None
            return threads[index - 1]
        return self.codex_state.get_thread(token)
