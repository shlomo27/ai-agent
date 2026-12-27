"""LinkedIn: posts from the customer's own profile."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Dict, List

import httpx

from .base import Network, NetworkError, Published, download, is_video

API = "https://api.linkedin.com/v2"
REST = "https://api.linkedin.com/rest"

PICTURE_LIMIT_MB = 20

# In the newer endpoint these have a meaning of their own, and a text with a
# bare bracket is cut there. A hash is left alone so hashtags stay hashtags.
_RESERVED = re.compile(r"([\\|{}@\[\]()<>*_~])")


def _versions() -> List[str]:
    """The newer endpoint is asked for by month. A month works for about a
    year and the newest may not be open yet, so a few recent ones are tried."""
    now = datetime.now(timezone.utc)
    months = now.year * 12 + now.month - 1
    return [f"{(months - back) // 12}{(months - back) % 12 + 1:02d}" for back in (1, 2, 4, 7)]


class LinkedIn(Network):
    name = "linkedin"
    label = "LinkedIn"

    async def _person(self, client: httpx.AsyncClient) -> Dict[str, Any]:
        answer = await self._send(client, "GET", f"{API}/userinfo", headers=self._auth())
        if answer.status_code != 200:
            raise self._refusal(answer)
        data = answer.json()
        if not data.get("sub"):
            raise NetworkError(
                "LinkedIn did not say whose account this is", "לינקדאין לא זיהה את החשבון. צריך לחבר מחדש"
            )
        return data

    async def publish(self, text: str, media_urls: List[str]) -> Published:
        media = media_urls[0] if media_urls else ""
        if media and is_video(media):
            raise NetworkError(
                "LinkedIn: videos cannot be published from here, only text and pictures",
                "לינקדאין: מכאן אפשר לפרסם רק טקסט ותמונות, לא סרטונים",
            )

        async with self._client(60.0) as client:
            author = f"urn:li:person:{(await self._person(client))['sub']}"
            picture = await download(media, "image", PICTURE_LIMIT_MB) if media else None

            answer = await self._older(client, author, text, picture)
            # These mean the endpoint itself is not there any more. Anything
            # else is an answer about this post, and trying again elsewhere
            # could publish it twice.
            if answer.status_code in (404, 410, 426):
                answer = await self._newer(client, author, text, picture)

        if answer.status_code not in (200, 201):
            raise self._refusal(answer)
        post_id = answer.headers.get("x-restli-id", "")
        if not post_id and answer.text:
            try:
                post_id = answer.json().get("id", "")
            except ValueError:
                post_id = ""
        return Published(
            post_id,
            f"https://www.linkedin.com/feed/update/{post_id}" if post_id else "https://www.linkedin.com/feed/",
        )

    async def _put(self, client, url: str, picture) -> None:
        data, content_type = picture
        sent = await self._send(
            client, "PUT", url, content=data,
            headers={**self._auth(), "Content-Type": content_type},
        )
        if sent.status_code not in (200, 201):
            raise NetworkError(
                f"LinkedIn did not accept the picture (HTTP {sent.status_code})",
                f"לינקדאין לא קיבל את התמונה (HTTP {sent.status_code})",
                sent.status_code,
            )

    async def _older(self, client, author: str, text: str, picture) -> httpx.Response:
        headers = {**self._auth(), "X-Restli-Protocol-Version": "2.0.0"}
        share: Dict[str, Any] = {"shareCommentary": {"text": text}, "shareMediaCategory": "NONE"}
        if picture:
            registered = await self._send(
                client, "POST", f"{API}/assets?action=registerUpload", headers=headers,
                json={"registerUploadRequest": {
                    "recipes": ["urn:li:digitalmediaRecipe:feedshare-image"],
                    "owner": author,
                    "serviceRelationships": [{
                        "relationshipType": "OWNER",
                        "identifier": "urn:li:userGeneratedContent",
                    }],
                }},
            )
            if registered.status_code in (404, 410, 426):
                return registered
            if registered.status_code not in (200, 201):
                raise self._refusal(registered)
            value = registered.json()["value"]
            mechanism = value["uploadMechanism"]["com.linkedin.digitalmedia.uploading.MediaUploadHttpRequest"]
            await self._put(client, mechanism["uploadUrl"], picture)
            share["shareMediaCategory"] = "IMAGE"
            share["media"] = [{"status": "READY", "media": value["asset"]}]

        return await self._send(
            client, "POST", f"{API}/ugcPosts", headers=headers,
            json={
                "author": author,
                "lifecycleState": "PUBLISHED",
                "specificContent": {"com.linkedin.ugc.ShareContent": share},
                "visibility": {"com.linkedin.ugc.MemberNetworkVisibility": "PUBLIC"},
            },
        )

    async def _newer(self, client, author: str, text: str, picture) -> httpx.Response:
        answer = None
        for version in _versions():
            headers = {
                **self._auth(),
                "X-Restli-Protocol-Version": "2.0.0",
                "LinkedIn-Version": version,
            }
            body: Dict[str, Any] = {
                "author": author,
                "commentary": _RESERVED.sub(r"\\\1", text),
                "visibility": "PUBLIC",
                "distribution": {
                    "feedDistribution": "MAIN_FEED",
                    "targetEntities": [],
                    "thirdPartyDistributionChannels": [],
                },
                "lifecycleState": "PUBLISHED",
                "isReshareDisabledByAuthor": False,
            }
            if picture:
                answer = await self._send(
                    client, "POST", f"{REST}/images?action=initializeUpload", headers=headers,
                    json={"initializeUploadRequest": {"owner": author}},
                )
                if answer.status_code == 426:
                    continue
                if answer.status_code != 200:
                    return answer
                value = answer.json()["value"]
                await self._put(client, value["uploadUrl"], picture)
                body["content"] = {"media": {"id": value["image"]}}
            answer = await self._send(client, "POST", f"{REST}/posts", headers=headers, json=body)
            if answer.status_code != 426:
                return answer
        return answer

    async def stats(self) -> Dict[str, Any]:
        async with self._client(10.0) as client:
            person = await self._person(client)
        return {
            "profile": person.get("name", ""),
            "note": "LinkedIn gives likes and views only inside LinkedIn itself",
        }
