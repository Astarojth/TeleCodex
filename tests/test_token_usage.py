from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import unittest

from codex_telegram_bridge.models import CodexEvent, ThreadRecord
from codex_telegram_bridge.runner.codex_exec import CodexExecRunner
from codex_telegram_bridge.service.dispatcher import (
    _append_preview_text,
    _build_progress_message,
    _compose_final_reply,
    _derive_task_title_from_prompt,
    _find_vscode_resume_candidates,
    _format_vscode_resume_required,
)


class TokenUsageParsingTests(unittest.TestCase):
    def test_extracts_nested_event_msg_token_usage(self) -> None:
        event = CodexEvent(
            type="event_msg",
            payload={
                "type": "token_count",
                "info": {
                    "last_token_usage": {
                        "input_tokens": 100,
                        "cached_input_tokens": 80,
                        "output_tokens": 20,
                        "reasoning_output_tokens": 5,
                        "total_tokens": 120,
                    },
                    "total_token_usage": {
                        "input_tokens": 1000,
                        "cached_input_tokens": 700,
                        "output_tokens": 200,
                        "reasoning_output_tokens": 50,
                        "total_tokens": 1200,
                    },
                },
            },
        )

        usage = CodexExecRunner._extract_token_usage(event)

        self.assertIsNotNone(usage)
        last_usage, total_usage = usage
        assert last_usage is not None
        assert total_usage is not None
        self.assertEqual(last_usage.input_tokens, 100)
        self.assertEqual(last_usage.cached_input_tokens, 80)
        self.assertEqual(total_usage.total_tokens, 1200)

    def test_extracts_direct_token_count_payload(self) -> None:
        event = CodexEvent(
            type="token_count",
            payload={
                "last_token_usage": {
                    "input_tokens": "12",
                    "cached_input_tokens": "3",
                    "output_tokens": "4",
                    "reasoning_output_tokens": "1",
                    "total_tokens": "16",
                }
            },
        )

        usage = CodexExecRunner._extract_token_usage(event)

        self.assertIsNotNone(usage)
        last_usage, total_usage = usage
        assert last_usage is not None
        self.assertIsNone(total_usage)
        self.assertEqual(last_usage.total_tokens, 16)


class FinalReplyFormattingTests(unittest.TestCase):
    def test_reply_appends_usage_block(self) -> None:
        event = CodexEvent(
            type="token_count",
            payload={
                "last_token_usage": {
                    "input_tokens": 10,
                    "cached_input_tokens": 2,
                    "output_tokens": 5,
                    "reasoning_output_tokens": 1,
                    "total_tokens": 15,
                }
            },
        )
        usage = CodexExecRunner._extract_token_usage(event)
        assert usage is not None
        last_usage, total_usage = usage

        reply = _compose_final_reply(
            body="done",
            last_token_usage=last_usage,
            total_token_usage=total_usage,
        )

        self.assertIn("done", reply)
        self.assertIn("Token 用量：", reply)
        self.assertIn("本次 input: 10", reply)

    def test_progress_message_uses_friendly_resume_label_and_title(self) -> None:
        message = _build_progress_message(
            is_resuming=True,
            task_title="修一下 bridge 的流式输出",
            preview_text="第一段输出",
        )

        self.assertIn("我已经开始正式工作了", message)
        self.assertIn("正在继续上一个任务", message)
        self.assertIn("任务：修一下 bridge 的流式输出", message)
        self.assertIn("实时输出：", message)
        self.assertNotIn("Thread:", message)

    def test_new_task_title_is_derived_from_prompt(self) -> None:
        title = _derive_task_title_from_prompt("  请继续优化   telegram  bridge 的 体验  ")

        self.assertEqual(title, "请继续优化 telegram bridge 的 体验")

    def test_preview_text_keeps_latest_tail(self) -> None:
        preview = _append_preview_text("", "a" * 2500)

        self.assertLessEqual(len(preview), 2400)
        self.assertTrue(preview.endswith("a" * 100))


class VscodeResumeStrategyTests(unittest.TestCase):
    def test_prefers_only_vscode_threads_inside_workspace(self) -> None:
        workspace = Path("/workspace")
        threads = [
            _make_thread("1", "vscode", workspace / "project-a"),
            _make_thread("2", "exec", workspace / "project-a"),
            _make_thread("3", "vscode", Path("/tmp")),
        ]

        candidates = _find_vscode_resume_candidates(threads, workspace)

        self.assertEqual([thread.id for thread in candidates], ["1"])

    def test_resume_required_message_is_friendly(self) -> None:
        message = _format_vscode_resume_required(
            [
                _make_thread("1", "vscode", Path("/workspace"), title="任务一"),
                _make_thread("2", "vscode", Path("/workspace"), title="任务二"),
            ]
        )

        self.assertIn("继续出现在 VS Code 里", message)
        self.assertIn("1. 任务一", message)
        self.assertIn("2. 任务二", message)
        self.assertIn("/resume <序号>", message)


def _make_thread(
    thread_id: str,
    source: str,
    cwd: Path,
    *,
    title: str | None = None,
) -> ThreadRecord:
    now = datetime.now(timezone.utc)
    return ThreadRecord(
        id=thread_id,
        rollout_path=Path("/tmp") / f"{thread_id}.jsonl",
        created_at=now,
        updated_at=now,
        source=source,
        model_provider="openai",
        cwd=cwd,
        title=title or thread_id,
        sandbox_policy="workspace-write",
        approval_mode="never",
        archived=False,
        cli_version="0.0.0",
    )


if __name__ == "__main__":
    unittest.main()
