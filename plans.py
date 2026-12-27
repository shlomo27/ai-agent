"""What each plan includes. Only Free and Pro are sold today; the other names
belong to customers who joined earlier."""
from __future__ import annotations

from typing import Dict, Optional

PRO = {"pro", "bundle_pro", "business", "bundle_business", "max"}

# How many posts may wait in the schedule, per calendar month. None: no limit.
_SCHEDULED: Dict[str, Optional[int]] = {
    "pro": 20, "bundle_pro": 20, "business": None, "bundle_business": None, "max": None,
}

# Messages to the assistant, per hour and per day.
_MESSAGES = {
    "free": (10, 10),
    "basic": (30, 30),
    "starter": (20, 20),
    "bundle_starter": (20, 20),
    "pro": (50, 100),
    "bundle_pro": (50, 75),
    "business": (100, 200),
    "bundle_business": (100, 200),
    "max": (500, 1000),
}


def is_pro(plan: str) -> bool:
    return plan in PRO


def scheduled_limit(plan: str) -> Optional[int]:
    return _SCHEDULED.get(plan, 5)


def message_limits(plan: str) -> tuple[int, int]:
    return _MESSAGES.get(plan, _MESSAGES["free"])
