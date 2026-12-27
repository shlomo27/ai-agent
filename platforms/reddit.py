"""Reddit: finding communities. Nothing is published there from here."""
from __future__ import annotations

from typing import Any, Dict, List

from .base import Network, NetworkError, Published

API = "https://oauth.reddit.com"


class Reddit(Network):
    name = "reddit"
    label = "Reddit"
    can_publish = False

    def _auth(self) -> Dict[str, str]:
        return {**super()._auth(), "User-Agent": "web:marketing-assistant:2.0"}

    async def publish(self, text: str, media_urls: List[str]) -> Published:
        raise NetworkError("Reddit: posts are not published from here", "Reddit: מכאן לא מפרסמים פוסטים")

    async def communities(self, words: List[str], limit: int = 10) -> List[Dict[str, Any]]:
        found: Dict[str, Dict[str, Any]] = {}
        async with self._client(15.0) as client:
            for word in words[:5]:
                answer = await self._send(
                    client, "GET", f"{API}/subreddits/search",
                    params={"q": word, "limit": "8"}, headers=self._auth(),
                )
                if answer.status_code != 200:
                    raise self._refusal(answer)
                for child in (answer.json().get("data") or {}).get("children") or []:
                    data = child.get("data") or {}
                    name = data.get("display_name_prefixed")
                    if not name or data.get("over18") or data.get("subreddit_type") not in ("public", "restricted"):
                        continue
                    found.setdefault(name, {
                        "name": name,
                        "members": data.get("subscribers") or 0,
                        "about": (data.get("public_description") or "")[:200],
                        "url": f"https://www.reddit.com/{name}/",
                    })
        return sorted(found.values(), key=lambda r: r["members"], reverse=True)[:limit]
