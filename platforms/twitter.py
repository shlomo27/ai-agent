"""X (Twitter): text posts from the customer's own account."""
from __future__ import annotations

import re
from typing import Any, Dict, List

from .base import Network, NetworkError, Published

API = "https://api.twitter.com/2"

LIMIT = 280
_LINK = re.compile(r"https?://\S+", re.IGNORECASE)


def length(text: str) -> int:
    """How long X counts a text: a link is always 23, and characters outside
    the ranges below (emoji, for one) count twice. Hebrew counts once."""
    total = 23 * len(_LINK.findall(text))
    for ch in _LINK.sub("", text):
        code = ord(ch)
        single = (
            code <= 4351 or 8192 <= code <= 8205
            or 8208 <= code <= 8223 or 8242 <= code <= 8247
        )
        total += 1 if single else 2
    return total


class Twitter(Network):
    name = "twitter"
    label = "X"

    async def publish(self, text: str, media_urls: List[str]) -> Published:
        async with self._client() as client:
            answer = await self._send(
                client, "POST", f"{API}/tweets", json={"text": text}, headers=self._auth()
            )
        if answer.status_code not in (200, 201):
            raise self._refusal(answer)
        post_id = (answer.json().get("data") or {}).get("id", "")
        if not post_id:
            raise NetworkError("X did not confirm the post", "X לא אישר שהפוסט עלה")
        return Published(post_id, f"https://x.com/i/status/{post_id}")

    async def stats(self) -> Dict[str, Any]:
        async with self._client(10.0) as client:
            me = await self._send(
                client, "GET", f"{API}/users/me",
                params={"user.fields": "public_metrics"}, headers=self._auth(),
            )
            if me.status_code != 200:
                raise self._refusal(me)
            user = me.json().get("data") or {}
            numbers = user.get("public_metrics") or {}
            out: Dict[str, Any] = {
                "account": user.get("username", ""),
                "followers": numbers.get("followers_count", 0),
                "posts": numbers.get("tweet_count", 0),
            }
            posts = await self._send(
                client, "GET", f"{API}/users/{user.get('id')}/tweets",
                params={"tweet.fields": "public_metrics,created_at", "max_results": "10"},
                headers=self._auth(),
            )
            if posts.status_code != 200:
                out["posts_error"] = str(self._refusal(posts))
            else:
                out["recent_posts"] = [
                    {
                        "text": t.get("text", "")[:80],
                        "date": (t.get("created_at") or "")[:10],
                        "url": f"https://x.com/i/status/{t.get('id')}",
                        "likes": (t.get("public_metrics") or {}).get("like_count", 0),
                        "reposts": (t.get("public_metrics") or {}).get("retweet_count", 0),
                        "replies": (t.get("public_metrics") or {}).get("reply_count", 0),
                        "views": (t.get("public_metrics") or {}).get("impression_count", 0),
                    }
                    for t in posts.json().get("data") or []
                ]
        return out
