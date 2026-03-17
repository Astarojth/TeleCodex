from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
import shutil


def _env_flag(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    workspace_root: Path
    codex_home: Path
    codex_state_db: Path
    bridge_state_db: Path
    codex_bin: str
    allow_archived_sessions: bool
    skip_git_repo_check: bool
    telegram_bot_token: str | None
    telegram_allowed_user_id: int | None
    telegram_api_base: str
    telegram_poll_timeout_sec: int
    telegram_poll_limit: int

    @classmethod
    def from_env(cls) -> "Settings":
        codex_home = Path(os.getenv("CODEX_HOME", str(Path.home() / ".codex"))).expanduser()
        workspace_root = Path(
            os.getenv("CODEX_AGENT_WORKSPACE_ROOT", str(Path.cwd()))
        ).expanduser()
        return cls(
            workspace_root=workspace_root,
            codex_home=codex_home,
            codex_state_db=Path(
                os.getenv(
                    "CODEX_AGENT_CODEX_STATE_DB",
                    str(codex_home / "state_5.sqlite"),
                )
            ).expanduser(),
            bridge_state_db=Path(
                os.getenv(
                    "CODEX_AGENT_BRIDGE_DB",
                    str(workspace_root / "data/bridge_state.sqlite"),
                )
            ).expanduser(),
            codex_bin=_resolve_codex_bin(os.getenv("CODEX_AGENT_CODEX_BIN")),
            allow_archived_sessions=_env_flag("CODEX_AGENT_ALLOW_ARCHIVED", default=False),
            skip_git_repo_check=_env_flag("CODEX_AGENT_SKIP_GIT_REPO_CHECK", default=True),
            telegram_bot_token=os.getenv("TELEGRAM_BOT_TOKEN"),
            telegram_allowed_user_id=_parse_optional_int(os.getenv("TELEGRAM_ALLOWED_USER_ID")),
            telegram_api_base=os.getenv("TELEGRAM_API_BASE", "https://api.telegram.org"),
            telegram_poll_timeout_sec=int(os.getenv("TELEGRAM_POLL_TIMEOUT_SEC", "20")),
            telegram_poll_limit=int(os.getenv("TELEGRAM_POLL_LIMIT", "20")),
        )


def _parse_optional_int(value: str | None) -> int | None:
    if value is None or not value.strip():
        return None
    return int(value)


def _resolve_codex_bin(explicit_value: str | None) -> str:
    candidates: list[str] = []
    if explicit_value and explicit_value.strip():
        candidates.append(explicit_value.strip())

    discovered = shutil.which("codex")
    if discovered:
        candidates.append(discovered)

    home = Path.home()
    candidates.append(str(home / ".local/bin/codex"))
    for path in sorted(
        home.glob(".vscode-server/extensions/openai.chatgpt-*/bin/linux-x86_64/codex"),
        reverse=True,
    ):
        candidates.append(str(path))

    for candidate in candidates:
        resolved = shutil.which(candidate) if "/" not in candidate else candidate
        if resolved and os.path.isfile(resolved) and os.access(resolved, os.X_OK):
            return resolved

    return explicit_value.strip() if explicit_value and explicit_value.strip() else "codex"
