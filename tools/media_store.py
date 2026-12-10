"""Where generated and uploaded media live.

A file written to the container's disk does not survive a deploy. UPLOAD_DIR
defaults to /tmp, Railway replaces the filesystem on every release, and there
is no volume mounted — so every image this service has ever generated is gone
the next time it ships.

That is not just untidy. Facebook and LinkedIn fetch a post's image from its
URL *after* we hand them the link, and a scheduled post fetches it later
still. An image that vanished in a redeploy becomes a post published without
its image, and the only trace is a 404 for /uploads/post_*.png in the logs —
which is exactly what those 404s were.

So: upload to Cloudinary when it is configured, and keep the local disk as a
fallback for development and for an instance that has no credentials. The
fallback is the old behaviour, no worse than before.
"""

import logging
import os
from typing import Optional

logger = logging.getLogger(__name__)

_REQUIRED = ("CLOUDINARY_CLOUD_NAME", "CLOUDINARY_API_KEY", "CLOUDINARY_API_SECRET")


def is_configured() -> bool:
    return all(os.getenv(k) for k in _REQUIRED)


def missing_vars() -> list:
    return [k for k in _REQUIRED if not os.getenv(k)]


def upload(data: bytes, public_id: str, resource_type: str = "image") -> Optional[str]:
    """Store bytes durably and return a public URL.

    Returns None when Cloudinary is not configured or the upload fails, which
    tells the caller to fall back to writing the file locally. Never raises:
    losing the image entirely would be worse than serving one that expires.
    """
    if not is_configured():
        logger.info(
            "[media_store] Cloudinary not configured (missing %s) — using local disk, "
            "which does not survive a deploy",
            ", ".join(missing_vars()),
        )
        return None

    try:
        import cloudinary
        import cloudinary.uploader

        cloudinary.config(
            cloud_name=os.getenv("CLOUDINARY_CLOUD_NAME"),
            api_key=os.getenv("CLOUDINARY_API_KEY"),
            api_secret=os.getenv("CLOUDINARY_API_SECRET"),
            secure=True,
        )
        result = cloudinary.uploader.upload(
            data,
            public_id=public_id,
            folder="ilmari-posts",
            resource_type=resource_type,
            overwrite=True,
        )
        url = result.get("secure_url")
        if url:
            logger.info("[media_store] uploaded %s to Cloudinary", public_id)
            return url
        logger.warning("[media_store] Cloudinary returned no secure_url for %s", public_id)
        return None
    except Exception as exc:  # noqa: BLE001 — any failure means fall back
        logger.warning(
            "[media_store] Cloudinary upload failed for %s (%s) — falling back to local disk",
            public_id, exc,
        )
        return None
