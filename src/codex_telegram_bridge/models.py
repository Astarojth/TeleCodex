from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path


def _from_unix_timestamp(value: int) -> datetime:
    return datetime.fromtimestamp(value, tz=timezone.utc)


@dataclass(frozen=True)
class ThreadRecord:
    id: str
    rollout_path: Path
    created_at: datetime
    updated_at: datetime
    source: str
    model_provider: str
    cwd: Path
    title: str
    sandbox_policy: str
    approval_mode: str
    archived: bool
    cli_version: str

    @classmethod
    def from_row(cls, row: dict[str, object]) -> "ThreadRecord":
        return cls(
            id=str(row["id"]),
            rollout_path=Path(str(row["rollout_path"])),
            created_at=_from_unix_timestamp(int(row["created_at"])),
            updated_at=_from_unix_timestamp(int(row["updated_at"])),
            source=str(row["source"]),
            model_provider=str(row["model_provider"]),
            cwd=Path(str(row["cwd"])),
            title=str(row["title"]),
            sandbox_policy=str(row["sandbox_policy"]),
            approval_mode=str(row["approval_mode"]),
            archived=bool(row["archived"]),
            cli_version=str(row.get("cli_version", "")),
        )


@dataclass(frozen=True)
class ThreadMessage:
    role: str
    text: str
    timestamp: datetime | None = None
    raw_type: str | None = None


@dataclass(frozen=True)
class ThreadPreview:
    thread: ThreadRecord
    last_user_message: str | None
    last_agent_message: str | None
    message_count: int


@dataclass(frozen=True)
class ChatBinding:
    chat_id: str
    codex_session_id: str
    workspace_path: Path
    binding_state: str
    last_bound_at: datetime

    @classmethod
    def from_row(cls, row: dict[str, object]) -> "ChatBinding":
        return cls(
            chat_id=str(row["chat_id"]),
            codex_session_id=str(row["codex_session_id"]),
            workspace_path=Path(str(row["workspace_path"])),
            binding_state=str(row["binding_state"]),
            last_bound_at=datetime.fromisoformat(str(row["last_bound_at"])),
        )


@dataclass(frozen=True)
class CodexEvent:
    type: str
    payload: dict[str, object] = field(default_factory=dict)
    raw_line: str | None = None


@dataclass(frozen=True)
class TokenUsage:
    input_tokens: int
    cached_input_tokens: int
    output_tokens: int
    reasoning_output_tokens: int
    total_tokens: int

    @classmethod
    def from_dict(cls, payload: dict[str, object] | None) -> "TokenUsage" | None:
        if not isinstance(payload, dict):
            return None
        return cls(
            input_tokens=_coerce_int(payload.get("input_tokens")),
            cached_input_tokens=_coerce_int(payload.get("cached_input_tokens")),
            output_tokens=_coerce_int(payload.get("output_tokens")),
            reasoning_output_tokens=_coerce_int(payload.get("reasoning_output_tokens")),
            total_tokens=_coerce_int(payload.get("total_tokens")),
        )

    def to_dict(self) -> dict[str, int]:
        return {
            "input_tokens": self.input_tokens,
            "cached_input_tokens": self.cached_input_tokens,
            "output_tokens": self.output_tokens,
            "reasoning_output_tokens": self.reasoning_output_tokens,
            "total_tokens": self.total_tokens,
        }


@dataclass(frozen=True)
class RunResult:
    command: list[str]
    thread_id: str | None
    exit_code: int
    final_text: str | None
    commentary: list[str]
    events: list[CodexEvent]
    stderr_lines: list[str]
    last_token_usage: TokenUsage | None = None
    total_token_usage: TokenUsage | None = None


def _coerce_int(value: object) -> int:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str):
        try:
            return int(value)
        except ValueError:
            return 0
    return 0
