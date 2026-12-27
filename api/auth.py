"""Only the site may use this service.

The address of this service can be found by anyone, and until now it did
whatever any caller asked. Every request from the site is now signed. The key
to check the signature with is public and comes from the site itself, so there
is nothing to configure here and nothing secret to lose.
"""
from __future__ import annotations

import base64
import binascii
import logging
import os
import time
from typing import Optional

import httpx
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from fastapi import HTTPException, Request

logger = logging.getLogger(__name__)

KEY_URL = os.getenv("SITE_KEY_URL", "https://ilmariai.com/api/agent-key")

# How old a signed request may be, in seconds.
MAX_AGE = 300

# A key that stopped matching is fetched again, but not on every bad request.
REFETCH_EVERY = 60
RETRY_EVERY = 5

_key: Optional[Ed25519PublicKey] = None
_fetched_at = 0.0


def _load(text: str) -> Ed25519PublicKey:
    return Ed25519PublicKey.from_public_bytes(base64.b64decode(text, validate=True))


async def _site_key(refresh: bool = False) -> Optional[Ed25519PublicKey]:
    global _key, _fetched_at

    fixed = os.getenv("SITE_PUBLIC_KEY")
    if fixed:
        return _load(fixed)

    if _key is not None and not refresh:
        return _key
    now = time.monotonic()
    if _fetched_at and now - _fetched_at < (REFETCH_EVERY if _key is not None else RETRY_EVERY):
        return _key

    _fetched_at = now
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            answer = await client.get(KEY_URL)
            answer.raise_for_status()
            _key = _load(answer.json()["key"])
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        logger.error("could not fetch the site's key from %s: %s", KEY_URL, exc)
    return _key


def _matches(key: Ed25519PublicKey, signature: bytes, text: bytes) -> bool:
    try:
        key.verify(signature, text)
        return True
    except InvalidSignature:
        return False


async def from_site(request: Request) -> None:
    """Refuse any request the site did not sign within the last few minutes."""
    refused = HTTPException(status_code=401, detail="Not authorized")

    sent_at = request.headers.get("x-ilmari-time", "")
    signature = request.headers.get("x-ilmari-signature", "")
    if not sent_at.isascii() or not sent_at.isdigit() or len(sent_at) > 12 or not signature:
        raise refused
    if abs(time.time() - int(sent_at)) > MAX_AGE:
        raise refused
    try:
        raw = base64.b64decode(signature, validate=True)
    except (binascii.Error, ValueError):
        raise refused

    path = (request.scope.get("raw_path") or request.url.path.encode()).decode("latin-1")
    query = request.scope.get("query_string", b"").decode("latin-1")
    if query:
        path = f"{path}?{query}"
    text = f"{sent_at}.{request.method}.{path}".encode()

    key = await _site_key()
    if key is None:
        raise HTTPException(status_code=503, detail="The service is starting, try again in a moment")
    if _matches(key, raw, text):
        return

    # The site may have changed its key since it was fetched.
    fresh = await _site_key(refresh=True)
    if fresh is None or fresh is key or not _matches(fresh, raw, text):
        raise refused
