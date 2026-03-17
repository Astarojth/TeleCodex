from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import time
import sys
from pathlib import Path

from codex_telegram_bridge.config import Settings
from codex_telegram_bridge.history.codex_state import CodexStateStore
from codex_telegram_bridge.history.transcript_reader import TranscriptReader
from codex_telegram_bridge.runner.codex_exec import CodexExecRunner
from codex_telegram_bridge.service.dispatcher import TelegramDispatcher, startup_notice_text
from codex_telegram_bridge.store.bridge_state import BridgeStateStore
from codex_telegram_bridge.transport.telegram_bot import TelegramApiError, TelegramBotClient


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Local Codex bridge harness.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    init_db = subparsers.add_parser("init-db", help="Initialize the local bridge state database.")
    init_db.set_defaults(func=_cmd_init_db)

    list_sessions = subparsers.add_parser("list-sessions", help="List active Codex sessions.")
    list_sessions.add_argument("--limit", type=int, default=10)
    list_sessions.add_argument("--archived", action="store_true")
    list_sessions.set_defaults(func=_cmd_list_sessions)

    show_session = subparsers.add_parser("show-session", help="Show one session preview.")
    show_session.add_argument("session_id")
    show_session.set_defaults(func=_cmd_show_session)

    run_parser = subparsers.add_parser("run", help="Start a new Codex exec run.")
    run_parser.add_argument("prompt")
    run_parser.add_argument("--cwd", type=Path)
    run_parser.set_defaults(func=_cmd_run)

    resume_parser = subparsers.add_parser("resume", help="Resume an existing Codex session.")
    resume_parser.add_argument("session_id")
    resume_parser.add_argument("prompt")
    resume_parser.set_defaults(func=_cmd_resume)

    telegram_poll = subparsers.add_parser("telegram-poll", help="Run Telegram long polling bridge.")
    telegram_poll.set_defaults(func=_cmd_telegram_poll)

    telegram_me = subparsers.add_parser("telegram-get-me", help="Print Telegram bot identity.")
    telegram_me.set_defaults(func=_cmd_telegram_get_me)

    return parser


def _cmd_init_db(settings: Settings, _args: argparse.Namespace) -> int:
    BridgeStateStore(settings.bridge_state_db).initialize()
    print(f"Initialized {settings.bridge_state_db}")
    return 0


def _cmd_list_sessions(settings: Settings, args: argparse.Namespace) -> int:
    state = CodexStateStore(settings.codex_state_db)
    reader = TranscriptReader()
    for thread in state.list_threads(limit=args.limit, archived=args.archived):
        if not settings.allow_archived_sessions and thread.archived and not args.archived:
            continue
        preview = reader.build_preview(thread)
        print(f"{thread.id}  {thread.updated_at.isoformat()}  {thread.cwd}")
        print(f"  title: {thread.title[:160]}")
        print(f"  messages: {preview.message_count}")
        if preview.last_user_message:
            print(f"  last_user: {_one_line(preview.last_user_message)}")
        if preview.last_agent_message:
            print(f"  last_agent: {_one_line(preview.last_agent_message)}")
        print()
    return 0


def _cmd_show_session(settings: Settings, args: argparse.Namespace) -> int:
    state = CodexStateStore(settings.codex_state_db)
    reader = TranscriptReader()
    thread = state.get_thread(args.session_id)
    if thread is None:
        print(f"Session not found: {args.session_id}", file=sys.stderr)
        return 1

    preview = reader.build_preview(thread)
    payload = {
        "id": thread.id,
        "cwd": str(thread.cwd),
        "title": thread.title,
        "source": thread.source,
        "archived": thread.archived,
        "updated_at": thread.updated_at.isoformat(),
        "rollout_path": str(thread.rollout_path),
        "message_count": preview.message_count,
        "last_user_message": preview.last_user_message,
        "last_agent_message": preview.last_agent_message,
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def _cmd_run(settings: Settings, args: argparse.Namespace) -> int:
    store = BridgeStateStore(settings.bridge_state_db)
    store.initialize()
    runner = CodexExecRunner(
        codex_bin=settings.codex_bin,
        workspace_root=settings.workspace_root,
        skip_git_repo_check=settings.skip_git_repo_check,
    )
    started_at = _utc_now()
    run_id = store.create_run(status="running", started_at=started_at)
    try:
        result = runner.run(
            args.prompt,
            cwd=args.cwd or settings.workspace_root,
            on_event=_print_event,
        )
    except Exception as exc:
        store.finish_run(
            run_id,
            status="failed",
            finished_at=_utc_now(),
            last_error=str(exc),
        )
        raise
    store.finish_run(
        run_id,
        status="completed" if result.exit_code == 0 else "failed",
        finished_at=_utc_now(),
        codex_session_id=result.thread_id,
        last_error="\n".join(result.stderr_lines) if result.exit_code != 0 else None,
        command=result.command,
    )
    return _print_run_summary(result)


def _cmd_resume(settings: Settings, args: argparse.Namespace) -> int:
    store = BridgeStateStore(settings.bridge_state_db)
    store.initialize()
    runner = CodexExecRunner(
        codex_bin=settings.codex_bin,
        workspace_root=settings.workspace_root,
        skip_git_repo_check=settings.skip_git_repo_check,
    )
    run_id = store.create_run(
        status="running",
        started_at=_utc_now(),
        codex_session_id=args.session_id,
    )
    try:
        result = runner.run(
            args.prompt,
            resume_session_id=args.session_id,
            on_event=_print_event,
        )
    except Exception as exc:
        store.finish_run(
            run_id,
            status="failed",
            finished_at=_utc_now(),
            codex_session_id=args.session_id,
            last_error=str(exc),
        )
        raise
    store.finish_run(
        run_id,
        status="completed" if result.exit_code == 0 else "failed",
        finished_at=_utc_now(),
        codex_session_id=result.thread_id or args.session_id,
        last_error="\n".join(result.stderr_lines) if result.exit_code != 0 else None,
        command=result.command,
    )
    return _print_run_summary(result)


def _cmd_telegram_get_me(settings: Settings, _args: argparse.Namespace) -> int:
    bot = _build_telegram_bot(settings)
    print(json.dumps(bot.get_me(), ensure_ascii=False, indent=2))
    return 0


def _cmd_telegram_poll(settings: Settings, _args: argparse.Namespace) -> int:
    bot = _build_telegram_bot(settings)
    bridge_state = BridgeStateStore(settings.bridge_state_db)
    bridge_state.initialize()
    codex_state = CodexStateStore(settings.codex_state_db)
    transcript_reader = TranscriptReader()
    runner = CodexExecRunner(
        codex_bin=settings.codex_bin,
        workspace_root=settings.workspace_root,
        skip_git_repo_check=settings.skip_git_repo_check,
    )
    dispatcher = TelegramDispatcher(
        settings=settings,
        bot=bot,
        bridge_state=bridge_state,
        codex_state=codex_state,
        transcript_reader=transcript_reader,
        runner=runner,
    )

    offset: int | None = None
    print("Telegram polling started.", flush=True)
    for chat_id in bridge_state.list_authorized_private_chat_ids():
        try:
            bot.send_message(chat_id, startup_notice_text(str(settings.workspace_root)))
        except TelegramApiError as exc:
            print(f"Telegram startup notice failed for chat {chat_id}: {exc}", file=sys.stderr, flush=True)
    while True:
        try:
            updates = bot.get_updates(
                offset=offset,
                timeout=settings.telegram_poll_timeout_sec,
                limit=settings.telegram_poll_limit,
            )
        except TelegramApiError as exc:
            print(f"Telegram polling error: {exc}", file=sys.stderr, flush=True)
            time.sleep(3)
            continue

        for update in updates:
            update_id = update.get("update_id")
            if isinstance(update_id, int):
                offset = update_id + 1
            dispatcher.handle_update(update)


def _print_event(event) -> None:
    print(event.raw_line or json.dumps(event.payload, ensure_ascii=False), flush=True)


def _print_run_summary(result) -> int:
    print(
        json.dumps(
            {
                "thread_id": result.thread_id,
                "exit_code": result.exit_code,
                "final_text": result.final_text,
                "last_token_usage": result.last_token_usage.to_dict() if result.last_token_usage else None,
                "total_token_usage": result.total_token_usage.to_dict() if result.total_token_usage else None,
                "stderr_lines": result.stderr_lines,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return result.exit_code


def _one_line(value: str, limit: int = 160) -> str:
    collapsed = " ".join(value.split())
    if len(collapsed) <= limit:
        return collapsed
    return collapsed[: limit - 3] + "..."


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _build_telegram_bot(settings: Settings) -> TelegramBotClient:
    if not settings.telegram_bot_token:
        raise SystemExit("TELEGRAM_BOT_TOKEN is not set.")
    return TelegramBotClient(
        token=settings.telegram_bot_token,
        api_base=settings.telegram_api_base,
    )


def main() -> int:
    parser = _build_parser()
    args = parser.parse_args()
    settings = Settings.from_env()
    return args.func(settings, args)


if __name__ == "__main__":
    raise SystemExit(main())
