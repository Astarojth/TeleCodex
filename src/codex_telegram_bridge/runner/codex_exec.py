from __future__ import annotations

import json
import subprocess
import threading
from collections.abc import Callable
from pathlib import Path

from codex_telegram_bridge.models import CodexEvent, RunResult, TokenUsage


EventCallback = Callable[[CodexEvent], None]


class CodexExecRunner:
    def __init__(
        self,
        codex_bin: str = "codex",
        workspace_root: Path | None = None,
        skip_git_repo_check: bool = True,
    ) -> None:
        self.codex_bin = codex_bin
        self.workspace_root = workspace_root
        self.skip_git_repo_check = skip_git_repo_check

    def run(
        self,
        prompt: str,
        *,
        resume_session_id: str | None = None,
        cwd: Path | None = None,
        on_event: EventCallback | None = None,
    ) -> RunResult:
        command = self._build_command(prompt=prompt, resume_session_id=resume_session_id, cwd=cwd)
        process = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
        )

        assert process.stdout is not None
        assert process.stderr is not None

        stderr_lines: list[str] = []
        stderr_thread = threading.Thread(
            target=self._consume_stderr,
            args=(process.stderr, stderr_lines),
            daemon=True,
        )
        stderr_thread.start()

        thread_id: str | None = None
        final_text: str | None = None
        commentary: list[str] = []
        events: list[CodexEvent] = []
        last_token_usage: TokenUsage | None = None
        total_token_usage: TokenUsage | None = None

        for raw_line in process.stdout:
            raw_line = raw_line.strip()
            if not raw_line:
                continue

            event = self._parse_event(raw_line)
            if event is None:
                stderr_lines.append(raw_line)
                continue

            events.append(event)
            if on_event is not None:
                on_event(event)

            usage = self._extract_token_usage(event)
            if usage is not None:
                maybe_last_usage, maybe_total_usage = usage
                if maybe_last_usage is not None:
                    last_token_usage = maybe_last_usage
                if maybe_total_usage is not None:
                    total_token_usage = maybe_total_usage

            if event.type == "thread.started":
                maybe_thread_id = event.payload.get("thread_id")
                if isinstance(maybe_thread_id, str):
                    thread_id = maybe_thread_id
            elif event.type == "item.completed":
                item = event.payload.get("item")
                if isinstance(item, dict) and item.get("type") == "agent_message":
                    text = item.get("text")
                    if isinstance(text, str) and text.strip():
                        final_text = text.strip()
            elif event.type == "item.delta":
                delta = event.payload.get("delta")
                if isinstance(delta, str) and delta.strip():
                    commentary.append(delta.strip())

        exit_code = process.wait()
        stderr_thread.join(timeout=1)

        return RunResult(
            command=command,
            thread_id=thread_id,
            exit_code=exit_code,
            final_text=final_text,
            commentary=commentary,
            events=events,
            stderr_lines=stderr_lines,
            last_token_usage=last_token_usage,
            total_token_usage=total_token_usage,
        )

    def _build_command(
        self,
        *,
        prompt: str,
        resume_session_id: str | None,
        cwd: Path | None,
    ) -> list[str]:
        command = [self.codex_bin, "exec"]
        if resume_session_id:
            command.extend(["resume", resume_session_id])
        command.append("--json")
        if self.skip_git_repo_check:
            command.append("--skip-git-repo-check")
        if cwd is None:
            cwd = self.workspace_root
        if cwd and not resume_session_id:
            command.extend(["-C", str(cwd)])
        command.append(prompt)
        return command

    @staticmethod
    def _consume_stderr(stream, output: list[str]) -> None:
        for line in stream:
            line = line.strip()
            if line:
                output.append(line)

    @staticmethod
    def _parse_event(raw_line: str) -> CodexEvent | None:
        try:
            payload = json.loads(raw_line)
        except json.JSONDecodeError:
            return None
        if not isinstance(payload, dict):
            return None
        event_type = payload.get("type")
        if not isinstance(event_type, str):
            return None
        return CodexEvent(type=event_type, payload=payload, raw_line=raw_line)

    @staticmethod
    def _extract_token_usage(
        event: CodexEvent,
    ) -> tuple[TokenUsage | None, TokenUsage | None] | None:
        payload = event.payload
        info: dict[str, object] | None = None

        if event.type == "event_msg" and payload.get("type") == "token_count":
            maybe_info = payload.get("info")
            if isinstance(maybe_info, dict):
                info = maybe_info
        elif event.type == "token_count":
            maybe_info = payload.get("info")
            if isinstance(maybe_info, dict):
                info = maybe_info
            else:
                info = payload
        elif event.type == "turn.completed":
            maybe_usage = payload.get("usage")
            if isinstance(maybe_usage, dict):
                usage = TokenUsage.from_dict(maybe_usage)
                if usage is not None:
                    return usage, usage

        if info is None:
            return None

        last_usage = TokenUsage.from_dict(_as_dict(info.get("last_token_usage")))
        total_usage = TokenUsage.from_dict(_as_dict(info.get("total_token_usage")))
        if last_usage is None and total_usage is None:
            return None
        return last_usage, total_usage


def _as_dict(value: object) -> dict[str, object] | None:
    return value if isinstance(value, dict) else None
