"""What the assistant writes down about a business and the people it meets."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List

from platforms.reddit import Reddit
from tools.errors import ToolError
from workspace import current

# Where each answer goes in the profile.
_FIELDS = {
    "business_name": "business_name",
    "website_url": "website_url",
    "description": "description",
    "product_service": "product_service",
    "unique_value": "unique_value",
    "price_range": "price_range",
    "competitors": "competitors",
    "audience_age": "target_audience.age_range",
    "audience_locations": "target_audience.locations",
    "audience_languages": "target_audience.languages",
    "audience_interests": "target_audience.interests",
    "audience_professions": "target_audience.profession",
    "audience_problems": "target_audience.pain_points",
    "main_goal": "goals.primary_goal",
    "other_goals": "goals.secondary_goals",
    "monthly_budget": "goals.monthly_budget",
    "tone": "content_strategy.tone",
    "content_types": "content_strategy.content_types",
    "posting_frequency": "content_strategy.posting_frequency",
    "preferred_platforms": "content_strategy.preferred_platforms",
    "brand_keywords": "content_strategy.brand_keywords",
    "avoid_topics": "content_strategy.avoid_topics",
}


async def save_business_profile(**answers: Any) -> Dict[str, Any]:
    ws = current()
    saved: List[str] = []
    for key, value in answers.items():
        path = _FIELDS.get(key)
        if path is None or value in (None, "", []):
            continue
        target = ws.profile
        *parents, name = path.split(".")
        for parent in parents:
            target = getattr(target, parent)
        if isinstance(getattr(target, name), list):
            items = value if isinstance(value, list) else [value]
            value = [str(v).strip()[:200] for v in items if str(v).strip()][:20]
        else:
            value = (", ".join(map(str, value)) if isinstance(value, list) else str(value)).strip()[:1500]
        setattr(target, name, value)
        saved.append(key)
    if not saved:
        raise ToolError("There was nothing to save", "לא היה מה לשמור")
    if ws.brand and (ws.profile.description or ws.profile.product_service):
        ws.profile.onboarding_complete = True
    ws.profile_changed = True
    return {"saved": saved}


async def save_contact(
    name: str, email: str = "", phone: str = "", source: str = "", note: str = ""
) -> Dict[str, Any]:
    ws = current()
    if not str(name or "").strip():
        raise ToolError("A contact needs a name", "צריך שם לאיש הקשר")
    ws.new_contacts.append({
        "name": str(name).strip()[:120],
        "email": str(email or "").strip()[:200],
        "phone": str(phone or "").strip()[:40],
        "source": str(source or "").strip()[:120],
        "note": str(note or "").strip()[:500],
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    })
    return {"saved": True, "contacts": len(ws.contacts) + len(ws.new_contacts)}


async def list_contacts() -> Dict[str, Any]:
    ws = current()
    return {"contacts": [*ws.contacts, *ws.new_contacts][-100:]}


async def find_subreddits(words: List[str]) -> Dict[str, Any]:
    ws = current()
    reddit = ws.platforms.get("reddit")
    if not isinstance(reddit, Reddit):
        raise ToolError(
            "Reddit is not connected. It is connected in the Platforms tab",
            "Reddit לא מחובר. אפשר לחבר בלשונית \"פלטפורמות\"",
        )
    return {"communities": await reddit.communities([str(w) for w in words if str(w).strip()])}
