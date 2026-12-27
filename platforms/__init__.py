"""The networks this service can work with."""
from __future__ import annotations

import os
from typing import Dict

from .base import Network, NetworkError, Published, is_video
from .facebook import Facebook
from .linkedin import LinkedIn
from .reddit import Reddit
from .twitter import Twitter
from .youtube import YouTube

NETWORKS = {n.name: n for n in (Facebook, Twitter, LinkedIn, YouTube, Reddit)}

LABELS = {
    **{name: network.label for name, network in NETWORKS.items()},
    "instagram": "Instagram",
    "tiktok": "TikTok",
}


def for_customer(tokens: Dict[str, str], page_ids: Dict[str, str]) -> Dict[str, Network]:
    """The accounts a customer connected, from the tokens the site sent."""
    return {
        name: network(tokens[name], (page_ids or {}).get(name) or "")
        for name, network in NETWORKS.items()
        if (tokens or {}).get(name)
    }


def from_environment() -> Dict[str, Network]:
    """The accounts named in this machine's own settings. For the command line
    only - a customer's request never reaches these."""
    names = {
        "facebook": ("FACEBOOK_ACCESS_TOKEN", "FACEBOOK_PAGE_ID"),
        "twitter": ("TWITTER_ACCESS_TOKEN", ""),
        "linkedin": ("LINKEDIN_ACCESS_TOKEN", ""),
        "youtube": ("YOUTUBE_ACCESS_TOKEN", ""),
        "reddit": ("REDDIT_ACCESS_TOKEN", ""),
    }
    return for_customer(
        {name: os.getenv(token, "") for name, (token, _) in names.items()},
        {name: os.getenv(page, "") if page else "" for name, (_, page) in names.items()},
    )


__all__ = [
    "Network", "NetworkError", "Published", "NETWORKS", "LABELS",
    "for_customer", "from_environment", "is_video",
]
