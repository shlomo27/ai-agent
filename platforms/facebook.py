"""Facebook: the customer's own Page, with the Page token the site stored."""
from __future__ import annotations

from typing import Any, Dict, List

from .base import Network, NetworkError, Published, is_video

GRAPH = "https://graph.facebook.com/v19.0"


class Facebook(Network):
    name = "facebook"
    label = "Facebook"

    async def publish(self, text: str, media_urls: List[str]) -> Published:
        if not self.page_id:
            raise NetworkError(
                "Facebook: no Page was chosen - connect Facebook again and pick one",
                "פייסבוק: לא נבחר דף. צריך לחבר שוב את פייסבוק ולבחור דף",
            )

        # A picture goes to /photos. Sent to /feed as a link, Facebook shows a
        # link card with our storage address on it instead of the picture.
        media = media_urls[0] if media_urls else ""
        if media and is_video(media):
            path, body, timeout = "videos", {"file_url": media, "description": text}, 120.0
        elif media:
            path, body, timeout = "photos", {"url": media, "caption": text}, 60.0
        else:
            path, body, timeout = "feed", {"message": text}, 30.0

        async with self._client(timeout) as client:
            answer = await self._send(
                client, "POST", f"{GRAPH}/{self.page_id}/{path}",
                json=body, headers=self._auth(),
            )
        if answer.status_code != 200:
            raise self._refusal(answer)
        data = answer.json()
        # /photos answers with the picture's id and the id of the post it made.
        post_id = data.get("post_id") or data.get("id") or ""
        if not post_id:
            raise NetworkError("Facebook did not confirm the post", "פייסבוק לא אישר שהפוסט עלה")
        return Published(post_id, f"https://facebook.com/{post_id}")

    async def stats(self) -> Dict[str, Any]:
        if not self.page_id:
            return {"error": "no Page chosen"}
        out: Dict[str, Any] = {}
        async with self._client(10.0) as client:
            page = await self._send(
                client, "GET", f"{GRAPH}/{self.page_id}",
                params={"fields": "name,followers_count,fan_count"}, headers=self._auth(),
            )
            if page.status_code != 200:
                raise self._refusal(page)
            data = page.json()
            out["page"] = data.get("name", "")
            followers = data.get("followers_count", data.get("fan_count"))
            if followers is not None:
                out["followers"] = followers

            posts = await self._send(
                client, "GET", f"{GRAPH}/{self.page_id}/posts",
                params={
                    "fields": "message,created_time,permalink_url,likes.summary(true).limit(0),"
                              "comments.summary(true).limit(0),shares",
                    "limit": "10",
                },
                headers=self._auth(),
            )
            if posts.status_code != 200:
                out["posts_error"] = str(self._refusal(posts))
            else:
                out["recent_posts"] = [
                    {
                        "text": (p.get("message") or "")[:80],
                        "date": (p.get("created_time") or "")[:10],
                        "url": p.get("permalink_url", ""),
                        "likes": p.get("likes", {}).get("summary", {}).get("total_count", 0),
                        "comments": p.get("comments", {}).get("summary", {}).get("total_count", 0),
                        "shares": p.get("shares", {}).get("count", 0),
                    }
                    for p in posts.json().get("data", [])
                ]
        return out
