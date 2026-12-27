"""Publishing a post now, or leaving it for later."""
from __future__ import annotations

import asyncio
import logging
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

import plans
from platforms import LABELS, NETWORKS, NetworkError, is_video
from platforms.twitter import LIMIT as X_LIMIT, length as x_length
from tools import pictures
from tools.errors import ToolError
from workspace import Workspace, current

logger = logging.getLogger(__name__)

ISRAEL = ZoneInfo("Asia/Jerusalem")

_ALIASES = {"x": "twitter", "x/twitter": "twitter", "twitter/x": "twitter", "fb": "facebook", "ig": "instagram"}
_DAYS_HE = ["שני", "שלישי", "רביעי", "חמישי", "שישי", "שבת", "ראשון"]


def network_name(platform: str) -> str:
    name = str(platform or "").strip().lower()
    return _ALIASES.get(name, name)


def full_text(content: str, hashtags: Optional[List[str]]) -> str:
    """The post exactly as it goes out: the hashtags that are not in it yet
    are added at its end."""
    text = str(content or "").strip()
    present = {t.lower() for t in re.findall(r"#\w+", text)}
    extra = []
    for tag in hashtags or []:
        tag = "#" + re.sub(r"\W+", "", str(tag))
        if len(tag) > 1 and tag.lower() not in present:
            present.add(tag.lower())
            extra.append(tag)
    return f"{text}\n\n{' '.join(extra)}".strip() if extra else text


def check(ws: Workspace, platform: str, text: str, media_urls: List[str]) -> None:
    """Raise when this post cannot go out on this network, and say why."""
    label = LABELS.get(platform, platform)
    if platform == "instagram":
        raise ToolError(
            "Posts for Instagram are made and published on the Autopilot page, with the Write me a post button",
            "פוסטים לאינסטגרם יוצרים ומפרסמים בדף האוטופיילוט, בכפתור \"כתוב לי פוסט\"",
        )
    if platform == "tiktok":
        raise ToolError("TikTok is not available yet", "טיקטוק עדיין לא זמין")
    if platform not in NETWORKS:
        raise ToolError(f"Unknown network: {label}", f"רשת לא מוכרת: {label}")
    if not NETWORKS[platform].can_publish:
        raise ToolError(
            f"The system does not publish on {label}; the text can be posted there by hand",
            f"המערכת לא מפרסמת ב-{label}. אפשר להעתיק את הטקסט ולפרסם שם ידנית",
        )
    if platform not in ws.platforms:
        raise ToolError(
            f"{label} is not connected. Connecting it takes a moment in the Platforms tab",
            f"{label} לא מחובר. אפשר לחבר בלשונית \"פלטפורמות\"",
        )
    if not text and platform != "youtube":
        raise ToolError("The post is empty", "הפוסט ריק")
    if platform == "twitter":
        size = x_length(text)
        if size > X_LIMIT:
            raise ToolError(
                f"The text is {size} characters long, and X allows {X_LIMIT} (hashtags and links included)",
                f"הטקסט באורך {size} תווים, וב-X מותר עד {X_LIMIT} (כולל האשטגים וקישורים)",
            )
    if platform == "youtube" and not any(is_video(u) for u in media_urls):
        raise ToolError(
            "YouTube takes videos only: a video file has to be attached",
            "ביוטיוב אפשר לפרסם רק סרטון: צריך לצרף קובץ סרטון",
        )
    if platform == "linkedin" and media_urls and is_video(media_urls[0]):
        raise ToolError(
            "Videos cannot be published on LinkedIn from here, only text and pictures",
            "ללינקדאין אפשר לפרסם מכאן רק טקסט ותמונות, לא סרטונים",
        )


def _notes(ws: Workspace, platform: str, media_urls: List[str]) -> List[str]:
    notes = []
    if platform == "twitter" and media_urls:
        notes.append(ws.say("ב-X עלה הטקסט בלבד, בלי הקובץ המצורף", "On X only the text went out, without the attached file"))
    elif len(media_urls) > 1:
        notes.append(ws.say("צורף הקובץ הראשון בלבד", "Only the first file was attached"))
    return notes


def _media(media_urls: Optional[List[str]]) -> List[str]:
    return [u.strip() for u in media_urls or [] if isinstance(u, str) and u.strip()][:4]


async def publish(ws: Workspace, platform: str, text: str, media_urls: List[str]) -> Dict[str, Any]:
    """Publish now. Raises ToolError or NetworkError when it did not go out."""
    check(ws, platform, text, media_urls)
    # The same post twice in one answer is the assistant repeating itself.
    if (platform, text) in ws.tried:
        raise ToolError(
            "This exact post was already sent to this network a moment ago; look at the result of that call",
            "הפוסט הזה כבר נשלח לרשת הזאת לפני רגע",
        )
    ws.tried.add((platform, text))

    # YouTube wants the video even when a picture was attached before it.
    media = [u for u in media_urls if is_video(u)] if platform == "youtube" else media_urls
    label = LABELS[platform]
    try:
        done = await ws.platforms[platform].publish(text, [] if platform == "twitter" else media)
    except NetworkError as exc:
        ws.log(
            "post_failed", ws.say(f"הפוסט ל-{label} לא עלה", f"The post for {label} was not published"),
            {"platform": platform, "content": text[:500], "error": exc.text(ws.language)}, ok=False,
        )
        raise
    ws.log(
        "post", ws.say(f"פורסם ב-{label}", f"Published on {label}"),
        {"platform": platform, "content": text[:500], "post_id": done.post_id, "url": done.url},
    )
    return {
        "published": True, "platform": platform, "post_id": done.post_id, "url": done.url,
        "notes": _notes(ws, platform, media),
    }


async def post_content(
    platform: str, content: str = "", hashtags: List[str] = None, media_urls: List[str] = None
) -> Dict[str, Any]:
    return await publish(current(), network_name(platform), full_text(content, hashtags), _media(media_urls))


# ── Later ───────────────────────────────────────────────────────────────────

def show_time(moment: datetime, language: str) -> str:
    local = moment.astimezone(ISRAEL)
    if language == "en":
        return local.strftime("%A, %d %B %Y at %H:%M")
    return f"יום {_DAYS_HE[local.weekday()]}, {local.strftime('%d/%m/%Y')} בשעה {local.strftime('%H:%M')}"


def parse_time(value: str) -> datetime:
    """A date and hour. Without a time zone it is Israel's."""
    try:
        moment = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    except ValueError:
        raise ToolError(
            f"The time '{value}' could not be read; it has to look like 2026-05-03T10:00",
            f"לא הצלחתי לקרוא את הזמן '{value}'",
        ) from None
    return (moment if moment.tzinfo else moment.replace(tzinfo=ISRAEL)).astimezone(timezone.utc)


async def schedule_post(
    platform: str, scheduled_for: str, content: str = "",
    hashtags: List[str] = None, media_urls: List[str] = None,
) -> Dict[str, Any]:
    ws = current()
    name, media = network_name(platform), _media(media_urls)
    text = full_text(content, hashtags)
    check(ws, name, text, media)

    now, moment = datetime.now(timezone.utc), parse_time(scheduled_for)
    if moment < now + timedelta(minutes=1):
        raise ToolError(
            f"That time has passed: it is now {show_time(now, 'en')} in Israel",
            f"הזמן הזה כבר עבר: עכשיו {show_time(now, 'he')}",
        )
    if moment > now + timedelta(days=366):
        raise ToolError("A post can be scheduled up to a year ahead", "אפשר לתזמן עד שנה קדימה")

    when = moment.isoformat(timespec="seconds")
    for job in ws.new_jobs:
        if (job["platform"], job["content"], job["scheduled_for"]) == (name, text, when):
            return {"scheduled": True, "job_id": job["job_id"], "platform": name, "when": show_time(moment, ws.language)}

    limit = plans.scheduled_limit(ws.plan)
    used = ws.scheduled_this_month + len(ws.new_jobs)
    if limit is not None and used >= limit:
        raise ToolError(
            f"All {limit} scheduled posts of this month are used. The post can be published now instead",
            f"נוצלו כל {limit} הפוסטים המתוזמנים של החודש. אפשר לפרסם את הפוסט עכשיו במקום",
        )

    job = {
        "job_id": uuid.uuid4().hex[:12],
        "platform": name,
        "content": text,
        "media_urls": media,
        "language": ws.language,
        "scheduled_for": when,
    }
    ws.new_jobs.append(job)
    ws.log(
        "schedule",
        ws.say(
            f"תוזמן פוסט ל-{LABELS[name]}: {show_time(moment, 'he')}",
            f"Scheduled a post for {LABELS[name]}: {show_time(moment, 'en')}",
        ),
        {"platform": name, "job_id": job["job_id"]},
    )
    return {
        "scheduled": True, "job_id": job["job_id"], "platform": name,
        "when": show_time(moment, ws.language),
        "left_this_month": None if limit is None else limit - used - 1,
        "notes": [
            ws.say("ב-X יעלה הטקסט בלבד, בלי הקובץ המצורף", "On X only the text will go out, without the attached file")
        ] if name == "twitter" and media else [],
    }


def waiting(ws: Workspace) -> List[Dict[str, Any]]:
    """The posts still waiting, soonest first."""
    jobs = [
        j for j in [*ws.jobs, *ws.new_jobs]
        if j.get("status", "pending") == "pending" and j["job_id"] not in ws.cancelled_jobs
    ]
    return sorted(jobs, key=lambda j: parse_time(j["scheduled_for"]))


async def list_scheduled_posts() -> Dict[str, Any]:
    ws = current()
    return {"waiting": [
        {
            "job_id": j["job_id"], "platform": j["platform"],
            "when": show_time(parse_time(j["scheduled_for"]), ws.language),
            "content": j["content"][:300], "media_urls": j.get("media_urls") or [],
        }
        for j in waiting(ws)
    ]}


async def cancel_scheduled_post(job_id: str) -> Dict[str, Any]:
    ws = current()
    job = next((j for j in waiting(ws) if j["job_id"] == job_id), None)
    if job is None:
        raise ToolError("There is no waiting post with this id", "אין פוסט ממתין עם המזהה הזה")
    if job in ws.new_jobs:
        ws.new_jobs.remove(job)
    else:
        ws.cancelled_jobs.append(job_id)
    ws.log(
        "schedule_cancelled",
        ws.say(f"בוטל פוסט מתוזמן ל-{LABELS[job['platform']]}", f"Cancelled a scheduled post for {LABELS[job['platform']]}"),
        {"platform": job["platform"], "job_id": job_id},
    )
    return {"cancelled": True, "job_id": job_id, "content": job["content"][:120]}


async def create_picture(headline: str, platform: str = "facebook") -> Dict[str, Any]:
    ws = current()
    if not str(headline or "").strip():
        raise ToolError("The picture needs a headline", "צריך כותרת לתמונה")
    url = await asyncio.to_thread(pictures.make, headline, ws.brand, network_name(platform), ws.base_url)
    return {"url": url}
