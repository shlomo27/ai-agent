"""How many messages a customer may send to the assistant.

Counted per customer, in memory: a restart gives everyone a fresh count, which
is a small price for not keeping customers' data on this machine.
"""
from __future__ import annotations

import time
from collections import defaultdict, deque
from datetime import datetime, timedelta
from typing import Deque, Dict
from zoneinfo import ZoneInfo

from plans import message_limits

ISRAEL = ZoneInfo("Asia/Jerusalem")
HOUR = 3600
DAY = 24 * HOUR

_sent: Dict[str, Deque[float]] = defaultdict(deque)

_DAYS_HE = ["שני", "שלישי", "רביעי", "חמישי", "שישי", "שבת", "ראשון"]


class TooMany(Exception):
    """The customer used up their messages. The text says until when."""


def _customer(session_id: str) -> str:
    """The site names a conversation <user>_<app>; the count is the user's."""
    return session_id.split("_", 1)[0]


def _recent(customer: str, now: float) -> Deque[float]:
    sent = _sent[customer]
    while sent and sent[0] <= now - DAY:
        sent.popleft()
    return sent


def _when(moment: float, language: str) -> str:
    at = datetime.fromtimestamp(moment, ISRAEL)
    today = datetime.now(ISRAEL).date()
    clock = at.strftime("%H:%M")
    if at.date() == today:
        return f"today at {clock}" if language == "en" else f"היום ב-{clock}"
    if at.date() == today + timedelta(days=1):
        return f"tomorrow at {clock}" if language == "en" else f"מחר ב-{clock}"
    if language == "en":
        return f"on {at.strftime('%A')} at {clock}"
    return f"ביום {_DAYS_HE[at.weekday()]} ב-{clock}"


def take(session_id: str, plan: str, language: str) -> float:
    """Count one message, or raise TooMany. Returns a receipt for give_back()."""
    now = time.time()
    hourly, daily = message_limits(plan)
    sent = _recent(_customer(session_id), now)

    if len(sent) >= daily:
        when = _when(sent[len(sent) - daily] + DAY, language)
        raise TooMany(
            f"You've used today's {daily} messages. More are available {when}." if language == "en"
            else f"השתמשת ב-{daily} ההודעות של היום. הודעות נוספות יהיו זמינות {when}."
        )
    last_hour = [t for t in sent if t > now - HOUR]
    if len(last_hour) >= hourly:
        when = _when(last_hour[len(last_hour) - hourly] + HOUR, language)
        raise TooMany(
            f"That was {hourly} messages within an hour. More are available {when}." if language == "en"
            else f"נשלחו {hourly} הודעות בתוך שעה. הודעות נוספות יהיו זמינות {when}."
        )
    sent.append(now)
    return now


def give_back(session_id: str, receipt: float) -> None:
    """A message that got no answer does not count."""
    try:
        _sent[_customer(session_id)].remove(receipt)
    except ValueError:
        pass


def usage(session_id: str, plan: str) -> dict:
    now = time.time()
    hourly, daily = message_limits(plan)
    sent = _recent(_customer(session_id), now)
    last_hour = sum(1 for t in sent if t > now - HOUR)
    return {
        "plan": plan,
        "hourly": {"used": last_hour, "limit": hourly, "remaining": max(0, hourly - last_hour)},
        "daily": {"used": len(sent), "limit": daily, "remaining": max(0, daily - len(sent))},
    }
