"""YouTube: videos on the customer's own channel."""
from __future__ import annotations

from typing import Any, Dict, List

from .base import Network, NetworkError, Published, download

API = "https://www.googleapis.com/youtube/v3"
UPLOAD = "https://www.googleapis.com/upload/youtube/v3/videos"

VIDEO_LIMIT_MB = 100


def _title(text: str) -> str:
    """The first line, as YouTube allows it: up to 100 characters, no < or >."""
    first = next((line.strip() for line in text.splitlines() if line.strip()), "Video")
    first = first.replace("<", "").replace(">", "").strip() or "Video"
    return first if len(first) <= 100 else first[:99].rsplit(" ", 1)[0] + "…"


class YouTube(Network):
    name = "youtube"
    label = "YouTube"

    async def publish(self, text: str, media_urls: List[str]) -> Published:
        if not media_urls:
            raise NetworkError(
                "YouTube: a video file is needed, text alone cannot be published there",
                "יוטיוב: צריך קובץ סרטון, אי אפשר לפרסם שם טקסט בלבד",
            )
        data, content_type = await download(media_urls[0], "video", VIDEO_LIMIT_MB)

        async with self._client(300.0) as client:
            started = await self._send(
                client, "POST", UPLOAD,
                params={"uploadType": "resumable", "part": "snippet,status"},
                headers={
                    **self._auth(),
                    "X-Upload-Content-Type": content_type,
                    "X-Upload-Content-Length": str(len(data)),
                },
                json={
                    "snippet": {
                        "title": _title(text),
                        "description": text.replace("<", "").replace(">", "")[:4900],
                        "categoryId": "22",
                    },
                    "status": {"privacyStatus": "public"},
                },
            )
            if started.status_code != 200:
                raise self._refusal(started)
            address = started.headers.get("location")
            if not address:
                raise NetworkError("YouTube did not open the upload", "יוטיוב לא פתח את ההעלאה")
            sent = await self._send(
                client, "PUT", address, content=data,
                headers={**self._auth(), "Content-Type": content_type},
            )
        if sent.status_code not in (200, 201):
            raise self._refusal(sent)
        post_id = sent.json().get("id", "")
        if not post_id:
            raise NetworkError("YouTube did not confirm the video", "יוטיוב לא אישר שהסרטון עלה")
        return Published(post_id, f"https://youtube.com/watch?v={post_id}")

    async def stats(self) -> Dict[str, Any]:
        async with self._client(10.0) as client:
            channels = await self._send(
                client, "GET", f"{API}/channels",
                params={"part": "snippet,statistics,contentDetails", "mine": "true"},
                headers=self._auth(),
            )
            if channels.status_code != 200:
                raise self._refusal(channels)
            items = channels.json().get("items") or []
            if not items:
                return {"note": "this Google account has no YouTube channel"}
            channel = items[0]
            numbers = channel.get("statistics") or {}
            out: Dict[str, Any] = {
                "channel": (channel.get("snippet") or {}).get("title", ""),
                "views": int(numbers.get("viewCount", 0)),
                "videos": int(numbers.get("videoCount", 0)),
            }
            if not numbers.get("hiddenSubscriberCount"):
                out["subscribers"] = int(numbers.get("subscriberCount", 0))

            uploads = ((channel.get("contentDetails") or {}).get("relatedPlaylists") or {}).get("uploads")
            if uploads:
                listed = await self._send(
                    client, "GET", f"{API}/playlistItems",
                    params={"part": "contentDetails", "playlistId": uploads, "maxResults": "10"},
                    headers=self._auth(),
                )
                ids = [
                    i["contentDetails"]["videoId"] for i in listed.json().get("items") or []
                ] if listed.status_code == 200 else []
                if ids:
                    videos = await self._send(
                        client, "GET", f"{API}/videos",
                        params={"part": "statistics,snippet", "id": ",".join(ids)},
                        headers=self._auth(),
                    )
                    if videos.status_code == 200:
                        out["recent_posts"] = [
                            {
                                "text": (v.get("snippet") or {}).get("title", "")[:80],
                                "date": ((v.get("snippet") or {}).get("publishedAt") or "")[:10],
                                "url": f"https://youtube.com/watch?v={v.get('id')}",
                                "views": int((v.get("statistics") or {}).get("viewCount", 0)),
                                "likes": int((v.get("statistics") or {}).get("likeCount", 0)),
                                "comments": int((v.get("statistics") or {}).get("commentCount", 0)),
                            }
                            for v in videos.json().get("items") or []
                        ]
        return out
