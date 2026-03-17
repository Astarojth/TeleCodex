from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import re
import time
from typing import Any

from codex_telegram_bridge.config import Settings
from codex_telegram_bridge.history.codex_state import CodexStateStore
from codex_telegram_bridge.models import ThreadRecord, TokenUsage
from codex_telegram_bridge.history.transcript_reader import TranscriptReader
from codex_telegram_bridge.runner.codex_exec import CodexExecRunner
from codex_telegram_bridge.service.authorization import is_authorized_message
from codex_telegram_bridge.service.natural_language import Intent, detect_intent
from codex_telegram_bridge.service.session_binding import SessionBindingService
from codex_telegram_bridge.store.bridge_state import BridgeStateStore
from codex_telegram_bridge.transport.telegram_bot import TelegramBotClient, TelegramMessageRef


HELP_TEXT = """使用方式：
- 直接发送普通消息：如果这个聊天还没绑定 session，就启动一个新的 Codex task；如果已经绑定，就继续当前 task。
- 也可以直接说自然语言控制语句，比如“列出现有任务”“看看活跃任务”“绑定到第 2 个任务”“当前状态”“清除绑定”“刚才发生了什么”。
- `/tasks`：列出这台机器上当前活跃的 Codex session。
- `/resume <序号|session_id>`：把当前聊天绑定到一个活跃 session。
- `/new`：清除当前绑定；下一条普通消息会新开一个 task。
- `/where`：查看当前聊天绑定到哪个 workspace 和 session。
- `/status`：查看当前是否有 Codex 任务正在运行。
- `/history`：查看这个聊天最近几条收发记录摘要。

推荐流程：
1. 先发 `/tasks`
2. 再发 `/resume 1`
3. 然后直接发普通消息，比如“继续这个任务”或“修一下 failing test”

如果你不先绑定 session，那么下一条普通消息会直接新建一个 task。"""

_PROGRESS_EDIT_INTERVAL_SEC = 1.2
_PROGRESS_PREVIEW_LIMIT = 1200
_UUID_RE = re.compile(r"\b[0-9a-f]{8}-[0-9a-f-]{27}\b", re.IGNORECASE)


def startup_notice_text(workspace_root: str) -> str:
    return (
        "Codex Telegram 桥接器已上线。\n\n"
        f"当前 workspace：{workspace_root}\n\n"
        f"{HELP_TEXT}"
    )


class TelegramDispatcher:
    def __init__(
        self,
        *,
        settings: Settings,
        bot: TelegramBotClient,
        bridge_state: BridgeStateStore,
        codex_state: CodexStateStore,
        transcript_reader: TranscriptReader,
        runner: CodexExecRunner,
    ) -> None:
        self.settings = settings
        self.bot = bot
        self.bridge_state = bridge_state
        self.codex_state = codex_state
        self.transcript_reader = transcript_reader
        self.runner = runner
        self.binding_service = SessionBindingService(bridge_state, codex_state)
        self.active_chat_ids: set[str] = set()

    def handle_update(self, update: dict[str, Any]) -> None:
        message = update.get("message")
        if not isinstance(message, dict):
            return

        chat = message.get("chat")
        sender = message.get("from")
        if not isinstance(chat, dict) or not isinstance(sender, dict):
            return

        chat_id = str(chat["id"])
        chat_type = str(chat.get("type", ""))
        username = sender.get("username")
        update_id = str(update.get("update_id")) if update.get("update_id") is not None else None
        text = message.get("text")
        if not isinstance(text, str) or not text.strip():
            return
        text = text.strip()
        now = _utc_now()

        authorized, reason = is_authorized_message(
            update,
            allowed_user_id=self.settings.telegram_allowed_user_id,
        )
        self.bridge_state.upsert_chat(
            chat_id=chat_id,
            chat_type=chat_type,
            username=str(username) if username else None,
            authorized=authorized,
            seen_at=now,
        )
        self.bridge_state.record_message(
            chat_id=chat_id,
            direction="inbound",
            text=text,
            created_at=now,
            telegram_update_id=update_id,
            telegram_message_id=str(message.get("message_id")) if message.get("message_id") else None,
        )

        if not authorized:
            self._reply(chat_id, reason or "未授权。")
            return

        if text.startswith("/"):
            self._handle_command(chat_id, text)
            return

        intent = detect_intent(text)
        if intent is not None:
            self._handle_intent(chat_id, intent)
            return

        self._handle_free_text(chat_id, text)

    def _handle_command(self, chat_id: str, text: str) -> None:
        command, _, arg = text.partition(" ")
        arg = arg.strip()

        if command == "/start":
            self._reply(
                chat_id,
                "Telegram 桥接器已连接。\n\n"
                + startup_notice_text(str(self.settings.workspace_root)),
            )
            return
        if command == "/help":
            self._reply(chat_id, HELP_TEXT)
            return
        if command == "/tasks":
            self._handle_intent(chat_id, Intent("tasks"))
            return
        if command == "/new":
            self._handle_intent(chat_id, Intent("new"))
            return
        if command == "/where":
            self._handle_intent(chat_id, Intent("where"))
            return
        if command == "/status":
            self._handle_intent(chat_id, Intent("status"))
            return
        if command == "/history":
            self._handle_intent(chat_id, Intent("history", arg or None))
            return
        if command == "/resume":
            if not arg:
                self._reply(chat_id, "用法：`/resume <序号|session_id>`")
                return
            self._handle_intent(chat_id, Intent("resume", arg))
            return

        self._reply(chat_id, f"未知命令：{command}\n\n{HELP_TEXT}")

    def _handle_intent(self, chat_id: str, intent: Intent) -> None:
        if intent.name == "tasks":
            self._reply(chat_id, self._format_tasks())
            return

        if intent.name == "new":
            self.binding_service.clear_binding(chat_id)
            self._reply(chat_id, "当前绑定已清除。下一条普通消息会启动新的 Codex task。")
            return

        if intent.name == "where":
            binding = self.binding_service.get_binding(chat_id)
            if binding is None:
                self._reply(
                    chat_id,
                    f"当前 workspace：{self.settings.workspace_root}\n已绑定 session：无",
                )
            else:
                self._reply(
                    chat_id,
                    f"当前 workspace：{binding.workspace_path}\n已绑定 session：{binding.codex_session_id}",
                )
            return

        if intent.name == "status":
            status = "运行中" if chat_id in self.active_chat_ids else "空闲"
            binding = self.binding_service.get_binding(chat_id)
            bound = binding.codex_session_id if binding else "无"
            self._reply(chat_id, f"当前状态：{status}\n已绑定 session：{bound}")
            return

        if intent.name == "history":
            limit = 6
            if intent.arg and intent.arg.isdigit():
                limit = max(1, min(int(intent.arg), 12))
            self._reply(chat_id, self._format_recent_history(chat_id, limit=limit))
            return

        if intent.name == "resume":
            if not intent.arg:
                self._reply(chat_id, "请告诉我要绑定哪个任务，比如“绑定到第 2 个任务”。")
                return
            thread = self.binding_service.resolve_thread_reference(intent.arg)
            if thread is None or thread.archived:
                self._reply(chat_id, f"没有找到活跃 session：{intent.arg}")
                return
            self.binding_service.bind_chat_to_thread(chat_id, thread, bound_at=_utc_now())
            self._reply(chat_id, f"当前聊天已绑定到 session：{thread.id}")
            return

    def _handle_free_text(self, chat_id: str, text: str) -> None:
        if chat_id in self.active_chat_ids:
            self._reply(chat_id, "这个聊天里已经有一个 Codex 任务在运行，请等它完成。")
            return

        binding = self.binding_service.get_binding(chat_id)
        bound_thread = self.codex_state.get_thread(binding.codex_session_id) if binding else None

        if binding is None:
            vscode_candidates = _find_vscode_resume_candidates(
                self.codex_state.list_threads(limit=20, archived=False),
                self.settings.workspace_root,
            )
            if len(vscode_candidates) == 1:
                bound_thread = vscode_candidates[0]
                self.binding_service.bind_chat_to_thread(chat_id, bound_thread, bound_at=_utc_now())
                binding = self.binding_service.get_binding(chat_id)
            elif len(vscode_candidates) > 1:
                self._reply(chat_id, _format_vscode_resume_required(vscode_candidates))
                return

        is_resuming = binding is not None
        live_thread_title = _resolve_initial_task_title(
            bound_thread,
            text,
            is_resuming=is_resuming,
        )
        progress_text = _build_progress_message(
            is_resuming=is_resuming,
            task_title=live_thread_title,
            preview_text=None,
        )
        progress_ref = self._reply(chat_id, progress_text)
        self.active_chat_ids.add(chat_id)
        run_id = self.bridge_state.create_run(
            status="running",
            started_at=_utc_now(),
            chat_id=chat_id,
            codex_session_id=binding.codex_session_id if binding else None,
        )

        live_thread_id: str | None = binding.codex_session_id if binding else None
        live_preview_text = ""
        last_progress_text = progress_text
        last_progress_edit_at = 0.0

        def refresh_progress(*, force: bool = False) -> None:
            nonlocal last_progress_text, last_progress_edit_at
            updated_text = _build_progress_message(
                is_resuming=is_resuming,
                task_title=live_thread_title,
                preview_text=live_preview_text,
            )
            if updated_text == last_progress_text:
                return
            now = time.monotonic()
            if not force and now - last_progress_edit_at < _PROGRESS_EDIT_INTERVAL_SEC:
                return
            self._edit(progress_ref, updated_text)
            last_progress_text = updated_text
            last_progress_edit_at = now

        def on_event(event) -> None:
            nonlocal live_preview_text, live_thread_id, live_thread_title
            if event.type == "thread.started":
                maybe_thread_id = event.payload.get("thread_id")
                if isinstance(maybe_thread_id, str):
                    live_thread_id = maybe_thread_id
                    started_thread = self.codex_state.get_thread(maybe_thread_id)
                    if started_thread is not None:
                        maybe_title = _clean_task_title(started_thread)
                        if maybe_title:
                            live_thread_title = maybe_title
                    refresh_progress(force=True)
                return
            if event.type == "item.delta":
                delta = event.payload.get("delta")
                if isinstance(delta, str) and delta:
                    live_preview_text = _append_preview_text(live_preview_text, delta)
                    refresh_progress(force=len(live_preview_text.strip()) <= len(delta.strip()))

        try:
            result = self.runner.run(
                text,
                resume_session_id=binding.codex_session_id if binding else None,
                cwd=self.settings.workspace_root,
                on_event=on_event,
            )
        except Exception as exc:
            self.active_chat_ids.discard(chat_id)
            self.bridge_state.finish_run(
                run_id,
                status="failed",
                finished_at=_utc_now(),
                codex_session_id=live_thread_id,
                last_error=str(exc),
            )
            self._edit(progress_ref, "Codex 运行失败。")
            self._reply(chat_id, f"Codex 运行失败：{exc}")
            return

        self.active_chat_ids.discard(chat_id)
        self.bridge_state.finish_run(
            run_id,
            status="completed" if result.exit_code == 0 else "failed",
            finished_at=_utc_now(),
            codex_session_id=result.thread_id or live_thread_id,
            last_error="\n".join(result.stderr_lines) if result.exit_code != 0 else None,
            command=result.command,
        )

        if result.thread_id:
            thread = self.codex_state.get_thread(result.thread_id)
            if thread is not None and not thread.archived:
                self.binding_service.bind_chat_to_thread(chat_id, thread, bound_at=_utc_now())

        if result.exit_code == 0:
            self._edit(progress_ref, "Codex 已完成。")
            self._reply(
                chat_id,
                _truncate_for_telegram(
                    _compose_final_reply(
                        body=result.final_text or "已完成，但没有返回最终文本。",
                        last_token_usage=result.last_token_usage,
                        total_token_usage=result.total_token_usage,
                    )
                ),
            )
        else:
            self._edit(progress_ref, "Codex 运行失败。")
            self._reply(
                chat_id,
                _truncate_for_telegram(
                    _compose_final_reply(
                        body="\n".join(result.stderr_lines) if result.stderr_lines else "Codex 运行失败。",
                        last_token_usage=result.last_token_usage,
                        total_token_usage=result.total_token_usage,
                    )
                ),
            )

    def _format_tasks(self) -> str:
        threads = self.codex_state.list_threads(limit=10, archived=False)
        if not threads:
            return "当前没有活跃的 Codex session。"

        lines: list[str] = ["活跃 session 列表："]
        for index, thread in enumerate(threads, start=1):
            preview = self.transcript_reader.build_preview(thread)
            title = _truncate_inline(_sanitize_task_text(thread.title), 90)
            source_label = "VS Code" if thread.source == "vscode" else "CLI"
            lines.append(f"{index}. [{source_label}] {title}")
            if preview.last_agent_message:
                lines.append(
                    f"   最近回复: {_truncate_inline(_sanitize_task_text(preview.last_agent_message), 90)}"
                )
            else:
                lines.append("   最近回复: 暂无")
        return "\n".join(lines)

    def _format_recent_history(self, chat_id: str, *, limit: int = 6) -> str:
        rows = self.bridge_state.get_recent_messages(chat_id, limit=limit + 2)
        filtered: list[dict[str, str]] = []
        skipped_current_request = False
        for row in rows:
            if not skipped_current_request and row["direction"] == "inbound":
                skipped_current_request = True
                continue
            filtered.append(row)
            if len(filtered) >= limit:
                break

        if not filtered:
            return "这个聊天里暂时还没有可回看的最近记录。"

        lines = ["最近记录摘要："]
        for row in reversed(filtered):
            speaker = "你" if row["direction"] == "inbound" else "我"
            lines.append(f"- {speaker}：{_truncate_inline(_sanitize_task_text(row['text']), 120)}")
        return "\n".join(lines)

    def _reply(self, chat_id: str, text: str) -> TelegramMessageRef:
        message_ref = self.bot.send_message(chat_id, _truncate_for_telegram(text))
        self.bridge_state.record_message(
            chat_id=chat_id,
            direction="outbound",
            text=text,
            created_at=_utc_now(),
            telegram_message_id=str(message_ref.message_id),
        )
        return message_ref

    def _edit(self, message_ref: TelegramMessageRef, text: str) -> None:
        try:
            self.bot.edit_message_text(
                chat_id=message_ref.chat_id,
                message_id=message_ref.message_id,
                text=_truncate_for_telegram(text),
            )
        except Exception:
            return


def _resolve_initial_task_title(
    thread: ThreadRecord | None,
    prompt: str,
    *,
    is_resuming: bool,
) -> str | None:
    existing_title = _clean_task_title(thread)
    if existing_title:
        return existing_title
    if is_resuming:
        return None
    return _derive_task_title_from_prompt(prompt)


def _clean_task_title(thread: ThreadRecord | None) -> str | None:
    if thread is None:
        return None
    title = _sanitize_task_text(thread.title).strip()
    if not title:
        return None
    return _truncate_inline(title, 90)


def _derive_task_title_from_prompt(prompt: str) -> str:
    return _truncate_inline(" ".join(prompt.split()), 90)


def _build_progress_message(
    *,
    is_resuming: bool,
    task_title: str | None,
    preview_text: str | None,
) -> str:
    lines = [
        "我已经开始正式工作了。",
        "正在继续上一个任务。" if is_resuming else "正在开始新任务。",
    ]
    if task_title:
        lines.append(f"任务：{task_title}")

    cleaned_preview = _truncate_tail((preview_text or "").strip(), _PROGRESS_PREVIEW_LIMIT)
    if cleaned_preview:
        lines.append("")
        lines.append("实时输出：")
        lines.append(cleaned_preview)
    return "\n".join(lines)


def _append_preview_text(existing: str, delta: str) -> str:
    return _truncate_tail(existing + delta, _PROGRESS_PREVIEW_LIMIT * 2)


def _find_vscode_resume_candidates(
    threads: list[ThreadRecord],
    workspace_root: Path,
) -> list[ThreadRecord]:
    return [
        thread
        for thread in threads
        if thread.source == "vscode" and _is_within_workspace(thread.cwd, workspace_root)
    ]


def _is_within_workspace(path: Path, workspace_root: Path) -> bool:
    try:
        path.resolve().relative_to(workspace_root.resolve())
        return True
    except ValueError:
        return False


def _format_vscode_resume_required(threads: list[ThreadRecord]) -> str:
    lines = [
        "为了让这次对话继续出现在 VS Code 里，我没有直接新开 bridge task。",
        "先选一个现有的 VS Code 任务再继续：",
    ]
    for index, thread in enumerate(threads[:5], start=1):
        lines.append(f"{index}. {_clean_task_title(thread) or thread.id}")
    lines.append("")
    lines.append("请发送 `/resume <序号>`。")
    return "\n".join(lines)


def _truncate_inline(value: str, limit: int) -> str:
    collapsed = " ".join(value.split())
    if len(collapsed) <= limit:
        return collapsed
    return collapsed[: limit - 3] + "..."


def _sanitize_task_text(value: str) -> str:
    text = " ".join(value.split())
    home = str(Path.home())
    if home:
        text = text.replace(home, "~")
    text = text.replace("session_id", "session")
    text = text.replace("thread_id", "thread")
    text = text.replace("cwd", "目录")
    text = _UUID_RE.sub("[session]", text)
    return text


def _truncate_for_telegram(value: str, limit: int = 3800) -> str:
    if len(value) <= limit:
        return value
    return value[: limit - 3] + "..."


def _truncate_tail(value: str, limit: int) -> str:
    if len(value) <= limit:
        return value
    return "..." + value[-(limit - 3) :]


def _compose_final_reply(
    *,
    body: str,
    last_token_usage: TokenUsage | None,
    total_token_usage: TokenUsage | None,
) -> str:
    usage_block = _format_token_usage(last_token_usage, total_token_usage)
    if not usage_block:
        return body
    return f"{body}\n\n{usage_block}"


def _format_token_usage(
    last_token_usage: TokenUsage | None,
    total_token_usage: TokenUsage | None,
) -> str | None:
    lines: list[str] = []
    if last_token_usage is not None:
        lines.append(
            "Token 用量："
            f"\n- 本次 input: {_format_count(last_token_usage.input_tokens)}"
            f"\n- 本次 cached: {_format_count(last_token_usage.cached_input_tokens)}"
            f"\n- 本次 output: {_format_count(last_token_usage.output_tokens)}"
            f"\n- 本次 total: {_format_count(last_token_usage.total_tokens)}"
        )
    if total_token_usage is not None:
        lines.append(
            "会话累计："
            f"\n- 累计 input: {_format_count(total_token_usage.input_tokens)}"
            f"\n- 累计 cached: {_format_count(total_token_usage.cached_input_tokens)}"
            f"\n- 累计 output: {_format_count(total_token_usage.output_tokens)}"
            f"\n- 累计 total: {_format_count(total_token_usage.total_tokens)}"
        )
    if not lines:
        return None
    return "\n".join(lines)


def _format_count(value: int) -> str:
    if value >= 1000:
        return f"{value:,}"
    return str(value)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()
