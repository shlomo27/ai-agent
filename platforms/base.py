"""What a connected network can do here: publish one post, and say how the
account is doing.

Each object holds one customer's own token and lives as long as one request.
There is no shared account to fall back on and no pretend mode: a post is
either on the network, or an error says why it is not.
"""
from __future__ import annotations

import asyncio
import ipaddress
import logging
import re
import socket
from dataclasses import dataclass
from typing import Any, Dict, List, Tuple
from urllib.parse import urljoin, urlsplit

import httpx

logger = logging.getLogger(__name__)

TIMEOUT = 30.0


class NetworkError(Exception):
    """A network refused, or could not be reached. The text is for the customer."""

    def __init__(self, en: str, he: str = "", status: int = 0):
        super().__init__(en)
        self.he = he or en
        self.status = status

    def text(self, language: str) -> str:
        return self.he if language == "he" else str(self)


@dataclass
class Published:
    post_id: str = ""
    url: str = ""


class Network:
    name = ""
    label = ""
    can_publish = True

    def __init__(self, token: str, page_id: str = ""):
        self.token = token
        self.page_id = page_id or ""

    async def publish(self, text: str, media_urls: List[str]) -> Published:
        raise NotImplementedError

    async def stats(self) -> Dict[str, Any]:
        return {}

    def _auth(self) -> Dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}

    def _client(self, timeout: float = TIMEOUT) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=timeout)

    async def _send(self, client: httpx.AsyncClient, method: str, url: str, **kwargs) -> httpx.Response:
        try:
            return await client.request(method, url, **kwargs)
        except httpx.TimeoutException:
            if method != "GET":
                # It may have arrived all the same. Trying again on a guess is
                # how a post goes out twice.
                raise NetworkError(
                    f"{self.label} did not answer in time - look at the account before trying again",
                    f"{self.label} לא ענה בזמן. כדאי לבדוק בחשבון אם הפוסט עלה לפני שמנסים שוב",
                )
            raise NetworkError(f"{self.label} did not answer in time", f"{self.label} לא ענה בזמן")
        except httpx.HTTPError as exc:
            # The class name only: the text of these can carry the address.
            raise NetworkError(
                f"{self.label} could not be reached ({type(exc).__name__})",
                f"לא הצלחנו להגיע ל-{self.label}",
            )

    def _refusal(self, answer: httpx.Response) -> NetworkError:
        """The network's own words about what went wrong."""
        message = ""
        try:
            body = answer.json()
            error = body.get("error")
            if isinstance(error, dict):
                message = error.get("message") or ""
            message = (
                message or body.get("detail") or body.get("message")
                or body.get("error_description") or body.get("title")
                or (error if isinstance(error, str) else "")
            )
        except (ValueError, AttributeError):
            message = answer.text[:200]
        code = f"(HTTP {answer.status_code})"
        if answer.status_code == 401:
            return NetworkError(
                f"{self.label}: the connection expired or was cancelled - connect it again {code}",
                f"{self.label}: החיבור פג או בוטל. צריך לחבר מחדש {code}",
                answer.status_code,
            )
        return NetworkError(
            f"{self.label}: {message or 'request refused'} {code}",
            f"{self.label} דחה את הבקשה: {message or 'ללא הסבר'} {code}",
            answer.status_code,
        )


# ── Media ───────────────────────────────────────────────────────────────────

_VIDEO = re.compile(r"\.(mp4|mov|m4v|webm)$", re.IGNORECASE)


def is_video(url: str) -> bool:
    path = urlsplit(url).path
    return bool(_VIDEO.search(path)) or "/video/upload/" in path


async def _public(url: str) -> None:
    """Refuse anything but a public https address, so a link in a chat can
    never be used to read something inside our own network."""
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname:
        raise NetworkError("The file needs a full https:// address", "צריך כתובת https:// מלאה של הקובץ")
    try:
        found = await asyncio.get_running_loop().getaddrinfo(
            parts.hostname, parts.port or 443, type=socket.SOCK_STREAM
        )
    except OSError:
        raise NetworkError(
            f"The address of the file was not found ({parts.hostname})",
            f"הכתובת של הקובץ לא נמצאה ({parts.hostname})",
        )
    for entry in found:
        if not ipaddress.ip_address(entry[4][0].split("%")[0]).is_global:
            raise NetworkError("The file is not at a public address", "הקובץ לא נמצא בכתובת ציבורית")


async def download(url: str, kind: str, limit_mb: int) -> Tuple[bytes, str]:
    """The bytes and type of a picture or a video. `kind` is image or video."""
    limit = limit_mb * 1024 * 1024
    async with httpx.AsyncClient(timeout=120.0, follow_redirects=False) as client:
        for _ in range(4):
            await _public(url)
            try:
                async with client.stream("GET", url) as answer:
                    if answer.is_redirect:
                        url = urljoin(url, answer.headers.get("location", ""))
                        continue
                    if answer.status_code != 200:
                        raise NetworkError(
                            f"The file could not be opened (HTTP {answer.status_code})",
                            f"אי אפשר לפתוח את הקובץ (HTTP {answer.status_code})",
                        )
                    content_type = answer.headers.get("content-type", "").split(";")[0].strip().lower()
                    if not content_type.startswith(f"{kind}/"):
                        raise NetworkError(
                            f"The file is not {'a video' if kind == 'video' else 'a picture'}",
                            f"הקובץ הוא לא {'סרטון' if kind == 'video' else 'תמונה'}",
                        )
                    data = bytearray()
                    async for chunk in answer.aiter_bytes():
                        data += chunk
                        if len(data) > limit:
                            raise NetworkError(
                                f"The file is larger than {limit_mb} MB",
                                f"הקובץ גדול מ-{limit_mb} MB",
                            )
                    return bytes(data), content_type
            except httpx.HTTPError as exc:
                raise NetworkError(
                    f"The file could not be opened ({type(exc).__name__})", "אי אפשר לפתוח את הקובץ"
                )
    raise NetworkError("The file could not be opened (too many redirects)", "אי אפשר לפתוח את הקובץ")
