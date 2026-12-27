"""Everything the assistant can do, besides talking."""
from __future__ import annotations

import inspect
import json
import logging
from typing import Any, Dict, Tuple

from platforms import NetworkError
from tools import customer, publishing, results
from tools.errors import ToolError
from workspace import current

logger = logging.getLogger(__name__)

_PLATFORM = {
    "type": "string",
    "enum": ["facebook", "twitter", "linkedin", "youtube"],
    "description": "The network. X is twitter.",
}
_CONTENT = {
    "type": "string",
    "description": "The text exactly as the customer approved it. For YouTube the first line is the title.",
}
_HASHTAGS = {
    "type": "array", "items": {"type": "string"},
    "description": "Hashtags that are not in the text yet; they are added at its end.",
}
_MEDIA = {
    "type": "array", "items": {"type": "string"},
    "description": "Full address of the picture or video to attach: a file the customer attached, "
                   "or the address create_picture returned. Leave out for a post without a file.",
}
_TEXT = {"type": "string"}
_LIST = {"type": "array", "items": {"type": "string"}}


def _tool(name: str, description: str, properties: Dict[str, Any] = None, required: list = None) -> Dict[str, Any]:
    return {
        "name": name,
        "description": description,
        "input_schema": {"type": "object", "properties": properties or {}, "required": required or []},
    }


TOOLS = [
    _tool(
        "post_content",
        "Publish one post on one network right now, on the customer's own account. Only after the customer "
        "approved this exact text for this network in the conversation. One call per network. The result says "
        "whether it is really online and gives its link.",
        {"platform": _PLATFORM, "content": _CONTENT, "hashtags": _HASHTAGS, "media_urls": _MEDIA},
        ["platform", "content"],
    ),
    _tool(
        "schedule_post",
        "Leave one post for one network to be published by itself at a later time. Only after the customer "
        "approved the text, the network and the time. One call per network.",
        {
            "platform": _PLATFORM, "content": _CONTENT, "hashtags": _HASHTAGS, "media_urls": _MEDIA,
            "scheduled_for": {
                "type": "string",
                "description": "Date and hour in Israel, like 2026-05-03T10:00. Work it out from the current time you were given.",
            },
        },
        ["platform", "content", "scheduled_for"],
    ),
    _tool("list_scheduled_posts", "The posts waiting to be published, with their ids and times."),
    _tool(
        "cancel_scheduled_post", "Cancel one waiting post.",
        {"job_id": {"type": "string", "description": "From list_scheduled_posts or schedule_post."}}, ["job_id"],
    ),
    _tool(
        "create_picture",
        "Make a simple picture for a post: a short headline and the business name on a dark background. Only "
        "when the customer wants one. Show it to the customer before publishing, as ![picture](address).",
        {
            "headline": {"type": "string", "description": "Up to 8 words, no emoji, in the language of the post."},
            "platform": {"type": "string", "enum": ["facebook", "linkedin"], "description": "Decides the size."},
        },
        ["headline"],
    ),
    _tool(
        "get_performance",
        "The real numbers of the connected accounts - followers, and likes, comments and views of recent posts - "
        "and the posts published through ILMARIAI. The only source of numbers there is.",
    ),
    _tool("get_action_log", "What was published, scheduled, cancelled or failed lately, with links and errors."),
    _tool(
        "save_business_profile",
        "Save what the customer told about their business, so nobody asks again. Call it as soon as they answer, "
        "with only what they really said.",
        {
            "business_name": _TEXT, "website_url": _TEXT, "description": _TEXT, "product_service": _TEXT,
            "unique_value": _TEXT, "price_range": _TEXT, "audience_age": _TEXT, "audience_locations": _LIST,
            "audience_languages": _LIST, "audience_interests": _LIST, "audience_professions": _LIST,
            "audience_problems": _LIST, "main_goal": _TEXT, "other_goals": _LIST, "monthly_budget": _TEXT,
            "tone": _TEXT, "content_types": _LIST, "posting_frequency": _TEXT, "preferred_platforms": _LIST,
            "brand_keywords": _LIST, "avoid_topics": _LIST, "competitors": _LIST,
        },
    ),
    _tool(
        "save_contact", "Save a person who may become a customer of the business.",
        {"name": _TEXT, "email": _TEXT, "phone": _TEXT, "source": _TEXT, "note": _TEXT}, ["name"],
    ),
    _tool("list_contacts", "The people saved so far."),
    _tool(
        "find_subreddits",
        "Search Reddit for communities about a subject. Needs a connected Reddit account.",
        {"words": {"type": "array", "items": {"type": "string"}, "description": "Up to 5 searches, in English."}},
        ["words"],
    ),
]

_RUN = {
    "post_content": publishing.post_content,
    "schedule_post": publishing.schedule_post,
    "list_scheduled_posts": publishing.list_scheduled_posts,
    "cancel_scheduled_post": publishing.cancel_scheduled_post,
    "create_picture": publishing.create_picture,
    "get_performance": results.get_performance,
    "get_action_log": results.get_action_log,
    "save_business_profile": customer.save_business_profile,
    "save_contact": customer.save_contact,
    "list_contacts": customer.list_contacts,
    "find_subreddits": customer.find_subreddits,
}


async def run(name: str, args: Dict[str, Any]) -> Tuple[str, bool]:
    """Do one thing the assistant asked for. Returns the result and whether it failed."""
    action = _RUN.get(name)
    if action is None:
        return json.dumps({"error": f"there is no tool called {name}"}), True
    try:
        inspect.signature(action).bind(**(args or {}))
    except TypeError as exc:
        return json.dumps({"error": f"wrong input: {exc}"}), True
    try:
        result = await action(**(args or {}))
    except (ToolError, NetworkError) as exc:
        return json.dumps({"error": exc.text(current().language)}, ensure_ascii=False), True
    except Exception:
        logger.exception("tool %s failed", name)
        return json.dumps({"error": "something went wrong on our side and this was not done"}), True
    return json.dumps(result, ensure_ascii=False, default=str), False
