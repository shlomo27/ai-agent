"""What was done for the customer, and how it did. Only numbers the networks
themselves return; nothing is estimated or filled in."""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Dict

from platforms import LABELS, NetworkError
from tools.errors import ToolError
from workspace import current

logger = logging.getLogger(__name__)


async def get_performance() -> Dict[str, Any]:
    ws = current()
    if not ws.platforms:
        raise ToolError(
            "No network is connected, so there are no numbers to show. Networks are connected in the Platforms tab",
            "אין רשתות מחוברות, ולכן אין נתונים להציג. מחברים רשתות בלשונית \"פלטפורמות\"",
        )

    async def one(name: str, network) -> tuple[str, Dict[str, Any]]:
        try:
            return LABELS[name], await network.stats()
        except NetworkError as exc:
            return LABELS[name], {"error": exc.text(ws.language)}
        except Exception:
            logger.exception("reading the numbers of %s failed", name)
            return LABELS[name], {"error": "the numbers could not be read"}

    found = await asyncio.gather(*(one(n, p) for n, p in ws.platforms.items() if p.can_publish))
    return {
        "networks": dict(found),
        "published_through_ilmariai": [
            {
                "platform": LABELS.get((a.get("details") or {}).get("platform", ""), ""),
                "at": a.get("at", ""),
                "content": (a.get("details") or {}).get("content", "")[:80],
                "url": (a.get("details") or {}).get("url", ""),
            }
            for a in [*ws.actions, *ws.new_actions] if a.get("type") == "post"
        ][-20:],
        "note": "Only these numbers are known. A missing number is not zero, it is unknown.",
    }


async def get_action_log() -> Dict[str, Any]:
    ws = current()
    return {"actions": [
        {
            "at": a.get("at", ""), "what": a.get("description", ""), "status": a.get("status", ""),
            **{k: v for k, v in (a.get("details") or {}).items() if k in ("url", "error", "content")},
        }
        for a in [*ws.actions, *ws.new_actions]
    ][-30:]}
