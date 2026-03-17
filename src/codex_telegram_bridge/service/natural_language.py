from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Intent:
    name: str
    arg: str | None = None


_UUID_RE = re.compile(r"\b[0-9a-f]{8}-[0-9a-f-]{27}\b", re.IGNORECASE)


def detect_intent(text: str) -> Intent | None:
    normalized = " ".join(text.strip().lower().split())
    if not normalized:
        return None

    if _looks_like_tasks_request(normalized):
        return Intent("tasks")
    if _looks_like_status_request(normalized):
        return Intent("status")
    if _looks_like_where_request(normalized):
        return Intent("where")
    if _looks_like_new_request(normalized):
        return Intent("new")
    if _looks_like_history_request(normalized):
        return Intent("history")

    resume_arg = _extract_resume_target(normalized)
    if resume_arg:
        return Intent("resume", resume_arg)

    return None


def _looks_like_tasks_request(text: str) -> bool:
    keywords = [
        "列出任务",
        "列出现有",
        "列出现有的任务",
        "看看任务",
        "现有任务",
        "现有的任务",
        "当前任务",
        "活跃任务",
        "活跃的任务",
        "有哪些任务",
        "任务列表",
        "list tasks",
        "show tasks",
        "active tasks",
        "active sessions",
    ]
    return any(keyword in text for keyword in keywords)


def _looks_like_status_request(text: str) -> bool:
    keywords = [
        "当前状态",
        "现在状态",
        "运行状态",
        "现在忙吗",
        "在运行吗",
        "是否在运行",
        "status",
    ]
    return any(keyword in text for keyword in keywords)


def _looks_like_where_request(text: str) -> bool:
    keywords = [
        "当前在哪",
        "当前 workspace",
        "当前工作区",
        "绑定到哪个",
        "绑定了哪个",
        "当前绑定",
        "现在在哪个session",
        "where",
    ]
    return any(keyword in text for keyword in keywords)


def _looks_like_new_request(text: str) -> bool:
    keywords = [
        "新开任务",
        "新建任务",
        "重新开始",
        "清除绑定",
        "解除绑定",
        "换个新任务",
        "start new",
        "new task",
    ]
    return any(keyword in text for keyword in keywords)


def _looks_like_history_request(text: str) -> bool:
    keywords = [
        "最近消息",
        "最近记录",
        "刚才发生了什么",
        "之前发生了什么",
        "总结一下之前发生了什么",
        "看看最近回复",
        "看看最近说了什么",
        "最近聊了什么",
        "recent messages",
        "what happened",
        "recent history",
    ]
    return any(keyword in text for keyword in keywords)


def _extract_resume_target(text: str) -> str | None:
    explicit_patterns = [
        r"(?:恢复|继续|绑定到|绑定|切到|切换到)\s*第?\s*(\d+)\s*(?:个)?\s*(?:任务|session|会话)?",
        r"(?:resume|bind|continue)\s+(\d+)\b",
    ]
    for pattern in explicit_patterns:
        match = re.search(pattern, text)
        if match:
            return match.group(1)

    uuid_match = _UUID_RE.search(text)
    if uuid_match and any(keyword in text for keyword in ["恢复", "继续", "绑定", "resume", "bind"]):
        return uuid_match.group(0)

    return None
