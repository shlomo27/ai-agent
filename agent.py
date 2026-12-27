"""The conversation: one message in, one answer out.

Nothing is remembered here between messages. Everything about the customer is
in the current workspace, and what changes stays there for the caller to keep.
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Dict, List

import anthropic

import prompts
import tools
from workspace import Workspace, current

logger = logging.getLogger(__name__)

EVERYDAY = "claude-sonnet-4-6"
THOROUGH = "claude-opus-4-6"

# Plans, reports and research get the stronger model and time to think.
_THOROUGH_WORDS = (
    "אסטרטגיה", "קמפיין", "ניתוח", "דוח", "תכנון", "מתחרים", "תקציב", "יעדים",
    "שנתי", "רבעוני", "מחקר", "השוואה", "לוח תוכן",
    "strategy", "campaign", "analysis", "report", "planning", "competitor", "budget",
    "annual", "quarterly", "research", "comprehensive", "detailed", "full plan", "content calendar",
)

MAX_ROUNDS = 10
MAX_SECONDS = 150

_client: anthropic.AsyncAnthropic | None = None


class Unavailable(Exception):
    """The model could not be reached, and nothing was done."""


def client() -> anthropic.AsyncAnthropic:
    global _client
    if _client is None:
        _client = anthropic.AsyncAnthropic(timeout=120.0, max_retries=2)
    return _client


def _model(message: str) -> Dict[str, Any]:
    lowered = message.lower()
    if any(word in lowered for word in _THOROUGH_WORDS):
        return {"model": THOROUGH, "thinking": {"type": "adaptive"}, "max_tokens": 16000}
    return {"model": EVERYDAY, "max_tokens": 6000}


def _history(ws: Workspace) -> List[Dict[str, Any]]:
    """The conversation so far. It has to start with the customer."""
    messages = [
        {"role": m["role"], "content": m["content"]}
        for m in ws.history
        if m.get("role") in ("user", "assistant") and str(m.get("content") or "").strip()
    ]
    while messages and messages[0]["role"] != "user":
        messages.pop(0)
    return messages


def _text(content: List[Any]) -> str:
    return "\n\n".join(b.text.strip() for b in content if b.type == "text" and b.text.strip())


async def reply(message: str) -> str:
    """Answer the customer, using the tools as needed."""
    ws = current()
    messages = [*_history(ws), {"role": "user", "content": message}]
    settings = _model(message)
    system = [
        # The same for everyone, so it is only paid for in full now and then.
        {"type": "text", "text": prompts.SYSTEM, "cache_control": {"type": "ephemeral"}},
        {"type": "text", "text": prompts.context(ws)},
    ]
    started = time.monotonic()
    said: List[str] = []

    for turn in range(MAX_ROUNDS + 1):
        last = turn == MAX_ROUNDS or time.monotonic() - started > MAX_SECONDS
        try:
            answer = await client().messages.create(
                system=system, messages=messages, tools=tools.TOOLS,
                tool_choice={"type": "none" if last else "auto"}, **settings,
            )
        except anthropic.APIError as exc:
            logger.error("the model could not answer: %s %s", type(exc).__name__, getattr(exc, "status_code", ""))
            if ws.changed:
                # Something is already done, on a network or in the schedule.
                # The customer has to hear about it, not a general error.
                return _summary(ws, said)
            raise Unavailable from exc

        text = _text(answer.content)
        if text:
            said.append(text)

        if answer.stop_reason != "tool_use":
            return _final(ws, answer.stop_reason, said)

        calls = [b for b in answer.content if b.type == "tool_use"]
        # Given back exactly as they came: the thinking in them has to stay whole.
        messages.append({"role": "assistant", "content": answer.content})
        done = await asyncio.gather(*(tools.run(c.name, c.input) for c in calls))
        messages.append({"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": c.id, "content": result, "is_error": failed}
            for c, (result, failed) in zip(calls, done)
        ]})

    return _summary(ws, said)


def _final(ws: Workspace, reason: str, said: List[str]) -> str:
    text = "\n\n".join(said)
    if reason == "refusal":
        return ws.say(
            "בזה אני לא יכול לעזור. אפשר לנסח את הבקשה אחרת, או לבקש פוסט אחר.",
            "I can't help with that one. Try asking in another way, or ask for a different post.",
        )
    if reason == "max_tokens":
        return text + "\n\n" + ws.say("(התשובה נקטעה. אפשר לכתוב \"המשך\".)", "(The answer was cut. Write \"continue\".)")
    return text or _summary(ws, said)


def _summary(ws: Workspace, said: List[str]) -> str:
    """What was done, when the model has no words of its own for it."""
    done = [
        f"{'✅' if a['status'] == 'completed' else '⚠️'} {a['description']}"
        + (f"\n{a['details'].get('url') or a['details'].get('error')}" if a["details"].get("url") or a["details"].get("error") else "")
        for a in ws.new_actions
    ]
    if done:
        return "\n\n".join([*said, *done])
    return "\n\n".join(said) or ws.say("הפרטים נשמרו.", "Saved.")
